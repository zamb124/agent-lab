"""Run the shipping Swift decoder through a real, loopback-only, TLS pass-through tunnel."""

import asyncio
import hashlib
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from core.push.preview import inline_preview

CUT_AFTER = 12 * 1024
PreviewMode = Literal["full", "cached", "interrupt", "slow"]


def cached_png(entry: bytes) -> bytes:
    """Check the actual disk entry independently of either platform's decoder."""
    start = entry.index(b"\x89PNG\r\n\x1a\n")
    end = entry.index(b"IEND\xaeB\x60\x82", start) + 8
    image = entry[start:end]
    assert 1024 < len(image) <= 1_048_576
    assert hashlib.sha256(image).digest() in entry
    return image


def damage_preview(entry: bytes) -> tuple[int, bytes]:
    image = cached_png(entry)
    offset = entry.index(image) + len(image) // 2
    damaged = bytearray(entry)
    damaged[offset] ^= 1
    return offset, bytes(damaged)


@asynccontextmanager
async def preview_link(mode: PreviewMode) -> AsyncGenerator[int]:
    requests = 0
    traffic = 0
    timings: dict[str, int] = {}
    done = asyncio.Event()

    async def relay(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        nonlocal traffic, requests
        upstream = None
        try:
            header = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 8)
            if not header.startswith(b"CONNECT linnex.io:443 HTTP/1."):
                return
            requests += 1
            loop = asyncio.get_running_loop()
            start = loop.time()

            def mark(stage: str) -> None:
                timings[stage] = round(1000 * (loop.time() - start))

            server, upstream = await asyncio.open_connection("linnex.io", 443)
            mark("connected_ms")
            writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            await writer.drain()

            async def forward(source: asyncio.StreamReader, target: asyncio.StreamWriter, *, inbound: bool) -> None:
                nonlocal traffic
                remaining = CUT_AFTER
                # Only the bandwidth-limited case needs pacing in small chunks.
                chunk = 1024 if inbound and mode == "slow" else 64 * 1024
                while data := await source.read(chunk):
                    if inbound and mode == "slow":
                        await asyncio.sleep(len(data) / 2048)
                    if inbound and mode == "interrupt":
                        data = data[:remaining]
                        remaining -= len(data)
                    target.write(data)
                    await target.drain()
                    if inbound:
                        if not traffic:
                            mark("first_ms")
                        traffic += len(data)
                        if traffic > CUT_AFTER and "past_cut_ms" not in timings:
                            mark("past_cut_ms")
                        mark("last_ms")
                        if not remaining:
                            return

            tasks = [asyncio.create_task(forward(reader, upstream, inbound=False)),
                     asyncio.create_task(forward(server, writer, inbound=True))]
            _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                _ = task.cancel()
            _ = await asyncio.gather(*tasks, return_exceptions=True)
        except (OSError, TimeoutError, asyncio.IncompleteReadError):
            pass
        finally:
            if upstream:
                upstream.close()
                done.set()
            writer.close()

    async with await asyncio.start_server(relay, "127.0.0.1", 0) as listener:
        try:
            yield listener.sockets[0].getsockname()[1]
        finally:
            # Android may keep the HTTP connection alive after the completed
            # banner. End this test's tunnel before waiting for relay shutdown.
            listener.close()
            listener.close_clients()
            print(mode, traffic, "encrypted bytes", "connections", requests, timings)
        if mode == "cached":
            assert requests == 0 and traffic == 0
            return
        async with asyncio.timeout(10):
            _ = await done.wait()
        if traffic == 0:
            raise AssertionError("No encrypted bytes from the origin")
        if mode == "interrupt":
            assert traffic == CUT_AFTER and requests == 1, (traffic, requests)
        if mode == "full":
            assert traffic > CUT_AFTER and requests == 1, (traffic, requests, timings)


async def check(command: list[str], mode: PreviewMode, cache: Path) -> None:
    preview = await inline_preview({"image": "https://linnex.io/static/core/pwa/icons/icon-192x192.png"})
    assert preview
    async with preview_link(mode) as port:
        process = await asyncio.create_subprocess_exec(*command, str(port), mode, cache, preview)
        if await process.wait() != 0:
            raise RuntimeError(f"Preview failed: {mode}")


async def check_disk(command: list[str], disk: Path) -> None:
    """Each miss must be rejected by the Swift reader before the original can replace it."""
    png = Path("core/frontend/static/pwa/icons/icon-192x192.png").resolve(strict=True)
    for state in ("empty", "bit-flip", "truncated"):
        if state == "bit-flip":
            offset, damaged = damage_preview(disk.read_bytes())
            _ = disk.write_bytes(damaged)
            print("changed one bit at offset", offset)
        elif state == "truncated":
            _ = disk.write_bytes(disk.read_bytes()[:4])
        writer = await asyncio.create_subprocess_exec(*command, "disk", png, disk)
        if await writer.wait() != 0:
            raise RuntimeError(f"Disk cache validation failed: {state}")
        snapshot = disk.read_bytes()
        assert cached_png(snapshot) == png.read_bytes()
        await check(command, "cached", disk)
        assert disk.read_bytes() == snapshot
        print("OK disk recovery", state)


async def main() -> None:
    simulator = os.environ.get("LINNEX_PREVIEW_SIMULATOR")
    sdk = ["xcrun", "--sdk", "iphonesimulator", "swiftc", "-target", "arm64-apple-ios17.0-simulator"] if simulator else ["swiftc"]
    run = ["xcrun", "simctl", "spawn", simulator] if simulator else []
    with TemporaryDirectory() as temp:
        executable = Path(temp) / "preview"
        compiler = await asyncio.create_subprocess_exec(
            *sdk, "-O", "-o", executable, "mobile/ios/App/NotificationService/Preview.swift", "mobile/scripts/CheckPreview.swift",
        )
        if await compiler.wait() != 0:
            raise RuntimeError("Swift compilation failed")
        command = [*run, str(executable)]
        jpeg = Path("apps/flows/static/demo_cards/lawyer.jpg").resolve(strict=True)
        decoder = await asyncio.create_subprocess_exec(*command, "jpeg", jpeg)
        if await decoder.wait() != 0:
            raise RuntimeError("JPEG validation failed")
        await check_disk(command, Path(temp) / "disk.plist")
        cache = Path(temp) / "preview.plist"
        # A first notification has no disk entry. Inline JPEG must work even before a successful download.
        await check(command, "slow", cache)
        assert not cache.exists(), "An incomplete first download poisoned the cache"
        await check(command, "full", cache)
        assert cache.is_file(), "Preview cache was not saved"
        original = cache.read_bytes()
        await check(command, "cached", cache)
        assert cache.read_bytes() == original
        offset, damaged = damage_preview(original)
        _ = cache.write_bytes(damaged)
        print("changed one bit at offset", offset, "of", len(original))
        await check(command, "interrupt", cache)
        assert cache.read_bytes() == damaged
        await check(command, "full", cache)
        assert cached_png(cache.read_bytes()) == cached_png(original)
        _ = cache.write_bytes(b"truncated")
        await check(command, "slow", cache)
        assert cache.read_bytes() == b"truncated"
        await check(command, "interrupt", cache)
        assert cache.read_bytes() == b"truncated"
        await check(command, "full", cache)
        assert cached_png(cache.read_bytes()) == cached_png(original)
        await check(command, "cached", cache)


if __name__ == "__main__":
    asyncio.run(main())
