"""Нагрузка на выделенном Linux-узле с программой проверки версии и состояния."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import cast

from apps.sandbox.worker import KataWorker
from scripts.testing.load_metrics import elapsed, timings


@dataclass
class Sample:
    index: int
    queue_ms: float | None = None
    startup_ms: float | None = None
    frame_ms: float | None = None
    completion_ms: float | None = None
    assigned_ms: float | None = None
    result_ms: float | None = None
    total_ms: float = 0
    boot: str | None = None
    error: str | None = None


def available_mib() -> int:
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) // 1024
    raise RuntimeError("missing MemAvailable")


def check_idle(scope: str) -> None:
    for resource in ("tasks", "containers"):
        remaining = subprocess.check_output([
            "/usr/local/bin/ctr", "--namespace", f"linnex-{scope}", resource, "list", "-q",
        ])
        if remaining.strip():
            raise RuntimeError(f"unexpected {resource} in benchmark namespace")


async def series(
    worker: KataWorker, digest: str, *, count: int, parallel: int,
    hold: float, seen: set[str],
) -> bool:
    work = iter(range(count))
    before = available_mib()
    minimum = before
    samples: list[Sample] = []
    started = time.monotonic()

    async def client() -> None:
        for index in work:
            sample = Sample(index)
            initial = time.monotonic()
            try:
                if available_mib() < 1100:
                    raise RuntimeError("node memory reserve")
                async with worker.reserve(digest, build=False, timeout=240) as attempt:
                    sample.queue_ms = round(attempt.queue_ms, 3)
                    sample.startup_ms = round(elapsed(initial) - attempt.queue_ms, 3)
                    if hold:
                        await asyncio.sleep(hold)
                    state = {"sequence": index}
                    payload = json.dumps({
                        "args": {"version": "3.0.0" if index % 2 else "2.5.1"},
                        "state": state, "metadata": {},
                    }).encode()
                    assigned = time.monotonic()
                    raw = await attempt.assign(payload)
                    sample.assigned_ms = elapsed(assigned)
                    sample.result_ms = elapsed(initial)
                    if attempt.completion_ms is None:
                        raise RuntimeError("missing task completion measurement")
                    sample.frame_ms = round(sample.assigned_ms - attempt.completion_ms, 3)
                    sample.completion_ms = round(attempt.completion_ms, 3)
                    answer = cast(dict[str, object], json.loads(raw))
                    boot = answer["boot"]
                    if not isinstance(boot, str) or not boot or boot in seen:
                        raise ValueError("missing or repeated boot")
                    seen.add(boot)
                    sample.boot = boot
                    if (
                        answer["state"] != state or answer["ok"] is not (index % 2 == 0)
                        or answer["routes"] != 0 or answer["writable"] is not False
                        or answer["source"] is not False
                    ):
                        raise ValueError("invalid guest result")
            except Exception as exc:
                sample.error = f"{type(exc).__name__}: {str(exc)[:256]}"
            sample.total_ms = elapsed(initial)
            samples.append(sample)
            print(json.dumps({"parallel": parallel, "hold": hold, **asdict(sample)}), flush=True)

    async with asyncio.TaskGroup() as group:
        clients = [group.create_task(client()) for _ in range(parallel)]
        while any(not task.done() for task in clients):
            minimum = min(minimum, available_mib())
            await asyncio.sleep(0.2)
    duration = elapsed(started)
    failures = sum(s.error is not None for s in samples)
    print(json.dumps({
        "summary": True, "parallel": parallel, "slots": worker.capacity.slots, "hold": hold, "count": count,
        "errors": failures, "elapsed_ms": duration,
        "success_per_second": round((count - failures) * 1000 / duration, 4),
        "before_mib": before, "minimum_mib": minimum,
        "queue_ms": timings([s.queue_ms for s in samples if s.queue_ms is not None]),
        "startup_ms": timings([s.startup_ms for s in samples if s.startup_ms is not None]),
        "frame_ms": timings([s.frame_ms for s in samples if s.frame_ms is not None]),
        "completion_ms": timings([s.completion_ms for s in samples if s.completion_ms is not None]),
        "assigned_ms": timings([s.assigned_ms for s in samples if s.assigned_ms is not None]),
        "result_ms": timings([s.result_ms for s in samples if s.result_ms is not None]),
        "total_ms": timings([s.total_ms for s in samples]),
    }), flush=True)
    return len(samples) == count and failures == 0


class _Args(argparse.Namespace):
    count: int = 0
    clients: list[int] = []
    digest: str = ""
    hold: float = 0


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--digest", required=True)
    _ = parser.add_argument("--count", type=int, required=True)
    _ = parser.add_argument("--clients", type=int, nargs="+", required=True)
    _ = parser.add_argument("--hold", type=float, default=0)
    args = parser.parse_args(namespace=_Args())
    if not 0 <= args.hold <= 30 or not all(
        1 <= clients <= min(args.count, 256) for clients in args.clients
    ):
        parser.error("invalid concurrency, count or hold")
    scope = hashlib.sha256(b"local").hexdigest()
    check_idle(scope)
    worker = KataWorker(scope)
    seen = {Path("/proc/sys/kernel/random/boot_id").read_text().strip()}
    ok = True
    for clients in args.clients:
        passed = await series(
            worker, args.digest, count=args.count, parallel=clients,
            hold=args.hold, seen=seen,
        )
        check_idle(scope)
        ok = ok and passed
    if not ok:
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
