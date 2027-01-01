"""Recover an admitted call after a pre-commit outage, using a real restricted PostgreSQL login."""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import httpx2
import pytest
from aiohttp import web
from asyncpg.exceptions import InsufficientPrivilegeError
from oxyde import atomic, execute_raw

from apps.idle.di import IdleDi
from apps.idle.tasks.router_review_tasks import open_review_case, router_review_tick
from core.ai.router_control import RouterControl
from core.billing.router import RouterBinding, RouterConflictError, RouterDelivery, RouterReceipt
from core.db.postgres_service_databases import open_postgres_connection
from core.errors.boundary import PlatformUnavailableError
from core.models.exchange_rate import ExchangeRate
from core.models.identity_models import Company
from core.models.router_operation import RouterOperation
from core.utils.time import utcnow
from core.worktracker.models import QueueAssignment, WorkItem, WorkItemState, WorkQueue
from tests.fixtures.aiohttp_ephemeral import ephemeral_web_server
from tests.fixtures.router_billing import AGE, admission, admit, service
from tests.fixtures.service_processes import ServiceProcesses
from tests.fixtures.shared_setup import SharedSetup
from tests.fixtures.test_database_env import TEST_DATABASE_ENV, TEST_POSTGRES_PORT
from tests.router.client import Router, running_router
from tests.timing.contention import resource_lock


@pytest.mark.usefixtures("setup_database_before_tests")
async def test_storage_readiness_requires_a_writer() -> None:
    await RouterOperation.check_storage()
    async with atomic(using="shared"):
        _ = await execute_raw("SET TRANSACTION READ ONLY", [], using="shared")
        with pytest.raises(PlatformUnavailableError, match="Router storage is not ready"):
            await RouterOperation.check_storage()
    await RouterOperation.check_storage()


@pytest.fixture
async def receipt_dsn(setup_database_before_tests: None, shared_setup: SharedSetup) -> AsyncIterator[str]:
    _ = setup_database_before_tests
    # Claims are intentionally global. Other test workers have different control servers.
    async with (
        resource_lock(shared_setup.directory / "router-receipt-worker.lock", timeout=45),
        delivery_role() as dsn,
    ):
        yield dsn


@asynccontextmanager
async def delivery_role() -> AsyncGenerator[str]:
    role, password = f"receipt_{uuid4().hex}", uuid4().hex
    owner = await open_postgres_connection(TEST_DATABASE_ENV["DATABASE__SHARED_URL"], command_timeout=8)
    dsn = f"postgresql://{role}:{password}@127.0.0.1:{TEST_POSTGRES_PORT}/platform_shared"
    try:
        _ = await owner.execute(f"CREATE ROLE {role} LOGIN PASSWORD '{password}'")
        grants = Path("deploy/scripts/router_receipts.sql").read_text().split("BEGIN;", 1)[1]
        _ = await owner.execute("BEGIN;" + grants.replace(':"receipt_role"', role))
        client = await open_postgres_connection(dsn, command_timeout=8)
        try:
            for sql in ("SELECT * FROM router_operations", "UPDATE companies SET balance=0 WHERE false"):
                with pytest.raises(InsufficientPrivilegeError):
                    _ = await client.execute(sql)
        finally:
            await client.close()
        yield dsn + "?sslmode=disable"
    finally:
        try:
            _ = await owner.execute(f"DROP OWNED BY {role}; DROP ROLE {role}")
        finally:
            await owner.close()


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
    measurement = RouterReceipt.from_wire(wire.encode())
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
    assert sends == ["Bearer provider-key"] and receipts == [receipts[0]] * 3
