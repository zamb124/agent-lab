"""Один владелец общих портов, баз и процессов тестового стенда на машине."""

from __future__ import annotations

import asyncio
import fcntl
import os
import sys
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager, suppress
from time import monotonic
from typing import BinaryIO

STACK_LOCK_FD = "LINNEX_TEST_STACK_LOCK_FD"
_LOCK_PATH = "/tmp/linnex-test-stack.lock"
_WEB_PATH = "/tmp/linnex-test-web.lock"
_WAIT_REPORT_SECONDS = 15.0


class StackBusy(RuntimeError):
    """Only a conflicting lease is retryable."""


def _open(*, web: bool = False) -> tuple[BinaryIO, bool]:
    inherited = None if web else os.environ.pop(STACK_LOCK_FD, None)
    if inherited is None:
        fd = os.open(_WEB_PATH if web else _LOCK_PATH, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    else:
        fd = int(inherited)
        if not os.path.samestat(os.fstat(fd), os.stat(_LOCK_PATH, follow_symlinks=False)):
            raise RuntimeError("Invalid inherited test stack lock")
        os.set_inheritable(fd, False)
    return os.fdopen(fd, "r+b"), inherited is None


def _contention(fd: int, observe: Callable[[int], None] | None, label: str) -> str:
    owner = os.pread(fd, 24, 0).strip()
    pid = int(owner) if owner.isdigit() else None
    if observe is not None and pid is not None:
        observe(pid)
    return f"{label} занят. owner_pid={pid or 'unknown'} waiting_pid={os.getpid()}"


def _try_lock(
    handle: BinaryIO, *, wait: bool, observe: Callable[[int], None] | None = None, label: str = "Тестовый стек",
) -> bool:
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        message = _contention(handle.fileno(), observe, label)
        if not wait:
            raise StackBusy(message) from exc
        print(message, file=sys.stderr, flush=True)
        return False
    return True


def _publish(handle: BinaryIO, owner: bool, started: float | None, label: str = "Стек") -> None:
    if owner:
        _ = os.pwrite(handle.fileno(), f"{os.getpid():24d}".encode(), 0)
    if started is not None:
        print(f"{label} получен через {monotonic() - started:.2f} с", file=sys.stderr, flush=True)


def acquire_stack(*, wait: bool = False) -> BinaryIO:
    handle, owner = _open()
    try:
        started = None
        if not _try_lock(handle, wait=wait):
            started = monotonic()
            fcntl.flock(handle, fcntl.LOCK_EX)
        _publish(handle, owner, started)
    except BaseException:
        handle.close()
        raise
    return handle


async def _wait(fd: int, started: float, observe: Callable[[int], None] | None, label: str) -> None:
    # flock belongs to the shared open file description. Only the blocking call
    # runs in a child so cancellation can interrupt it without stranding a thread.
    waiter = await asyncio.create_subprocess_exec(
        sys.executable, "-I", "-S", __file__, str(fd), pass_fds=(fd,),
    )
    try:
        # Observe the current owner without releasing our position in the kernel queue.
        while waiter.returncode is None:
            try:
                async with asyncio.timeout(_WAIT_REPORT_SECONDS):
                    _ = await waiter.wait()
            except TimeoutError:
                print(f"{_contention(fd, observe, label)} elapsed={monotonic() - started:.1f}s", file=sys.stderr, flush=True)
        if waiter.returncode:
            raise RuntimeError(f"Не удалось получить ресурс {label}")
    finally:
        if waiter.returncode is None:
            with suppress(ProcessLookupError):
                waiter.kill()
            _ = await waiter.wait()


@asynccontextmanager
async def resource_lease(
    *, wait: bool, observe: Callable[[int], None] | None = None, web: bool = False,
) -> AsyncGenerator[BinaryIO]:
    """Queue in the kernel while the coordinator supervises independent suites."""
    label = "Веб-набор" if web else "Тестовый стек"
    handle, owner = _open(web=web)
    with handle:
        started = None
        if not _try_lock(handle, wait=wait, observe=observe, label=label):
            started = monotonic()
            await _wait(handle.fileno(), started, observe, label)
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _publish(handle, owner, started, label)
        try:
            yield handle
        finally:
            # Coordinator teardown runs inside the lease, including on SIGINT.
            # A surviving adb daemon can keep an inherited copy open afterwards.
            # Only the original owner may release the shared open file description.
            if owner:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


if __name__ == "__main__":
    fcntl.flock(int(sys.argv[1]), fcntl.LOCK_EX)
