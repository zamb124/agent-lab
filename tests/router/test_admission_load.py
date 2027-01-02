"""Admission and settlement against real PG, OpenFGA and a local provider, without HTTP control."""

import asyncio
import json
import os
import time
from contextlib import AsyncExitStack
from decimal import Decimal
from pathlib import Path

import httpx2
import pytest

from apps.frontend.di import FrontendDi
from core.ai.router_control import RouterControl
from core.models.billing_models import UsageRecord
from core.models.identity_models import Company
from core.models.router_operation import RouterOperation
from core.utils.time import utcnow
from scripts.testing.load_metrics import elapsed, timings
from scripts.testing.paths import RUN_DIR
from scripts.testing.router_latency import BillingMode, latency_report
from tests.fixtures.auth import Principal
from tests.fixtures.financial import post_test_movement
from tests.router.application import publish_application
from tests.router.client import Router, published_identity, running_router, wait_publication_ready
from tests.router.linux import binary_digest, selected_image
from tests.router.load_probe import stage_means


@pytest.mark.usefixtures("openai_chat_deployment")
@pytest.mark.timeout(300, func_only=True)
@pytest.mark.parametrize("replicas", [1, 2])
@pytest.mark.parametrize("mode", ["byok", "managed"])
async def test_autonomous_accounting_under_load(
    frontend_client: httpx2.AsyncClient, auth_principal: Principal, frontend_di: FrontendDi, control: RouterControl,
    publication_release: str, router_control_url: Router, router_executable: Path,
    receipt_dsn: str, monkeypatch: pytest.MonkeyPatch, mode: BillingMode, replicas: int, router_binary_sha256: str,
) -> None:
    origin, sends, _ = router_control_url
    access, key, secret = await publish_application(
        auth_principal, frontend_di, control, origin, mode, publication_release, frontend_client, monkeypatch,
    )
    env, access.publisher = published_identity(publication_release)
    await access.publish_catalog(key.key_id)
    extended = os.environ.get("TEST_ROUTER_LOAD") == "extended"
    concurrency = (1, 8, 32, 64, 128) if extended else (1, 8)
    rounds, count = (3, 128) if extended else (1, 32)
    expected = replicas + rounds * count * len(concurrency)
    if mode == "managed":
        _ = await post_test_movement(key.company_id, expected)
    before = await Company.get(key.company_id)
    assert before
    image = selected_image()
    if image:
        router_binary_sha256 = await binary_digest(image)
    since = utcnow()
    urls: list[str] = []
    observed: set[str] = set()
    measurements: list[dict[str, object]] = []
    limits = httpx2.Limits(max_connections=max(concurrency), max_keepalive_connections=max(concurrency))
    async with AsyncExitStack() as stack, httpx2.AsyncClient(trust_env=False, timeout=15, limits=limits) as client:
        for _replica in range(replicas):
            url, _ = await stack.enter_async_context(running_router(
                router_executable, None, identity=env, receipt_dsn=receipt_dsn, isolate_to=origin,
            ))
            urls.append(url)
        assert len(set(urls)) == replicas
        _ = await asyncio.gather(*(wait_publication_ready(client, url, "applications") for url in urls))

        async def submit(slot: int, intent: str) -> float:
            start = time.monotonic()
            reply = await client.post(
                urls[slot % replicas] + "/chat/completions",
                headers={"Authorization": f"Bearer {secret}", "Idempotency-Key": intent},
                json={"model": "test/chat", "messages": [{"role": "user", "content": "token-price"}]},
            )
            duration = elapsed(start)
            assert reply.status_code == 200, reply.status_code
            assert reply.json()["choices"][0]["message"]["content"] == "ok"
            operation = reply.headers["x-request-id"]
            assert operation and operation not in observed
            observed.add(operation)
            return duration

        async def metrics() -> list[str]:
            responses = await asyncio.gather(*(client.get(url.removesuffix("/v1") + "/metrics") for url in urls))
            assert all(response.status_code == 200 for response in responses)
            return [response.text for response in responses]

        _ = await asyncio.gather(*(submit(i, f"warmup-{i}") for i in range(replicas)))
        snapshot = await metrics()
        for iteration in range(rounds):
            for limit in concurrency:
                slots = asyncio.Semaphore(limit)

                async def run(index: int) -> float:
                    async with slots:
                        return await submit(index, f"load-{iteration}-{limit}-{index}")

                start = time.monotonic()
                durations = await asyncio.gather(*(run(i) for i in range(count)))
                duration = elapsed(start)
                current = await metrics()
                stages = latency_report(snapshot, current, mode=mode, samples=[count // replicas] * replicas)
                means = [stage_means(a, b) for a, b in zip(snapshot, current, strict=True)]
                for replica in means:
                    assert {"admission", "admission_identity", "admission_roles", "confirmation"} <= replica.keys()
                measurements.append({
                    "parallelism": limit, "round": iteration + 1, "duration_ms": duration,
                    "client_ms": timings(durations), "stages": stages, "replica_means_ms": means,
                })
                snapshot = current
    assert len(observed) == expected
    assert sends == ["Bearer client-key" if mode == "byok" else "Bearer provider-key"] * expected
    rows = await RouterOperation.objects.filter(principal_id=key.key_id).all()
    assert len(rows) == expected and {row.operation_id for row in rows} == observed
    charge = Decimal("0.105") if mode == "managed" else Decimal(0)
    assert all(
        row.state == "settled" and row.receipt and row.pending_receipt is None
        and row.charged_rub == charge and row.held_rub == 0 and row.usage_id
        for row in rows
    )
    usage = await UsageRecord.list_unordered_since(key.company_id, since)
    assert len(usage) == expected and all(item.cost == charge for item in usage)
    assert {(item.span_id, item.usage_id) for item in usage} == {(row.operation_id, row.usage_id) for row in rows}
    after = await Company.get(key.company_id)
    assert after and after.balance == before.balance - expected * charge
    assert after.balance_version == before.balance_version + (expected if mode == "managed" else 0)
    report = {
        "mode": mode, "replicas": replicas, "router_binary_sha256": router_binary_sha256, "linux_image": image,
        "requests_including_warmup": expected, "usage_records": len(usage), "provider_calls": len(sends),
        "charged_rub": str(expected * charge), "measurements": measurements,
    }
    _ = (RUN_DIR / f"router-latency-{mode}-{replicas}.json").write_text(json.dumps(report, indent=2))
