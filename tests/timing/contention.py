"""Identify the actual holder of a shared test resource, independently of phase timing."""

import asyncio
import os
import time
from collections.abc import AsyncGenerator, Callable, Generator, Iterator
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager
from pathlib import Path
from typing import TypedDict
from uuid import uuid4

from filelock import AsyncFileLock
from pydantic import TypeAdapter

from scripts.testing.paths import worker_label, write_json
from scripts.testing.resources import RESOURCE_DIR
from tests.timing.measure import append_jsonl, timing_directory

_WAIT_SECONDS = 0.25


class ResourceWait(TypedDict):
    resource: str
    waiting: str
    held_by: str
    seconds: float
    acquired: bool


_WAIT = TypeAdapter(ResourceWait)


def completed_waits(directory: Path) -> list[ResourceWait]:
    return [
        _WAIT.validate_json(line, strict=True)
        for path in sorted(directory.glob("*.waits.jsonl"))
        for line in path.read_text().splitlines()
    ]


def actor() -> str:
    test = os.environ.get("PYTEST_CURRENT_TEST", "session")
    return f"{worker_label()} pid={os.getpid()} {test}"


def _holder(path: Path) -> str:
    try:
        return path.read_text() or "handoff"
    except FileNotFoundError:
        return "handoff"


def active_waits(directory: Path, *, compact: bool = False) -> Iterator[tuple[str, str]]:
    for path in directory.glob("*.waiting"):
        try:
            text = path.read_text()
        except FileNotFoundError:
            continue
        data = _WAIT.validate_json(text, strict=True)
        if compact:
            waiting = data["waiting"].partition(" ")[0]
            owner = data["held_by"].partition(" ")[0]
            yield path.stem, f"{waiting} ждёт {data['resource']} · владелец {owner}"
            continue
        yield path.stem, f"{data['resource']} waiting={data['waiting']} held_by={data['held_by']}"


@contextmanager
def measure_wait(resource: str, holder: Callable[[], str]) -> Generator[None]:
    """Time acquisition only. Successful readers never report themselves as owners."""
    if not os.environ.get("PLATFORM_TEST_TIMING_DIR") or RESOURCE_DIR not in os.environ:
        yield
        return

    directory = timing_directory()
    waiter = directory / f"{uuid4().hex}.waiting"
    record = ResourceWait(resource=resource, waiting=actor(), held_by="", seconds=0, acquired=False)
    started = time.monotonic()

    def announce() -> None:
        record["held_by"] = holder()
        write_json(waiter, record)

    timer = asyncio.get_running_loop().call_later(_WAIT_SECONDS, announce)
    try:
        yield
        record["acquired"] = True
    finally:
        timer.cancel()
        if record["held_by"]:
            waiter.unlink(missing_ok=True)
            record["seconds"] = round(time.monotonic() - started, 4)
            append_jsonl(directory / f"{worker_label()}.waits.jsonl", record)


@asynccontextmanager
async def resource_lock(path: Path, *, timeout: float) -> AsyncGenerator[None]:
    """Exclusive lease for a single-consumer resource."""
    lock = AsyncFileLock(path, timeout=timeout)
    if not os.environ.get("PLATFORM_TEST_TIMING_DIR") or RESOURCE_DIR not in os.environ:
        async with lock:
            yield
        return
    owner = Path(os.environ[RESOURCE_DIR]) / f"{path.stem}.owner"
    async with AsyncExitStack() as lifetime:
        with measure_wait(path.stem, lambda: _holder(owner)):
            _ = await lifetime.enter_async_context(lock)
        _ = owner.write_text(actor())
        try:
            yield
        finally:
            owner.unlink(missing_ok=True)
