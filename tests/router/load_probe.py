"""Small loopback-only load generator. Receive test credentials over stdin, emit timings only."""

import asyncio
import json
import sys
import time
from collections import Counter
from dataclasses import asdict, dataclass
from importlib.metadata import version
from platform import python_version
from urllib.parse import urlsplit

import httpx2

from core.types import parse_json_object, require_json_object
from scripts.testing.load_metrics import elapsed, timings


@dataclass(frozen=True, slots=True)
class Sample:
    status: str
    queue_ms: float
    request_ms: float
    total_ms: float


async def run(base: str, key: str, model: str, *, rate: int, reuse: bool) -> dict[str, object]:
    endpoint = urlsplit(base)
    if endpoint.scheme != "http" or endpoint.hostname != "127.0.0.1" or not endpoint.port:
        raise ValueError("Only the local Router test fixture may be measured")
    limit = 4
    slots = asyncio.Semaphore(limit)
    prompt = "x" * 1024
    async with httpx2.AsyncClient(
        trust_env=False, follow_redirects=False, timeout=10,
        limits=httpx2.Limits(max_connections=limit, max_keepalive_connections=limit if reuse else 0),
    ) as client:
        async def request(at: float) -> Sample:
            if rate:
                await asyncio.sleep(max(0, at - time.monotonic()))
            async with slots:
                start = time.monotonic()
                if not rate:
                    at = start
                try:
                    result = await client.post(
                        base + "/chat/completions", headers={"authorization": f"Bearer {key}"},
                        json={"model": model, "messages": [{"role": "user", "content": prompt}]},
                    )
                    status = str(result.status_code)
                    if result.status_code == 200:
                        choices = parse_json_object(result.content)["choices"]
                        assert isinstance(choices, list) and len(choices) == 1
                        message = require_json_object(require_json_object(choices[0])["message"])
                        assert message["content"] == prompt
                except httpx2.TransportError as error:
                    status = type(error).__name__
                return Sample(status, round((start - at) * 1000, 3), elapsed(start), elapsed(at))

        warmup = await request(time.monotonic())
        start = time.monotonic()
        samples = await asyncio.gather(*(request(start + (i / rate if rate else 0)) for i in range(12)))
        return {
            "rate_per_second": rate or None, "parallelism": limit, "keepalive": reuse,
            "duration_ms": elapsed(start), "warmup": asdict(warmup),
            "statuses": dict(Counter(s.status for s in samples)),
            "total_ms": timings([s.total_ms for s in samples]),
            "request_ms": timings([s.request_ms for s in samples]),
            "samples": [asdict(s) for s in samples],
        }


async def main() -> None:
    source = parse_json_object(sys.stdin.buffer.read())
    url, key, provider = source["url"], source["key"], source["provider"]
    assert isinstance(url, str) and isinstance(key, str) and isinstance(provider, str)
    report: list[dict[str, object]] = []
    scenarios = [(0, True), (25, True), (0, False)]
    async with httpx2.AsyncClient(trust_env=False) as metrics:
        metrics_url = url.removesuffix("/v1") + "/metrics"
        baseline = await metrics.get(metrics_url)
        _ = baseline.raise_for_status()
        for offset in range(len(scenarios)):
            for index, (rate, reuse) in enumerate(scenarios[offset:] + scenarios[:offset]):
                first_router = (offset + index) % 2 == 1
                for via_router in (first_router, not first_router):
                    # The parent can time out before stdout has a complete report.
                    # Keep enough progress on stderr to locate the stalled stage.
                    series = f"round={offset + 1} router={via_router} rate={rate} keepalive={reuse}"
                    print(f"probe start {series}", file=sys.stderr, flush=True)
                    sample = await run(
                        url if via_router else provider, key if via_router else "client-key",
                        "test/chat" if via_router else "upstream", rate=rate, reuse=reuse,
                    )
                    print(
                        f"probe responses {series} elapsed_ms={sample['duration_ms']} statuses={sample['statuses']}",
                        file=sys.stderr, flush=True,
                    )
                    if via_router:
                        snapshot = await metrics.get(metrics_url)
                        assert snapshot.status_code == 200
                        sample["cumulative_metrics"] = snapshot.text
                    report.append({"round": offset + 1, "router": via_router, **sample})
    print(json.dumps({
        "python": python_version(), "httpx2": version("httpx2"), "payload_bytes": 1024,
        "initial_metrics": baseline.text, "runs": report,
    }))


if __name__ == "__main__":
    asyncio.run(main())
