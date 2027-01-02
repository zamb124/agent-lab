"""Two real Router processes, real admission locks and journal, a local upstream."""

import asyncio
import base64
import hashlib
import secrets
from asyncio import gather, sleep, timeout
from collections.abc import Sequence
from contextlib import AsyncExitStack
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from httpx2 import AsyncClient, TransportError
from linnex_native import router_publication_aad, router_readiness_aad
from openai import APIStatusError, AsyncOpenAI, InternalServerError, PermissionDeniedError
from pydantic import SecretStr

from apps.frontend.di import FrontendDi
from core.ai import router_publication
from core.ai.router_access import AdmissionTiming
from core.ai.router_control import RouterCall, RouterControl
from core.ai.router_identity import ApplicationIdentity
from core.ai.router_publication import RoutePublisher
from core.config.router_egress import ProviderEgress
from core.db.postgres_service_databases import open_postgres_connection
from core.http.router_egress import ConnectionPlan, NetworkPath
from core.models.api_key import ApiKeyRecord
from core.models.billing_models import UsageRecord
from core.models.billing_resource_price import BillingResourcePrice
from core.models.identity_models import Company
from core.models.router_operation import RouterOperation
from core.secrets.signing import derive_execution_token_keypair_from_secret
from core.types import JsonObject, parse_json_object, require_json_object
from core.utils.time import utcnow
from tests.fixtures.auth import Principal, seed_principal
from tests.fixtures.emulators import EmulatorServer
from tests.fixtures.financial import post_test_movement
from tests.fixtures.router_gateway import serve_router_control
from tests.fixtures.router_identity import active_router_key
from tests.fixtures.tcp_proxy import TcpProxy
from tests.fixtures.test_database_env import TEST_DATABASE_ENV, router_identity_env
from tests.router.application import (
    KEYS,
    policy,
    publish_application,
    seed_application_key,
)
from tests.router.client import (
    Router,
    published_identity,
    running_router,
    sdk,
    wait_publication_ready,
    waiting_transaction,
)
from tests.router.egress import ProxyPeer, setup_proxy
from tests.router.linux import kill_router

pytestmark = pytest.mark.usefixtures("openai_chat_deployment")


@pytest.mark.parametrize("mode", ["managed", "byok"])
async def test_two_gateways_share_one_admission(
    frontend_client: AsyncClient, auth_principal: Principal, frontend_di: FrontendDi,
    admission_gateway: tuple[str, RoutePublisher | None], publication_release: str, router_control_url: Router, control: RouterControl,
    router_executable: Path, emulator_server: EmulatorServer, monkeypatch: pytest.MonkeyPatch, mode: str,
) -> None:
    origin, sends, _ = router_control_url
    access, key, secret = await publish_application(
        auth_principal, frontend_di, control, origin, mode, publication_release, frontend_client, monkeypatch,
    )
    planned_url, access.publisher = admission_gateway
    if access.publisher:
        await access.publish_catalog(key.key_id)
    async with (
        serve_router_control(router_executable, emulator_server, access) as other,
        sdk(planned_url, secret) as first,
        sdk(other, secret) as second,
    ):
        model, = (await first.models.list()).data
        assert "_bindings" not in model.to_dict()
        assert model.to_dict() == (await second.models.retrieve(model.id)).to_dict()

        before = await Company.get(auth_principal.company_id)
        assert before is not None

        async def submit(client: AsyncOpenAI, retry_key: str = "parallel") -> str | None:
            try:
                reply = await client.chat.completions.with_raw_response.create(
                    extra_headers={"Idempotency-Key": retry_key}, model=model.id,
                    messages=[{"role": "user", "content": "token-price"}],
                )
                return reply.headers["x-request-id"]
            except APIStatusError as failure:
                assert failure.status_code == 409 and failure.code == "operation_already_admitted"
                return None

        replies = await gather(*(submit(client) for client in (first, second) * 4))
        operation_id, = [reply for reply in replies if reply]
        assert replies.count(None) == 7
        operation = await RouterOperation.get(operation_id)
        assert operation and operation.state == "settled" and operation.principal_id == key.key_id
        assert operation.held_rub == 0 and operation.usage_id
        assert operation.cost_origin == ("company" if mode == "byok" else "platform")
        assert operation.charged_rub == (0 if mode == "byok" else Decimal("0.105"))
        assert await submit(second) is None
        credential = "Bearer client-key" if mode == "byok" else "Bearer provider-key"
        assert sends == [credential]
        stream = await second.chat.completions.create(
            model=model.id, messages=[{"role": "user", "content": "token-price"}],
            stream=True, stream_options={"include_usage": True},
        )
        chunks = [chunk async for chunk in stream]
        assert chunks[-1].usage and chunks[-1].usage.total_tokens == 105
        assert sends == [credential, credential]

        # Distinct reservations race each other and their twin on the other process.
        # Alternate which gateway starts first. Replays arrive after both have committed.
        winners = {operation_id}
        for batch in range(4):
            keys = [f"overlap-{batch}-{i}" for i in range(8)]
            clients = (second, first) if batch % 2 else (first, second)
            results = await gather(*(submit(client, retry_key) for retry_key in keys for client in clients))
            for i in range(0, len(results), 2):
                winner, = [value for value in results[i:i + 2] if value is not None]
                assert winner not in winners
                winners.add(winner)
            assert all(value is None for value in await gather(*(
                submit(clients[i % 2], retry_key) for i, retry_key in enumerate(keys)
            )))

        # The stream has its own admission. Check the ledger independently of the HTTP results.
        count = len(winners) + 1
        assert count == 34 and sends == [credential] * count
        rows = await RouterOperation.objects.filter(principal_id=key.key_id).all()
        assert len(rows) == count and winners < {row.operation_id for row in rows}
        assert len({row.scope_digest for row in rows}) == len({row.usage_id for row in rows}) == count
        price = Decimal(0) if mode == "byok" else Decimal("0.105")
        for row in rows:
            assert row.state == "settled" and row.held_rub == 0 and row.charged_rub == price
            usage = await UsageRecord.by_span_and_rule(row.operation_id, "router:inference")
            assert usage and usage.usage_id == row.usage_id and usage.cost == price
        after = await Company.get(auth_principal.company_id)
        assert after and after.balance == before.balance - count * price
        assert after.current_month_spent == before.current_month_spent + count * price


async def test_identity_read_returns_only_requested_bindings(
    frontend_client: AsyncClient, auth_principal: Principal, frontend_di: FrontendDi, publication_release: str,
    router_control_url: Router, control: RouterControl, monkeypatch: pytest.MonkeyPatch, planned_url: str,
) -> None:
    origin, sends, _ = router_control_url
    access, _, _ = await publish_application(
        auth_principal, frontend_di, control, origin, "byok", publication_release, frontend_client, monkeypatch,
    )
    target, = access.deployment.routes
    # Sending this entire policy inside a base64-encoded decision would exceed the 256 KiB envelope.
    aliases = ["test/chat", *(f"test/{'🌱' * 230}-{i}" for i in range(255))]
    access.deployment.routes = [target.model_copy(update={"model_id": name}) for name in aliases]
    key, secret = await seed_application_key(
        auth_principal.headers, {**policy("byok"), "grants": {name: ["chat/completions"] for name in aliases}},
    )
    await access.publish_catalog(key.key_id)
    db = await open_postgres_connection(router_identity_env()["ROUTER_IDENTITY_DSN"], command_timeout=5)
    try:
        query = "SELECT * FROM public.router_admission_context($1,$2,$3,$4)"
        digest = hashlib.sha256(secret.encode()).hexdigest()
        assert not await db.fetch(query, digest, publication_release, aliases[:5], "chat/completions")
        names = [aliases[255], aliases[0]]
        row, = await db.fetch(query, digest, publication_release, names, "chat/completions")
        raw = row["choices"]
        assert row["publication_id"] and isinstance(raw, str) and origin not in raw and "client-key" not in raw
        # Names are caller-controlled. Count them separately from the fixed binding budget.
        assert len(raw.encode()) < 1024 + sum(len(name.encode()) for name in names)
        snapshot = row["snapshot"]
        assert isinstance(snapshot, str) and len(snapshot.encode()) < 4096
        scope = require_json_object(parse_json_object(snapshot)["policy"])
        assert set(require_json_object(scope["grants"])) == set(names)
        choices = parse_json_object(raw)
        assert set(choices) == set(names)
        for name in names:
            assert set(require_json_object(choices[name])) == {
                "target_id", "connection_revision", "destination", "maximum_usd", "maximum_token_rub",
                "network_mode", "effective_mode",
            }
        denied, = await db.fetch(query, digest, publication_release, names, "responses")
        missing = denied["choices"]
        assert isinstance(missing, str) and parse_json_object(missing) == dict.fromkeys(names)
        stale, = await db.fetch(query, digest, "different-release", names, "chat/completions")
        assert stale["publication_id"] is None and stale["choices"] is None
        assert not sends
    finally:
        await db.close()
    async with sdk(planned_url, secret) as client:
        _ = await client.chat.completions.create(
            model=target.model_id, messages=[{"role": "user", "content": "large catalog"}],
        )
    assert sends == ["Bearer client-key"]


@pytest.mark.parametrize("change", ["catalog", "model"])
async def test_change_during_reservation_rolls_back_key_and_funds(
    frontend_client: AsyncClient, auth_principal: Principal, frontend_di: FrontendDi, planned_url: str,
    publication_release: str, router_control_url: Router, control: RouterControl, change: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    origin, sends, _ = router_control_url
    access, key, secret = await publish_application(
        auth_principal, frontend_di, control, origin, "managed", publication_release, frontend_client, monkeypatch,
    )
    dsn = TEST_DATABASE_ENV["DATABASE__SHARED_URL"].replace("postgresql+asyncpg://", "postgresql://")
    writer = await open_postgres_connection(dsn, command_timeout=5)
    pending: list[str] = []
    insert = RouterOperation.insert_admission

    async def replaced(operation: RouterOperation) -> None:
        await insert(operation)
        if change == "catalog":
            result = await writer.execute(
                "UPDATE router_catalogs SET models = '[]' WHERE key_id = $1 AND release = $2",
                key.key_id, publication_release,
            )
            assert result == "UPDATE 1"
        else:
            _ = await writer.execute(
                """INSERT INTO router_catalog_versions AS v VALUES ('model:openai:upstream', 1)
                   ON CONFLICT (dependency) DO UPDATE SET generation = v.generation + 1""",
            )
        pending.append(operation.operation_id)

    try:
        async with sdk(planned_url, secret) as client:
            async def submit() -> None:
                _ = await client.chat.completions.create(
                    model="test/chat", messages=[{"role": "user", "content": "token-price"}],
                    extra_headers={"Idempotency-Key": "rolled-back"},
                )

            with monkeypatch.context() as race:
                race.setattr(RouterOperation, "insert_admission", replaced)
                with pytest.raises(InternalServerError) as failure:
                    await submit()
                assert failure.value.status_code == 503
            operation_id, = pending
            assert await RouterOperation.get(operation_id) is None and not sends
            current = await ApiKeyRecord.get(key.key_id)
            assert current and current.last_used is None
            await access.publish_catalog(key.key_id)
            await submit()
            assert sends == ["Bearer provider-key"]
    finally:
        await writer.close()


@pytest.mark.parametrize("change", ["removed", "revision", "replacement", "network"])
async def test_deployment_change_between_planning_and_reserve(
    frontend_client: AsyncClient, auth_principal: Principal, frontend_di: FrontendDi, planned_url: str,
    publication_release: str, router_control_url: Router, control: RouterControl, monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    origin, sends, _ = router_control_url
    access, key, secret = await publish_application(
        auth_principal, frontend_di, control, origin, "byok", publication_release, frontend_client, monkeypatch,
    )
    plan = control.egress.plan
    events: list[str] = []

    async def replace(
        endpoint: str, mode: ProviderEgress, pool: Sequence[str], *, previous: NetworkPath | None = None,
        prebind: bool = False,
    ) -> ConnectionPlan:
        route = await plan(endpoint, mode, pool, previous=previous, prebind=prebind)
        current, = access.deployment.routes
        if change == "network":
            response = await frontend_client.put(
                "/frontend/api/settings/ai-providers/network", headers=auth_principal.headers,
                json={"provider": current.provider, "mode": "blocked", "expected": None},
            )
            assert response.status_code == 200
        elif change == "revision":
            current.revision = "changed"
        else:
            update = {"model_id": "test/other"} if change == "removed" else {"revision": "new"}
            access.deployment.routes = [current.model_copy(update=update)]
        events.append(change)
        return route

    monkeypatch.setattr(control.egress, "plan", replace)
    async with sdk(planned_url, secret) as client:
        with pytest.raises(InternalServerError if change == "network" else PermissionDeniedError) as rejected:
            _ = await client.chat.completions.create(
                model="test/chat", messages=[{"role": "user", "content": "private"}],
            )
    assert rejected.value.status_code == (503 if change == "network" else 403)
    assert events == [change] and not sends
    current = await ApiKeyRecord.get(key.key_id)
    assert current and current.last_used is None
    assert not await RouterOperation.objects.filter(principal_id=key.key_id).count()


async def test_mismatched_response_releases_reservation_before_send(
    frontend_client: AsyncClient, auth_principal: Principal, frontend_di: FrontendDi, planned_url: str,
    publication_release: str, router_control_url: Router, control: RouterControl, monkeypatch: pytest.MonkeyPatch,
    application_url: str,
) -> None:
    origin, sends, _ = router_control_url
    access, _, secret = await publish_application(
        auth_principal, frontend_di, control, origin, "managed", publication_release, frontend_client, monkeypatch,
    )
    admit = access.admit
    ids: list[str] = []
    changes: list[JsonObject] = [
        {"cost_origin": "company", "reservation_id": None}, {"provider_model": "other"},
        {"endpoint": origin + "/another"}, {"adapter": "openrouter"}, {"scope_digest": "0" * 64},
        {"connection_revision": "a" * 64}, {"free_pool": True}, {"cache_scope": "wrong"},
    ]

    async def mismatch(
        token: str | ApplicationIdentity, call: RouterCall, timing: AdmissionTiming, *, reconnect: bool = False,
    ) -> tuple[RouterOperation, JsonObject]:
        operation, grant = await admit(token, call, timing, reconnect=reconnect)
        grant.update(changes[len(ids)])
        ids.append(operation.operation_id)
        return operation, grant

    async with sdk(application_url, secret) as unpinned, sdk(planned_url, secret) as client:
        with pytest.raises(InternalServerError) as downgrade:
            _ = await unpinned.chat.completions.create(
                model="test/chat", messages=[{"role": "user", "content": "token-price"}],
            )
        assert downgrade.value.status_code == 503
        monkeypatch.setattr(access, "admit", mismatch)
        for index in range(len(changes)):
            with pytest.raises(InternalServerError) as denied:
                _ = await client.chat.completions.create(
                    model="test/chat", messages=[{"role": "user", "content": "token-price"}],
                )
            assert denied.value.status_code == 503
            assert len(ids) == index + 1 and not sends
            operation = await RouterOperation.get(ids[index])
            assert operation and operation.state == "rejected" and operation.held_rub == 0
            assert operation.usage_id is None and operation.charged_rub is None


async def test_no_control_required_to_deny_unapproved_fallback(
    frontend_client: AsyncClient, auth_principal: Principal, frontend_di: FrontendDi,
    offline_catalog: tuple[str, str], router_control_url: Router, control: RouterControl, monkeypatch: pytest.MonkeyPatch,
) -> None:
    origin, sends, _ = router_control_url
    revision, url = offline_catalog
    _, key, secret = await publish_application(
        auth_principal, frontend_di, control, origin, "byok", revision, frontend_client, monkeypatch,
    )
    async with sdk(url, secret) as client:
        with pytest.raises(PermissionDeniedError):
            _ = await client.chat.completions.create(
                model="test/chat", messages=[{"role": "user", "content": "private"}],
                extra_body={"fallback_models": ["test/unapproved"]},
            )
        current = await ApiKeyRecord.get(key.key_id)
        assert current and current.last_used is None and not sends


@pytest.mark.parametrize("mode", ["managed", "byok"])
async def test_cold_replicas_without_control_credentials(
    frontend_client: AsyncClient, auth_principal: Principal, frontend_di: FrontendDi, control: RouterControl,
    publication_release: str, router_control_url: Router, router_executable: Path,
    receipt_dsn: str, monkeypatch: pytest.MonkeyPatch, mode: str,
) -> None:
    origin, sends, _ = router_control_url
    access, key, secret = await publish_application(
        auth_principal, frontend_di, control, origin, mode, publication_release, frontend_client, monkeypatch,
    )
    before = await Company.get(auth_principal.company_id)
    assert before
    credential = "Bearer client-key" if mode == "byok" else "Bearer provider-key"
    price = Decimal(0) if mode == "byok" else Decimal("0.105")
    material = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    access.publisher = RoutePublisher(SecretStr(material))
    await access.publish_catalog(key.key_id)
    env = {**router_identity_env(), "ROUTER_CATALOG_REVISION": publication_release, "ROUTER_PUBLICATION_KEY": material}
    wrong = {**env, "ROUTER_PUBLICATION_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()}

    async def invoke(client: AsyncOpenAI, text: str = "token-price") -> str:
        try:
            response = await client.chat.completions.with_raw_response.create(
                model="test/chat", messages=[{"role": "user", "content": text}],
                extra_headers={"Idempotency-Key": "one-intent"},
            )
        except APIStatusError as failure:
            assert failure.status_code == 409 and failure.code in ("operation_conflict", "operation_already_admitted")
            return str(failure.code)
        return response.headers["x-request-id"]

    # A previous verifier alone cannot recreate a settlement grant without control.
    _, verifier = derive_execution_token_keypair_from_secret("previous-verifier-only")
    incomplete = {**env, "ROUTER_RECEIPT_PREVIOUS_PUBLIC_KEY": verifier}
    reason = "Standalone receipt recovery requires the previous settlement key"
    with pytest.raises(RuntimeError, match=reason):
        async with running_router(
            router_executable, None, identity=incomplete, receipt_dsn=receipt_dsn, expected_error=reason,
        ):
            pytest.fail("A standalone replica must be able to settle receipts from both generations")

    async with (
        running_router(router_executable, None, identity=wrong, receipt_dsn=receipt_dsn, isolate_to=origin) as (address, _),
        sdk(address, secret) as client,
    ):
        async with AsyncClient(trust_env=False) as probe:
            root = address.removesuffix("/v1")
            assert (await probe.get(root + "/health")).status_code == 200
            assert (await probe.get(root + "/ready/applications")).status_code == 503
        with pytest.raises(InternalServerError):
            _ = await client.chat.completions.create(
                model="test/chat", messages=[{"role": "user", "content": "secret"}],
            )
        assert sends == []
        assert not await RouterOperation.objects.filter(principal_id=key.key_id).all()
    async with (
        running_router(router_executable, None, identity=env, receipt_dsn=receipt_dsn, isolate_to=origin) as (url, _),
        running_router(router_executable, None, identity=env, receipt_dsn=receipt_dsn, isolate_to=origin) as (other, _),
        sdk(url, secret) as first,
        sdk(other, secret) as second,
    ):
        async with AsyncClient(trust_env=False) as probe:
            for base in (url, other):
                root = base.removesuffix("/v1")
                assert (await probe.get(root + "/health")).status_code == 200
                async with timeout(6):
                    while (await probe.get(root + "/ready")).status_code != 200:
                        await sleep(0.05)
        catalog = (await first.models.list()).model_dump_json()
        assert "test/chat" in catalog and all(s not in catalog for s in ("client-key", "execution", material, origin))
        if mode == "managed":
            # Changing even one rate invalidates both replicas before the next hold.
            await BillingResourcePrice.replace_catalog(key.company_id, {"llm": {"*": 0.002}})
            async with AsyncClient(trust_env=False) as probe:
                assert (await probe.get(url.removesuffix("/v1") + "/ready/applications")).status_code == 503
            for replica in (first, second):
                with pytest.raises(InternalServerError) as stale:
                    _ = await replica.chat.completions.create(
                        model="test/chat", messages=[{"role": "user", "content": "token-price"}],
                        extra_headers={"Idempotency-Key": "one-intent"},
                    )
                assert stale.value.status_code == 503
            assert not sends and not await RouterOperation.objects.filter(principal_id=key.key_id).all()
            unchanged = await Company.get(key.company_id)
            assert unchanged and unchanged.balance_version == before.balance_version
            await access.publish_catalog(key.key_id)
            price = Decimal("0.210")
        attempts = await gather(*(invoke(client) for client in (first, second) * 4))
        assert attempts.count("operation_already_admitted") == 7
        assert await invoke(second, "changed") == "operation_conflict"
        assert sends == [credential]
        record, = await RouterOperation.objects.filter(principal_id=key.key_id).all()
        assert record.operation_id in attempts and record.state == "settled"
        assert record.usage_id and record.held_rub == 0 and record.charged_rub == price
        assert "client-key" not in record.model_dump_json()
        usage = await UsageRecord.by_span_and_rule(record.operation_id, "router:inference")
        assert usage and usage.usage_id == record.usage_id and usage.cost == price
        stream = await second.chat.completions.create(
            model="test/chat", messages=[{"role": "user", "content": "token-price"}],
            stream=True, stream_options={"include_usage": True},
        )
        chunks = [chunk async for chunk in stream]
        assert chunks[-1].usage and chunks[-1].usage.total_tokens == 105
        records = await RouterOperation.objects.filter(principal_id=key.key_id).all()
        assert len(records) == 2 and len({row.usage_id for row in records}) == 2
        assert all(row.state == "settled" and row.usage_id and row.held_rub == 0 and row.charged_rub == price for row in records)
    # A broken control upstream in a mixed deployment must not evict healthy application routes.
    async with (
        running_router(router_executable, "http://127.0.0.1:1", identity=env, receipt_dsn=receipt_dsn) as (mixed, _),
        AsyncClient(base_url=mixed.removesuffix("/v1"), trust_env=False) as health,
        sdk(mixed, secret) as independent,
    ):
        async with timeout(6):
            while (await health.get("/ready/applications")).status_code != 200:
                await sleep(0.05)
        assert (await health.get("/ready")).status_code == 503
        assert await invoke(independent) == "operation_already_admitted"
        assert len(sends) == 2

    # A fresh process with a rotated key can consume the previous publication but cannot re-dispatch.
    async with (
        running_router(router_executable, None, identity={
            **wrong, "ROUTER_PUBLICATION_PREVIOUS_KEY": material,
        }, receipt_dsn=receipt_dsn, isolate_to=origin) as (url, _),
        sdk(url, secret) as restarted,
    ):
        assert await invoke(restarted) == "operation_already_admitted"
        # A project limit must also fence a previously published catalog.
        updated = await frontend_client.put(f"{KEYS}/project-limits", headers=auth_principal.headers, json={
            "project_id": "support" if mode == "byok" else "paid", "revision": 0,
            "managed_daily_limit_rub": "1", "byok_daily_requests": 1,
        })
        assert updated.status_code == 200
        with pytest.raises(APIStatusError) as exhausted:
            _ = await restarted.chat.completions.create(
                model="test/chat", messages=[{"role": "user", "content": "new intent"}],
            )
        assert exhausted.value.status_code == (429 if mode == "byok" else 402)
        assert exhausted.value.code == (
            "project_byok_quota_exceeded" if mode == "byok" else "project_daily_limit_exceeded"
        )
        # Revocation must win even if the request exactly matches a committed operation.
        assert (await frontend_client.delete(f"{KEYS}/{key.key_id}", headers=auth_principal.headers)).status_code == 200
        with pytest.raises(APIStatusError) as revoked:
            _ = await restarted.chat.completions.create(
                model="test/chat", messages=[{"role": "user", "content": "token-price"}],
                extra_headers={"Idempotency-Key": "one-intent"},
            )
        assert revoked.value.status_code == 401
        assert sends == [credential, credential]
        assert len(await RouterOperation.objects.filter(principal_id=key.key_id).all()) == 2
    after = await Company.get(auth_principal.company_id)
    assert after and after.balance == before.balance - price * 2
    assert after.balance_version == before.balance_version + 2 * int(mode == "managed")


@pytest.mark.parametrize("expire_first_lock", [False, True])
async def test_another_company_can_commit_during_an_admission_lock(
    expire_first_lock: bool,
    frontend_client: AsyncClient, auth_principal: Principal, frontend_di: FrontendDi, control: RouterControl,
    publication_release: str, router_control_url: Router, router_executable: Path,
    receipt_dsn: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    origin, sends, _ = router_control_url
    other = await seed_principal(frontend_di, unique_id=secrets.token_hex(12))
    material = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    env = {**router_identity_env(), "ROUTER_CATALOG_REVISION": publication_release, "ROUTER_PUBLICATION_KEY": material}
    tokens: list[str] = []
    for owner, mode in ((auth_principal, "managed"), (other, "byok")):
        access, key, secret = await publish_application(
            owner, frontend_di, control, origin, mode, publication_release, frontend_client, monkeypatch,
        )
        access.publisher = RoutePublisher(SecretStr(material))
        await access.publish_catalog(key.key_id)
        tokens.append(secret)
    writer = await open_postgres_connection(TEST_DATABASE_ENV["DATABASE__SHARED_URL"], command_timeout=5)
    waiting = """SELECT EXISTS(SELECT FROM pg_locks
                 WHERE NOT granted AND pg_backend_pid()=ANY(pg_blocking_pids(pid)))"""
    try:
        async with (
            running_router(router_executable, None, identity=env, receipt_dsn=receipt_dsn) as (url, _),
            AsyncClient(base_url=url, trust_env=False) as client,
        ):
            async def submit(token: str) -> str:
                response = await client.post("chat/completions", headers={"authorization": f"Bearer {token}"}, json={
                    "model": "test/chat", "messages": [{"role": "user", "content": "token-price"}],
                })
                assert response.status_code == 200
                return response.headers["x-request-id"]

            async with asyncio.TaskGroup() as group:
                async with writer.transaction():
                    _ = await writer.execute("SELECT FROM companies WHERE company_id=$1 FOR UPDATE", auth_principal.company_id)
                    blocked = group.create_task(submit(tokens[0]))
                    original = await waiting_transaction(writer)
                    if expire_first_lock:
                        _ = await waiting_transaction(writer, after=original)
                        assert not blocked.done() and not sends
                    completed = await submit(tokens[1])
                    assert not blocked.done() and await writer.fetchval(waiting)
                    assert sends == ["Bearer client-key"]
            assert sends == ["Bearer client-key", "Bearer provider-key"]
            for op_id, expected in ((completed, other), (blocked.result(), auth_principal)):
                operation = await RouterOperation.get(op_id)
                assert operation and operation.state == "settled" and operation.company_id == expected.company_id
    finally:
        await writer.close()


async def _redirect(proxy: TcpProxy, target: str) -> str:
    address = urlsplit(target)
    assert address.hostname in {"localhost", "127.0.0.1"} and address.port
    _ = await proxy.start(address.hostname, address.port)
    return address._replace(netloc=address.netloc.rsplit(":", 1)[0] + f":{proxy.port}").geturl()


@pytest.mark.parametrize("balance_lost", [False, True])
@pytest.mark.parametrize("rotated", [False, True])
async def test_published_debit_recovers_after_kill(
    balance_lost: bool, rotated: bool,
    frontend_client: AsyncClient, auth_headers: dict[str, str], frontend_di: FrontendDi,
    control: RouterControl, publication_release: str, router_executable: Path, receipt_dsn: str,
) -> None:
    """Hold only this tenant after dispatch. Recovery must not replay the HTTP request."""
    peer = ProxyPeer()
    connected, reply = asyncio.Event(), asyncio.Event()

    async def stalled(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        connected.set()
        _ = await reply.wait()
        await peer.serve(reader, writer)

    material = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    env = {**router_identity_env(), "ROUTER_CATALOG_REVISION": publication_release, "ROUTER_PUBLICATION_KEY": material}
    async with await asyncio.start_server(stalled, "127.0.0.1", 0) as server:
        proxy = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        access, secret = await setup_proxy(frontend_client, auth_headers, frontend_di, control, "managed", [proxy])
        key = await active_router_key(secret)
        assert key
        access.catalog_revision = publication_release
        access.publisher = RoutePublisher(SecretStr(material))
        await access.publish_catalog(key.key_id)
        before = await Company.get(key.company_id)
        assert before
        writer = await open_postgres_connection(TEST_DATABASE_ENV["DATABASE__SHARED_URL"], command_timeout=8)
        try:
            async with (
                running_router(
                    router_executable, None, identity=env, receipt_dsn=receipt_dsn, isolate_to=proxy,
                ) as (url, process),
                AsyncClient(base_url=url, trust_env=False, timeout=15) as client,
                writer.transaction(),
            ):
                task = asyncio.create_task(client.post("chat/completions", headers={
                    "authorization": f"Bearer {secret}", "idempotency-key": "crash",
                }, json={"model": "test/chat", "messages": [{"role": "user", "content": "private question"}]}))
                try:
                    _ = await asyncio.wait_for(connected.wait(), timeout=6)
                    _ = await writer.execute("SELECT FROM companies WHERE company_id=$1 FOR UPDATE", key.company_id)
                    reply.set()
                    response = await task
                finally:
                    reply.set()
                    if not task.done():
                        _ = task.cancel()
                        _ = await gather(task, return_exceptions=True)
                assert response.status_code == 502
                operation_id = response.headers["x-request-id"]
                pending = await RouterOperation.get(operation_id)
                assert pending and pending.pending_receipt and pending.receipt_proof
                assert pending.usage_id is None and pending.held_rub == 1
                assert all(v not in pending.pending_receipt for v in (proxy, secret, material, "private question"))
                await kill_router(process)
        finally:
            await writer.close()
        if balance_lost:
            before = await post_test_movement(key.company_id, -before.balance)
            assert before.balance == 0
        _ = await RouterOperation.objects.filter(operation_id=operation_id).update(receipt_retry_at=utcnow())
        # Interrupt a second worker after the lease commits but before the finish SQL reaches PG.
        # Let the lease expire on the database clock. Neither replacement may process it early.
        bridge = TcpProxy()
        try:
            intercepted_dsn = await _redirect(bridge, receipt_dsn)
            bridge.hold_next_stream(b"router_finish_published($", at="before-request")
            async with running_router(
                router_executable, None, identity=env, receipt_dsn=intercepted_dsn, rotated=rotated, isolate_to=proxy,
            ) as (_, worker):
                _ = await asyncio.wait_for(bridge.intercepted.wait(), timeout=8)
                leased = await RouterOperation.get(operation_id)
                assert leased and leased.receipt_retry_at and leased.receipt_retry_at > utcnow()
                assert leased.receipt_attempts == pending.receipt_attempts + 1
                assert leased.pending_receipt == pending.pending_receipt and leased.receipt_proof == pending.receipt_proof
                assert not leased.usage_id and leased.held_rub == 1
                await kill_router(worker)
        finally:
            await bridge.close()
        async with (
            running_router(router_executable, None, identity=env, receipt_dsn=receipt_dsn, rotated=rotated, isolate_to=proxy),
            running_router(router_executable, None, identity=env, receipt_dsn=receipt_dsn, rotated=rotated, isolate_to=proxy),
            timeout(40),
        ):
            while not (settled := await RouterOperation.get(operation_id)) or settled.pending_receipt:
                if settled and utcnow() < leased.receipt_retry_at:
                    assert settled.receipt_attempts == leased.receipt_attempts and not settled.usage_id
                await sleep(0.1)
            assert settled.updated_at >= leased.receipt_retry_at
            assert settled.receipt_wire_digest == hashlib.sha256(pending.pending_receipt.encode()).hexdigest()
            if balance_lost:
                assert settled.state == "reconciliation" and settled.usage_id is None
                assert settled.held_rub == 1 and settled.charged_rub is None
            else:
                assert settled.state == "settled" and settled.usage_id
                assert settled.charged_rub == Decimal("0.002") and settled.held_rub == 0
        after = await Company.get(key.company_id)
        assert after and after.balance == before.balance - (0 if balance_lost else Decimal("0.002"))
        assert after.balance_version == before.balance_version + int(not balance_lost) and len(peer.requests) == 1


@pytest.mark.parametrize("failure", [
    "openfga", "postgres", "admission_ack", "settlement_ack", "kill_before_reserve",
    "kill_after_reserve", "kill_before_settlement", "kill_after_settlement",
])
async def test_live_dependency_reconnect(
    frontend_client: AsyncClient, auth_principal: Principal, frontend_di: FrontendDi, control: RouterControl,
    publication_release: str, router_control_url: Router, router_executable: Path,
    receipt_dsn: str, monkeypatch: pytest.MonkeyPatch, failure: str,
) -> None:
    """Only the isolated replica loses its link. Observe the actual commit through a separate connection."""
    origin, sends, _ = router_control_url
    access, key, secret = await publish_application(
        auth_principal, frontend_di, control, origin, "managed", publication_release, frontend_client, monkeypatch,
    )
    env, access.publisher = published_identity(publication_release)
    await access.publish_catalog(key.key_id)
    before = await Company.get(key.company_id)
    assert before
    receipt = failure in {"settlement_ack", "kill_before_settlement", "kill_after_settlement"}
    committed = receipt and failure != "kill_before_settlement"
    before_reserve = failure == "kill_before_reserve"
    target = "OPENFGA__API_URL" if failure == "openfga" else "ROUTER_IDENTITY_DSN"
    proxy = TcpProxy()
    redirected = await _redirect(proxy, receipt_dsn if receipt else env[target])
    if receipt:
        receipt_dsn = redirected
    else:
        env[target] = redirected
    headers = {"Authorization": f"Bearer {secret}", "Idempotency-Key": "reconnect"}
    body = {"model": "test/chat", "messages": [{"role": "user", "content": "token-price"}]}
    activity = RouterOperation.objects.filter(principal_id=key.key_id)
    def replica():
        return running_router(router_executable, None, identity=env, receipt_dsn=receipt_dsn, isolate_to=origin)

    try:
        async with AsyncExitStack() as stack, AsyncClient(trust_env=False, timeout=15) as http:
            url, process = await stack.enter_async_context(replica())
            ready = url.removesuffix("/v1") + "/ready/applications"
            await wait_publication_ready(http, url, "applications")
            endpoint = url + "/chat/completions"
            if failure in ("postgres", "openfga"):
                assert proxy.connected.is_set()
                proxy.break_network()
                failed = await http.post(endpoint, headers=headers, json=body)
                assert failed.status_code == 503
                assert not sends and not await activity.all()
                assert (await http.get(ready)).status_code == 503
                proxy.heal_network()
                await wait_publication_ready(http, url, "applications")
                assert (await http.post(endpoint, headers=headers, json=body)).status_code == 200
            else:
                marker = b"router_finish_published($" if receipt else b"router_admit_published($"
                proxy.hold_next_stream(marker, at="before-request" if failure.startswith("kill_before_") else "before-reply")
                request = asyncio.create_task(http.post(endpoint, headers=headers, json=body))
                try:
                    async with timeout(8):
                        _ = await proxy.intercepted.wait()
                        while True:
                            rows = await activity.all()
                            if before_reserve or (rows and rows[0].state == ("settled" if committed else "admitted")):
                                break
                            await sleep(0.01)
                    assert not request.done() and len(rows) == int(not before_reserve)
                    assert len(sends) == int(receipt)
                    if failure.startswith("kill_"):
                        await kill_router(process)
                        with pytest.raises(TransportError):
                            _ = await request
                        proxy.break_network()
                        proxy.heal_network()
                        assert proxy.matched_requests == 1
                        replacement, _ = await stack.enter_async_context(replica())
                        await wait_publication_ready(http, replacement, "applications")
                        endpoint = replacement + "/chat/completions"
                        if before_reserve:
                            assert not await activity.all()
                            assert (await http.post(endpoint, headers=headers, json=body)).status_code == 200
                    else:
                        proxy.break_network()
                        proxy.heal_network()
                        reply = await request
                        assert reply.status_code == (200 if receipt else 503)
                        assert proxy.matched_requests == 1
                finally:
                    if not request.done():
                        _ = request.cancel()
                        _ = await gather(request, return_exceptions=True)
            duplicate = await http.post(endpoint, headers=headers, json=body)
            assert duplicate.status_code == 409
            assert duplicate.json()["error"]["code"] == "operation_already_admitted"
    finally:
        await proxy.close()
    [operation] = await activity.all()
    after = await Company.get(key.company_id)
    assert after and operation.pending_receipt is None
    if failure in {"admission_ack", "kill_after_reserve", "kill_before_settlement"}:
        assert operation.state == "admitted" and operation.held_rub > 0
        assert operation.receipt is None and operation.usage_id is None and operation.charged_rub is None
        assert sends == (["Bearer provider-key"] if receipt else [])
        assert (after.balance, after.balance_version) == (before.balance, before.balance_version)
    else:
        assert sends == ["Bearer provider-key"]
        assert operation.state == "settled" and operation.receipt and operation.usage_id
        charge = Decimal("0.105")
        assert operation.held_rub == 0 and operation.charged_rub == charge
        assert after.balance == before.balance - charge
        assert after.balance_version == before.balance_version + 1


async def test_publication_version_skew(
    frontend_client: AsyncClient, auth_principal: Principal, frontend_di: FrontendDi, control: RouterControl,
    publication_release: str, router_control_url: Router, router_executable: Path,
    receipt_dsn: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A valid readiness proof cannot authorize an incompatible provider binding."""
    origin, sends, _ = router_control_url
    access, key, secret = await publish_application(
        auth_principal, frontend_di, control, origin, "managed", publication_release, frontend_client, monkeypatch,
    )
    env, access.publisher = published_identity(publication_release)
    before = await Company.get(key.company_id)
    assert before
    activity = RouterOperation.objects.filter(principal_id=key.key_id)
    headers = {"Authorization": f"Bearer {secret}", "Idempotency-Key": "publication-skew"}
    body = {"model": "test/chat", "messages": [{"role": "user", "content": "token-price"}]}

    def future_route(**values: str) -> bytes:
        return router_publication_aad(**values).replace(b"router-publication-v1", b"router-publication-v2", 1)

    def future_proof(release: str) -> bytes:
        return router_readiness_aad(release).replace(b"router-readiness-v1", b"router-readiness-v2", 1)

    async with (
        running_router(
            router_executable, None, identity=env, receipt_dsn=receipt_dsn, isolate_to=origin,
        ) as (url, _),
        AsyncClient(trust_env=False, timeout=15) as http,
    ):
        ready = url.removesuffix("/v1") + "/ready/applications"
        endpoint = url + "/chat/completions"
        for mixed in (False, True):
            with monkeypatch.context() as skew:
                skew.setattr(router_publication, "router_publication_aad", future_route)
                if not mixed:
                    skew.setattr(router_publication, "router_readiness_aad", future_proof)
                await access.publish_catalog(key.key_id)
            assert (await http.get(ready)).status_code == (200 if mixed else 503)
            assert (await http.post(endpoint, headers=headers, json=body)).status_code == 503
            assert not sends and not await activity.all()
            unchanged = await Company.get(key.company_id)
            assert unchanged and unchanged.balance_version == before.balance_version
        await access.publish_catalog(key.key_id)
        assert (await http.get(ready)).status_code == 200
        assert (await http.post(endpoint, headers=headers, json=body)).status_code == 200
        await access.publish_catalog(key.key_id)
        assert (await http.post(endpoint, headers=headers, json=body)).status_code == 409
        assert sends == ["Bearer provider-key"]
        [operation] = await activity.all()
        charge = Decimal("0.105")
        assert operation.state == "settled" and operation.charged_rub == charge
        after = await Company.get(key.company_id)
        assert after and after.balance_version == before.balance_version + 1
        assert after.balance == before.balance - charge
