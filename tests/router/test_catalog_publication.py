"""An application catalog must survive a cold Router start with no Python HTTP server."""

from pathlib import Path
from uuid import uuid4

import pytest
from httpx2 import AsyncClient
from openai import AuthenticationError, InternalServerError, NotFoundError, PermissionDeniedError

from apps.frontend.di import FrontendDi
from apps.frontend.models import ApiKeyCreated, ApiKeyRotated
from apps.frontend.services.router_catalog import refresh_catalogs
from core.ai.models.model_record import AIModelRecord, CatalogEntry
from core.ai.providers import AICapability
from core.ai.router_access import RouterProjectCatalog
from core.ai.router_control import RouterControl
from core.ai.router_identity import InvalidRouterKey
from core.models.api_key import ApiKeyRecord
from core.models.router_key import ROUTER_SCOPE, RouterKeyPolicy
from core.pagination import OffsetPage
from scripts.testing.router_console import project_pair
from tests.fixtures.agreements import business_workspace
from tests.fixtures.auth import Principal, set_test_company_member_roles
from tests.fixtures.router_identity import active_router_key
from tests.fixtures.test_database_env import router_identity_env
from tests.router.application import (
    CUSTOM,
    KEYS,
    application_access,
    attach_chat_provider,
    policy,
    seed_application_key,
)
from tests.router.client import running_router, sdk

_OFFLINE = "http://127.0.0.1:1/unreachable"


@pytest.mark.parametrize("mode", ["managed", "byok"])
@pytest.mark.usefixtures("openai_chat_deployment")
async def test_cold_catalog_without_control(
    frontend_client: AsyncClient, auth_principal: Principal, frontend_di: FrontendDi,
    router_executable: Path, control: RouterControl, mode: str,
) -> None:
    cid, uid = auth_principal.company_id, auth_principal.user_id
    own, paid = project_pair(cid, uid, "https://example.test/v1")
    if mode == "byok":
        await attach_chat_provider(frontend_client, auth_principal.headers, own)
    target = own if mode == "byok" else paid.model_copy(update={"project_id": "support"})
    access = application_access(target, frontend_di, control)
    key, secret = await seed_application_key(auth_principal.headers, policy(mode))
    revision = uuid4().hex
    access.catalog_revision = revision
    env = {**router_identity_env(), "ROUTER_CATALOG_REVISION": revision}
    async with running_router(router_executable, _OFFLINE, identity=env) as (url, _), sdk(url, secret) as client:
        with pytest.raises(InternalServerError) as missing:
            _ = await client.models.list()
        assert missing.value.status_code == 503
        await access.publish_catalog(key.key_id)
        item, = (await client.models.list()).data
        assert item.id == "test/chat"
        assert item.to_dict()["allowed_methods"] == ["chat/completions"]
        assert (await client.models.retrieve(item.id)).to_dict() == item.to_dict()
        with pytest.raises(NotFoundError):
            _ = await client.models.retrieve("test/hidden")
    async with running_router(router_executable, _OFFLINE, identity=env) as (url, _), sdk(url, secret) as client:
        assert (await client.models.retrieve(item.id)).to_dict() == item.to_dict()
        await set_test_company_member_roles(frontend_di.authz_service, company_id=cid, user_id=uid, roles=["member"])
        with pytest.raises(PermissionDeniedError):
            _ = await client.models.list()
        await set_test_company_member_roles(frontend_di.authz_service, company_id=cid, user_id=uid, roles=["admin"])
        if mode == "byok":
            changed = await frontend_client.patch(f"{CUSTOM}/lab", headers=auth_principal.headers, json={
                "model_by_capability": {"llm_chat": "other"},
            })
            assert changed.status_code == 200
            with pytest.raises(InternalServerError) as stale:
                _ = await client.models.list()
            assert stale.value.status_code == 503
            assert await refresh_catalogs(access) >= 1
            assert not (await client.models.list()).data
            restored = await frontend_client.patch(f"{CUSTOM}/lab", headers=auth_principal.headers, json={
                "model_by_capability": {"llm_chat": "upstream"},
            })
            assert restored.status_code == 200
            assert await refresh_catalogs(access) >= 1
        assert [model.id for model in (await client.models.list()).data] == [item.id]
        paused = await frontend_client.put(
            f"{KEYS}/{key.key_id}/pause", headers=auth_principal.headers,
            json={"paused": True, "revision": key.revision},
        )
        assert paused.status_code == 200
        with pytest.raises(AuthenticationError):
            _ = await client.models.retrieve(item.id)


async def test_issuance_publishes_once_and_rotation_requires_no_refresh(
    frontend_client: AsyncClient, auth_principal: Principal, frontend_di: FrontendDi, control: RouterControl,
    router_executable: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = auth_principal.headers
    own, _ = project_pair(auth_principal.company_id, auth_principal.user_id, "https://example.test/v1")
    await attach_chat_provider(frontend_client, headers, own)
    access = application_access(own, frontend_di, control)
    revision = uuid4().hex
    access.catalog_revision = revision
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    preview = await frontend_client.get(f"{KEYS}/project-models", headers=headers)
    assert preview.status_code == 200
    project, = OffsetPage[RouterProjectCatalog].model_validate_json(preview.content).items
    offer, = project.byok[own.model_id]
    draft = {
        "name": "Own", "scopes": ["router:invoke"], "router_policy": policy("byok"),
        "router_issuance_id": str(uuid4()), "router_offers": [offer.offer_id],
    }
    created = await frontend_client.post(KEYS, headers=headers, json=draft)
    assert created.status_code == 200
    key = ApiKeyCreated.model_validate_json(created.content)
    assert key.secret
    duplicate = await frontend_client.post(KEYS, headers=headers, json=draft)
    assert duplicate.status_code == 200 and not ApiKeyCreated.model_validate_json(duplicate.content).secret
    env = {**router_identity_env(), "ROUTER_CATALOG_REVISION": revision}
    async with (
        running_router(router_executable, _OFFLINE, identity=env) as (first, _),
        running_router(router_executable, _OFFLINE, identity=env) as (second, _),
        sdk(first, key.secret) as initial,
    ):
        model, = (await initial.models.list()).data
        assert model.id == own.model_id
        for forbidden in ("client-key", "example.test", "custom:lab", "upstream", key.secret):
            assert forbidden not in model.model_dump_json()
        path = f"{KEYS}/{key.key_id}/rotation"
        updated = await frontend_client.post(path, headers=headers, json={"mode": "hour", "revision": 0})
        assert updated.status_code == 200
        replacement = ApiKeyRotated.model_validate_json(updated.content)
        assert replacement.secret
        async with sdk(second, replacement.secret) as current:
            assert (await current.models.retrieve(model.id)).to_dict() == model.to_dict()
            assert (await initial.models.retrieve(model.id)).to_dict() == model.to_dict()
            finished = await frontend_client.post(path, headers=headers, json={"mode": "finish", "revision": 1})
            assert finished.status_code == 200
            with pytest.raises(AuthenticationError):
                _ = await initial.models.list()
            assert [item.id for item in (await current.models.list()).data] == [model.id]
            grant = await active_router_key(replacement.secret)
            assert grant and grant.last_used is None


async def test_change_during_publication_discards_stale_snapshot(
    auth_principal: Principal, frontend_di: FrontendDi, control: RouterControl,
    router_executable: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, paid = project_pair(auth_principal.company_id, auth_principal.user_id, "https://example.test/v1")
    row = AIModelRecord(
        provider=paid.provider, model_id=uuid4().hex, capabilities=(AICapability.LLM_CHAT,), payload={"endpoints": ["chat/completions"]},
        context_length=131072, availability_status="available",
    )
    target = paid.model_copy(update={"project_id": "support", "provider_model": row.model_id})
    access = application_access(target, frontend_di, control)
    key, secret = await seed_application_key(auth_principal.headers, policy("managed"))
    revision = uuid4().hex
    access.catalog_revision = revision
    env = {**router_identity_env(), "ROUTER_CATALOG_REVISION": revision}
    read = AIModelRecord.catalog_entries_by_id_unordered

    async def disable(ids: set[str], *, include_payload: bool = False) -> dict[str, CatalogEntry]:
        models = await read(ids, include_payload=include_payload)
        assert models[row.ai_model_id].context_length == 131072
        row.availability_status = "disabled"
        _ = await AIModelRecord.set(row)
        return models

    _ = await AIModelRecord.set(row)
    try:
        await access.publish_catalog(key.key_id)
        async with running_router(router_executable, _OFFLINE, identity=env) as (url, _), sdk(url, secret) as client:
            assert (await client.models.retrieve(target.model_id)).to_dict()["context_length"] == 131072
            with monkeypatch.context() as patch:
                patch.setattr(AIModelRecord, "catalog_entries_by_id_unordered", staticmethod(disable))
                with pytest.raises(InvalidRouterKey):
                    await access.publish_catalog(key.key_id)
            with pytest.raises(InternalServerError) as stale:
                _ = await client.models.list()
            assert stale.value.status_code == 503
            await access.publish_catalog(key.key_id)
            assert not (await client.models.list()).data
            assert key.key_id not in await ApiKeyRecord.pending_router_catalogs_by_key_id_asc(revision, "", 100)
    finally:
        _ = await AIModelRecord.delete_by_id(row.ai_model_id)


@pytest.mark.usefixtures("openai_chat_deployment")
async def test_suspension_invalidates_publication(
    frontend_client: AsyncClient, auth_headers: dict[str, str], frontend_di: FrontendDi, control: RouterControl,
    unique_id: str, offline_catalog: tuple[str, str],
) -> None:
    revision, url = offline_catalog
    workspace = await business_workspace(frontend_client, auth_headers, unique_id)
    cid, uid = workspace.company.company_id, workspace.company.owner_user_id
    assert uid
    _, paid = project_pair(cid, uid, "https://example.test/v1")
    access = application_access(paid, frontend_di, control)
    access.catalog_revision = revision
    with workspace.as_owner():
        key, secret = await ApiKeyRecord.issue(
            company_id=cid, name="Suspension", scopes=[ROUTER_SCOPE], created_by=uid,
            router_policy=RouterKeyPolicy.model_validate({**policy("managed"), "project_id": "paid"}),
            router_issuance_id=uuid4(),
        )
        await access.publish_catalog(key.key_id)
    async with sdk(url, secret) as client:
        assert [model.id for model in (await client.models.list()).data] == [paid.model_id]
        await workspace.hold(True)
        with pytest.raises(AuthenticationError):
            _ = await client.models.retrieve(paid.model_id)
        await workspace.hold(False)
        with pytest.raises(AuthenticationError):
            _ = await client.models.list()


async def test_catalog_parity_and_control_request_count(
    frontend_client: AsyncClient, auth_principal: Principal, frontend_di: FrontendDi, control: RouterControl,
    application_url: str, router_executable: Path, router_binary_sha256: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Compare equivalent reads in alternating order. No timing threshold on a shared test host."""
    import json
    from time import monotonic

    from aiohttp import web

    from scripts.testing.load_metrics import elapsed, timings
    from scripts.testing.paths import RUN_DIR
    from tests.fixtures.aiohttp_ephemeral import ephemeral_web_server

    own, _ = project_pair(auth_principal.company_id, auth_principal.user_id, "https://example.test/v1")
    await attach_chat_provider(frontend_client, auth_principal.headers, own)
    key, secret = await seed_application_key(auth_principal.headers, policy("byok"))
    access = application_access(own, frontend_di, control)
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    attempts: list[str] = []

    async def control_probe(request: web.Request) -> web.Response:
        attempts.append(request.path)
        return web.json_response({"models": []})

    app = web.Application()
    _ = app.router.add_post("/{method}", control_probe)
    access.catalog_revision = uuid4().hex
    await access.publish_catalog(key.key_id)
    env = {**router_identity_env(), "ROUTER_CATALOG_REVISION": access.catalog_revision}
    samples: dict[str, list[float]] = {"control": [], "published": []}
    async with (
        ephemeral_web_server(app) as origin,
        running_router(router_executable, origin, identity=env) as (pinned, _),
        sdk(pinned, secret) as published,
        sdk(application_url, secret) as dynamic,
        AsyncClient(trust_env=False, timeout=5) as http,
    ):
        for index in range(44):
            clients = [("control", dynamic), ("published", published)]
            if index % 2:
                clients.reverse()
            responses: list[list[str]] = []
            for name, client in clients:
                start = monotonic()
                result = await client.models.list()
                if index >= 4:
                    samples[name].append(elapsed(start))
                responses.append([item.model_dump_json() for item in result.data])
            assert len(responses[0]) == 1 and responses[0] == responses[1]
        headers = {"Authorization": f"Bearer {secret}"}
        reply = await http.get(pinned + "/models", headers=headers)
        assert reply.status_code == 200 and reply.headers["cache-control"] == "private, no-store"
        for token in ("lnxr_unknown", "lnxf_wrong_scope", "unsupported"):
            reply = await http.get(pinned + "/models", headers={"Authorization": f"Bearer {token}"})
            assert reply.status_code == 401
        other = {**env, "ROUTER_CATALOG_REVISION": uuid4().hex}
        async with running_router(router_executable, origin, identity=other) as (wrong, _):
            reply = await http.get(wrong + "/models", headers=headers)
            assert reply.status_code == 503
        assert (await frontend_client.delete(f"{CUSTOM}/lab", headers=auth_principal.headers)).status_code == 200
        reply = await http.get(pinned + "/models", headers=headers)
        assert reply.status_code == 503
    assert not attempts
    report = {
        "router_binary_sha256": router_binary_sha256, "published_http_calls": len(attempts),
        "requests_per_path": 40, "warmups_per_path": 4,
        "duration_ms": {name: timings(values) for name, values in samples.items()},
    }
    _ = (RUN_DIR / "router-catalog-read.json").write_text(json.dumps(report), encoding="utf-8")


@pytest.mark.parametrize(("change", "expected"), [("pause", 401), ("regrant", 403)])
@pytest.mark.usefixtures("openai_chat_deployment")
async def test_catalog_discards_authorization_in_flight(
    frontend_client: AsyncClient, auth_principal: Principal, frontend_di: FrontendDi, control: RouterControl,
    router_executable: Path, change: str, expected: int,
) -> None:
    """Hold a real positive OpenFGA response until the previous decision no longer applies."""
    import asyncio

    from aiohttp import web

    from tests.fixtures.aiohttp_ephemeral import ephemeral_web_server

    cid, uid = auth_principal.company_id, auth_principal.user_id
    _, paid = project_pair(cid, uid, "https://example.test/v1")
    access = application_access(paid, frontend_di, control)
    key, secret = await seed_application_key(auth_principal.headers, {**policy("managed"), "project_id": "paid"})
    access.catalog_revision = uuid4().hex
    await access.publish_catalog(key.key_id)
    env = {**router_identity_env(), "ROUTER_CATALOG_REVISION": access.catalog_revision}
    fga_url = env["OPENFGA__API_URL"].rstrip("/")
    checked = asyncio.Event()
    release = asyncio.Event()

    async def hold(request: web.Request) -> web.Response:
        headers = {"Content-Type": "application/json"}
        if bearer := request.headers.get("Authorization"):
            headers["Authorization"] = bearer
        async with AsyncClient(trust_env=False, timeout=3) as fga:
            result = await fga.post(fga_url + request.path, content=await request.read(), headers=headers)
        assert result.status_code == 200 and result.json()["allowed"] is True
        checked.set()
        _ = await release.wait()
        return web.Response(body=result.content, content_type="application/json")

    relay = web.Application()
    _ = relay.router.add_post("/stores/{store}/check", hold)
    async with (
        ephemeral_web_server(relay) as proxy,
        running_router(router_executable, _OFFLINE, identity={**env, "OPENFGA__API_URL": proxy}) as (url, _),
        AsyncClient(trust_env=False, timeout=6) as http,
        asyncio.timeout(7),
    ):
        pending = asyncio.create_task(http.get(url + "/models", headers={"Authorization": f"Bearer {secret}"}))
        try:
            _ = await checked.wait()
            if change == "pause":
                updated = await frontend_client.put(
                    f"{KEYS}/{key.key_id}/pause", headers=auth_principal.headers,
                    json={"paused": True, "revision": key.revision},
                )
                assert updated.status_code == 200
            else:
                for role in ("member", "admin"):
                    await set_test_company_member_roles(
                        frontend_di.authz_service, company_id=cid, user_id=uid, roles=[role],
                    )
        finally:
            release.set()
            reply = await pending
        assert reply.status_code == expected
        assert paid.model_id not in reply.text and secret not in reply.text


@pytest.mark.usefixtures("openai_chat_deployment")
async def test_publisher_restores_only_available_models_after_restart(
    auth_principal: Principal, frontend_di: FrontendDi, control: RouterControl, offline_catalog: tuple[str, str],
) -> None:
    import asyncio

    from apps.frontend.services.router_catalog import publish_catalogs
    from core.db.advisory_lock import try_session_advisory_lock
    from tests.fixtures.test_database_env import TEST_DATABASE_ENV

    revision, url = offline_catalog
    _, paid = project_pair(auth_principal.company_id, auth_principal.user_id, "https://example.test/v1")
    disabled = AIModelRecord(
        provider=paid.provider, model_id=uuid4().hex, capabilities=(AICapability.LLM_CHAT,), payload={"endpoints": ["chat/completions"]},
        context_length=131072, availability_status="disabled",
    )
    other = paid.model_copy(update={"model_id": "test/other", "provider_model": disabled.model_id})
    access = application_access(paid, frontend_di, control)
    access.deployment.routes = [other, paid]
    access.catalog_revision = revision
    _, secret = await seed_application_key(auth_principal.headers, {
        **policy("managed"), "project_id": "paid",
        "grants": {paid.model_id: ["chat/completions"], other.model_id: ["chat/completions"]},
    })
    database = TEST_DATABASE_ENV["DATABASE__SHARED_URL"]
    _ = await AIModelRecord.set(disabled)
    try:
        async with sdk(url, secret) as client, asyncio.timeout(15):
            with pytest.raises(InternalServerError):
                _ = await client.models.list()
            leader = asyncio.create_task(publish_catalogs(access, database))
            try:
                while True:
                    try:
                        assert [model.id for model in (await client.models.list()).data] == [paid.model_id]
                        break
                    except InternalServerError as waiting:
                        assert waiting.status_code == 503
                        await asyncio.sleep(0.1)
            finally:
                _ = leader.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await leader
            async with try_session_advisory_lock(database, "router.catalog", revision) as acquired:
                assert acquired
            assert (await client.models.retrieve(paid.model_id)).id == paid.model_id
            with pytest.raises(NotFoundError):
                _ = await client.models.retrieve(other.model_id)
    finally:
        _ = await AIModelRecord.delete_by_id(disabled.ai_model_id)
