"""Агент Linux-узла. Локальный вход оператора, отдельная Kata VM на попытку."""

from __future__ import annotations

import argparse
import asyncio
import fcntl
import json
import re
import signal
import sys
import time
import tomllib
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

KATA_RUNTIME = "/opt/kata/bin/containerd-shim-kata"

_CTR = "/usr/local/bin/ctr"
_IMAGE = "localhost/linnex/program"
_CAPS = (
    "CHOWN", "DAC_OVERRIDE", "FSETID", "FOWNER", "MKNOD", "NET_RAW", "SETGID",
    "SETUID", "SETFCAP", "SETPCAP", "NET_BIND_SERVICE", "SYS_CHROOT", "KILL", "AUDIT_WRITE",
)
_MESSAGE_BYTES = 1 << 20
_BUILD_BYTES = 128 << 20
_FRAME_HEADER = 128
_MAX_CALLS = 128
TaskCall = Callable[[bytes], Awaitable[bytes]]


async def _read(stream: asyncio.StreamReader, limit: int) -> bytes:
    data = bytearray()
    while chunk := await stream.read(65536):
        if len(data) + len(chunk) > limit:
            raise ValueError("worker stream limit exceeded")
        data.extend(chunk)
    return bytes(data)


@dataclass(frozen=True, slots=True)
class NodeCapacity:
    """Лимит узла разделяется всеми процессами и компаниями. Дескриптор живёт до уборки VM."""

    directory: Path
    slots: int
    queue: int

    def __post_init__(self) -> None:
        if type(self.slots) is not int or not 1 <= self.slots <= 256:
            raise ValueError("invalid node slots")
        if type(self.queue) is not int or not 0 <= self.queue <= 1024:
            raise ValueError("invalid node queue")

    @classmethod
    def load(cls) -> NodeCapacity:
        policy: dict[str, object] = tomllib.loads(Path("/etc/linnex/capacity.toml").read_text(encoding="utf-8"))
        if set(policy) != {"slots", "queue"}:
            raise ValueError("invalid node capacity policy")
        slots, queue = policy["slots"], policy["queue"]
        if type(slots) is not int or type(queue) is not int:
            raise ValueError("node capacity must be integers")
        return cls(Path("/run/linnex/slots"), slots=slots, queue=queue)

    @asynccontextmanager
    async def _claim(self, kind: str, count: int, *, wait: bool) -> AsyncGenerator[None]:
        while True:
            for index in range(count):
                with (self.directory / f"{kind}-{index}").open("ab") as handle:
                    try:
                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        continue
                    yield
                    return
            if not wait:
                raise RuntimeError("node queue full")
            await asyncio.sleep(0.05)

    @asynccontextmanager
    async def admit(self) -> AsyncGenerator[None]:
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        async with self._claim("admission", self.slots + self.queue, wait=False):
            async with self._claim("vm", self.slots, wait=True):
                yield


class KataAttempt:
    """Готовая VM принимает один вход. После назначения переиспользование запрещено."""

    def __init__(self, stdin: asyncio.StreamWriter, stdout: asyncio.StreamReader, *, build: bool, queue_ms: float) -> None:
        self.queue_ms: float = queue_ms
        self._stdin: asyncio.StreamWriter = stdin
        self._stdout: asyncio.StreamReader = stdout
        self._build: bool = build
        self._assigned: bool = False

    async def _send(self, header: bytes, body: bytes) -> None:
        if not body or len(body) > _MESSAGE_BYTES or b"\n" in body or b"\r" in body:
            raise ValueError("invalid task input")
        self._stdin.write(header + b" " + body + b"\n")
        await self._stdin.drain()

    async def assign(self, payload: bytes, *, call: TaskCall | None = None) -> bytes:
        if self._assigned:
            raise RuntimeError("attempt already assigned")
        self._assigned = True
        attempt = uuid.uuid4().hex.encode()
        try:
            if len(payload) > _MESSAGE_BYTES or (self._build and (payload or call is not None)):
                raise ValueError("invalid task input")
            await self._send(attempt + b":0:invoke", b"{}" if self._build else payload.strip())
            for seq in range(1, _MAX_CALLS + 2):
                line = await self._stdout.readuntil(b"\n")
                header, _, body = line[:-1].partition(b" ")
                prefix = attempt + b":" + str(seq).encode() + b":"
                if not body or b"\r" in body or len(body) > (_BUILD_BYTES if self._build else _MESSAGE_BYTES):
                    raise ValueError("invalid task frame")
                if header == prefix + b"result":
                    return body
                if header != prefix + b"call" or self._build or seq > _MAX_CALLS:
                    raise ValueError("unexpected task frame")
                if call is None:
                    raise PermissionError("capabilities require a signed invocation")
                await self._send(prefix + b"reply", await call(body))
            raise RuntimeError("task did not finish")
        except asyncio.IncompleteReadError as exc:
            raise RuntimeError("task closed without a result") from exc
        finally:
            self._stdin.close()

    async def relay(self) -> None:
        """Канал оператора передаёт кадры без изменения или повторной сериализации."""
        if self._assigned:
            raise RuntimeError("attempt already assigned")
        self._assigned = True
        source = asyncio.StreamReader(limit=_MESSAGE_BYTES + _FRAME_HEADER)
        transport, _ = await asyncio.get_running_loop().connect_read_pipe(
            lambda: asyncio.StreamReaderProtocol(source), sys.stdin.buffer
        )
        try:
            line = await source.readline()
            async with asyncio.TaskGroup() as streams:
                while line:
                    if not line.endswith(b"\n"):
                        raise ValueError("incomplete task frame")
                    self._stdin.write(line)
                    await self._stdin.drain()
                    incoming = streams.create_task(source.readline())
                    outgoing = streams.create_task(self._stdout.readuntil(b"\n"))
                    done, _ = await asyncio.wait((incoming, outgoing), return_when=asyncio.FIRST_COMPLETED)
                    if incoming in done:
                        raise RuntimeError("operator disconnected or sent an unsolicited frame")
                    _ = sys.stdout.buffer.write(outgoing.result())
                    _ = sys.stdout.buffer.flush()
                    line = await incoming
        finally:
            transport.close()
            self._stdin.close()


async def invoke_node(
    command: tuple[str, ...], *, build: bool, payload: bytes, timeout: int, call: TaskCall | None
) -> bytes:
    """Оператор управляет той же попыткой через stdin и stdout агента узла."""
    process = await asyncio.create_subprocess_exec(
        *command, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        limit=(_BUILD_BYTES if build else _MESSAGE_BYTES) + _FRAME_HEADER,
    )
    try:
        if process.stdin is None or process.stdout is None:
            raise RuntimeError("missing node streams")
        async with asyncio.timeout(timeout + 60):
            attempt = KataAttempt(process.stdin, process.stdout, build=build, queue_ms=0)
            result = await attempt.assign(payload, call=call)
            if await process.stdout.read(1) or await process.wait() != 0:
                raise RuntimeError("invalid node completion")
            return result
    finally:
        if process.stdin is not None:
            process.stdin.close()
        if process.returncode is None:
            try:
                async with asyncio.timeout(30):
                    _ = await process.wait()
            except TimeoutError:
                process.kill()
                _ = await process.wait()


class KataWorker:
    """Доверенная сторона присылает проверенный архив и digest из своей публикации."""

    def __init__(self, scope: str) -> None:
        if re.fullmatch(r"[a-f0-9]{64}", scope) is None:
            raise ValueError("invalid program scope")
        self.capacity: NodeCapacity = NodeCapacity.load()
        self.scope: str = scope
        self._prefix: tuple[str, ...] = (
            _CTR, "--address", "/run/containerd/containerd.sock", "--namespace", f"linnex-{scope}"
        )

    async def invoke(
        self, digest: str, *, build: bool, payload: bytes, timeout: int, call: TaskCall | None = None
    ) -> bytes:
        async with self.reserve(digest, build=build, timeout=timeout) as attempt:
            return await attempt.assign(payload, call=call)

    async def install(self, archive: Path) -> None:
        """Устанавливает экспорт ProgramStore. Запросов к registry нет."""
        with archive.open("rb") as data:
            process = await asyncio.create_subprocess_exec(
                *self._prefix, "--timeout", "5m", "images", "import", "--local",
                "--base-name", _IMAGE, "--digests", "-", stdin=data, stdout=asyncio.subprocess.DEVNULL,
            )
            try:
                if await process.wait() != 0:
                    raise RuntimeError("containerd failed to import local OCI archive")
            finally:
                if process.returncode is None:
                    process.kill()
                    _ = await process.wait()

    async def _reconcile(self, name: str) -> None:
        for resource in ("tasks", "containers"):
            listing = await asyncio.create_subprocess_exec(
                *self._prefix, "--timeout", "10s", resource, "list", "-q",
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            )
            identifiers, _ = await listing.communicate()
            if listing.returncode != 0:
                raise RuntimeError(f"failed to confirm cleanup of {name}")
            if name.encode() not in identifiers.splitlines():
                continue
            args = ["--force"] if resource == "tasks" else []
            remove = await asyncio.create_subprocess_exec(
                *self._prefix, "--timeout", "15s", resource, "delete", *args, name,
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
            )
            if await remove.wait() != 0:
                raise RuntimeError(f"failed to release {resource} for {name}")

    async def _stop(self, name: str, process: asyncio.subprocess.Process) -> None:
        if process.returncode == 0:
            return
        if process.returncode is None:
            if process.stdin is not None:
                process.stdin.close()
            killer = await asyncio.create_subprocess_exec(
                *self._prefix, "--timeout", "10s", "tasks", "kill", "--signal", "SIGKILL",
                "--all", name, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            _ = await killer.wait()
            try:
                async with asyncio.timeout(20):
                    _ = await process.wait()
            except TimeoutError:
                if process.returncode is None:
                    process.kill()
                _ = await process.wait()
        await self._reconcile(name)

    @asynccontextmanager
    async def reserve(
        self, digest: str, *, build: bool, timeout: int
    ) -> AsyncGenerator[KataAttempt]:
        if re.fullmatch(r"sha256:[a-f0-9]{64}", digest) is None:
            raise ValueError("invalid program digest")
        if not 1 <= timeout <= 600:
            raise ValueError("invalid execution request")
        if not Path("/dev/kvm").is_char_device():
            raise RuntimeError("KVM required")
        start = time.monotonic()
        async with asyncio.timeout(timeout), self.capacity.admit():
            queue_ms = (time.monotonic() - start) * 1000
            async with self._start(digest, build=build, queue_ms=queue_ms) as attempt:
                yield attempt

    @asynccontextmanager
    async def _start(
        self, digest: str, *, build: bool, queue_ms: float
    ) -> AsyncGenerator[KataAttempt]:
        name = f"attempt-{uuid.uuid4().hex}"
        drops = [arg for cap in _CAPS for arg in ("--cap-drop", f"CAP_{cap}")]
        argv = [
            *self._prefix, "run", "--runtime", KATA_RUNTIME, "--rm", "--read-only",
            "--user", "65534:65534", "--cpus", "1", "--memory-limit", str(512 << 20),
            "--mount", "type=tmpfs,src=tmpfs,dst=/tmp,options=nosuid:nodev:mode=1777:size=256m",
            *drops, f"{_IMAGE}@{digest}", name,
        ]
        process = await asyncio.create_subprocess_exec(
            *argv, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, limit=(_BUILD_BYTES if build else _MESSAGE_BYTES) + _FRAME_HEADER,
        )
        try:
            if process.stdin is None or process.stdout is None or process.stderr is None:
                raise RuntimeError("containerd task streams are missing")
            async with asyncio.TaskGroup() as streams:
                stderr = streams.create_task(_read(process.stderr, _MESSAGE_BYTES))
                try:
                    expected = b'{"ready":"build"}\n' if build else b'{"ready":"program"}\n'
                    ready = await process.stdout.readuntil(b"\n")
                    if ready != expected:
                        raise RuntimeError("unexpected guest readiness frame")
                    yield KataAttempt(process.stdin, process.stdout, build=build, queue_ms=queue_ms)
                    if not process.stdin.is_closing():
                        raise RuntimeError("attempt released without assignment")
                    if await process.stdout.read(1):
                        raise RuntimeError("guest produced more than one result")
                    if await process.wait() != 0:
                        raise RuntimeError("guest task failed")
                    _ = await stderr
                except (asyncio.IncompleteReadError, RuntimeError) as exc:
                    if process.stdout.at_eof():
                        async with asyncio.timeout(10):
                            details = (await stderr).decode("utf-8", "replace").strip()
                            if details:
                                raise RuntimeError(details) from exc
                    raise
        except ExceptionGroup as failures:
            if len(failures.exceptions) == 1:
                raise failures.exceptions[0] from failures
            raise
        finally:
            async with asyncio.TaskGroup() as releases:
                cleanup = releases.create_task(self._stop(name, process), name=f"release-{name}")
                try:
                    await asyncio.shield(cleanup)
                except asyncio.CancelledError:
                    await cleanup
                    raise


class _Command(argparse.Namespace):
    scope: str = ""
    action: str = ""
    archive: Path = Path()
    digest: str = ""
    timeout: int = 0


async def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--scope", required=True)
    commands = parser.add_subparsers(dest="action", required=True)
    _ = commands.add_parser("install").add_argument("archive", type=Path)
    for action in ("build", "run"):
        command = commands.add_parser(action)
        _ = command.add_argument("digest")
        _ = command.add_argument("--timeout", type=int, required=True)
    args = parser.parse_args(namespace=_Command())
    worker = KataWorker(args.scope)
    task = asyncio.current_task()
    if task is None:
        raise RuntimeError("missing worker task")
    loop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGTERM, task.cancel)
    if args.action == "install":
        await worker.install(args.archive)
        return
    start = time.monotonic_ns()
    async with worker.reserve(args.digest, build=args.action == "build", timeout=args.timeout) as attempt:
        ready = time.monotonic_ns()
        await attempt.relay()
        finished = time.monotonic_ns()
    metrics = json.dumps({
        "queue_ms": attempt.queue_ms,
        "startup_ms": (ready - start) / 1e6 - attempt.queue_ms,
        "execution_ms": (finished - ready) / 1e6,
        "cleanup_ms": (time.monotonic_ns() - finished) / 1e6,
    })
    _ = sys.stderr.write(metrics + "\n")


if __name__ == "__main__":
    asyncio.run(_main())
