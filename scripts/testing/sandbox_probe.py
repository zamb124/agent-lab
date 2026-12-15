"""Запускается на узле Kata из sandbox_latency. Все интервалы на одних монотонных часах."""

from __future__ import annotations

import asyncio
import json
import sys
import time

if __name__ == "__main__":
    sys.path.insert(0, "/opt/linnex")
    from worker import KataWorker


class Probe:
    """Контроль порядка маркеров, результата и возвращённого состояния."""

    def __init__(self, index: int, *, markers: bool) -> None:
        self.expected = ("probe.enter", "probe.leave") if markers else ()
        self.events: list[float] = []
        self.index = index
        self.payload = json.dumps({"args": {"x": index}, "state": {}, "metadata": {}}).encode()

    async def mark(self, body: bytes) -> bytes:
        received = time.monotonic()
        if len(self.events) >= len(self.expected) or json.loads(body)["name"] != self.expected[len(self.events)]:
            raise ValueError("unexpected probe event")
        self.events.append(received)
        return b'{"status":"ok","result":null,"state":null}'

    def report(self, language: str, raw: bytes, start: float, **metrics: float) -> None:
        result = json.loads(raw)
        if (
            result["status"] != "completed" or result["result"] != {"ok": self.index + 1}
            or result["state"] != {"x": self.index + 1} or len(self.events) != len(self.expected)
        ):
            raise RuntimeError(f"invalid {language} benchmark result")
        if self.events:
            metrics["entry"] = (self.events[0] - start) * 1000
            metrics["turn"] = (self.events[1] - self.events[0]) * 1000
        print(json.dumps({
            "name": language, "run": self.index, **{key: round(value, 3) for key, value in metrics.items()},
        }), flush=True)


async def main() -> None:
    programs = json.loads(sys.argv[1])
    count = int(sys.argv[2])
    markers = bool(int(sys.argv[3]))
    worker = KataWorker(programs.pop("scope"))
    for index in range(count):
        for language, digest in programs.items():
            probe = Probe(index, markers=markers)
            start = time.monotonic()
            if not await worker.installed(digest):
                raise RuntimeError("missing published program")
            checked = time.monotonic()
            async with worker.reserve(digest, build=False, timeout=60) as attempt:
                ready = time.monotonic()
                raw = await attempt.assign(probe.payload, call=probe.mark if markers else None)
                done = time.monotonic()
            end = time.monotonic()
            completion = attempt.completion_ms
            if completion is None:
                raise RuntimeError("missing completion measurement")
            metrics = {
                "installed": (checked - start) * 1000,
                "queue": attempt.queue_ms,
                "startup": (ready - checked) * 1000 - attempt.queue_ms,
                "frame": (done - ready) * 1000,
                "completion": completion,
                "release": (end - done) * 1000 - completion,
                "total": (end - start) * 1000,
            }
            probe.report(language, raw, ready, **metrics)


if __name__ == "__main__":
    asyncio.run(main())
