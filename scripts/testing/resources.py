"""One private directory and UI resource owner per run, including nested pytest."""

from __future__ import annotations

import asyncio
import json
import os
import socket
from collections.abc import Generator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import AsyncExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from typing import Literal, Never
from uuid import uuid4

from pydantic import BaseModel

RESOURCE_DIR = "LINNEX_TEST_RESOURCE_DIR"
REDUCED_DISPATCH = "reduced-dispatch"
SERIAL_DISPATCH = "serial-dispatch"
DEFER_MODELS = "defer-models"
_SOCKET = "ui.sock"
_BROWSER_STOP_SECONDS = 15
_EMPTY: frozenset[Never] = frozenset()
FlowSeedStage = Literal[
    "flows-tools", "flows-bundles", "flows-mcp-defaults", "flows-mcp-sync",
    "flows-hitl", "flows-variables", "flows-skills",
]
type BrowserProfile = Literal["chromium", "webkit", "chromium-no-media"]


def reduced_workers(workers: int) -> int:
    return min(workers, max(2, workers // 2))


class Startup(BaseModel):
    pid: int
    status: Literal["starting", "ready", "failed"]
    seconds: float = 0.0
    owner: str | None = None
    error_type: str | None = None


def startup_status(directory: Path, name: str) -> Startup | None:
    try:
        data = (directory / f"{name}.startup.json").read_bytes()
    except FileNotFoundError:
        return None
    return Startup.model_validate_json(data, strict=True)


async def wait_for_startup(directory: Path, name: str, current: Startup, *, timeout: float) -> None:
    """Join a published owner. Cancellation, owner death and failed setup never grant access."""
    owner = current.pid
    async with asyncio.timeout(timeout):
        while current.status == "starting":
            try:
                os.kill(owner, 0)
            except ProcessLookupError:
                # The final atomic publication can race the owner's exit.
                final = startup_status(directory, name)
                if final and final.pid == owner and final.status == "ready":
                    return
                break
            await asyncio.sleep(0.05)
            record = startup_status(directory, name)
            if record is None or record.pid != owner:
                break
            current = record
    if current.status != "ready":
        raise RuntimeError(f"Shared setup {name} did not complete in {current.owner or f'pid={owner}'}")


@contextmanager
def startup(directory: Path, name: str, *, join: bool = False, owner: str | None = None) -> Generator[bool]:
    """Publish ownership atomically. An interrupted start cannot authorize a second launch."""
    if not name or not name.replace("-", "").isalnum():
        raise ValueError(f"Invalid resource name: {name}")
    started = monotonic()
    path = directory / f"{name}.startup.json"
    record = Startup(pid=os.getpid(), status="starting", owner=owner)
    pending = path.with_suffix(f".{uuid4().hex}.tmp")
    _ = pending.write_text(record.model_dump_json())
    try:
        path.hardlink_to(pending)
    except FileExistsError:
        if not join:
            raise
        yield False
        return
    finally:
        pending.unlink()
    try:
        yield True
    except BaseException as error:
        record.status = "failed"
        record.error_type = type(error).__name__
        raise
    else:
        record.status = "ready"
    finally:
        record.seconds = round(monotonic() - started, 3)
        _ = pending.write_text(record.model_dump_json())
        _ = pending.replace(path)


@contextmanager
def stack_stage(name: str, *, owner: str | None = None) -> Generator[None]:
    directory = os.environ.get(RESOURCE_DIR)
    if not directory:
        yield
        return
    with startup(Path(directory), name, owner=owner):
        yield


def report_startups(
    directory: Path, report: Path, *, required: frozenset[str] = _EMPTY,
) -> list[str]:
    records: dict[str, Startup] = {}
    for path in sorted(directory.rglob("*.startup.json")):
        name = path.relative_to(directory).as_posix().removesuffix(".startup.json")
        records[name] = Startup.model_validate_json(path.read_bytes(), strict=True)
    _ = report.write_text(json.dumps({k: v.model_dump() for k, v in records.items()}, indent=2))
    failed = {key for key, item in records.items() if item.status != "ready"}
    return sorted(failed | (required - records.keys()))


async def ui_resource(name: BrowserProfile | Literal["centrifugo"]) -> str:
    """Ask the controller for a live endpoint. Never keep addresses between runs."""
    async with asyncio.timeout(130):
        reader, writer = await asyncio.open_unix_connection(Path(os.environ[RESOURCE_DIR]) / _SOCKET)
        try:
            writer.write(f"{name}\n".encode())
            await writer.drain()
            result = (await reader.read()).decode()
        finally:
            writer.close()
            await writer.wait_closed()
        if not result.startswith("ws://127.0.0.1:"):
            raise RuntimeError(f"Could not start {name}: {result}")
        return result


async def _close_browser(name: str, child: asyncio.subprocess.Process) -> None:
    assert child.stdin is not None
    child.stdin.close()
    try:
        async with asyncio.timeout(_BROWSER_STOP_SECONDS):
            code = await child.wait()
    except TimeoutError as error:
        if child.returncode is None:
            child.kill()
        _ = await child.wait()
        raise TimeoutError(f"{name} owner PID {child.pid} did not stop in {_BROWSER_STOP_SECONDS}s") from error
    if code:
        raise RuntimeError(f"{name} owner PID {child.pid} exited with code {code}")


async def _start(name: str, lifetime: AsyncExitStack) -> str:
    if name == "centrifugo":
        from tests.ui.centrifugo_ws_proxy import browser_gateway

        return await lifetime.enter_async_context(browser_gateway())

    import playwright

    driver = Path(playwright.__file__).parent / "driver"
    child = await asyncio.create_subprocess_exec(
        driver / "node", Path(__file__).with_name("browsers.cjs"), driver / "package", name,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, start_new_session=True,
    )
    _ = lifetime.push_async_callback(_close_browser, name, child)
    assert child.stdout is not None
    async with asyncio.timeout(125):
        endpoint = await child.stdout.readline()
    if not endpoint:
        raise RuntimeError(f"Browser process exited before publishing {name}")
    return endpoint.decode().strip()


async def close_profiles(profiles: list[AsyncExitStack]) -> None:
    results = await asyncio.gather(*(profile.aclose() for profile in profiles), return_exceptions=True)
    errors = [error for error in results if isinstance(error, BaseException)]
    if errors:
        raise RuntimeError(f"UI shutdown failed: {errors}") from BaseExceptionGroup("UI shutdown", errors)


async def _serve(directory: Path, listener: socket.socket, stop: socket.socket, warm: frozenset[BrowserProfile]) -> None:
    starts: dict[str, asyncio.Task[str]] = {}
    profiles: list[AsyncExitStack] = []

    async def launch(name: str) -> str:
        if name not in ("chromium", "chromium-no-media", "webkit", "centrifugo"):
            raise ValueError("Unknown UI resource")
        with startup(directory, name, owner="prewarm" if name in warm else "on-demand"):
            profile = AsyncExitStack()
            profiles.append(profile)
            return await _start(name, profile)

    def request(name: str) -> asyncio.Task[str]:
        if name not in starts:
            starts[name] = asyncio.create_task(launch(name))
        return starts[name]

    async def respond(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            name = (await reader.readuntil(b"\n"))[:-1].decode()
            response = await asyncio.shield(request(name))
        except Exception as exc:
            response = str(exc)
        except asyncio.CancelledError:
            writer.close()
            raise
        writer.write(response.encode())
        writer.close()

    try:
        async with await asyncio.start_unix_server(respond, sock=listener, limit=64) as server:
            try:
                for profile in warm:
                    _ = request(profile)
                _ = await asyncio.get_running_loop().sock_recv(stop, 1)
            finally:
                # wait_closed also waits for clients. A lost worker may have opened
                # a socket without ever sending its profile or reading the reply.
                server.close()
                server.abort_clients()
    finally:
        for start in starts.values():
            _ = start.cancel()
        _ = await asyncio.gather(*starts.values(), return_exceptions=True)
        await close_profiles(profiles)


@dataclass(frozen=True, slots=True)
class RunResources:
    directory: Path
    signal: socket.socket
    owner: Future[None]

    def stop(self) -> None:
        self.signal.close()

    async def wait_closed(self) -> None:
        await asyncio.wrap_future(self.owner)


@contextmanager
def run_resources(*, warm: frozenset[BrowserProfile] = _EMPTY) -> Generator[RunResources]:
    """Bind before starting workers. The controller stays responsive during synchronous pytest hooks."""
    # Keep the Unix socket name below macOS sockaddr_un limits regardless of checkout path.
    with TemporaryDirectory(prefix="linnex-", dir="/tmp") as socket_dir, socket.socket(socket.AF_UNIX) as listener:
        directory = Path(socket_dir)
        listener.bind(str(directory / _SOCKET))
        listener.listen()
        stop, signal = socket.socketpair()
        stop.setblocking(False)
        with stop, signal, ThreadPoolExecutor(max_workers=1, thread_name_prefix="ui-owner") as executor:
            owner = executor.submit(asyncio.run, _serve(directory, listener, stop, warm))
            resources = RunResources(directory, signal, owner)
            try:
                yield resources
            finally:
                resources.stop()
                owner.result()
