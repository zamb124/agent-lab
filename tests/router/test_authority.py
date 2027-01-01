"""Contract suspension races against real transactions in the shared test database."""

import asyncio
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import Request
from fastapi.responses import JSONResponse
from httpx2 import AsyncClient
from linnex_native import verify_signed_payload
from openai import AsyncOpenAI, PermissionDeniedError
from oxyde import atomic

from apps.frontend.di import FrontendDi
from core.ai.router_control import RouterControl
from core.ai.router_identity import ApplicationIdentity, InvalidRouterKey
from core.errors.boundary import (
    PlatformAccessDeniedError,
    PlatformConflictError,
    PlatformUnavailableError,
)
from core.identity import authority
from core.identity.legal_access import current_workspace
from core.models import router_operation
from core.models.api_key import ApiKeyRecord, RouterKeyAccess
from core.models.router_key import ROUTER_SCOPE, RouterKeyPolicy
from core.models.router_key_change import RouterKeyChange
from core.models.router_operation import RouterOperation
from core.platform_brand.resolver import require_brand_resolver
from core.secrets.signing import public_key
from core.types import parse_json_object, parse_json_value
from core.utils.time import utcnow
from scripts.testing.router_console import project_pair
from tests.fixtures.agreements import business_workspace
from tests.fixtures.auth import Principal, set_test_company_member_roles
from tests.fixtures.emulators import EmulatorServer
from tests.fixtures.router_gateway import serve_router_control
from tests.fixtures.router_identity import active_router_key
from tests.fixtures.test_database_env import (
    TEST_DATABASE_ENV,
    TEST_IDENTITY_PUBLIC,
    TEST_PERMIT_PUBLIC,
    TEST_ROUTER_CONTROL_TOKEN,
    router_identity_env,
)
from tests.router.application import (
    CONTROL,
    KEYS,
    application_access,
    application_identity,
    attach_chat_provider,
    policy,
    seed_application_key,
)
from tests.router.client import Router, running_router, sdk


async def _issue(company: str, owner: str) -> tuple[ApiKeyRecord, str]:
    async with atomic(using="shared"):
        _ = await current_workspace(company, owner, lock=True)
        return await ApiKeyRecord.issue(
            company_id=company, name="Concurrent key", scopes=[ROUTER_SCOPE], created_by=owner,
            router_policy=RouterKeyPolicy(
                project_id="test", billing_mode="byok", grants={"example": ["responses"]},
                expires_at=utcnow() + timedelta(days=1),
            ),
            router_issuance_id=uuid4(),
        )


@pytest.mark.parametrize("concurrent_issues", [1, 3])
async def test_suspension_rereads_keys_before_any_revocation(
    frontend_client: AsyncClient, auth_headers: dict[str, str], unique_id: str,
    system_user_id: str, monkeypatch: pytest.MonkeyPatch, concurrent_issues: int,
) -> None:
    workspace = await business_workspace(frontend_client, auth_headers, unique_id)
    company, owner = workspace.company.company_id, workspace.company.owner_user_id
    assert owner
    snapshots: list[list[str]] = []
    locked = asyncio.Queue[int]()
    inserted = asyncio.Queue[int]()
    read = ApiKeyRecord.lock_for_authority_by_key_id_asc

    async def observe(company_id: str) -> list[ApiKeyRecord]:
        keys = await read(company_id)
        snapshots.append([key.key_id for key in keys])
        attempt = len(snapshots)
        if attempt <= concurrent_issues:
            locked.put_nowait(attempt)
            assert await inserted.get() == attempt
        return keys

    with workspace.as_owner(), monkeypatch.context() as patch:
        issued = [await _issue(company, owner)]
        patch.setattr(ApiKeyRecord, "lock_for_authority_by_key_id_asc", staticmethod(observe))
        async with asyncio.timeout(10):
            # Two independent DB transactions. The second issuer commits between
            # the ordered key read and the company lock on each conflicting pass.
            task = asyncio.create_task(workspace.hold(True, actor_id=system_user_id))
            try:
                for attempt in range(1, concurrent_issues + 1):
                    assert await locked.get() == attempt
                    issued.append(await _issue(company, owner))
                    inserted.put_nowait(attempt)
                if concurrent_issues == 3:
                    with pytest.raises(PlatformConflictError):
                        await task
                    for _, secret in issued:
                        assert await active_router_key(secret)
                    _ = await current_workspace(company, owner)
                    await workspace.hold(True, actor_id=system_user_id)
                else:
                    await task
            finally:
                if not task.done():
                    _ = task.cancel()
                    _ = await asyncio.gather(task, return_exceptions=True)
        # Ordering follows the database collation, which can differ from Unicode
        # code point order. Previously locked keys must retain their relative order.
        assert len(snapshots) == len(issued)
        for n, snapshot in enumerate(snapshots, 1):
            expected = {key.key_id for key, _ in issued[:n]}
            assert len(snapshot) == n and set(snapshot) == expected
            assert snapshot == [key_id for key_id in snapshots[-1] if key_id in expected]
        with pytest.raises(PlatformAccessDeniedError):
            _ = await _issue(company, owner)
        await workspace.hold(False, actor_id=system_user_id)
        for key, secret in issued:
            assert await active_router_key(secret) is None
            history = await RouterKeyChange.page_by_revision_desc(company, key.key_id, None, limit=3)
            assert [entry.action for entry in history] == ["revoked", "issued"]


async def test_suspension_waits_for_admission_without_holding_company(
    frontend_client: AsyncClient, auth_headers: dict[str, str], unique_id: str,
    system_user_id: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = await business_workspace(frontend_client, auth_headers, unique_id)
    company, owner = workspace.company.company_id, workspace.company.owner_user_id
    assert owner
    with workspace.as_owner():
        _, secret = await _issue(company, owner)
    have_key = asyncio.Event()
    revocation_started = asyncio.Event()
    read = ApiKeyRecord.lock_for_authority_by_key_id_asc

    async def observe(company_id: str) -> list[ApiKeyRecord]:
        revocation_started.set()
        return await read(company_id)

    async def admission_lock() -> None:
        assert await active_router_key(secret, mark_used=True)
        have_key.set()
        _ = await revocation_started.wait()

    async def admit() -> None:
        async with RouterOperation.lock_admission(company, admission_lock) as locked:
            assert locked.company_id == company
            _ = await current_workspace(company, owner)

    async def suspend() -> None:
        _ = await have_key.wait()
        await workspace.hold(True, actor_id=system_user_id)

    monkeypatch.setattr(ApiKeyRecord, "lock_for_authority_by_key_id_asc", staticmethod(observe))
    async with asyncio.timeout(8), asyncio.TaskGroup() as group:
        _ = group.create_task(admit())
        _ = group.create_task(suspend())
    assert await active_router_key(secret) is None
    with pytest.raises(PlatformAccessDeniedError):
        _ = await current_workspace(company, owner)


@pytest.mark.parametrize("suspend", [True, False])
async def test_lock_timeout_rolls_back_key_use_or_revocation(
    frontend_client: AsyncClient, auth_headers: dict[str, str], unique_id: str, system_user_id: str,
    monkeypatch: pytest.MonkeyPatch, suspend: bool,
) -> None:
    monkeypatch.setattr(authority, "_LOCK_BUDGET_SECONDS", 0.3)
    monkeypatch.setattr(router_operation, "_ADMISSION_LOCK_MS", 300)
    workspace = await business_workspace(frontend_client, auth_headers, unique_id)
    company, owner = workspace.company.company_id, workspace.company.owner_user_id
    assert owner
    with workspace.as_owner():
        key, secret = await _issue(company, owner)
    ready = asyncio.Event()
    release = asyncio.Event()

    async def use_key() -> None:
        assert await active_router_key(secret, mark_used=True)

    async def occupy_company() -> None:
        async with RouterOperation.lock_admission(company, None):
            ready.set()
            _ = await asyncio.wait_for(release.wait(), 9)

    async with asyncio.TaskGroup() as group:
        _ = group.create_task(occupy_company())
        _ = await ready.wait()
        try:
            with pytest.raises(PlatformUnavailableError, match="Workspace is busy" if suspend else "Admission is busy"):
                if suspend:
                    await workspace.hold(True, actor_id=system_user_id)
                else:
                    async with RouterOperation.lock_admission(company, use_key):
                        pytest.fail("The company lock is still held")
        finally:
            release.set()
    _ = await current_workspace(company, owner)
    after = await active_router_key(secret)
    assert after is not None and after.last_used == key.last_used
    with workspace.as_owner():
        issued, = await RouterKeyChange.page_by_revision_desc(company, key.key_id, None, limit=2)
        assert issued.action == "issued"
    await workspace.hold(True, actor_id=system_user_id)
    assert await active_router_key(secret) is None


@pytest.mark.usefixtures("openai_chat_deployment")
async def test_catalog_uses_the_same_contract_as_admission(
    application_url: str,
    frontend_client: AsyncClient, auth_headers: dict[str, str], frontend_di: FrontendDi,
    control: RouterControl, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A test tenant deliberately has no agreement. A production tenant must
    # satisfy the real Identity policy even when the key is otherwise valid.
    key, secret = await seed_application_key(auth_headers, policy("managed"))
    _, paid = project_pair(key.company_id, key.created_by, "https://example.test/v1")
    access = application_access(paid.model_copy(update={"project_id": "support"}), frontend_di, control)
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    async with AsyncClient(trust_env=False, timeout=8) as health:
        ready_url = application_url.removesuffix("/v1") + "/ready"
        assert (await health.get(ready_url)).status_code == 200
        with monkeypatch.context() as mismatch:
            mismatch.setattr(frontend_di.router_http, "issuer", public_key(TEST_PERMIT_PUBLIC))
            assert (await health.get(ready_url)).status_code == 503
        assert (await health.get(ready_url)).status_code == 200
    headers = {"Authorization": f"Bearer {secret}", "x-linnex-service": TEST_ROUTER_CONTROL_TOKEN}
    raw = await frontend_client.post(f"{CONTROL}/catalog", headers=headers, json={})
    assert raw.status_code == 401
    handle = frontend_di.router_http.handle
    captured: list[bytes] = []

    async def observe(request: Request, action: str) -> JSONResponse:
        if action == "catalog":
            assert request.headers.getlist("authorization") == ["Linnex-Identity"]
            captured.append(await request.body())
        return await handle(request, action)

    monkeypatch.setattr(frontend_di.router_http, "handle", observe)
    async with sdk(application_url, secret) as client:
        assert (await client.models.list()).data
    wire, = captured
    headers["Authorization"] = "Linnex-Identity"
    headers["Content-Type"] = "application/json"
    signature = parse_json_value(wire)
    assert isinstance(signature, str)
    payload = verify_signed_payload(public_key(TEST_IDENTITY_PUBLIC).public_bytes_raw(), signature)
    assert secret.encode() not in payload and sha256(secret.encode()).hexdigest().encode() not in payload
    for action in ("admit", "reconnect"):
        swapped = await frontend_client.post(f"{CONTROL}/{action}", headers=headers, content=wire)
        assert swapped.status_code == 401
    corrupted = ("a" if signature[0] != "a" else "b") + signature[1:]
    forged = await frontend_client.post(f"{CONTROL}/catalog", headers=headers, json=corrupted)
    assert forged.status_code == 401
    healthy = await frontend_client.post(f"{CONTROL}/catalog", headers=headers, content=wire)
    assert healthy.status_code == 200 and "test/chat" in healthy.text

    resolver = require_brand_resolver()
    assert resolver.server.env == "test"
    monkeypatch.setattr(resolver, "server", resolver.server.model_copy(update={"env": "production"}))
    denied = await frontend_client.post(f"{CONTROL}/catalog", headers=headers, content=wire)
    assert denied.status_code == 403
    error = parse_json_object(denied.content)
    assert set(error) == {"request_id", "trace_id", "service"} and error["service"] == "frontend"
    assert "no-store" in denied.headers["cache-control"]


@pytest.mark.asyncio
@pytest.mark.parametrize("restore_before_commit", [False, True])
async def test_two_replicas_reject_decisions_that_predate_revocation(
    frontend_client: AsyncClient, auth_principal: Principal, frontend_di: FrontendDi,
    router_executable: Path, emulator_server: EmulatorServer, router_control_url: Router,
    control: RouterControl, monkeypatch: pytest.MonkeyPatch, restore_before_commit: bool,
) -> None:
    origin, sends, _ = router_control_url
    cid, uid = auth_principal.company_id, auth_principal.user_id
    target, _ = project_pair(cid, uid, origin + "/v1")
    await attach_chat_provider(frontend_client, auth_principal.headers, target)
    record, secret = await seed_application_key(auth_principal.headers, policy("byok"))
    first = application_access(target, frontend_di, control)
    second = application_access(target, frontend_di, control)
    authz = frontend_di.authz_service
    original = ApplicationIdentity.current
    checked = asyncio.Barrier(3)
    resume = asyncio.Event()

    async def hold_decision(identity: ApplicationIdentity, *, mark_used: bool) -> RouterKeyAccess:
        if mark_used and identity.record.key_id == record.key_id:
            _ = await checked.wait()
            _ = await resume.wait()
        return await original(identity, mark_used=mark_used)

    async def change(role: str) -> None:
        await set_test_company_member_roles(authz, company_id=cid, user_id=uid, roles=[role])

    async def ask(client: AsyncOpenAI) -> None:
        _ = await client.chat.completions.create(
            model=target.model_id, messages=[{"role": "user", "content": "test"}],
        )

    async with (
        serve_router_control(router_executable, emulator_server, first) as url_a,
        serve_router_control(router_executable, emulator_server, second) as url_b,
        sdk(url_a, secret) as a, sdk(url_b, secret) as b,
        asyncio.timeout(12),
    ):
        assert url_a != url_b
        assert (await a.models.list()).data and (await b.models.list()).data
        with monkeypatch.context() as patch:
            patch.setattr(ApplicationIdentity, "current", hold_decision)
            waiting = asyncio.gather(ask(a), ask(b), return_exceptions=True)
            try:
                _ = await checked.wait()
                await change("member")
                if restore_before_commit:
                    await change("admin")
            finally:
                resume.set()
                results = await waiting
        assert len(results) == 2 and all(isinstance(e, PermissionDeniedError) for e in results), results
        assert not sends
        assert not await RouterOperation.objects.filter(principal_id=record.key_id).exists()
        current = await active_router_key(secret)
        assert current and current.last_used is None
        if not restore_before_commit:
            for client in (a, b):
                with pytest.raises(PermissionDeniedError):
                    _ = await client.models.list()
            await change("admin")
        await ask(a)
        await ask(b)
        assert sends == ["Bearer client-key", "Bearer client-key"]


async def test_catalog_discards_results_when_key_paused_during_lookup(
    frontend_client: AsyncClient, auth_principal: Principal, frontend_di: FrontendDi,
    router_control_url: Router, control: RouterControl, monkeypatch: pytest.MonkeyPatch,
) -> None:
    origin, sends, _ = router_control_url
    cid, uid = auth_principal.company_id, auth_principal.user_id
    target, _ = project_pair(cid, uid, origin + "/v1")
    await attach_chat_provider(frontend_client, auth_principal.headers, target)
    record, secret = await seed_application_key(auth_principal.headers, policy("byok"))
    access = application_access(target, frontend_di, control)
    identity = await application_identity(access, secret)
    assert await access.catalog(identity)
    current = ApplicationIdentity.current

    async def pause(subject: ApplicationIdentity, *, mark_used: bool) -> RouterKeyAccess:
        paused = await frontend_client.put(
            f"{KEYS}/{record.key_id}/pause", headers=auth_principal.headers,
            json={"paused": True, "revision": record.revision},
        )
        assert paused.status_code == 200
        assert await active_router_key(secret) is None
        return await current(subject, mark_used=mark_used)

    monkeypatch.setattr(ApplicationIdentity, "current", pause)
    with pytest.raises(InvalidRouterKey):
        _ = await access.catalog(identity)
    assert not sends


async def test_key_projection_and_use_mark_share_a_transaction(
    frontend_client: AsyncClient, auth_headers: dict[str, str], unique_id: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = await business_workspace(frontend_client, auth_headers, unique_id)
    company, owner = workspace.company.company_id, workspace.company.owner_user_id
    assert owner
    key, token = await _issue(company, owner)
    grant = await active_router_key(token)
    assert grant and grant.key_id == key.key_id and grant.created_by == owner and grant.company_id == company
    assert grant.last_used is None and grant.policy.project_id == "test" and grant.valid()
    assert set(grant.model_dump()) == {
        "key_id", "company_id", "created_by", "policy", "revision", "observed_at", "valid_until", "last_used",
    }
    assert key.key_hash not in grant.model_dump_json() and token not in grant.model_dump_json()
    with pytest.raises(RuntimeError, match="transaction"):
        _ = await active_router_key(token, mark_used=True)
    with pytest.raises(RuntimeError, match="cancel"):
        async with atomic(using="shared"):
            marked = await active_router_key(token, mark_used=True)
            assert marked and marked.last_used == marked.observed_at
            raise RuntimeError("cancel")
    after = await active_router_key(token)
    assert after and after.last_used is None

    # A clock moving backwards on the application host cannot extend the DB lifetime.
    with monkeypatch.context() as clock:
        clock.setattr("core.models.api_key.utcnow", lambda: grant.observed_at - timedelta(days=2))
        clock.setattr("core.models.api_key.monotonic", lambda: 10.0)
        clock.setattr("tests.fixtures.router_identity.monotonic", lambda: 10.0)
        live = await active_router_key(token)
        assert live and live.valid()
        clock.setattr("core.models.api_key.monotonic", lambda: 10.0 + (live.valid_until - live.observed_at).total_seconds())
        assert not live.valid()
        expired = grant.policy.model_copy(update={"expires_at": grant.observed_at - timedelta(minutes=1)})
        _ = await ApiKeyRecord.objects.filter(key_id=key.key_id).update(router_policy=expired.model_dump(mode="json"))
        assert await active_router_key(token) is None

async def test_identity_read_without_control(
    auth_principal: Principal, frontend_di: FrontendDi, router_executable: Path,
) -> None:
    """Only a successful local decision may reach the unavailable planning service."""
    record, secret = await seed_application_key(auth_principal.headers, policy("managed"))
    authz = frontend_di.authz_service
    origin = "http://127.0.0.1:1"

    async with (
        running_router(router_executable, origin, identity=router_identity_env()) as (url, _),
        AsyncClient(trust_env=False, timeout=8) as client,
    ):
        async def status(key: str) -> int:
            headers = {"Authorization": f"Bearer {key}"}
            result = await client.get(url + "/models", headers=headers)
            assert key not in result.text
            return result.status_code

        assert await status(secret + "x") == 401
        assert await status(secret) == 503
        await set_test_company_member_roles(
            authz, company_id=record.company_id, user_id=record.created_by, roles=["member"],
        )
        try:
            assert await status(secret) == 403
            denied = await client.post(url + "/chat/completions", headers={"Authorization": f"Bearer {secret}"},
                                       json={"model": "test/chat", "messages": [{"role": "user", "content": "test"}]})
            assert denied.status_code == 403
        finally:
            await set_test_company_member_roles(
                authz, company_id=record.company_id, user_id=record.created_by, roles=["admin"],
            )
        assert await status(secret) == 503
        current = await active_router_key(secret)
        assert current and current.last_used is None
        assert not await RouterOperation.objects.filter(principal_id=record.key_id).exists()


async def test_router_identity_login_is_read_only_for_key_and_billing() -> None:
    from asyncpg.exceptions import InsufficientPrivilegeError

    from core.db.postgres_service_databases import open_postgres_connection

    client = await open_postgres_connection(router_identity_env()["ROUTER_IDENTITY_DSN"], command_timeout=8)
    try:
        assert not await client.fetch("SELECT * FROM public.router_identity('absent')")
        for query in (
            "SELECT key_hash FROM api_keys", "SELECT * FROM users",
            "SELECT * FROM router_catalogs", "SELECT * FROM router_catalog_versions",
            "UPDATE router_catalogs SET models = '[]' WHERE false",
            "SELECT * FROM company_grant_epochs", "SELECT * FROM router_operations",
            "UPDATE api_keys SET paused=true WHERE false", "UPDATE companies SET balance=0 WHERE false",
            "SELECT public.router_key_access('absent', true)", "SELECT * FROM public.router_claim_receipts()",
            "SELECT * FROM public.router_claim_batch(false)",
        ):
            with pytest.raises(InsufficientPrivilegeError):
                _ = await client.execute(query)
    finally:
        await client.close()

@pytest.mark.parametrize("failure", ["overprivileged", "fga_offline", "pg_offline"])
async def test_identity_failures_never_reach_planning(
    failure: str, auth_principal: Principal, router_executable: Path,
) -> None:
    from aiohttp import web

    from tests.fixtures.aiohttp_ephemeral import ephemeral_web_server

    record, secret = await seed_application_key(auth_principal.headers, policy("managed"))
    auth = router_identity_env()
    if failure == "overprivileged":
        owner = TEST_DATABASE_ENV["DATABASE__SHARED_URL"].replace("postgresql+asyncpg://", "postgresql://")
        auth["ROUTER_IDENTITY_DSN"] = owner + "?sslmode=disable"
    elif failure == "fga_offline":
        auth["OPENFGA__API_URL"] = "http://127.0.0.1:1"
    else:
        auth["ROUTER_IDENTITY_DSN"] = "postgresql://reader@127.0.0.1:1/db?sslmode=disable"
    attempts: list[str] = []

    async def called(request: web.Request) -> web.Response:
        attempts.append(request.path)
        return web.json_response({"models": []})

    app = web.Application()
    _ = app.router.add_post("/{method}", called)
    async with (
        ephemeral_web_server(app) as origin,
        running_router(router_executable, origin, identity=auth) as (url, _),
        AsyncClient(trust_env=False, timeout=8) as client,
    ):
        assert (await client.get(url.removesuffix("/v1") + "/ready")).status_code == 503
        result = await client.get(url + "/models", headers={"authorization": f"Bearer {secret}"})
        assert result.status_code == 503
        assert secret not in result.text and record.key_id not in result.text
    assert not attempts
    current = await active_router_key(secret)
    assert current and current.last_used is None
