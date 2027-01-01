"""Join the loopback probe to its control intervals without exporting IDs or changing public headers."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from time import monotonic

from fastapi import Request
from fastapi.responses import JSONResponse

from core.api.router_control import RouterControlHttp
from core.types import JsonObject, parse_json_object
from scripts.testing.load_metrics import timings


@dataclass(frozen=True, slots=True)
class Interval:
    start: float
    end: float
    stages: str


class ProbeTraces:
    def __init__(self, http: RouterControlHttp) -> None:
        self._handle: Callable[[Request, str], Awaitable[JSONResponse]] = http.handle
        self._intervals: dict[tuple[str, str], Interval] = {}

    async def handle(self, request: Request, action: str) -> JSONResponse:
        start = monotonic()
        result = await self._handle(request, action)
        end = monotonic()
        if result.status_code == 200 and action in {"admit", "finish"}:
            identity = parse_json_object(bytes(result.body))["operation_id"]
            assert isinstance(identity, str)
            key = identity, action
            assert key not in self._intervals
            self._intervals[key] = Interval(start, end, result.headers.get("server-timing", ""))
        return result

    def _sample(self, sample: JsonObject, *, routed: bool) -> dict[str, float]:
        identity = sample.pop("operation_id")
        start = sample.pop("started")
        end = sample.pop("ended")
        if not routed:
            return {}
        assert isinstance(identity, str) and isinstance(start, float) and isinstance(end, float)
        admit = self._intervals.pop((identity, "admit"))
        finish = self._intervals.pop((identity, "finish"))
        # Probe and server run on the same host and use the same monotonic clock.
        edges = [start, admit.start, admit.end, finish.start, finish.end, end]
        assert edges == sorted(edges)
        names = ["to_control", "admission", "between_handlers", "confirmation", "to_client"]
        result = {name: round((edges[i + 1] - edges[i]) * 1000, 3) for i, name in enumerate(names)}
        stages: dict[str, float] = {}
        for field in admit.stages.split(", "):
            name, value = field.split(";dur=")
            assert name not in stages and float(value) >= 0
            stages[name] = float(value)
        assert set(stages) == {"planning", "egress", "key_lock", "company_lock", "resolve", "reserve", "commit"}
        assert sum(stages.values()) <= result["admission"] + 0.01
        result.update(stages)
        sample["trace_ms"] = {name: value for name, value in result.items()}
        return result

    def annotate(self, report: JsonObject) -> None:
        runs = report["runs"]
        assert isinstance(runs, list)
        for run in runs:
            assert isinstance(run, dict)
            warmup, samples, routed = run["warmup"], run["samples"], run["router"]
            assert isinstance(warmup, dict) and isinstance(samples, list) and isinstance(routed, bool)
            _ = self._sample(warmup, routed=routed)
            traces: list[dict[str, float]] = []
            for sample in samples:
                assert isinstance(sample, dict)
                traces.append(self._sample(sample, routed=routed))
            if routed:
                limit = run["parallelism"]
                assert isinstance(limit, int) and 0 < limit < len(traces)
                for label, group in (("first_group_ms", traces[:limit]), ("remaining_ms", traces[limit:])):
                    run[label] = {
                        name: {key: value for key, value in timings([row[name] for row in group]).items()}
                        for name in traces[0]
                    }
        assert not self._intervals
