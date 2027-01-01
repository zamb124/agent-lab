"""Two real Router processes, real admission locks and journal, a local upstream."""

import hashlib
from asyncio import gather
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path

import pytest
from httpx2 import AsyncClient
from openai import APIStatusError, AsyncOpenAI, InternalServerError, PermissionDeniedError

from apps.frontend.di import FrontendDi
from core.ai.router_access import AdmissionTiming, RouterApplicationAccess
from core.ai.router_control import RouterCall, RouterControl
from core.ai.router_identity import ApplicationIdentity
from core.config.router_egress import ProviderEgress
from core.db.postgres_service_databases import open_postgres_connection
from core.http.router_egress import ConnectionPlan, NetworkPath
from core.models.api_key import ApiKeyRecord
from core.models.billing_models import UsageRecord
from core.models.billing_resource_price import BillingResourcePrice
from core.models.identity_models import Company
from core.models.router_operation import RouterOperation
from core.types import JsonObject, parse_json_object, require_json_object
from scripts.testing.router_console import project_pair
from tests.fixtures.auth import Principal
from tests.fixtures.emulators import EmulatorServer
from tests.fixtures.financial import post_test_movement
from tests.fixtures.router_gateway import serve_router_control
from tests.fixtures.test_database_env import TEST_DATABASE_ENV, router_identity_env
from tests.router.application import (
    application_access,
    attach_chat_provider,
    policy,
    seed_application_key,
)
from tests.router.client import Router, sdk

pytestmark = pytest.mark.usefixtures("openai_chat_deployment")


async def _publish(
    principal: Principal, di: FrontendDi, control: RouterControl, origin: str, mode: str,
    release: str, http: AsyncClient, patch: pytest.MonkeyPatch,
) -> tuple[RouterApplicationAccess, ApiKeyRecord, str]:
    own, paid = project_pair(principal.company_id, principal.user_id, origin + "/v1")
    if mode == "byok":
        await attach_chat_provider(http, principal.headers, own)
        target = own
    else:
        _ = await post_test_movement(principal.company_id, 10)
        await BillingResourcePrice.replace_catalog(principal.company_id, {"llm": {"*": 0.001}})
        target = paid
    access = application_access(target, di, control)
    access.catalog_revision = release
    patch.setattr(di.router_http, "access", access)
    key, secret = await seed_application_key(principal.headers, {**policy(mode), "project_id": target.project_id})
    await access.publish_catalog(key.key_id)
    return access, key, secret


@pytest.mark.parametrize("mode", ["managed", "byok"])
async def test_two_gateways_share_one_admission(
    frontend_client: AsyncClient, auth_principal: Principal, frontend_di: FrontendDi,
    planned_url: str, publication_release: str, router_control_url: Router, control: RouterControl,
    router_executable: Path, emulator_server: EmulatorServer, monkeypatch: pytest.MonkeyPatch, mode: str,
) -> None:
    origin, sends, _ = router_control_url
    access, key, secret = await _publish(
        auth_principal, frontend_di, control, origin, mode, publication_release, frontend_client, monkeypatch,
    )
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
    access, _, _ = await _publish(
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
    access, key, secret = await _publish(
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
    access, key, secret = await _publish(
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
    access, _, secret = await _publish(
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
    _, key, secret = await _publish(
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
