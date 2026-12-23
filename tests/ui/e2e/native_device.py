"""Operations on a disposable mobile test device. No commands target the default device."""

from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path
from typing import Protocol

from tests.fixtures.process import spawn_tool


class PageView(Protocol):
    async def evaluate(self, expression: str, *, await_promise: bool = False) -> object: ...
    async def close(self) -> None: ...


def launch_timings(log: str) -> dict[str, int]:
    """One first frame per PID. All offsets use the native controller's monotonic clock."""
    event, = re.finditer(r"first_route_ms=(\d+) panel_ms=(\d+) remote_ms=(\d+) retry_ms=(\d+) entry_ms=(\d+)", log)
    route, panel, remote, retry, entry = map(int, event.groups())
    assert 0 < panel <= entry <= remote <= route and (retry == 0 or panel <= retry <= route), event.group()
    return {"native_first_route_ms": route, "native_entry_ms": entry, "native_panel_ms": panel, "native_remote_ms": remote, "native_retry_ms": retry}


class Device(Protocol):
    async def launch(self) -> str: ...
    async def launch_timings(self, pid: str) -> dict[str, int]: ...
    async def retry_visible(self, *, title: str | None = None) -> bool: ...
    async def press_retry(self) -> None: ...
    async def terminate(self) -> None: ...
    async def attach(self, pid: str) -> PageView: ...
    async def screenshot(self, path: Path) -> None: ...
    async def stage(self, path: Path) -> None: ...
    async def choose(self, name: str) -> None: ...


async def execute(*args: str, timeout: float = 45) -> str:
    process = await spawn_tool(*args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        async with asyncio.timeout(timeout):
            stdout, stderr = await process.communicate()
    except (TimeoutError, asyncio.CancelledError) as error:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            _ = await process.communicate()
        if isinstance(error, TimeoutError):
            raise TimeoutError(f"{args[0]} did not respond within {timeout:g}s") from error
        raise
    if process.returncode:
        raise RuntimeError(f"{args[0]}: {stderr.decode()}")
    return stdout.decode().strip()


if __name__ == "__main__":
    # The provisioning shell and native scenarios use the same bounded device calls.
    print(asyncio.run(execute(*sys.argv[2:], timeout=float(sys.argv[1]))))
