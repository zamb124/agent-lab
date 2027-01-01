"""Contract tests for the shared OpenFGA Check transport and actual store."""

from __future__ import annotations

import asyncio
import sys

import pytest
from aiohttp import web
from oxyde import atomic

from apps.frontend.di import FrontendDi
from core.authz import (
    AuthzCheckItem,
    AuthzConsistency,
    AuthzDenied,
    AuthzObject,
    AuthzRelation,
    AuthzService,
    AuthzSubject,
    AuthzTuple,
    AuthzUnavailable,
    company_role_tuples,
    sync_company_member_roles,
)
from core.authz.backfill_company import reconcile_after_drain
from core.authz.client import OpenFgaAuthzClient
from core.authz.company_grants import changing_grants, company_grant_scope
from core.models.company_grant_epoch import CompanyGrantEpoch
from core.types import parse_json_object
from tests.fixtures.aiohttp_ephemeral import ephemeral_web_server
from tests.fixtures.auth import Principal, seed_principal

pytestmark = pytest.mark.asyncio

_HIGH = AuthzConsistency.HIGHER_CONSISTENCY
_CAN_ADMIN = AuthzRelation.CAN_ADMIN
_USER = AuthzSubject.user("alice")
_COMPANY = AuthzObject.company("alpha")


async def test_check_matches_sdk_batch_across_revocation(
    authz_service: AuthzService, unique_id: str
) -> None:
    subject = AuthzSubject.user(f"user-{unique_id}")
    companies = (AuthzObject.company(f"a-{unique_id}"), AuthzObject.company(f"b-{unique_id}"))
    grant = AuthzTuple(subject, AuthzRelation.ADMIN, companies[0])
    items = [AuthzCheckItem(subject, _CAN_ADMIN, obj, str(i)) for i, obj in enumerate(companies)]

    async def verify(expected: bool) -> None:
        individual = await asyncio.gather(
            *(authz_service.check(subject, _CAN_ADMIN, obj, consistency=_HIGH) for obj in companies)
        )
        batch = await authz_service.batch_check(items, consistency=_HIGH)
        assert individual == batch == [expected, False]

    await verify(False)
    assert await authz_service.check(
        subject, _CAN_ADMIN, companies[0], contextual_tuples=[grant], consistency=_HIGH
    )
    await verify(False)
    await authz_service.write([grant])
    try:
        await verify(True)
    finally:
        await authz_service.delete([grant])
    await verify(False)


def _client(url: str, *, timeout_ms: int = 1500) -> OpenFgaAuthzClient:
    return OpenFgaAuthzClient(
        api_url=f"{url}/internal/",
        store_id="store",
        authorization_model_id="model",
        api_token="test-credential",
        timeout_ms=timeout_ms,
    )


async def test_single_check_wire_format_and_reuse_after_close() -> None:
    bodies: list[object] = []

    async def check(request: web.Request) -> web.Response:
        assert request.headers["Authorization"] == "Bearer test-credential"
        assert request.content_type == "application/json"
        body = parse_json_object(await request.read())
        bodies.append(body)
        return web.json_response({"allowed": len(bodies) == 1})

    app = web.Application()
    _ = app.router.add_post("/internal/stores/store/check", check)
    async with ephemeral_web_server(app) as url:
        client = _client(url)
        assert await client.check(
            _USER,
            _CAN_ADMIN,
            _COMPANY,
            contextual_tuples=[AuthzTuple(_USER, AuthzRelation.ADMIN, _COMPANY)],
            context={"units": 7, "name": "кофе", "enabled": True},
            consistency=_HIGH,
        )
        await client.close()
        assert not await client.check(_USER, _CAN_ADMIN, _COMPANY)
        await client.close()
    key = {"user": "user:alice", "relation": "can_admin", "object": "company:alpha"}
    base = {"authorization_model_id": "model", "tuple_key": key}
    assert bodies == [
        {
            **base,
            "contextual_tuples": {"tuple_keys": [{**key, "relation": "admin"}]},
            "context": {"units": 7, "name": "кофе", "enabled": True},
            "consistency": "HIGHER_CONSISTENCY",
        },
        base,
    ]


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (200, b"{}"),
        (200, b'{"allowed":"true"}'),
        (200, b'{"allowed":false,"allowed":true}'),
        (200, b'{"allowed":true}' + b" " * 65536),
        (201, b'{"allowed":true}'),
        (307, b'{"allowed":true}'),
        (429, b'{"allowed":true}'),
        (503, b'{"allowed":true}'),
    ],
)
async def test_invalid_decision_never_grants_or_redirects(status: int, body: bytes) -> None:
    calls: list[str] = []

    async def invalid(request: web.Request) -> web.Response:
        calls.append(request.path)
        return web.Response(status=status, headers={"Location": "/unexpected"}, body=body)

    app = web.Application()
    _ = app.router.add_route("*", "/{tail:.*}", invalid)
    async with ephemeral_web_server(app) as url:
        client = _client(url)
        with pytest.raises(AuthzUnavailable, match="OpenFGA check failed") as info:
            _ = await client.check(_USER, _CAN_ADMIN, _COMPANY)
        await client.close()
    assert "test-credential" not in str(info.value)
    assert calls == ["/internal/stores/store/check"]


@pytest.mark.parametrize("cancel", [True, False])
async def test_cancel_or_timeout_does_not_consume_a_late_allow(cancel: bool) -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    async def hold(_request: web.Request) -> web.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            entered.set()
            _ = await release.wait()
            return web.json_response({"allowed": True})
        return web.json_response({"allowed": False})

    app = web.Application()
    _ = app.router.add_post("/internal/stores/store/check", hold)
    async with ephemeral_web_server(app) as url:
        client = _client(url, timeout_ms=250)
        try:
            async with asyncio.timeout(3):
                task = asyncio.create_task(client.check(_USER, _CAN_ADMIN, _COMPANY))
                _ = await entered.wait()
                if cancel:
                    assert task.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await task
                else:
                    with pytest.raises(AuthzUnavailable):
                        await task
                assert not await client.check(_USER, _CAN_ADMIN, _COMPANY)
                assert calls == 2
        finally:
            release.set()
            await client.close()


@pytest.mark.parametrize("status", [409, 429, 503])
async def test_permission_writes_only_retry_explicit_refusals(status: int, unique_id: str) -> None:
    calls = 0

    async def write(request: web.Request) -> web.Response:
        nonlocal calls
        assert "writes" in parse_json_object(await request.read())
        calls += 1
        if calls == 1:
            return web.json_response({"code": "error", "message": "error"}, status=status)
        return web.json_response({})

    app = web.Application()
    store = "01H00000000000000000000001"
    _ = app.router.add_post(f"/stores/{store}/write", write)
    grant = AuthzTuple(_USER, AuthzRelation.ADMIN, AuthzObject.company(unique_id))
    async with ephemeral_web_server(app) as url:
        client = OpenFgaAuthzClient(
            api_url=url, store_id=store, authorization_model_id="01H00000000000000000000002",
            api_token=None, timeout_ms=1500,
        )
        try:
            if status == 503:
                with pytest.raises(AuthzUnavailable):
                    await client.write_and_delete([grant], [])
            else:
                await client.write_and_delete([grant], [])
        finally:
            await client.close()
    epoch = await CompanyGrantEpoch.objects.filter(
        scope=company_grant_scope(grant.obj, grant.subject),
    ).get()
    assert calls == (1 if status == 503 else 2)
    assert epoch.uncertain == (status == 503)
    assert epoch.pending == 0


async def test_uncertain_write_cannot_be_cleared_by_a_successful_retry(
    authz_service: AuthzService, frontend_di: FrontendDi, unique_id: str,
) -> None:
    actor = await seed_principal(frontend_di, unique_id=unique_id, roles=["admin"])
    company, user = actor.company_id, actor.user_id
    grant = AuthzTuple(AuthzSubject.user(user), AuthzRelation.ADMIN, AuthzObject.company(company))
    original = await authz_service.check_company_grants(company, {user}, admin_id=user)

    async def restore() -> None:
        await sync_company_member_roles(
            authz_service, company_id=company, user_id=user, roles=["admin"]
        )

    async def expect_pending() -> None:
        with pytest.raises(AuthzUnavailable, match="permission update pending"):
            _ = await authz_service.check_company_grants(company, {user}, admin_id=user)

    try:
        # Simulate the transport going away after the request may have reached OpenFGA.
        with pytest.raises(ConnectionError):
            async with changing_grants((), [grant]):
                await expect_pending()
                await restore()
                await expect_pending()
                raise ConnectionError
        await expect_pending()
        await authz_service.write([grant])
        await expect_pending()
        all_relations = company_role_tuples(company, user, ["admin", "owner"])
        await authz_service.write_and_delete(all_relations, all_relations)
        await expect_pending()
    finally:
        await restore()
    await expect_pending()
    scope = company_grant_scope(grant.obj, grant.subject)
    epoch = await CompanyGrantEpoch.objects.filter(scope=scope).get()
    assert epoch.uncertain and epoch.pending == 0
    await reconcile_after_drain(
        authz_service, company_id=company, user_id=user, revision=epoch.revision,
    )
    with pytest.raises(AuthzDenied):
        await original.verify()
    fresh = await authz_service.check_company_grants(company, {user}, admin_id=user)
    await fresh.verify()
    async with atomic(using="shared"):
        await fresh.lock()


async def test_cannot_publish_grants_before_their_fence_commits(
    authz_service: AuthzService,
    auth_principal: Principal,
) -> None:
    company, user = auth_principal.company_id, auth_principal.user_id
    before = await authz_service.check_company_grants(company, {user}, admin_id=user)
    async with atomic(using="shared"):
        with pytest.raises(AuthzUnavailable, match="Cannot start"):
            await sync_company_member_roles(
                authz_service, company_id=company, user_id=user, roles=["member"]
            )
    await before.verify()
    with pytest.raises(RuntimeError, match="admission transaction"):
        await before.lock()


async def test_recover_after_writer_exit_requires_matching_revision_and_roles(
    authz_service: AuthzService,
    frontend_di: FrontendDi,
    unique_id: str,
) -> None:
    actor = await seed_principal(frontend_di, unique_id=unique_id, roles=["admin"])
    cid, uid = actor.company_id, actor.user_id
    obj, user = AuthzObject.company(cid), AuthzSubject.user(uid)
    scope = company_grant_scope(obj, user)
    before = await authz_service.check_company_grants(cid, {uid}, admin_id=uid)
    writer = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        """
import asyncio, os, sys
from tests.fixtures.test_database_env import TEST_DATABASE_ENV
os.environ.update(TEST_DATABASE_ENV, TESTING="true")
from core.db.oxyde_runtime import init_oxyde_databases
from core.models.company_grant_epoch import CompanyGrantEpoch

async def run():
    await init_oxyde_databases(default_url=None, shared_url=TEST_DATABASE_ENV["DATABASE__SHARED_URL"])
    await CompanyGrantEpoch.begin_changes({sys.argv[1]})
    os._exit(38)
asyncio.run(run())
""",
        scope,
    )
    try:
        assert await asyncio.wait_for(writer.wait(), 20) == 38
    finally:
        if writer.returncode is None:
            writer.kill()
            _ = await writer.wait()

    async def reconcile(revision: int) -> None:
        await reconcile_after_drain(authz_service, company_id=cid, user_id=uid, revision=revision)

    with pytest.raises(AuthzUnavailable):
        _ = await authz_service.check_company_grants(cid, {uid}, admin_id=uid)
    first = await CompanyGrantEpoch.objects.filter(scope=scope).get()
    assert first.pending == 1
    await sync_company_member_roles(authz_service, company_id=cid, user_id=uid, roles=["member"])
    with pytest.raises(ValueError, match="stale"):
        await reconcile(first.revision)
    second = await CompanyGrantEpoch.objects.filter(scope=scope).get()
    with pytest.raises(ValueError, match="OpenFGA differs"):
        await reconcile(second.revision)
    await sync_company_member_roles(authz_service, company_id=cid, user_id=uid, roles=["admin"])
    latest = await CompanyGrantEpoch.objects.filter(scope=scope).get()
    assert latest.pending == 1
    await reconcile(latest.revision)
    with pytest.raises(ValueError, match="stale"):
        await reconcile(latest.revision)
    with pytest.raises(AuthzDenied):
        await before.verify()
    fresh = await authz_service.check_company_grants(cid, {uid}, admin_id=uid)
    await fresh.verify()
