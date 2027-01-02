"""Recover an admitted call after a pre-commit outage, using a real restricted PostgreSQL login."""

import asyncio
import json
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import httpx2
import pytest
from aiohttp import web
from fastapi import FastAPI
from oxyde import atomic, execute_raw
from starlette.datastructures import URL
from starlette.responses import Response
from starlette.types import Message, Receive, Scope, Send

from apps.frontend.di import FrontendDi
from apps.idle.di import IdleDi
from apps.idle.tasks.router_review_tasks import open_review_case, router_review_tick
from core.ai.router_control import RouterControl
from core.billing.router import RouterBinding, RouterConflictError, RouterDelivery, RouterReceipt
from core.db.postgres_service_databases import open_postgres_connection
from core.errors.boundary import PlatformUnavailableError
from core.http.router_egress import NetworkPath
from core.models.billing_models import UsageRecord
from core.models.exchange_rate import ExchangeRate
from core.models.identity_models import Company
from core.models.router_operation import RouterOperation
from core.types import parse_json_object
from core.utils.time import utcnow
from core.worktracker.models import QueueAssignment, WorkItem, WorkItemState, WorkQueue
from tests.fixtures.aiohttp_ephemeral import ephemeral_web_server
from tests.fixtures.emulators import EmulatorServer
from tests.fixtures.router_billing import AGE, admission, admit, free_turn, service
from tests.fixtures.router_identity import active_router_key
from tests.fixtures.service_processes import ServiceProcesses
from tests.fixtures.test_database_env import TEST_DATABASE_ENV, router_identity_env
from tests.router.application import CONTROL
from tests.router.client import Router, running_router, waiting_transaction
from tests.router.egress import ProxyPeer, setup_proxy


@pytest.mark.usefixtures("setup_database_before_tests")
async def test_storage_readiness_requires_a_writer() -> None:
    await RouterOperation.check_storage()
    async with atomic(using="shared"):
        _ = await execute_raw("SET TRANSACTION READ ONLY", [], using="shared")
        with pytest.raises(PlatformUnavailableError, match="Router storage is not ready"):
            await RouterOperation.check_storage()
    await RouterOperation.check_storage()


_HEADERS = {"authorization": "Bearer managed-openrouter", "idempotency-key": "one-admission"}
_BODY = {"model": "test/chat", "messages": [{"role": "user", "content": "private question"}]}


async def _due(operation_id: str) -> None:
    _ = await RouterOperation.objects.filter(operation_id=operation_id).update(
        receipt_retry_at=utcnow() - timedelta(seconds=1),
    )


async def _wait_for(operation_id: str, attempt: int) -> RouterOperation:
    async with asyncio.timeout(12):
        while True:
            op = await RouterOperation.get(operation_id)
            if op and op.receipt_attempts == attempt and op.receipt_retry_at is None:
                return op
            await asyncio.sleep(0.05)


@pytest.mark.parametrize("managed", [True, False])
async def test_kill_restart_two_replicas_one_charge(
    receipt_dsn: str, router_control_url: Router, router_executable: Path,
    billing_bindings: dict[str, RouterBinding], system_user_id: str, usd_rub_rate: ExchangeRate,
    receipt_failures: list[tuple[int, int | None]], control: RouterControl, managed: bool,
) -> None:
    target, sends, receipts = router_control_url
    binding = await admission(system_user_id, origin="platform" if managed else "company", balance=10 if managed else 0)
    billing_bindings[_HEADERS["authorization"]] = binding
    receipt_failures.extend([(503, None), (504, None), (502, None)] if managed else [(503, 60)])
    async with (
        running_router(router_executable, target, receipt_dsn=receipt_dsn) as (url, process),
        httpx2.AsyncClient(base_url=url, trust_env=False) as client,
    ):
        result = await client.post("chat/completions", headers=_HEADERS, json=_BODY)
        assert result.status_code == 502 and result.headers["x-should-retry"] == "false"
        operation_id = result.headers["x-request-id"]
        process.kill()
        _ = await process.wait()
    assert not receipt_failures
    assert len(receipts) == (3 if managed else 1)
    original = await RouterOperation.get(operation_id)
    assert original and original.state == "admitted" and original.held_rub == (10 if managed else 0)
    if managed:
        assert original.tariff and original.tariff["rate_id"] == usd_rub_rate.rate_id
    assert original.pending_receipt and original.receipt_retry_at and not original.allows_reconnect()
    assert original.receipt_attempts == 0 and original.usage_id is None and original.receipt is None
    if not managed:
        assert original.receipt_retry_at > utcnow() + timedelta(seconds=45)
    wire = original.pending_receipt
    proof = original.receipt_proof
    assert proof
    assert all(value not in wire for value in ("private", "provider-key", "client-key", "one-admission"))
    original_delivery = RouterDelivery.from_wire(wire.encode())
    measurement = original_delivery.receipt
    reformatted = RouterDelivery.from_wire((" " + wire).encode())
    assert reformatted.receipt == measurement and reformatted.wire_digest != original_delivery.wire_digest
    with pytest.raises(RouterConflictError):
        _ = await control.finish(reformatted)
    with pytest.raises(RouterConflictError):
        _ = await control.finish(RouterDelivery(measurement))
    with pytest.raises(RouterConflictError):
        _ = await control.finish(RouterDelivery(RouterReceipt(operation_id=measurement.operation_id, outcome="unknown")))
    db = await open_postgres_connection(receipt_dsn.split("?")[0], command_timeout=5)
    try:
        assert await db.fetchval("SELECT router_defer_receipt($1, $2, 1)", wire, proof) == "deferred"
        assert await db.fetchval("SELECT router_defer_receipt($1, $2, 1)", wire.replace("completed", "unknown"), proof) == "refused"
        assert await db.fetchval("SELECT router_defer_receipt($1, $2, 1)", " " * 8193, proof) == "refused"
        after = await RouterOperation.get(operation_id)
        assert after and after.receipt_retry_at == original.receipt_retry_at and after.pending_receipt == wire
        # Kill the actual worker while its first leased POST is waiting for a response.
        arrivals: list[bytes] = []
        arrived, release = asyncio.Event(), asyncio.Event()

        async def hold(request: web.Request) -> web.Response:
            assert "authorization" not in request.headers
            arrivals.append(await request.read())
            arrived.set()
            _ = await release.wait()
            return web.Response(status=503)

        app = web.Application()
        _ = app.router.add_post("/finish", hold)
        await _due(operation_id)
        async with (
            ephemeral_web_server(app) as endpoint,
            running_router(router_executable, endpoint, receipt_dsn=receipt_dsn) as (_address, worker),
        ):
            try:
                async with asyncio.timeout(7):
                    _ = await arrived.wait()
                assert arrivals == [wire.encode()]
                assert not await db.fetch("SELECT * FROM router_claim_receipts()")
                worker.kill()
                _ = await worker.wait()
            finally:
                release.set()
    finally:
        await db.close()
    await _due(operation_id)
    async with (
        running_router(router_executable, target, receipt_dsn=receipt_dsn, rotated=True) as (url, _first),
        running_router(router_executable, target, receipt_dsn=receipt_dsn, rotated=True) as (_url, _second),
        httpx2.AsyncClient(base_url=url, trust_env=False) as client,
    ):
        settled = await _wait_for(operation_id, 2)
        assert settled.state == "settled" and settled.usage_id and settled.held_rub == 0
        assert settled.pending_receipt is None and settled.receipt_proof is None
        assert settled.charged_rub == (Decimal("0.0001") if managed else 0)
        assert settled.receipt_wire_digest == original_delivery.wire_digest
        assert (await control.finish(RouterDelivery(measurement))).usage_id == settled.usage_id
        reader = await open_postgres_connection(receipt_dsn.split("?")[0], command_timeout=5)
        try:
            statement = "SELECT router_defer_receipt($1, $2, 1)"
            assert await reader.fetchval(statement, wire, proof) == "recorded"
            # Same ID and semantically equivalent JSON are not a byte-for-byte acknowledgement.
            assert await reader.fetchval(statement, wire + " ", proof) == "refused"
            assert await reader.fetchval(statement, wire.replace("completed", "unknown"), proof) == "refused"
        finally:
            await reader.close()
        retry = await client.post("chat/completions", headers=_HEADERS, json=_BODY)
        assert retry.status_code == 409 and "operation_already_admitted" in retry.text
    company = await Company.get(binding.company_id)
    assert company and company.balance == (Decimal("9.9999") if managed else 0)
    assert sends == (["Bearer provider-key"] if managed else ["Bearer client-key"])
    assert receipts == [receipts[0]] * (4 if managed else 2)


@pytest.mark.parametrize("status", [402, 429])
async def test_free_pause_survives_failed_confirmation_and_process_exit(
    receipt_dsn: str, router_control_url: Router, router_executable: Path, billing_bindings: dict[str, RouterBinding],
    system_user_id: str, receipt_failures: list[tuple[int, int | None]], status: int,
) -> None:
    target, sends, receipts = router_control_url
    provider = uuid4().hex
    binding = free_turn(await admission(system_user_id, balance=0), provider, None)
    headers = {"authorization": "Bearer managed-free"}
    billing_bindings[headers["authorization"]] = binding
    # The control endpoint's delay concerns evidence delivery only. The upstream delay
    # belongs to the provider and must be preserved through the replay unchanged.
    receipt_failures.append((503, 120))
    async with (
        running_router(router_executable, target, receipt_dsn=receipt_dsn) as (url, process),
        httpx2.AsyncClient(base_url=url, trust_env=False) as client,
    ):
        result = await client.post("chat/completions", headers=headers, json={
            **_BODY, "fixture_status": status, "fixture_delay": "37",
        })
        assert result.status_code == 503 and result.headers["x-should-retry"] == "false"
        assert result.json()["error"]["code"] == "control_unavailable"
        operation_id = result.headers["x-request-id"]
        process.kill()
        _ = await process.wait()
    pending = await RouterOperation.get(operation_id)
    assert pending and pending.pending_receipt and pending.receipt_proof and pending.receipt_retry_at
    assert pending.receipt_retry_at > utcnow() + timedelta(seconds=90)
    assert pending.state == "admitted" and not pending.allows_reconnect()
    assert len(receipts) == 1 and receipts[0]["provider_retry_after"] == 37
    assert await RouterOperation.free_pauses([provider]) == {}
    await _due(operation_id)
    async with running_router(router_executable, target, receipt_dsn=receipt_dsn):
        settled = await _wait_for(operation_id, 1)
    assert settled.state == "rejected" and settled.usage_id is None and settled.held_rub == 0
    assert settled.pending_receipt is None and settled.receipt_proof is None and settled.receipt_wire_digest
    assert receipts == [receipts[0], receipts[0]] and sends == ["Bearer provider-key"]
    assert 0 < (await RouterOperation.free_pauses([provider]))[provider] <= 37


@pytest.mark.parametrize("managed", [True, False])
async def test_free_pause_cannot_release_an_unrelated_reservation(
    receipt_dsn: str, system_user_id: str, usd_rub_rate: ExchangeRate, managed: bool,
) -> None:
    account = await admission(system_user_id, origin="platform" if managed else "company")
    billing = service()
    operation = await admit(billing, account, max_age=AGE)
    if managed:
        assert operation.tariff and operation.tariff["rate_id"] == usd_rub_rate.rate_id
    body = {"operation_id": operation.operation_id, "outcome": "rejected", "usage": None}
    invalid = json.dumps({**body, "provider_retry_after": 15})
    db = await open_postgres_connection(receipt_dsn.split("?")[0], command_timeout=5)
    try:
        assert await db.fetchval("SELECT router_defer_receipt($1, $2, 1)", invalid, "x" * 173) == "refused"
    finally:
        await db.close()
    with pytest.raises(RouterConflictError, match="operation_conflict"):
        _ = await billing.settle_router_operation(account.company_id, RouterReceipt.from_wire(invalid.encode()))
    stored = await RouterOperation.get(operation.operation_id)
    assert stored and stored.state == "admitted" and stored.receipt is None and stored.pending_receipt is None
    assert stored.held_rub == (10 if managed else 0) and stored.usage_id is None
    settled, fresh = await billing.settle_router_operation(account.company_id, RouterReceipt.model_validate(body))
    assert fresh and settled.state == "rejected" and settled.held_rub == 0 and settled.usage_id is None


async def test_receipt_store_refuses_invalid_pause_before_queueing(receipt_dsn: str, system_user_id: str) -> None:
    request = free_turn(await admission(system_user_id), uuid4().hex, None)
    operation = await admit(service(), request, max_age=AGE)
    db = await open_postgres_connection(receipt_dsn.split("?")[0], command_timeout=5)
    body = {"operation_id": operation.operation_id, "outcome": "rejected", "usage": None}
    try:
        for extra in (
            {"provider_retry_after": 0}, {"provider_retry_after": 86401}, {"provider_retry_after": "1"},
            {"provider_retry_after": 1.5}, {"provider_retry_after": None}, {"provider_retry_after": True},
            {"provider_retry_after": 5, "usage": {"cost": 0}}, {"provider_retry_after": 5, "outcome": "completed"},
            {"provider_retry_after": 5, "proxy_connect_failed": True}, {"provider_retry_after": 5, "unrelated": 1},
        ):
            result = await db.fetchval("SELECT router_defer_receipt($1, $2, 1)", json.dumps({**body, **extra}), "x" * 173)
            assert result == "refused"
    finally:
        await db.close()
    stored = await RouterOperation.get(operation.operation_id)
    assert stored and stored.pending_receipt is None and stored.receipt_attempts == 0


@pytest.mark.parametrize("tampered", [False, True])
async def test_refused_replay_stays_for_review(
    tampered: bool,
    receipt_dsn: str, router_control_url: Router, router_executable: Path, billing_bindings: dict[str, RouterBinding],
    system_user_id: str, usd_rub_rate: ExchangeRate, receipt_failures: list[tuple[int, int | None]],
) -> None:
    target, sends, receipts = router_control_url
    binding = await admission(system_user_id)
    billing_bindings[_HEADERS["authorization"]] = binding
    receipt_failures.append((429, 120))
    if not tampered:
        receipt_failures.append((409, None))
    async with (
        running_router(router_executable, target, receipt_dsn=receipt_dsn) as (url, _process),
        httpx2.AsyncClient(base_url=url, trust_env=False) as client,
    ):
        result = await client.post("chat/completions", headers=_HEADERS, json=_BODY)
        operation_id = result.headers["x-request-id"]
        assert result.status_code == 502 and len(receipts) == 1
        if tampered:
            _ = await RouterOperation.objects.filter(operation_id=operation_id).update(receipt_proof="x" * 173)
        await _due(operation_id)
        refused = await _wait_for(operation_id, 1)
        assert refused.tariff and refused.tariff["rate_id"] == usd_rub_rate.rate_id
        assert refused.pending_receipt and refused.held_rub == 10 and refused.receipt is None
        assert sends == ["Bearer provider-key"] and receipts == [receipts[0]] * (1 if tampered else 2)


async def test_system_case_survives_both_worker_crash_windows(
    service_processes: ServiceProcesses, system_user_id: str, usd_rub_rate: ExchangeRate,
) -> None:
    idle = await service_processes.di(IdleDi)
    request = await admission(system_user_id)
    op = await admit(service(), request, max_age=AGE)
    assert op.tariff and op.tariff["rate_id"] == usd_rub_rate.rate_id
    target = RouterOperation.objects.filter(operation_id=op.operation_id)
    _ = await target.update(created_at=utcnow() - timedelta(minutes=11))
    # First worker stops after recording the stage, before talking to Worktracker.
    assert await RouterOperation.flag_overdue(op.company_id)
    assert not await RouterOperation.flag_overdue(op.company_id)
    assert not await RouterOperation.claim_review_delivery_by_retry_at_asc(uuid4().hex)
    batches = await asyncio.gather(*(RouterOperation.claim_review_delivery_by_retry_at_asc(op.company_id) for _ in range(3)))
    assert [key for batch in batches for key in batch] == [op.operation_id]
    pending = await RouterOperation.get(op.operation_id)
    assert pending and pending.review_retry_at and pending.review_reported_at is None
    # Second worker stops between the Worktracker commit and the Billing acknowledgement.
    ticket_id = await open_review_case(pending, idle.work_items)
    before = await WorkItem.require_in_company("system", ticket_id)
    assert before.queue_only and before.state == WorkItemState.OPEN
    assert isinstance(before.assignment, QueueAssignment) and before.assignment.work_queue_id == WorkQueue.PAYMENTS_ID
    assert before.due_date == pending.created_at + timedelta(minutes=35)
    assert op.operation_id in before.description and "10 ₽" in before.description
    assert all(value not in before.description for value in (request.principal_id, request.user_id, request.request_digest))
    _ = await target.update(review_retry_at=utcnow() - timedelta(seconds=1))
    stats = await router_review_tick(di=idle, company_id=op.company_id)
    assert stats == {"flagged": 0, "escalated": 0}
    saved = await RouterOperation.get(op.operation_id)
    assert saved and saved.review_ticket_id == ticket_id and saved.review_reported_at and saved.review_retry_at is None
    assert saved.state == "reconciliation" and saved.held_rub == 10 and saved.usage_id is None
    _ = await target.update(created_at=utcnow() - timedelta(minutes=36))
    assert await router_review_tick(di=idle, company_id=op.company_id) == {"flagged": 1, "escalated": 1}
    assert not await RouterOperation.claim_review_delivery_by_retry_at_asc(op.company_id)
    assert await WorkItem.require_in_company("system", ticket_id) == before


async def test_late_receipt_before_delivery_needs_no_ticket(system_user_id: str, usd_rub_rate: ExchangeRate) -> None:
    request = await admission(system_user_id)
    billing = service()
    op = await admit(billing, request, max_age=AGE)
    assert op.tariff and op.tariff["rate_id"] == usd_rub_rate.rate_id
    _ = await RouterOperation.objects.filter(operation_id=op.operation_id).update(
        created_at=utcnow() - timedelta(minutes=36),
    )
    assert await RouterOperation.flag_overdue(op.company_id)
    receipt = RouterReceipt(operation_id=request.operation_id, outcome="rejected")
    final, _ = await billing.settle_router_operation(op.company_id, receipt)
    assert final.held_rub == 0 and not await RouterOperation.claim_review_delivery_by_retry_at_asc(op.company_id)


async def test_backoff_last_lease_and_stale_worker(
    receipt_dsn: str, router_control_url: Router, router_executable: Path, billing_bindings: dict[str, RouterBinding],
    system_user_id: str, usd_rub_rate: ExchangeRate, receipt_failures: list[tuple[int, int | None]],
) -> None:
    target, sends, receipts = router_control_url
    binding = await admission(system_user_id)
    billing_bindings[_HEADERS["authorization"]] = binding
    receipt_failures.append((503, 90))
    async with (
        running_router(router_executable, target, receipt_dsn=receipt_dsn) as (url, _),
        httpx2.AsyncClient(base_url=url, trust_env=False) as client,
    ):
        result = await client.post("chat/completions", headers=_HEADERS, json=_BODY)
        operation_id = result.headers["x-request-id"]
        assert result.status_code == 502
    db = await open_postgres_connection(receipt_dsn.split("?")[0], command_timeout=5)
    try:
        for attempt in range(1, 13):
            await _due(operation_id)
            before = utcnow()
            # A process without control must leave these leases for a compatible replica.
            assert not await db.fetch("SELECT * FROM router_claim_batch(true)")
            row, = await db.fetch("SELECT operation_id, attempt, last_attempt FROM router_claim_receipts()")
            assert row["operation_id"] == operation_id and row["attempt"] == attempt
            assert row["last_attempt"] is (attempt == 12)
            op = await RouterOperation.get(operation_id)
            assert op and op.receipt_attempts == attempt and op.pending_receipt and op.held_rub == 10
            assert op.tariff and op.tariff["rate_id"] == usd_rub_rate.rate_id
            if attempt < 12:
                assert op.receipt_retry_at is not None
                expected = min(480, 15 << (attempt - 1))
                assert abs((op.receipt_retry_at - before).total_seconds() - expected) < 3
                _ = await db.execute("SELECT router_pause_receipt($1,$2,0)", operation_id, attempt - 1)
                newer = await RouterOperation.get(operation_id)
                assert newer and newer.receipt_retry_at == op.receipt_retry_at
                _ = await db.execute("SELECT router_pause_receipt($1,$2,600)", operation_id, attempt)
                paused = await RouterOperation.get(operation_id)
                assert paused and paused.receipt_retry_at and paused.receipt_retry_at >= before + timedelta(seconds=597)
            else:
                assert op.receipt_retry_at is None and op.receipt is None
            assert not await db.fetch("SELECT * FROM router_claim_receipts()")
    finally:
        await db.close()
    assert sends == ["Bearer provider-key"] and len(receipts) == 1


async def test_kill_during_first_retry_preserves_signed_evidence(
    receipt_dsn: str, router_control_url: Router, router_executable: Path, billing_bindings: dict[str, RouterBinding],
    system_user_id: str, usd_rub_rate: ExchangeRate, receipt_failures: list[tuple[int, int | None]],
    control: RouterControl, monkeypatch: pytest.MonkeyPatch,
) -> None:
    target, sends, receipts = router_control_url
    binding = await admission(system_user_id)
    billing_bindings[_HEADERS["authorization"]] = binding
    receipt_failures.append((503, None))
    arrived, release = asyncio.Event(), asyncio.Event()

    async def stalled(delivery: RouterDelivery) -> RouterOperation:
        assert delivery.wire_digest
        arrived.set()
        _ = await release.wait()
        raise PlatformUnavailableError("Failed before commit")

    with monkeypatch.context() as patch:
        patch.setattr(control, "finish", stalled)
        async with (
            running_router(router_executable, target, receipt_dsn=receipt_dsn) as (url, process),
            httpx2.AsyncClient(base_url=url, trust_env=False) as client,
        ):
            call = asyncio.create_task(client.post("chat/completions", headers=_HEADERS, json=_BODY))
            try:
                async with asyncio.timeout(8):
                    _ = await arrived.wait()
                process.kill()
                _ = await process.wait()
                with pytest.raises(httpx2.TransportError):
                    _ = await call
            finally:
                release.set()
                if not call.done():
                    _ = call.cancel()
                    _ = await asyncio.gather(call, return_exceptions=True)
    operation_id = str(receipts[0]["operation_id"])
    row = await RouterOperation.get(operation_id)
    assert row and row.pending_receipt and row.receipt_proof and row.held_rub == 10 and row.usage_id is None
    assert row.tariff and row.tariff["rate_id"] == usd_rub_rate.rate_id
    await _due(operation_id)
    async with running_router(router_executable, target, receipt_dsn=receipt_dsn):
        settled = await _wait_for(operation_id, 1)
    assert settled.state == "settled" and settled.usage_id and settled.held_rub == 0
    assert sends == ["Bearer provider-key"] and receipts == [receipts[0]] * 3
    company = await Company.get(binding.company_id)
    assert company and company.balance == Decimal("9.9999")


@pytest.mark.parametrize("next_status", [200, 409, 429])
async def test_second_confirmation_preserves_the_original_delivery_policy(
    receipt_dsn: str, router_control_url: Router, router_executable: Path, billing_bindings: dict[str, RouterBinding],
    system_user_id: str, usd_rub_rate: ExchangeRate, receipt_failures: list[tuple[int, int | None]], next_status: int,
) -> None:
    target, sends, receipts = router_control_url
    binding = await admission(system_user_id)
    billing_bindings[_HEADERS["authorization"]] = binding
    receipt_failures.append((503, None))
    if next_status != 200:
        receipt_failures.append((next_status, 120 if next_status == 429 else None))
    async with (
        running_router(router_executable, target, receipt_dsn=receipt_dsn) as (url, _),
        httpx2.AsyncClient(base_url=url, trust_env=False) as client,
    ):
        result = await client.post("chat/completions", headers=_HEADERS, json=_BODY)
        row = await RouterOperation.get(result.headers["x-request-id"])
        assert row and row.receipt_attempts == 0 and row.tariff and row.tariff["rate_id"] == usd_rub_rate.rate_id
        assert receipts == [receipts[0], receipts[0]] and sends == ["Bearer provider-key"]
        metrics = await client.get(url.removesuffix("/v1") + "/metrics")
        assert "router_receipts_deferred_total 1" in metrics.text
        if next_status == 200:
            assert result.status_code == 200 and row.state == "settled" and row.usage_id and row.held_rub == 0
            assert row.pending_receipt is None and row.receipt_retry_at is None
        else:
            assert result.status_code == 502 and row.pending_receipt and row.receipt_proof
            assert row.state == "admitted" and row.usage_id is None and row.held_rub == 10
            if next_status == 409:
                assert row.receipt_retry_at is None
            else:
                assert row.receipt_retry_at and row.receipt_retry_at > utcnow() + timedelta(seconds=90)


@pytest.mark.parametrize("stream", [False, True])
async def test_response_lost_after_commit_never_queues_second_settlement(
    receipt_dsn: str, router_control_url: Router, router_executable: Path, billing_bindings: dict[str, RouterBinding],
    system_user_id: str, usd_rub_rate: ExchangeRate, stream: bool,
) -> None:
    target, sends, receipts = router_control_url
    binding = await admission(system_user_id)
    billing_bindings["Bearer outage"] = binding
    async with (
        running_router(router_executable, target, receipt_dsn=receipt_dsn) as (url, _process),
        httpx2.AsyncClient(base_url=url, trust_env=False) as client,
    ):
        result = await client.post(
            "chat/completions", headers={"authorization": "Bearer outage"}, json={**_BODY, "stream": stream},
        )
        assert result.status_code == 200
        if stream:
            assert result.text.count("data: [DONE]") == 1
        else:
            assert result.json()["choices"]
        record = await RouterOperation.get(result.headers["x-request-id"])
        assert record and record.state == "settled" and record.usage_id and record.held_rub == 0
        assert record.tariff and record.tariff["rate_id"] == usd_rub_rate.rate_id
        assert record.pending_receipt is None and record.receipt_attempts == 0 and record.receipt_retry_at is None
        metrics = await client.get(url.removesuffix("/v1") + "/metrics")
        assert "router_receipts_not_deferred_total 0" in metrics.text
        assert "router_receipts_confirmed_by_store_total 1" in metrics.text
        assert "router_receipts_deferred_total 0" in metrics.text
        assert "router_receipt_storage_errors_total 0" in metrics.text
    company = await Company.get(binding.company_id)
    assert company and company.balance == Decimal("9.9999")
    # The first lost HTTP acknowledgement is recovered from the exact committed wire.
    assert sends == ["Bearer provider-key"] and len(receipts) == 1


@pytest.mark.parametrize(("status", "expected", "state", "recovery"), [
    (200, 200, "settled", None), (429, 429, "rejected", None), (502, 502, "reconciliation", None),
    (200, 200, "settled", "brief_lock"),
    (200, 502, "settled", "replica"), (200, 502, "settled", "rotation"),
])
async def test_direct_byok_finishes_when_control_disappears(
    receipt_dsn: str, frontend_client: httpx2.AsyncClient, auth_headers: dict[str, str], frontend_di: FrontendDi,
    frontend_app: FastAPI, emulator_server: EmulatorServer, router_executable: Path, publication_release: str,
    control: RouterControl, monkeypatch: pytest.MonkeyPatch, status: int, expected: int, state: str, recovery: str | None,
) -> None:
    restart = recovery in {"replica", "rotation"}
    rotated = recovery == "rotation"
    peer = ProxyPeer(status=status)
    peer.usage["cost"] = 0.00000001
    actions: list[str] = []
    internal = bytearray()
    admitted, allowed = asyncio.Event(), asyncio.Event()

    async def admit_once(scope: Scope, receive: Receive, send: Send) -> None:
        actions.append(URL(scope=scope).path.rsplit("/", 1)[-1])
        if rotated and actions == ["admit", "finish"]:
            await frontend_app(scope, receive, send)
            return
        if actions != ["admit"]:
            await Response(status_code=503)(scope, receive, send)
            return

        async def capture(message: Message) -> None:
            if message["type"] == "http.response.body":
                assert isinstance(message["body"], bytes)
                internal.extend(message["body"])
                if recovery is not None:
                    admitted.set()
                    _ = await allowed.wait()
            await send(message)

        await frontend_app(scope, receive, capture)

    async with await asyncio.start_server(peer.serve, "127.0.0.1", 0) as server:
        endpoint = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/v1"
        access, secret = await setup_proxy(
            frontend_client, auth_headers, frontend_di, control, "byok", [], endpoint=endpoint, provider_policy="direct",
        )
        monkeypatch.setattr(frontend_di.router_http, "access", access)
        key = await active_router_key(secret)
        assert key
        before = await Company.get(key.company_id)
        assert before
        access.catalog_revision = publication_release
        await access.publish_catalog(key.key_id)
        env = {**router_identity_env(), "ROUTER_CATALOG_REVISION": publication_release}
        with emulator_server.serve(admit_once, strip_prefix=True) as origin:
            async with (
                running_router(router_executable, origin + CONTROL, identity=env, receipt_dsn=receipt_dsn) as (url, process),
                httpx2.AsyncClient(base_url=url, trust_env=False, timeout=15) as client,
            ):
                async with asyncio.timeout(20), asyncio.TaskGroup() as group:
                    response = group.create_task(client.post(
                        "chat/completions", headers={"authorization": f"Bearer {secret}"}, json=_BODY,
                    ))
                    if recovery is not None:
                        _ = await admitted.wait()
                        writer = await open_postgres_connection(TEST_DATABASE_ENV["DATABASE__SHARED_URL"], command_timeout=5)
                        try:
                            async with writer.transaction():
                                _ = await writer.execute("SELECT FROM companies WHERE company_id=$1 FOR UPDATE", key.company_id)
                                allowed.set()
                                if restart:
                                    # Exhaust every foreground attempt while the company remains locked.
                                    _ = await response
                                else:
                                    first = await waiting_transaction(writer)
                                    _ = await waiting_transaction(writer, after=first)
                                    assert not response.done()
                        finally:
                            await writer.close()
                answer = response.result()
                assert actions == ["admit"]
                assert answer.status_code == expected
                operation_id = answer.headers["x-request-id"]
                metrics = await client.get(url.removesuffix("/v1") + "/metrics")
                assert f"router_receipts_direct_total {int(not restart)}" in metrics.text
                assert f"router_receipts_deferred_total {int(restart)}" in metrics.text
                if recovery == "brief_lock":
                    assert "router_confirmation_retries_total 0" in metrics.text
                if not restart:
                    assert "router_receipt_storage_errors_total 0" in metrics.text
                process.kill()
                _ = await process.wait()
            if restart:
                pending = await RouterOperation.get(operation_id)
                assert pending and pending.pending_receipt and pending.receipt_proof and pending.usage_id is None
                assert not pending.receipt and "private question" not in pending.pending_receipt
                await _due(operation_id)
                async with running_router(
                    router_executable, origin + CONTROL, identity=env, receipt_dsn=receipt_dsn, rotated=rotated,
                ):
                    restored = await _wait_for(operation_id, 1)
                    assert restored.receipt_wire_digest == sha256(pending.pending_receipt.encode()).hexdigest()
                    assert restored.pending_receipt is restored.receipt_proof is None
                assert actions == (["admit", "finish"] if rotated else ["admit"])
    grant = parse_json_object(bytes(internal))
    assert "settlement_proof" not in grant and "settlement_digest" not in grant
    operation = await RouterOperation.get(operation_id)
    assert operation and operation.network_path and operation.receipt and operation.receipt_wire_digest
    binding = operation.network_path["settlement_digest"]
    assert isinstance(binding, str) and len(binding) == 64
    assert operation.state == state and operation.held_rub == 0 and operation.pending_receipt is None
    headers, body = peer.requests[0]
    assert len(peer.requests) == 1
    assert binding.encode() not in headers + body + answer.content
    assert "private question" not in operation.model_dump_json()
    usage = await UsageRecord.by_span_and_rule(operation_id, "router:inference")
    if status == 200:
        assert usage and usage.usage_id == operation.usage_id and usage.cost == operation.charged_rub == 0
        assert usage.metadata["receipt"] == operation.receipt and usage.metadata["project_id"] == "support"
        assert usage.metadata["cost_origin"] == "company" and usage.metadata["charge_rub"] == "0"
        receipt = RouterReceipt.model_validate(operation.receipt, context="stored")
        assert receipt.usage and receipt.usage.cost == Decimal("1e-8")
        replay = await control.finish(RouterDelivery(receipt, operation.receipt_wire_digest))
        assert replay.usage_id == usage.usage_id
    else:
        assert usage is None and operation.usage_id is None and operation.charged_rub is None
        assert operation.receipt["outcome"] == ("rejected" if status == 429 else "unknown")
    after = await Company.get(key.company_id)
    assert after and after.balance == before.balance and after.balance_version == before.balance_version
    assert after.current_month_spent == before.current_month_spent


async def test_only_bound_direct_receipt_may_commit_once(
    receipt_dsn: str, system_user_id: str, control: RouterControl, usd_rub_rate: ExchangeRate,
) -> None:
    """An independent worker, a stale grant and differently encoded retries race the same commit."""
    _ = usd_rub_rate
    proof = uuid4().hex + uuid4().hex
    path = NetworkPath(network=control.egress.network, origin="c" * 64, settlement_digest=sha256(proof.encode()).hexdigest())
    request = await admission(system_user_id, origin="company")
    operation, _ = await control.admit(request.company_id, path, lambda _: (request, None))
    other = await admission(system_user_id)
    paid, _ = await control.admit(other.company_id, path, lambda _: (other, None))
    db = await open_postgres_connection(receipt_dsn.split("?")[0], command_timeout=5)
    stmt = "SELECT public.router_finish_byok($1,$2,$3)"
    body = {"operation_id": operation.operation_id, "outcome": "completed", "usage": {"prompt_tokens": 1}}
    wire = json.dumps(body)
    try:
        assert not await db.fetchval(stmt, wire, "0" * 64, "settled")
        assert not await db.fetchval(stmt, wire, proof, "rejected")
        assert not await db.fetchval(stmt, json.dumps({**body, "operation_id": paid.operation_id}), proof, "settled")
        for extra in ({"proxy_connect_us": 4}, {"inference_units": 1}, {"usage": None}, {"amount_rub": 1},
                      {"usage": {"cost": 1}}, {"usage": {"prompt_tokens": "1"}}):
            assert not await db.fetchval(stmt, json.dumps({**body, **extra}), proof, "settled")
        assert not await db.fetchval(stmt, wire.replace('{"prompt_tokens"', '{"prompt_tokens":2,"prompt_tokens"'),
                                     proof, "settled")
        original = await RouterOperation.get(operation.operation_id)
        assert original and original.state == "admitted" and original.usage_id is None
        untouched = await RouterOperation.get(paid.operation_id)
        assert untouched and untouched.held_rub == paid.held_rub > 0 and untouched.state == "admitted"
        deferred = "SELECT public.router_defer_receipt($1, repeat('x',173), 600)"
        assert await db.fetchval(deferred, wire) == "deferred"
        assert not await db.fetchval(stmt, wire + " ", proof, "settled")
        delivery = RouterDelivery.from_wire(wire.encode())
        confirmed, replay = await asyncio.gather(db.fetchval(stmt, wire, proof, "settled"), control.finish(delivery))
        assert confirmed and replay.usage_id
        assert await db.fetchval(stmt, wire, proof, "settled")
        assert not await db.fetchval(stmt, wire + " ", proof, "settled")
        with pytest.raises(RouterConflictError):
            _ = await control.finish(RouterDelivery.from_wire((wire + " ").encode()))
        assert await db.fetchval(deferred, wire) == "recorded"
        assert await db.fetchval(deferred, wire + " ") == "refused"
        final = await RouterOperation.get(operation.operation_id)
        assert final and final.usage_id == replay.usage_id and final.receipt_wire_digest == delivery.wire_digest
        assert final.pending_receipt is final.receipt_proof is final.receipt_retry_at is None
        assert await UsageRecord.objects.filter(span_id=operation.operation_id).count() == 1
    finally:
        await db.close()


@pytest.mark.usefixtures("openai_chat_deployment")
@pytest.mark.parametrize("published", [True, False], ids=["published_sent", "lost_before_send"])
async def test_recover_replacement_after_control_outage(
    receipt_dsn: str, frontend_client: httpx2.AsyncClient, auth_headers: dict[str, str], frontend_di: FrontendDi,
    frontend_app: FastAPI, emulator_server: EmulatorServer, router_executable: Path, publication_release: str,
    refused_proxy: str, control: RouterControl, monkeypatch: pytest.MonkeyPatch, published: bool,
) -> None:
    peer = ProxyPeer()
    actions: list[str] = []
    offline = False

    async def disrupted(scope: Scope, receive: Receive, send: Send) -> None:
        nonlocal offline
        action = URL(scope=scope).path.rsplit("/", 1)[-1]
        actions.append(action)
        if offline:
            await Response(status_code=503)(scope, receive, send)
        elif action == "reconnect":
            async def discard(message: Message) -> None:
                if message["type"] == "http.response.start":
                    assert message["status"] == 200

            await frontend_app(scope, receive, discard)
            offline = True
            await Response(status_code=502)(scope, receive, send)
        else:
            if action == "admit" and published:
                offline = True
            await frontend_app(scope, receive, send)

    async with await asyncio.start_server(peer.serve, "127.0.0.1", 0) as server:
        working = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        access, secret = await setup_proxy(
            frontend_client, auth_headers, frontend_di, control, "managed", [refused_proxy, working],
        )
        monkeypatch.setattr(frontend_di.router_http, "access", access)
        key = await active_router_key(secret)
        assert key
        before = await Company.get(key.company_id)
        assert before
        env = router_identity_env()
        if published:
            env["ROUTER_CATALOG_REVISION"] = publication_release
            access.catalog_revision = publication_release
            await access.publish_catalog(key.key_id)
        with emulator_server.serve(disrupted, strip_prefix=True) as origin:
            async with (
                running_router(router_executable, origin + CONTROL, identity=env, receipt_dsn=receipt_dsn) as (url, process),
                httpx2.AsyncClient(base_url=url, trust_env=False, timeout=15) as client,
            ):
                result = await client.post("chat/completions", headers={"authorization": f"Bearer {secret}"}, json=_BODY)
                assert result.status_code == (502 if published else 503)
                operation_id = result.headers["x-request-id"]
                process.kill()
                _ = await process.wait()
            assert actions == ["admit", *([] if published else ["reconnect"]), "finish", "finish", "finish"]
            original = await RouterOperation.get(operation_id)
            assert original and original.pending_receipt and original.receipt_proof and original.held_rub == 1
            assert original.network_path and original.network_path.get("failed_proxy")
            assert original.receipt is None and original.usage_id is None
            receipt = RouterDelivery.from_wire(original.pending_receipt.encode()).receipt
            assert receipt.proxy_attempt == ("replacement" if published else "not_sent")
            assert receipt.outcome == ("completed" if published else "rejected")
            assert all(value not in original.pending_receipt for value in (working, refused_proxy, secret, "private question"))
            offline = False
            await _due(operation_id)
            async with running_router(router_executable, origin + CONTROL, identity=env, receipt_dsn=receipt_dsn):
                settled = await _wait_for(operation_id, 1)
            assert actions[-4:] == ["finish"] * 4
        assert len(peer.requests) == int(published)
        assert settled.state == ("settled" if published else "rejected")
        assert settled.held_rub == 0 and settled.pending_receipt is None
        assert bool(settled.usage_id) == published
        assert settled.charged_rub == (Decimal("0.002") if published else None)
        company = await Company.get(settled.company_id)
        assert company and company.company_id == key.company_id
        assert company.balance == before.balance - (Decimal("0.002") if published else 0)
