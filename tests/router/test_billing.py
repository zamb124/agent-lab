"""SDK → compiled Rust gateway → control domain → Billing and PostgreSQL."""

import asyncio
from collections import Counter
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

import httpx2
import pytest
from openai import ConflictError, InternalServerError

from apps.idle.di import IdleDi
from apps.idle.tasks.router_review_tasks import router_review_tick
from core.ai.models import AIModelRecord
from core.ai.providers import AICapability
from core.ai.router_control import RouterCall, RouterControl
from core.billing.router import (
    RouterBinding,
    RouterDecision,
    RouterDelivery,
    RouterReceipt,
    RouterUsage,
)
from core.db.postgres_service_databases import open_postgres_connection
from core.http.proxy_pool import ProxyPool
from core.http.router_egress import RouterEgress
from core.models.billing_models import UsageRecord
from core.models.billing_resource_price import BillingResourcePrice
from core.models.exchange_rate import ExchangeRate
from core.models.identity_models import Company, User
from core.models.router_operation import RouterOperation
from core.utils.time import utcnow
from tests.fixtures.router_billing import AGE, admission, fresh_test_quote
from tests.fixtures.service_processes import ServiceProcesses
from tests.router.client import Router, running_router, sdk


async def test_long_run_renews_expired_test_quote_once(tmp_path: Path, setup_database_before_tests: None) -> None:
    _ = setup_database_before_tests
    rate_id = str(uuid4())
    expired = utcnow() - AGE
    lock = tmp_path / "quote.lock"
    # XTS keeps the expired record out of other workers' USD/RUB lookups.
    _ = await ExchangeRate.set(ExchangeRate(
        rate_id=rate_id, base_currency="XTS", quote_currency="RUB", rate=80,
        effective_on=expired.date(), fetched_at=expired,
    ))
    try:
        before = utcnow()
        first, second = await asyncio.gather(fresh_test_quote(rate_id, lock), fresh_test_quote(rate_id, lock))
        stored = await ExchangeRate.get(rate_id)
        assert stored is not None and stored.rate == 80
        assert before <= first.fetched_at == second.fetched_at == stored.fetched_at
        assert stored.effective_on == stored.fetched_at.date()
    finally:
        _ = await ExchangeRate.delete_by_id(rate_id)


@pytest.mark.parametrize("key", [
    "openrouter", "managed-openrouter", "wrong-ack", "lost-ack", "outage", "retry-later", "stalled-ack", "stalled-body",
])
async def test_one_request_one_settlement(
    router_url: Router, control: RouterControl, billing_bindings: dict[str, RouterBinding],
    system_user_id: str, usd_rub_rate: ExchangeRate, key: str,
) -> None:
    url, sends, receipts = router_url
    managed = key != "openrouter"
    request = await admission(system_user_id, origin="platform" if managed else "company", balance=10 if managed else 0)
    billing_bindings[f"Bearer {key}"] = request
    headers = {"Idempotency-Key": "private-retry-token"}
    async with sdk(url, key) as client:
        async def ask(message: str) -> None:
            _ = await client.chat.completions.create(
                model="test/chat", messages=[{"role": "user", "content": message}], extra_headers=headers
            )
        if key in {"wrong-ack", "outage", "retry-later"}:
            with pytest.raises(InternalServerError) as lost:
                await ask("private question")
            assert lost.value.status_code == 502
        else:
            await ask("private question")
        for message, code in (("private question", "operation_already_admitted"), ("other", "operation_conflict")):
            with pytest.raises(ConflictError) as conflict:
                await ask(message)
            assert conflict.value.code == code
            assert conflict.value.response.headers["x-should-retry"] == "false"
    assert sends == (["Bearer provider-key"] if managed else ["Bearer client-key"])
    assert receipts == [receipts[0]] * {"lost-ack": 2, "stalled-ack": 2, "stalled-body": 2, "outage": 3}.get(key, 1)
    receipt = RouterReceipt.model_validate(receipts[0])
    operation = await RouterOperation.get(str(receipt.operation_id))
    assert operation and operation.state == "settled" and operation.usage_id
    assert operation.network_path and "127.0.0.1" not in str(operation.network_path)
    assert "private" not in str(operation)
    assert operation.held_rub == 0
    if managed:
        assert operation.tariff and operation.tariff["rate_id"] == usd_rub_rate.rate_id
        assert operation.reservation_id and operation.charged_rub == Decimal("0.0001")
    else:
        assert operation.reservation_id is None and operation.tariff is None and operation.charged_rub == 0
    duplicate = await control.finish(RouterDelivery(receipt))
    assert operation.usage_id == duplicate.usage_id
    usage = await UsageRecord.by_span_and_rule(operation.operation_id, "router:inference")
    assert usage and usage.cost == (Decimal("0.0001") if managed else 0)
    assert isinstance(receipt.usage, RouterUsage)
    assert receipt.usage.prompt_tokens_details and receipt.usage.prompt_tokens_details.cached_tokens == 80
    company = await Company.get(request.company_id)
    assert company and company.balance == (Decimal("9.9999") if managed else 0)


@pytest.mark.parametrize(("code", "hint"), [
    ("insufficient_balance", "баланс"), ("key_daily_limit_exceeded", "00:00 UTC"),
    ("company_budget_exceeded", "месячный бюджет"),
])
async def test_budget_denied_before_provider(
    code: str, hint: str,
    router_url: Router, billing_bindings: dict[str, RouterBinding], system_user_id: str, usd_rub_rate: ExchangeRate
) -> None:
    url, sends, receipts = router_url
    assert usd_rub_rate.rate > 0
    binding = await admission(
        system_user_id, balance=0 if code == "insufficient_balance" else 100,
        budget=5 if code == "company_budget_exceeded" else 0,
    )
    if code == "key_daily_limit_exceeded":
        binding.daily_limit_rub = Decimal(5)
    billing_bindings["Bearer managed-openrouter"] = binding
    async with httpx2.AsyncClient(base_url=url, trust_env=False) as client:
        result = await client.post(
            "chat/completions", headers={"authorization": "Bearer managed-openrouter", "accept-language": "ru"},
            json={"model": "test/chat", "messages": [{"role": "user", "content": "private"}]},
        )
    assert result.status_code == 402 and code in result.text and hint in result.text
    assert not sends and not receipts
    assert await RouterOperation.get(result.headers["x-request-id"]) is None


async def test_crash_after_first_chunk_preserves_hold(
    service_processes: ServiceProcesses,
    control: RouterControl, router_control_url: Router, router_executable: Path, billing_bindings: dict[str, RouterBinding],
    system_user_id: str, usd_rub_rate: ExchangeRate,
) -> None:
    control_url, sends, receipts = router_control_url
    binding = await admission(system_user_id)
    billing_bindings["Bearer managed-openrouter"] = binding
    headers = {"authorization": "Bearer managed-openrouter", "idempotency-key": "stable-key"}
    payload = {"model": "test/chat", "messages": [{"role": "user", "content": "cancel"}], "stream": True}
    async with (
        running_router(router_executable, control_url) as (url, process),
        httpx2.AsyncClient(base_url=url, trust_env=False) as client,
        client.stream("POST", "chat/completions", headers=headers, json=payload) as response,
    ):
        assert response.status_code == 200
        operation_id = response.headers["x-request-id"]
        assert b"partial" in await anext(response.aiter_bytes())
        process.kill()
        _ = await process.wait()
    async with (
        running_router(router_executable, control_url) as (url, _process),
        httpx2.AsyncClient(base_url=url, trust_env=False) as client,
    ):
        replay = await client.post("chat/completions", headers=headers, json=payload)
        assert replay.status_code == 409 and "operation_already_admitted" in replay.text
    assert sends == ["Bearer provider-key"] and not receipts
    op = await RouterOperation.get(operation_id)
    assert op and op.held_rub == 10 and op.state == "admitted" and op.usage_id is None
    assert op.tariff and op.tariff["rate_id"] == usd_rub_rate.rate_id
    _ = await RouterOperation.objects.filter(operation_id=operation_id).update(created_at=utcnow() - timedelta(minutes=11))
    idle = await service_processes.di(IdleDi)
    stats = await router_review_tick(di=idle, company_id=binding.company_id)
    assert stats == {"flagged": 1, "escalated": 0}
    page = await control.billing.router_project_activity(binding.company_id, binding.project_id)
    row, = page.items
    assert row.operation_id == operation_id and row.state == "reconciliation"
    assert row.held_rub == 10 and row.charged_rub is None and not row.reconciled
    async with (
        running_router(router_executable, control_url) as (url, _),
        httpx2.AsyncClient(base_url=url, trust_env=False) as client,
    ):
        retry = await client.post("chat/completions", headers=headers, json=payload)
        assert retry.status_code == 409 and "operation_already_admitted" in retry.text
    assert sends == ["Bearer provider-key"] and not receipts
    late = RouterReceipt(
        operation_id=UUID(operation_id), outcome="completed", usage=RouterUsage(prompt_tokens=5, completion_tokens=1, cost=Decimal("0.05")),
    )
    first, repeat = await asyncio.gather(control.finish(RouterDelivery(late)), control.finish(RouterDelivery(late)))
    assert first.usage_id and first.usage_id == repeat.usage_id and first.charged_rub == 5
    company, remaining, reserved = await control.billing.subscription_funds(binding.company_id)
    assert company.balance == remaining == 5 and reserved == 0
    assert await router_review_tick(di=idle, company_id=binding.company_id) == {"flagged": 0, "escalated": 0}
    assert sends == ["Bearer provider-key"] and not receipts


async def test_only_first_receipt_updates_connection_ranking(control: RouterControl, system_user_id: str) -> None:
    binding = await admission(system_user_id, origin="company")
    endpoint = "https://example.test/v1"
    first, second = "https://one.test", "https://two.test"
    routes = [first, second]
    for expected, micros in ((first, 10_000), (second, 30_000), (first, 70_000)):
        call = RouterCall(
            operation_id=uuid4(), request_digest="c" * 64, idempotency_digest=None, endpoint="chat/completions",
            api_version=None, model="test/chat", fields=["model", "messages"], stream=False,
            pricing_dimensions={}, body_bytes=100, max_tokens=None,
        )
        route = await control.egress.plan(endpoint, "proxy", routes)
        path, grant = route.path, route.egress
        operation, _ = await control.admit(binding.company_id, path, lambda _: (call.bind(binding), None))
        assert grant == {"kind": "proxy", "url": expected}
        assert operation.network_path and ".test" not in str(operation.network_path)
        receipt = RouterReceipt(operation_id=call.operation_id, outcome="rejected", usage=None, proxy_connect_us=micros)
        other = RouterControl(control.billing, RouterEgress("second-node", ProxyPool(), control.egress.preference, policy=control.egress.policy),
                              max_rate_age=control.max_rate_age)
        with pytest.raises(ValueError, match="network mismatch"):
            _ = await other.finish(RouterDelivery(receipt))
        for _attempt in range(2):
            result = await control.finish(RouterDelivery(receipt))
            assert result.state == "rejected"
    # First route has EWMA 25 ms. Applying the last observation twice would give 36.25 ms.
    assert (await control.egress.plan(endpoint, "proxy", routes)).egress["url"] == first
    assert (await control.egress.plan(endpoint, "proxy", [second])).egress["url"] == second
    assert (await control.egress.plan(endpoint, "direct", [])).egress == {"kind": "direct"}
    for denied in ([], ["http://unapproved.test"], ["https://user@example.test"], ["https://example.test/path"]):
        with pytest.raises(ValueError, match="No permitted"):
            _ = await control.egress.plan(endpoint, "proxy", denied)


@pytest.mark.parametrize(("prompt", "price"), [("token-price", "5.25"), ("mixed-ttl", "5.1")])
async def test_token_tariff_paid_once_via_sdk(
    prompt: str, price: str, router_url: Router, billing_bindings: dict[str, RouterBinding], system_user_id: str,
) -> None:
    url, sends, receipts = router_url
    binding = await admission(system_user_id)
    binding = binding.model_copy(update={"maximum_usd": None, "maximum_token_rub": Decimal(10)})
    billing_bindings["Bearer managed"] = binding
    rates = {"*": 0.1, "cache_read": 0.025, "cache_write": 0.15, "output": 0.2}
    if prompt == "mixed-ttl":
        rates.update({"cache_write_5m": 0.0, "cache_write_1h": 0.3})
    await BillingResourcePrice.replace_catalog(binding.company_id, {"llm": rates})
    async with sdk(url, "managed") as client:
        _ = await client.chat.completions.create(
            model="test/chat", messages=[{"role": "user", "content": prompt}]
        )
    assert sends == ["Bearer provider-key"] and len(receipts) == 1
    operation = await RouterOperation.get(str(receipts[0]["operation_id"]))
    assert operation and operation.state == "settled" and operation.charged_rub == Decimal(price)
    assert operation.tariff and "rate_id" not in operation.tariff
    company = await Company.get(binding.company_id)
    assert company and company.balance == 10 - Decimal(price) and company.current_month_spent == Decimal(price)


@pytest.mark.parametrize("stream", [False, True])
async def test_responses_cache_prices_paid_once(
    stream: bool, router_url: Router, billing_bindings: dict[str, RouterBinding], system_user_id: str,
) -> None:
    url, sends, receipts = router_url
    binding = await admission(system_user_id)
    billing_bindings["Bearer managed"] = binding.model_copy(update={"maximum_usd": None, "maximum_token_rub": Decimal(10)})
    await BillingResourcePrice.replace_catalog(binding.company_id, {"llm": {
        "*": 0.1, "cache_read": 0.025, "cache_write": 0.15, "output": 0.2,
        "cache_write_30m": 0.0, "cache_write_12h": 0.4,
    }})
    async with sdk(url, "managed") as client:
        if stream:
            events = await client.responses.create(model="test/gpt", input="cache-ttl", max_output_tokens=100, stream=True)
            assert [event.type async for event in events][-1] == "response.completed"
        else:
            result = await client.responses.create(model="test/gpt", input="cache-ttl", max_output_tokens=100)
            assert result.output_text == "ответ"
    assert sends == ["Bearer provider-key"] and len(receipts) == 1
    operation = await RouterOperation.get(str(receipts[0]["operation_id"]))
    # 40 input = 3 ordinary + 32 reads + 3 short + 2 long. Reasoning is already in the 15 output.
    assert operation and operation.charged_rub == Decimal("4.9") and operation.held_rub == 0
    company = await Company.get(binding.company_id)
    assert company and company.balance == Decimal("5.1") and company.current_month_spent == Decimal("4.9")


async def test_two_replicas_cannot_overbook_last_ten_rubles(
    router_control_url: Router, router_executable: Path, control: RouterControl,
    billing_bindings: dict[str, RouterBinding], system_user_id: str,
) -> None:
    origin, sends, receipts = router_control_url
    binding = await admission(system_user_id, balance=10)
    binding = binding.model_copy(update={"maximum_usd": None, "maximum_token_rub": Decimal(2)})
    billing_bindings["Bearer managed"] = binding
    await BillingResourcePrice.replace_catalog(binding.company_id, {"llm": {"*": 0.1}})
    async with (
        running_router(router_executable, origin) as (first, _a),
        running_router(router_executable, origin) as (second, _b),
        httpx2.AsyncClient(trust_env=False, timeout=20) as client,
    ):
        async def invoke(index: int) -> int:
            url = first if index % 2 else second
            response = await client.post(
                f"{url}/chat/completions",
                headers={"authorization": "Bearer managed", "idempotency-key": f"budget-{index}"},
                json={"model": "test/chat", "messages": [{"role": "user", "content": "partial-usage"}]},
            )
            return response.status_code

        outcomes = await asyncio.gather(*(invoke(i) for i in range(100)))
        assert Counter(outcomes) == {402: 95, 200: 5}, (Counter(outcomes), len(sends), len(receipts))
        assert len(sends) == len(receipts) == 5
        assert all(item["outcome"] == "unknown" for item in receipts)
        assert await RouterOperation.held_for_company(binding.company_id) == 10
        op = await RouterOperation.get(str(receipts[0]["operation_id"]))
        assert op
        decision = RouterDecision(
            evidence_digest=uuid4().hex + uuid4().hex, authority_id="usage-export",
            connection_revision=op.connection_revision, request_digest=op.request_digest,
            receipt=RouterReceipt(
                operation_id=UUID(op.operation_id), outcome="completed",
                usage=RouterUsage(prompt_tokens=7, completion_tokens=0),
            ),
        )
        for _attempt in range(2):
            updated = await control.billing.reconcile_router_operation(binding.company_id, decision)
            assert updated.charged_rub == Decimal("0.70")
        company, available, held = await control.billing.subscription_funds(binding.company_id)
        assert company.balance == Decimal("9.3") and held == 8 and available == Decimal("1.30")
        user = await User.get(system_user_id)
        assert user
        allowed, _reason = await control.billing.can_use_resource(user, company, "llm:*", quantity=14)
        assert not allowed
        assert await invoke(100) == 402 and len(sends) == 5


@pytest.mark.parametrize("managed", [True, False])
@pytest.mark.parametrize("stream", [False, True])
async def test_explicit_model_chain_one_charge(
    router_url: Router, control: RouterControl, billing_bindings: dict[str, RouterBinding], admissions: list[RouterCall],
    system_user_id: str, usd_rub_rate: ExchangeRate, managed: bool, stream: bool,
) -> None:
    url, sends, receipts = router_url
    request = await admission(system_user_id, origin="platform" if managed else "company", balance=10 if managed else 0)
    key = "Bearer managed-openrouter" if managed else "Bearer openrouter"
    billing_bindings[key] = request
    headers = {"Authorization": key, "Idempotency-Key": "order"}
    body = {"messages": [{"role": "user", "content": "private"}], "model": "limited/a",
            "fallback_models": ["limited/b", "test/chat"], "stream": stream}
    async with httpx2.AsyncClient(base_url=url, trust_env=False) as client:
        response = await client.post("chat/completions", headers=headers, json=body)
        assert response.status_code == 200 and response.headers["x-linnex-fallbacks"] == "2"
        assert "test/chat" in response.text
        root = UUID(response.headers["x-request-id"])
        assert root == admissions[0].operation_id
        assert [call.model for call in admissions] == ["limited/a", "limited/b", "test/chat"]
        assert len({call.request_digest for call in admissions}) == 1
        assert [receipt["outcome"] for receipt in receipts] == ["rejected", "rejected", "completed"]
        completed_id = str(receipts[-1]["operation_id"])
        assert completed_id == str(admissions[-1].operation_id)
        assert len(sends) == 3
        for chain in (["limited/b", "test/chat"], ["test/chat"]):
            repeat = await client.post("chat/completions", headers=headers, json={**body, "fallback_models": chain})
            assert repeat.status_code == 409
        assert len(sends) == len(receipts) == 3
    page = await control.billing.router_project_activity(request.company_id, request.project_id, operation_id=root)
    assert len(page.items) == 3 and all(item.request_id == str(root) and item.held_rub == 0 for item in page.items)
    assert sum(item.state == "settled" for item in page.items) == 1
    assert sum(item.charged_rub is not None for item in page.items) == 1
    final = await RouterOperation.get(completed_id)
    assert final and final.usage_id and final.receipt_wire_digest
    if managed:
        assert final.tariff and final.tariff["rate_id"] == usd_rub_rate.rate_id

@pytest.mark.parametrize("outcome", ["completed", "unknown"])
@pytest.mark.parametrize("cost", [None, Decimal(0), Decimal("0.001000000000000000000001")])
@pytest.mark.parametrize("direct", [True, False])
async def test_free_spend_evidence_and_quarantine(
    direct: bool, receipt_dsn: str,
    control: RouterControl, system_user_id: str, unique_id: str, cost: Decimal | None, outcome: str,
) -> None:
    binding = await admission(system_user_id, balance=0)
    binding = binding.model_copy(update={"free_provider": "requesty", "maximum_usd": None, "model_id": unique_id})
    model = AIModelRecord(provider="requesty", model_id=unique_id, is_free=True, capabilities=(AICapability.LLM_CHAT,))
    try:
        _ = await AIModelRecord.publish_catalog("requesty", [model], authoritative=False)
        path = (await control.egress.plan("https://example.test/v1", "direct", [])).path
        proof = uuid4().hex + uuid4().hex
        if direct:
            path.settlement_digest = sha256(proof.encode()).hexdigest()
        operation, _ = await control.admit(binding.company_id, path, lambda _: (binding, None))
        receipt = RouterReceipt(
            operation_id=UUID(operation.operation_id), outcome="completed" if outcome == "completed" else "unknown",
            usage=RouterUsage(prompt_tokens=5, completion_tokens=1, total_tokens=6, cost=cost),
        )
        if direct:
            usd = "" if cost is None else f',"cost":{cost}'
            wire = (
                f'{{"operation_id":"{operation.operation_id}","outcome":"{outcome}",'
                f'"usage":{{"prompt_tokens":5,"completion_tokens":1,"total_tokens":6{usd}}}}}'
            )
            state = "settled" if outcome == "completed" and cost == 0 else "reconciliation"
            db = await open_postgres_connection(receipt_dsn.split("?")[0], command_timeout=5)
            try:
                stmt = "SELECT public.router_finish_published($1,$2,$3,$4)"
                assert not await db.fetchval(stmt, wire, proof, "settled", "0.01")
                assert not await db.fetchval(stmt, wire, "0" * 64, state, "")
                if cost != 0:
                    assert not await db.fetchval(stmt, wire, proof, "settled", "")
                assert await db.fetchval(stmt, wire, proof, state, "")
                assert await db.fetchval(stmt, wire, proof, state, "")
                assert not await db.fetchval(stmt, wire + " ", proof, state, "")
            finally:
                await db.close()
            result = await RouterOperation.get(operation.operation_id)
            assert result and result.receipt_wire_digest == sha256(wire.encode()).hexdigest()
        else:
            result = await control.finish(RouterDelivery(receipt))
        assert result.receipt is not None
        saved = RouterReceipt.model_validate(result.receipt, context="stored")
        assert saved.usage is not None and saved.usage.cost == cost
        assert (await control.finish(RouterDelivery(receipt))).state == result.state
        _ = await AIModelRecord.publish_catalog("requesty", [model], authoritative=False)
        current = await AIModelRecord.get(model.ai_model_id)
        assert current is not None
        if cost != 0 or outcome == "unknown":
            assert current.free_policy == ("charge_review" if cost else None)
            assert result.state == "reconciliation" and result.usage_id is None and result.charged_rub is None
        else:
            assert current.free_policy is None
            assert result.state == "settled" and result.charged_rub == 0
        company = await Company.get(binding.company_id)
        assert company is not None and company.balance == 0
    finally:
        _ = await AIModelRecord.delete_by_id(model.ai_model_id)
