"""Operations on a disposable mobile test device. No commands target the default device."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Protocol


class PageView(Protocol):
    async def evaluate(self, expression: str) -> object: ...
    async def close(self) -> None: ...


class Device(Protocol):
    async def launch(self) -> str: ...
    async def terminate(self) -> None: ...
    async def attach(self, pid: str) -> PageView: ...
    async def screenshot(self, path: Path) -> None: ...
    async def stage(self, path: Path) -> None: ...
    async def choose(self, name: str) -> None: ...


async def execute(*args: str) -> str:
    process = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        stdout, stderr = await process.communicate()
    except asyncio.CancelledError:
        if process.returncode is None:
            process.kill()
            _ = await process.wait()
        raise
    if process.returncode:
        raise RuntimeError(f"{args[0]}: {stderr.decode()}")
    return stdout.decode().strip()
