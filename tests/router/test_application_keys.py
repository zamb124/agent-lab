"""Console → shared key store → SDK → Rust → access policy → Billing."""

from asyncio import gather
from base64 import b64encode
from collections import Counter
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from httpx2 import AsyncClient
from openai import APIStatusError, AuthenticationError, BadRequestError, PermissionDeniedError
from pydantic import SecretStr, ValidationError

from apps.frontend.di import FrontendDi
from apps.frontend.models import ApiKeyCreated, ApiKeyRotated
from apps.frontend.services.router_catalog import refresh_catalogs
from core.ai.models.model_record import AIModelRecord
from core.ai.providers import AICapability
from core.ai.router_publication import RoutePublisher
from core.ai.router_access import (
    AdmissionTiming,
    RouterAccessDenied,
    RouterApplicationAccess,
    RouterProjectCatalog,
)
from core.ai.router_control import (
    RouterCall,
    RouterControl,
    UnsupportedImageParameter,
    image_parameters,
)
from core.ai.router_routes import (
    ModelBinding,
    RouterAdapter,
    RouterConnection,
    RouterDeployment,
    RouterTarget,
)
from core.billing.router import RouterReceipt
from core.config.models import (
    AITunnelProviderConfig,
    OpenRouterProviderConfig,
    ProxyConfig,
)
from core.models.api_key import ApiKeyRecord
from core.models.billing_models import TariffPlan
from core.models.billing_resource_price import BillingResourcePrice
from core.models.exchange_rate import ExchangeRate
from core.models.identity_models import Company, User, UserStatus
from core.models.router_key import RouterChatProfile, RouterMethod
from core.models.router_key_change import RouterKeyChange
from core.models.router_operation import RouterOperation
from core.pagination import OffsetPage
from core.types import JsonObject, parse_json_object, require_json_array, require_json_object
from core.utils.time import utcnow
from scripts.testing.router_console import project_pair
from tests.fixtures.auth import (
    AccountCompany,
    Principal,
    seed_principal,
    set_test_company_member_roles,
)
from tests.fixtures.financial import fund_test_company, post_test_movement
from tests.fixtures.router_identity import active_router_key
from tests.fixtures.test_database_env import TEST_ROUTER_CONTROL_TOKEN
from tests.router.application import (
    CONTROL,
    CUSTOM,
    KEYS,
    application_access,
    application_identity,
    attach_chat_provider,
    check_project_receipt,
    policy,
    seed_application_key,
)
from tests.router.client import Router, sdk
from tests.router.load_probe import router_metrics
from tests.router.media import PNG, WAV
from tests.router.native import (
    GENERATE,
    STREAM,
    check_claude_usage,
    check_gemini_usage,
    claude_payload,
    gemini,
    gemini_payload,
)


def test_admission_requires_the_exact_published_binding() -> None:
    target, _ = project_pair("test", "issuer", "https://example.test/v1")
    other = target.model_copy(update={"provider": "custom:other"})
    first = RouterConnection(target, ("chat/completions",), SecretStr("test-first"))
    second = RouterConnection(other, ("chat/completions",), SecretStr("test-second"))
    call = RouterCall(
        operation_id=uuid4(), request_digest="a" * 64, idempotency_digest=None, endpoint="chat/completions",
        api_version=None, model=target.model_id, fields=[], stream=False, body_bytes=64, max_tokens=None,
        pricing_dimensions={},
    )
    for connections in ([], [first, second], [second, first], [first, first], [second]):
        with pytest.raises(RouterAccessDenied):
            _ = RouterApplicationAccess.bind_selection(
                ((item, "chat/completions") for item in connections), call, [target],
            )
    incompatible: list[tuple[RouterConnection, RouterMethod]] = [(first, "responses")]
    with pytest.raises(RouterAccessDenied):
        _ = RouterApplicationAccess.bind_selection(iter(incompatible), call, [target])


@pytest.mark.usefixtures("openai_chat_deployment")
async def test_project_models_are_isolated_across_companies(
    frontend_client: AsyncClient, auth_principal: Principal, unique_id: str,
    frontend_di: FrontendDi, monkeypatch: pytest.MonkeyPatch, control: RouterControl,
    application_url: str, router_control_url: Router,
) -> None:
    origin, sends, _ = router_control_url
    peer = await seed_principal(frontend_di, unique_id=unique_id)
    first, paid = project_pair(auth_principal.company_id, auth_principal.user_id, origin + "/v1")
    other, other_paid = project_pair(peer.company_id, peer.user_id, origin + "/v1")
    other = other.model_copy(update={"provider": "custom:busy"})
    access = application_access(first, frontend_di, control)
    access.deployment.routes = [other_paid, other, paid, first]
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    await attach_chat_provider(frontend_client, auth_principal.headers, first)
    await attach_chat_provider(frontend_client, peer.headers, other)
    for actor, target in ((auth_principal, first), (peer, other)):
        page = await frontend_client.get(f"{KEYS}/project-models", headers=actor.headers)
        assert page.status_code == 200
        managed, own = OffsetPage[RouterProjectCatalog].model_validate_json(page.content).items
        assert managed.project_id == "paid" and not managed.byok
        assert own.project_id == "support" and not own.managed
        offer, = own.byok[target.model_id]
        assert offer.provider == target.provider
        _, secret = await seed_application_key(actor.headers, policy("byok"))
        async with sdk(application_url, secret) as client:
            model, = (await client.models.list()).data
            assert model.id == target.model_id
            access.deployment.routes = [item for item in access.deployment.routes if item != target]
            assert not (await client.models.list()).data
            with pytest.raises(PermissionDeniedError):
                _ = await client.chat.completions.create(model=model.id, messages=[{"role": "user", "content": "test"}])
            assert not sends
            access.deployment.routes = [target, *access.deployment.routes]


async def test_private_control_protocol(
    frontend_client: AsyncClient, frontend_di: FrontendDi, monkeypatch: pytest.MonkeyPatch,
    auth_headers: dict[str, str], control: RouterControl, application_url: str,
) -> None:
    service = ("x-linnex-service", TEST_ROUTER_CONTROL_TOKEN)
    user = ("authorization", "Bearer lnxr_unissued")
    ready = f"{CONTROL}/ready"
    disabled = await frontend_client.post(ready, headers=[service], json={})
    assert disabled.status_code == 404
    async with sdk(application_url, "lnxr_unissued") as client:
        with pytest.raises(APIStatusError) as unavailable:
            _ = await client.models.list()
        assert unavailable.value.status_code == 401 and unavailable.value.code == "invalid_api_key"
    target = RouterTarget(
        company_id="company", project_id="support", user_id="issuer",
        model_id="test/chat", methods=["chat/completions"], revision="rev-1",
        provider="openai", provider_model="upstream", endpoint="https://example.test/v1",
        egress="direct", maximum_token_rub=Decimal(1),
    )
    access = application_access(target, frontend_di, control)
    with pytest.raises(ValidationError, match="Ambiguous Router route"):
        _ = RouterDeployment(service_token=SecretStr(TEST_ROUTER_CONTROL_TOKEN), network="test", routes=[target, target])
    other = target.model_copy(update={"model_id": "other"})
    responses = target.model_copy(update={"methods": ["responses"]})
    deployment = RouterDeployment(service_token=SecretStr(TEST_ROUTER_CONTROL_TOKEN), network="test", routes=[other, target, responses])
    assert list(deployment.for_scope(("company", "issuer", "support", "platform"), ["test/chat"])) == [target, responses]
    assert not list(deployment.for_scope(("company", "issuer", "support", "company")))
    assert not list(deployment.for_scope(("company", "issuer", "private", "platform")))
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    session = await frontend_client.post(ready, headers=auth_headers, json={})
    assert session.status_code == 404
    for action, headers, status in (
        ("ready", [], 404), ("ready", [service, service], 404),
        ("catalog", [user], 404), ("catalog", [service], 401),
        ("catalog", [service, user, user], 401), ("catalog", [service, user], 401),
        ("reconnect", [user], 404), ("reconnect", [service], 401),
        ("reconnect", [service, user, user], 401), ("reconnect", [service, user], 400),
        ("admit", [service, user], 400), ("finish", [service, user], 400), ("finish", [service], 400),
    ):
        response = await frontend_client.post(f"{CONTROL}/{action}", headers=headers, json={})
        assert response.status_code == status
        assert "no-store" in response.headers["cache-control"]
        error = parse_json_object(response.content)
        assert set(error) == {"request_id", "trace_id", "service"} and error["service"] == "frontend"
        assert TEST_ROUTER_CONTROL_TOKEN not in response.text and user[1] not in response.text
    for content, status in ((b"{ }", 200), (b'{"price":1}', 400), (b"[]", 400), (b" " * 65537, 413)):
        response = await frontend_client.post(ready, headers=[service, ("content-type", "application/json")], content=content)
        assert response.status_code == status
    for body in (b"{", b'{"outcome":"completed","outcome":"unknown"}', b"[" * 1500):
        response = await frontend_client.post(
            f"{CONTROL}/finish", headers=[service, ("content-type", "application/json")], content=body,
        )
        assert response.status_code == 400
    wrong_type = await frontend_client.post(ready, headers=[service], content="{}")
    assert wrong_type.status_code == 415


async def test_key_page_counts_visible_keys_across_pages(
    frontend_client: AsyncClient, auth_headers: dict[str, str],
) -> None:
    for mode in ("byok", "managed"):
        _ = await seed_application_key(auth_headers, policy(mode), name=mode)
    for offset, mode_name in enumerate(("managed", "byok", None)):
        response = await frontend_client.get(KEYS, params={"limit": 1, "offset": offset}, headers=auth_headers)
        assert response.status_code == 200
        page = parse_json_object(response.content)
        assert page["total"] == 2 and page["offset"] == offset
        items = page["items"]
        assert isinstance(items, list)
        assert [require_json_object(item, "key")["name"] for item in items] == ([mode_name] if mode_name else [])


def _router_counts(metrics: str) -> dict[str, int]:
    return {
        name: int(value) for name, value in router_metrics(metrics).items()
        if name.endswith(("_seconds_count", "_total"))
    }


async def _application_counts(url: str) -> dict[str, int]:
    async with AsyncClient(trust_env=False) as probe:
        response = await probe.get(f"{url.removesuffix('/v1')}/metrics")
        assert response.status_code == 200
        return _router_counts(response.text)


async def test_rotation_cutoff_and_administrator_race(
    frontend_client: AsyncClient, auth_principal: Principal, frontend_di: FrontendDi, monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant = auth_principal.company_id
    company = AccountCompany(company_id=tenant, name=tenant, email_domain="test.local")
    peer = await company.provision(frontend_di, user_id=f"operator-{uuid4().hex}", name="Admin", roles=["admin"])
    original, initial_secret = await seed_application_key(auth_principal.headers, policy("byok"))
    path = f"{KEYS}/{original.key_id}/rotation"
    request = {"mode": "hour", "revision": 0}
    actors = [auth_principal, peer]
    responses = await gather(*(frontend_client.post(path, headers=a.headers, json=request) for a in actors))
    assert sorted(r.status_code for r in responses) == [200, 409]
    index, = [i for i, response in enumerate(responses) if response.status_code == 200]
    current = ApiKeyRotated.model_validate_json(responses[index].content)
    assert current.secret and current.previous_valid_until
    assert all("previous_hash" not in r.text and "key_hash" not in r.text for r in responses)
    repeated = await frontend_client.post(path, headers=actors[index].headers, json=request)
    assert repeated.status_code == 409 and current.secret not in repeated.text
    event = await RouterKeyChange.objects.filter(key_id=original.key_id, revision=1).get()
    assert event.actor_id == actors[index].user_id
    with monkeypatch.context() as clock:
        cutoff = current.previous_valid_until
        clock.setattr("core.models.api_key.utcnow", lambda: cutoff - timedelta(microseconds=1))
        assert await active_router_key(initial_secret) is not None
        clock.setattr("core.models.api_key.utcnow", lambda: cutoff)
        assert await active_router_key(initial_secret) is None
    fast = await frontend_client.post(path, headers=peer.headers, json={"mode": "immediate", "revision": 1})
    newest = ApiKeyRotated.model_validate_json(fast.content)
    assert newest.secret and newest.previous_valid_until is None
    assert await active_router_key(initial_secret) is None
    assert await active_router_key(current.secret) is None
    assert await active_router_key(newest.secret) is not None
    audit = await frontend_client.get(f"{KEYS}/history", headers=peer.headers, params={"key_id": original.key_id, "before": 2})
    entries = require_json_array(parse_json_object(audit.content)["items"], "items")
    assert [require_json_object(row, "event")["revision"] for row in entries] == [1, 0]


@pytest.mark.usefixtures("openai_chat_deployment")
async def test_offer_confirmation_is_scoped_and_read_only(
    frontend_client: AsyncClient, auth_principal: Principal, frontend_di: FrontendDi, monkeypatch: pytest.MonkeyPatch,
    application_url: str, router_control_url: Router, control: RouterControl,
) -> None:
    origin, sends, _ = router_control_url
    headers = auth_principal.headers
    tenant = auth_principal.company_id
    byok, managed = project_pair(tenant, auth_principal.user_id, origin + "/v1")
    await attach_chat_provider(frontend_client, headers, byok)
    access = application_access(managed, frontend_di, control)
    access.deployment.routes = [managed, byok]
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    _ = await post_test_movement(tenant, 10)
    await BillingResourcePrice.replace_catalog(tenant, {"llm": {"*": 0.001}})
    preview = await frontend_client.get(f"{KEYS}/project-models", headers=headers)
    assert preview.status_code == 200
    paid, own = OffsetPage[RouterProjectCatalog].model_validate_json(preview.content).items
    assert paid.project_id == "paid" and not paid.byok
    assert own.project_id == "support" and not own.managed
    paid_offer = paid.managed["test/chat"][0].offer_id
    own_offer = own.byok["test/chat"][0].offer_id
    assert paid_offer != own_offer
    byok_request = {
        "name": "Own", "scopes": ["router:invoke"], "router_policy": policy("byok"), "router_issuance_id": str(uuid4()),
    }
    managed_request = {
        "router_issuance_id": str(uuid4()), "name": "Paid", "scopes": ["router:invoke"], "router_policy": {**policy("managed"), "project_id": "paid"},
    }
    for payload, code in (
        (byok_request, 400),
        ({**byok_request, "router_issuance_id": None, "router_offers": [own_offer]}, 400),
        ({**byok_request, "router_offers": [paid_offer]}, 409),
        ({**managed_request, "router_offers": [own_offer]}, 409),
        ({**byok_request, "router_offers": [own_offer, own_offer]}, 409),
        ({"name": "Other", "scopes": ["agents:read"], "router_offers": [own_offer]}, 400),
    ):
        result = await frontend_client.post(KEYS, headers=headers, json=payload)
        assert result.status_code == code
    confirmed = {**byok_request, "router_offers": [own_offer]}
    for scopes in (["router:invoke", "agents:read"], ["router:invoke", "rag:read"], [], ["router:invoke"] * 2):
        mixed = await frontend_client.post(KEYS, headers=headers, json={**confirmed, "scopes": scopes})
        assert mixed.status_code == 400
    expired = await frontend_client.post(KEYS, headers=headers, json={
        **confirmed, "router_policy": {**policy("byok"), "expires_at": "2020-01-01T00:00:00Z"},
    })
    assert expired.status_code == 400
    assert (await frontend_client.get(KEYS, headers=headers)).json()["total"] == 0
    assert not sends
    access.deployment.routes = [byok, managed.model_copy(update={"maximum_token_rub": Decimal(2)})]
    changed = await frontend_client.post(KEYS, headers=headers, json={**managed_request, "router_offers": [paid_offer]})
    assert changed.status_code == 409
    access.deployment.routes = [byok, managed, managed.model_copy(update={"methods": ["responses"]})]
    for payload, offer, target, other in (
        (byok_request, own_offer, byok, managed), (managed_request, paid_offer, managed, byok),
    ):
        draft = {**payload, "router_offers": [offer]}
        attempts = await gather(*(frontend_client.post(KEYS, headers=headers, json=draft) for _ in range(3)))
        assert all(item.status_code == 200 and offer not in item.text for item in attempts)
        results = [ApiKeyCreated.model_validate_json(item.content) for item in attempts]
        assert len({item.key_id for item in results}) == 1
        secret, = [item.secret for item in results if item.secret is not None]
        assert secret and sum(secret in item.text for item in attempts) == 1
        conflict = await frontend_client.post(KEYS, headers=headers, json={**draft, "name": "Changed"})
        assert conflict.status_code == 409
        async with sdk(application_url, secret) as client:
            model, = (await client.models.list()).data
            assert model.id == "test/chat" and model.to_dict()["allowed_methods"] == ["chat/completions"]
            before = len(sends)
            access.deployment.routes = [other]
            with pytest.raises(PermissionDeniedError):
                _ = await client.chat.completions.create(model=model.id, messages=[{"role": "user", "content": "hello"}])
            assert len(sends) == before and not (await client.models.list()).data
            access.deployment.routes = [other, target]
            response = await client.chat.completions.with_raw_response.create(
                model=model.id, messages=[{"role": "user", "content": "token-price"}],
            )
            assert len(sends) == before + 1
            await check_project_receipt(
                frontend_client, headers, target, response.headers["x-request-id"], llm_multiplier=Decimal(1),
            )
            key_path = f"{KEYS}/{results[0].key_id}"
            pause = f"{key_path}/pause"
            concurrent = await gather(*(
                frontend_client.put(pause, headers=headers, json={"paused": True, "revision": 0}) for _ in range(2)
            ))
            assert sorted(item.status_code for item in concurrent) == [200, 409]
            with pytest.raises(AuthenticationError):
                _ = await client.models.list()
            with pytest.raises(AuthenticationError):
                _ = await client.chat.completions.create(model=model.id, messages=[{"role": "user", "content": "hello"}])
            assert len(sends) == before + 1
            resume = await frontend_client.put(pause, headers=headers, json={"paused": False, "revision": 1})
            assert resume.status_code == 200 and secret not in resume.text
            assert [entry.id for entry in (await client.models.list()).data] == [model.id]
            await check_project_receipt(
                frontend_client, headers, target, response.headers["x-request-id"], llm_multiplier=Decimal(1),
            )
            rotation = f"{key_path}/rotation"
            trials = await gather(*(
                frontend_client.post(rotation, headers=headers, json={"mode": "day", "revision": 2}) for _ in range(2)
            ))
            assert sorted(trial.status_code for trial in trials) == [200, 409]
            successor = ApiKeyRotated.model_validate_json(next(t.content for t in trials if t.status_code == 200))
            assert successor.key_id == results[0].key_id and successor.router_policy == results[0].router_policy
            assert successor.router_policy and successor.previous_valid_until == successor.router_policy.expires_at
            assert successor.previous_last_used and successor.last_used is None
            assert successor.secret and successor.secret != secret
            cutoff = successor.previous_valid_until
            assert cutoff is not None
            pending: list[str] = []
            insert = RouterOperation.insert_admission
            with monkeypatch.context() as clock:
                async def expire_after_insert(operation: RouterOperation) -> None:
                    await insert(operation)
                    pending.append(operation.operation_id)
                    clock.setattr("core.models.api_key.utcnow", lambda: cutoff)

                clock.setattr(RouterOperation, "insert_admission", expire_after_insert)
                with pytest.raises(AuthenticationError):
                    _ = await client.chat.completions.create(model=model.id, messages=[{"role": "user", "content": "late"}])
            rolled_back, = pending
            assert await RouterOperation.get(rolled_back) is None
            after = await ApiKeyRecord.get(successor.key_id)
            assert after and after.previous_last_used == successor.previous_last_used
            assert len(sends) == before + 1
            if successor.router_policy.billing_mode == "managed":
                assert successor.router_budget and successor.router_budget.charged_rub == Decimal("0.105")
            assert [entry.id for entry in (await client.models.list()).data] == [model.id]
            async with sdk(application_url, successor.secret) as replacement:
                assert [entry.id for entry in (await replacement.models.list()).data] == [model.id]
                invalid = await frontend_client.post(rotation, headers=headers, json={"mode": "hour", "revision": 3})
                assert invalid.status_code == 409
                finished = await frontend_client.post(rotation, headers=headers, json={"mode": "finish", "revision": 3})
                assert finished.status_code == 200 and parse_json_object(finished.content)["secret"] is None
                with pytest.raises(AuthenticationError):
                    _ = await client.models.list()
                assert [entry.id for entry in (await replacement.models.list()).data] == [model.id]
            again = await frontend_client.put(pause, headers=headers, json={"paused": True, "revision": 4})
            assert again.status_code == 200
        revoked = await frontend_client.delete(key_path, headers=headers)
        assert revoked.status_code == 200
        denied = await frontend_client.put(pause, headers=headers, json={"paused": False, "revision": 5})
        assert denied.status_code == 404
        changes = await RouterKeyChange.objects.filter(company_id=tenant, key_id=results[0].key_id).order_by("revision").all()
        assert [(item.revision, item.action) for item in changes] == list(enumerate([
            "issued", "paused", "resumed", "rotated", "overlap_ended", "paused", "revoked",
        ]))
        assert all(item.actor_id == auth_principal.user_id for item in changes)
        archive = await frontend_client.get(f"{KEYS}/archive", headers=headers)
        assert archive.status_code == 200 and secret not in archive.text and successor.secret not in archive.text
        entries = require_json_array(parse_json_object(archive.content)["items"], "items")
        archived = [require_json_object(entry, "key") for entry in entries]
        row, = [item for item in archived if item["key_id"] == successor.key_id]
        assert set(row) == {"name", "key_id", "project_id", "created_at"}
        assert row["project_id"] == successor.router_policy.project_id
        audit = await frontend_client.get(f"{KEYS}/history", headers=headers, params={"key_id": successor.key_id})
        assert audit.status_code == 200 and secret not in audit.text and successor.secret not in audit.text
        events = require_json_array(parse_json_object(audit.content)["items"], "items")
        assert [require_json_object(item, "change")["action"] for item in events] == [c.action for c in reversed(changes)]
        replay = await frontend_client.post(KEYS, headers=headers, json=draft)
        assert replay.status_code == 409 and secret not in replay.text
    assert sends == ["Bearer client-key", "Bearer provider-key"]


def _published_pair(
    target: RouterTarget, alternate: str = "custom:busy", *, profile: RouterChatProfile = "text_chat_v1",
) -> tuple[RouterTarget, RouterTarget]:
    now = utcnow()
    binding = ModelBinding(
        version="lab/V3", profile=profile, evidence="contract-v3", verified_revision=target.revision, priority=1,
        verified_at=now - timedelta(hours=1), valid_until=now + timedelta(days=1),
    )
    return (
        target.model_copy(update={"binding": binding}),
        target.model_copy(update={"provider": alternate, "binding": binding.model_copy(update={"priority": 50})}),
    )


def test_model_publication_never_infers_equivalence_from_the_alias() -> None:
    target, _ = project_pair("test", "issuer", "https://example.test/v1")
    first, second = _published_pair(target)
    assert second.binding is not None
    for conflicting in (
        target, first,
        second.model_copy(update={"binding": second.binding.model_copy(update={"version": "lab/V4"})}),
        second.model_copy(update={"binding": second.binding.model_copy(update={"profile": "function_chat_v1"})}),
        second.model_copy(update={"binding": second.binding.model_copy(update={"priority": 1})}),
        second.model_copy(update={"provider": first.provider}),
        second.model_copy(update={"project_id": "unrelated"}),
    ):
        with pytest.raises(ValidationError):
            _ = RouterDeployment(
                service_token=SecretStr(TEST_ROUTER_CONTROL_TOKEN), network="test", routes=[first, conflicting],
            )


async def test_publication_can_pin_model_provider_or_one_company_connection(
    offline_catalog: tuple[str, str], planned_url: str,
    frontend_client: AsyncClient, auth_principal: Principal, frontend_di: FrontendDi, monkeypatch: pytest.MonkeyPatch,
    application_url: str, router_control_url: Router, control: RouterControl,
) -> None:
    origin, sends, _ = router_control_url
    headers = auth_principal.headers
    tenant = auth_principal.company_id
    own, _ = project_pair(tenant, auth_principal.user_id, origin + "/v1")
    endpoint = "/frontend/api/settings/ai-providers"

    async def save(label: str, secret: str, previous: JsonObject | None = None) -> JsonObject:
        body: JsonObject = {"company_id": tenant, "action": "save", "provider": "openai",
                            "label": label, "api_key": secret}
        if previous:
            body.update({"ref": previous["ref"], "expected": previous["version"]})
        assert (await frontend_client.put(f"{endpoint}/connections", headers=headers, json=body)).status_code == 200
        response = await frontend_client.get(endpoint, headers=headers)
        rows = require_json_array(parse_json_object(response.content)["connections"])
        return next(row for row in map(require_json_object, rows) if row["label"] == label)

    async def remove(row: JsonObject) -> None:
        result = await frontend_client.put(f"{endpoint}/connections", headers=headers, json={
            "action": "remove", "company_id": tenant, "provider": "openai",
            "ref": row["ref"], "expected": row["version"],
        })
        assert result.status_code == 200

    sales = await save("Sales", "sales-original")
    other = await save("Support", "support-key")
    await attach_chat_provider(frontend_client, headers, own)
    first, backup = _published_pair(own.model_copy(update={"provider": "openai"}), own.provider)
    assert first.binding
    primary = RouterTarget.model_validate({
        **first.model_dump(), "byok_task": "llm_chat", "connection_ref": sales["ref"],
    })
    second = RouterTarget.model_validate({
        **primary.model_dump(), "binding": first.binding.model_copy(update={"priority": 2}),
        "connection_ref": other["ref"],
    })
    access = application_access(own, frontend_di, control)
    access.deployment.routes = [backup, second, primary]
    access.catalog_revision, offline_url = offline_catalog
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    entry = AIModelRecord(provider="openai", model_id=primary.provider_model, availability_status="available",
                          capabilities=(AICapability.LLM_CHAT,), payload={"endpoints": ["chat/completions"]})
    _ = await AIModelRecord.set(entry)
    try:
        response = await frontend_client.get(f"{KEYS}/project-models", headers=headers)
        assert "sales-original" not in response.text and str(sales["ref"]) not in response.text
        project, = OffsetPage[RouterProjectCatalog].model_validate_json(response.content).items
        offer, = project.byok[own.model_id]
        publication = offer.publication
        assert publication and publication.providers == ["openai", "custom:lab"]
        pins = {(p.provider, p.connection_label): p.choice_id for p in publication.choices}
        assert set(pins) == {("openai", "Sales"), ("openai", "Support"), ("openai", None), ("custom:lab", None)}

        async def issue(choice: str, status: int = 200) -> str:
            grant = {**policy("byok"), "publications": {own.model_id: choice}}
            result = await frontend_client.post(KEYS, headers=headers, json={
                "name": "Scoped", "scopes": ["router:invoke"], "router_issuance_id": str(uuid4()),
                "router_policy": grant, "router_offers": [offer.offer_id],
            })
            assert result.status_code == status
            if status != 200:
                return ""
            token = ApiKeyCreated.model_validate_json(result.content).secret
            assert token
            return token

        async def ask(token: str, expected: str | None) -> None:
            sends.clear()
            async with sdk(application_url, token) as client:
                models = (await client.models.list()).data
                assert [m.id for m in models] == ([own.model_id] if expected else [])
                assert "Sales" not in str(models) and "choice_id" not in str(models)
                _ = await refresh_catalogs(access)
                async with sdk(offline_url, token) as detached:
                    listed = (await detached.models.list()).data
                    assert [item.to_dict() for item in listed] == [item.to_dict() for item in models]
            async with sdk(planned_url, token) as planned:
                request = planned.chat.completions.create(model=own.model_id, messages=[{"role": "user", "content": "test"}])
                if expected:
                    _ = await request
                    assert sends == [f"Bearer {expected}"]
                else:
                    with pytest.raises(PermissionDeniedError):
                        _ = await request
                    assert not sends

        _ = await issue("0" * 64, 409)
        exact = await issue(pins["openai", "Sales"])
        supplier = await issue(pins["openai", None])
        model = await issue(publication.publication_id)
        await ask(exact, "sales-original")
        await ask(await issue(pins["openai", "Support"]), "support-key")
        sales = await save("Sales", "sales-rotated", sales)
        _ = await issue(publication.publication_id, 409)
        access.deployment.routes = [primary, second, backup]
        await ask(exact, "sales-rotated")
        await remove(sales)
        _ = await save("Sales", "unapproved")
        await ask(exact, None)
        await ask(supplier, "support-key")
        await remove(other)
        await ask(supplier, None)
        await ask(model, "client-key")
    finally:
        _ = await AIModelRecord.delete_by_id(entry.ai_model_id)


@pytest.mark.parametrize("profile", ["text_chat_v1", "function_chat_v1", "vision_chat_v1"])
async def test_published_chat_contract(
    frontend_client: AsyncClient, auth_principal: Principal, frontend_di: FrontendDi, monkeypatch: pytest.MonkeyPatch,
    application_url: str, router_control_url: Router, control: RouterControl, profile: RouterChatProfile,
) -> None:
    origin, sends, _ = router_control_url
    own, _ = project_pair(auth_principal.company_id, auth_principal.user_id, origin + "/v1")
    first, second = _published_pair(own, profile=profile)
    access = application_access(own, frontend_di, control)
    access.deployment.routes = [second, first]
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    headers = auth_principal.headers
    await attach_chat_provider(frontend_client, headers, first)
    await attach_chat_provider(frontend_client, headers, second, key="portable-key")
    preview = await frontend_client.get(f"{KEYS}/project-models", headers=headers)
    project, = OffsetPage[RouterProjectCatalog].model_validate_json(preview.content).items
    offer, = project.byok[own.model_id]
    assert offer.publication and offer.publication.profile == profile
    grant = policy("byok")
    grant["publications"] = {own.model_id: offer.publication.publication_id}
    _, secret = await seed_application_key(headers, grant)
    assert (await frontend_client.delete(f"{CUSTOM}/lab", headers=headers)).status_code == 200
    async with sdk(application_url, secret) as client:
        model, = (await client.models.list()).data
        view = parse_json_object(model.to_json())
        assert view["route_profile"] == profile
        assert view["supports_tools"] is (profile == "function_chat_v1")
        params = require_json_array(view["supported_parameters"])
        assert ("tools" in params) is (profile == "function_chat_v1")
        vision = profile == "vision_chat_v1"
        assert view["input_modalities"] == (["text", "image"] if vision else ["text"])
        image = b64encode(PNG).decode()
        for invalid in ("https://example.test/one.png", "data:image/jpeg;base64," + image, "data:image/png;base64,?"):
            with pytest.raises(BadRequestError) as rejected:
                _ = await client.chat.completions.create(model=model.id, messages=[{
                    "role": "user", "content": [{"type": "image_url", "image_url": {"url": invalid}}],
                }])
            assert rejected.value.code == "unsupported_route_profile" and not sends
        with pytest.raises(BadRequestError) as malformed:
            _ = await client.chat.completions.create(
                model=model.id, messages=[{"role": "tool", "tool_call_id": "orphan", "content": "result"}],
            )
        assert malformed.value.code == "unsupported_route_profile" and not sends
        if profile != "function_chat_v1":
            with pytest.raises(BadRequestError) as unsupported:
                _ = await client.chat.completions.create(
                    model=model.id, messages=[{"role": "user", "content": "hello"}],
                    tools=[{"type": "function", "function": {"name": "lookup"}}],
                )
            assert unsupported.value.code == "unsupported_route_profile" and not sends
            if vision:
                answer = await client.chat.completions.create(model=model.id, messages=[{
                    "role": "user", "content": [
                        {"type": "text", "text": "Describe"},
                        {"type": "image_url", "image_url": {"url": "data:image/png;base64," + image, "detail": "low"}},
                    ],
                }])
                assert answer.choices[0].message.content == "ok" and sends == ["Bearer portable-key"]
            return
        stream = await client.chat.completions.create(
            model=model.id, messages=[{"role": "user", "content": "portable"}], stream=True,
            tools=[{"type": "function", "function": {"name": "lookup", "parameters": {"type": "object"}}}],
            tool_choice="required", parallel_tool_calls=True,
        )
        args = ["", ""]
        ids = ["", ""]
        async for chunk in stream:
            for choice in chunk.choices:
                for part in choice.delta.tool_calls or []:
                    if part.id:
                        ids[part.index] = part.id
                    assert part.function and part.function.arguments
                    args[part.index] += part.function.arguments
        assert args == ['{"x":1}', '{"x":2}'] and ids == ["c0", "c1"]
        reply = await client.chat.completions.create(model=model.id, messages=[
            {"role": "user", "content": "portable"},
            {"role": "assistant", "content": None, "tool_calls": [
                {"type": "function", "id": ids[i], "function": {"name": "lookup", "arguments": args[i]}}
                for i in range(2)
            ]},
            {"role": "tool", "tool_call_id": ids[1], "content": "two"},
            {"role": "tool", "tool_call_id": ids[0], "content": "one"},
        ])
        assert reply.choices[0].message.content == "ok" and sends == ["Bearer portable-key"] * 2


@pytest.mark.usefixtures("openai_chat_deployment")
async def test_model_publication_requires_approval_and_never_switches_after_dispatch(
    frontend_client: AsyncClient, auth_principal: Principal, frontend_di: FrontendDi, monkeypatch: pytest.MonkeyPatch,
    application_url: str, router_control_url: Router, control: RouterControl,
) -> None:
    origin, sends, _ = router_control_url
    headers = auth_principal.headers
    own, paid = project_pair(auth_principal.company_id, auth_principal.user_id, origin + "/v1")
    first, second = _published_pair(own)
    await attach_chat_provider(frontend_client, headers, first, key="limited-pool-key")
    await attach_chat_provider(frontend_client, headers, second)
    access = application_access(own, frontend_di, control)
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    _, pinned = await seed_application_key(headers, policy("byok"))
    access.deployment.routes = [second, first, paid.model_copy(update={"project_id": own.project_id})]
    with monkeypatch.context() as blocked:
        blocked.setitem(control.egress.policy.providers, second.provider, "blocked")
        incomplete = await frontend_client.get(f"{KEYS}/project-models", headers=headers)
        project, = OffsetPage[RouterProjectCatalog].model_validate_json(incomplete.content).items
        assert not project.byok and project.managed and not sends
    async with sdk(application_url, pinned) as pinned_client:
        assert not (await pinned_client.models.list()).data
        with pytest.raises(PermissionDeniedError):
            _ = await pinned_client.chat.completions.create(model=own.model_id, messages=[{"role": "user", "content": "test"}])
    preview = await frontend_client.get(f"{KEYS}/project-models", headers=headers)
    project, = OffsetPage[RouterProjectCatalog].model_validate_json(preview.content).items
    offer, = project.byok[own.model_id]
    publication = offer.publication
    assert publication and publication.providers == [first.provider, second.provider]
    assert publication.version == "lab/V3"
    access.deployment.routes = [first, second]
    draft = {
        "name": "Version", "scopes": ["router:invoke"], "router_issuance_id": str(uuid4()),
        "router_offers": [offer.offer_id],
    }
    grant = policy("byok")
    assert (await frontend_client.post(KEYS, headers=headers, json={**draft, "router_policy": grant})).status_code == 409
    grant["publications"] = {own.model_id: publication.publication_id}
    issued = await frontend_client.post(KEYS, headers=headers, json={**draft, "router_policy": grant})
    assert issued.status_code == 200 and not sends
    secret = ApiKeyCreated.model_validate_json(issued.content).secret
    assert secret
    async with sdk(application_url, secret) as client:
        model, = (await client.models.list()).data
        assert model.id == own.model_id
        view = model.to_dict()
        assert view["route_profile"] == "text_chat_v1" and view["supports_tools"] is False
        assert view["input_modalities"] == ["text"] and "publication_id" not in view
        with pytest.raises(BadRequestError) as incompatible:
            _ = await client.chat.completions.create(
                model=model.id, messages=[{"role": "user", "content": "test"}],
                response_format={"type": "json_object"},
            )
        assert incompatible.value.code == "unsupported_route_profile" and not sends
        with pytest.raises(APIStatusError) as limited:
            _ = await client.chat.completions.create(model=model.id, messages=[{"role": "user", "content": "hello"}])
        assert limited.value.status_code == 429 and sends == ["Bearer limited-pool-key"]
        sends.clear()
        # A drifted revision disables only that recipient. Existing grants still
        # reach the verified peer. New grants require a complete review.
        drifted = second.model_copy(update={"revision": "new"})
        access.deployment.routes = [first, drifted]
        incomplete = await frontend_client.get(f"{KEYS}/project-models", headers=headers)
        project, = OffsetPage[RouterProjectCatalog].model_validate_json(incomplete.content).items
        assert not project.byok and not sends
        with pytest.raises(APIStatusError) as refused:
            _ = await client.chat.completions.create(model=model.id, messages=[{"role": "user", "content": "hello"}])
        assert refused.value.status_code == 429
        assert sends == ["Bearer limited-pool-key"]
        access.deployment.routes = [first.model_copy(update={"revision": "new"}), drifted]
        assert not (await client.models.list()).data
        with pytest.raises(PermissionDeniedError):
            _ = await client.chat.completions.create(model=model.id, messages=[{"role": "user", "content": "test"}])
        assert sends == ["Bearer limited-pool-key"]
        access.deployment.routes = [first, second]
        # A missing connection before the next request permits the other approved recipient.
        assert (await frontend_client.delete(f"{CUSTOM}/lab", headers=headers)).status_code == 200
        response = await client.chat.completions.with_raw_response.create(
            model=model.id, messages=[{"role": "user", "content": "token-price"}],
        )
        assert sends == ["Bearer limited-pool-key", "Bearer client-key"]
        await check_project_receipt(frontend_client, headers, second, response.headers["x-request-id"], llm_multiplier=Decimal(1))
        assert second.binding is not None
        reverified = drifted.model_copy(update={"binding": second.binding.model_copy(update={"verified_revision": "new"})})
        for replacement in ([first, drifted], [first, reverified], [own]):
            access.deployment.routes = replacement
            assert not (await client.models.list()).data
            with pytest.raises(PermissionDeniedError):
                _ = await client.chat.completions.create(model=model.id, messages=[{"role": "user", "content": "test"}])
        assert len(sends) == 2
        await check_project_receipt(frontend_client, headers, second, response.headers["x-request-id"], llm_multiplier=Decimal(1))


async def test_managed_publication_confirms_every_recipient_and_charges_only_the_selected_one(
    frontend_client: AsyncClient, auth_principal: Principal, frontend_di: FrontendDi, monkeypatch: pytest.MonkeyPatch,
    application_url: str, router_control_url: Router, control: RouterControl,
) -> None:
    origin, sends, _ = router_control_url
    headers = auth_principal.headers
    tenant = auth_principal.company_id
    _, paid = project_pair(tenant, auth_principal.user_id, origin + "/v1")
    first, second = _published_pair(paid, "aitunnel", profile="function_chat_v1")
    with pytest.raises(ValidationError, match="Vision publications require BYOK"):
        _ = RouterDeployment(
            service_token=SecretStr(TEST_ROUTER_CONTROL_TOKEN), network="test",
            routes=list(_published_pair(paid, "aitunnel", profile="vision_chat_v1")),
        )
    access = application_access(paid, frontend_di, control)
    access.llm.aitunnel = AITunnelProviderConfig(api_key="alternate-key", base_url=paid.endpoint)
    access.deployment.routes = [second, first]
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    _ = await post_test_movement(tenant, 10)
    await BillingResourcePrice.replace_catalog(tenant, {"llm": {"*": 0.001}})
    entries = [AIModelRecord(
        provider=item.provider, model_id=item.provider_model, availability_status="available",
        capabilities=(AICapability.LLM_CHAT,), supports_tools=True, payload={"endpoints": ["chat/completions"]},
    ) for item in (first, second)]

    async def preview() -> RouterProjectCatalog:
        page = await frontend_client.get(f"{KEYS}/project-models", headers=headers)
        project, = OffsetPage[RouterProjectCatalog].model_validate_json(page.content).items
        return project

    try:
        for entry in entries:
            _ = await AIModelRecord.set(entry)
        offer, = (await preview()).managed[paid.model_id]
        assert offer.publication
        grant = {**policy("managed"), "project_id": paid.project_id,
                 "publications": {paid.model_id: offer.publication.publication_id}}
        draft = {"name": "Version", "scopes": ["router:invoke"], "router_issuance_id": str(uuid4()),
                 "router_policy": grant, "router_offers": [offer.offer_id]}
        access.llm.aitunnel.api_key = "rotated-key"
        assert (await frontend_client.post(KEYS, headers=headers, json=draft)).status_code == 409
        updated, = (await preview()).managed[paid.model_id]
        assert updated.publication == offer.publication and updated.offer_id != offer.offer_id
        draft["router_offers"] = [updated.offer_id]
        issued = await frontend_client.post(KEYS, headers=headers, json=draft)
        assert issued.status_code == 200 and not sends
        secret = ApiKeyCreated.model_validate_json(issued.content).secret
        assert secret
        async with sdk(application_url, secret) as client:
            for index, entry in enumerate(entries):
                _ = await AIModelRecord.set(entry.model_copy(update={"supports_tools": False}))
                assert not (await preview()).managed
                assert bool((await client.models.list()).data) is (index == 0)
            with pytest.raises(PermissionDeniedError):
                _ = await client.chat.completions.create(
                    model=paid.model_id, messages=[{"role": "user", "content": "test"}],
                    tools=[{"type": "function", "function": {"name": "lookup"}}],
                )
            assert not sends
            for entry in entries:
                _ = await AIModelRecord.set(entry)
            access.llm.openai = None
            assert not (await preview()).managed
            response = await client.chat.completions.with_raw_response.create(
                model=paid.model_id, messages=[{"role": "user", "content": "token-price"}],
                tools=[{"type": "function", "function": {"name": "lookup"}}],
            )
            assert sends == ["Bearer rotated-key"]
            await check_project_receipt(frontend_client, headers, second, response.headers["x-request-id"], llm_multiplier=Decimal(1))
            access.llm.aitunnel = None
            assert not (await client.models.list()).data
            with pytest.raises(PermissionDeniedError):
                _ = await client.chat.completions.create(model=paid.model_id, messages=[{"role": "user", "content": "test"}])
            assert len(sends) == 1
    finally:
        for entry in entries:
            _ = await AIModelRecord.delete_by_id(entry.ai_model_id)


@pytest.mark.parametrize("published", [False, True])
async def test_byok_application_uses_only_requested_backups(
    published: bool, auth_principal: Principal,
    frontend_client: AsyncClient, frontend_di: FrontendDi, monkeypatch: pytest.MonkeyPatch,
    admission_gateway: tuple[str, RoutePublisher | None], publication_release: str, router_control_url: Router, control: RouterControl,
) -> None:
    origin, sends, _ = router_control_url
    planned_url, publisher = admission_gateway
    before = await _application_counts(planned_url)
    models = ["test/busy", "test/chat"]
    auth_headers = auth_principal.headers
    grant: JsonObject = {**policy("byok"), "grants": {name: ["chat/completions"] for name in models}}
    backup = RouterTarget(
        company_id=auth_principal.company_id, project_id="support", user_id=auth_principal.user_id,
        model_id=models[1], methods=["chat/completions"], revision="backup",
        provider="custom:lab", provider_model="upstream", endpoint=origin + "/v1", egress="direct",
    )
    await attach_chat_provider(frontend_client, auth_headers, backup)
    primary = backup.model_copy(update={"model_id": models[0], "provider": "custom:busy", "revision": "primary"})
    await attach_chat_provider(frontend_client, auth_headers, primary, key="limited-pool-key")
    access = application_access(backup, frontend_di, control)
    if published:
        primary, alternate = _published_pair(primary, "custom:media")
        await attach_chat_provider(frontend_client, auth_headers, alternate, key="unused-key")
        access.deployment.routes = [alternate, primary, backup]
        publication = access.deployment.publication(
            (primary.company_id, primary.user_id, primary.project_id, "company"), primary.model_id,
        )
        assert publication
        grant["publications"] = {primary.model_id: publication.publication_id}
    else:
        access.deployment.routes = [primary, backup]
    record, secret = await seed_application_key(auth_headers, grant)
    access.publisher = publisher
    access.catalog_revision = publication_release
    await access.publish_catalog(record.key_id)
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    async with sdk(planned_url, secret) as client:
        without_backups: tuple[JsonObject, ...] = ({}, {"fallback_models": []})
        for extras in without_backups:
            with pytest.raises(APIStatusError) as refused:
                _ = await client.chat.completions.create(
                    model=models[0], messages=[{"role": "user", "content": "hello"}], extra_body=extras,
                )
            assert refused.value.status_code == 429
            assert "x-linnex-model-refused" not in refused.value.response.headers
        assert sends == ["Bearer limited-pool-key"] * 2
        result = await client.chat.completions.with_raw_response.create(
            model=models[0], messages=[{"role": "user", "content": "hello"}], extra_body={"fallback_models": models[1:]},
        )
        assert result.headers["x-linnex-fallbacks"] == "1" and result.parse().model == models[1]
        assert sends[2:] == ["Bearer limited-pool-key", "Bearer client-key"]
        page = await frontend_client.get(
            f"{KEYS}/project-activity", headers=auth_headers,
            params={"project_id": "support", "operation_id": result.headers["x-request-id"]},
        )
        assert page.status_code == 200
        items = require_json_array(parse_json_object(page.content)["items"], "activity")
        assert [require_json_object(item)["model_id"] for item in items] == models[::-1]
        assert [require_json_object(item)["state"] for item in items] == ["settled", "rejected"]
        assert require_json_object(items[0]).get("model_selection") is None
        assert require_json_object(items[1]).get("model_selection") == (
            {"version": "lab/V3", "provider": primary.provider, "position": 1} if published else None
        )
    # The gateway also serves preceding cases in this worker. Compare only this scenario.
    after = await _application_counts(planned_url)
    assert after["router_model_fallbacks_total"] - before["router_model_fallbacks_total"] == 1
    assert after["router_proxy_replacements_total"] == before["router_proxy_replacements_total"]


@pytest.mark.parametrize("provider", ["openai", "cloud_ru", "aitunnel"])
async def test_builtin_byok_catalog_respects_status_and_method_context(
    provider: str,
    frontend_client: AsyncClient, auth_headers: dict[str, str], frontend_di: FrontendDi, monkeypatch: pytest.MonkeyPatch,
    application_url: str, router_control_url: Router, control: RouterControl,
) -> None:
    origin, sends, _ = router_control_url
    record, secret = await seed_application_key(auth_headers, {**policy("byok"), "grants": {"test/chat": ["chat/completions", "responses"]}},
    )
    item = AIModelRecord(
        provider=provider, model_id=uuid4().hex, availability_status="disabled",
        capabilities=(AICapability.LLM_CHAT,), context_length=131072, payload={"endpoints": ["chat/completions"]},
    )
    target = RouterTarget(
        company_id=record.company_id, project_id="support", user_id=record.created_by,
        model_id="test/chat", methods=["chat/completions"], revision="first", byok_task=AICapability.LLM_CHAT,
        provider=item.provider, provider_model=item.model_id, endpoint=origin + "/v1", egress="direct",
    )
    saved = await frontend_client.put("/frontend/api/settings/ai-providers/llm_chat", headers=auth_headers, json={
        "provider": target.provider, "model": target.provider_model, "api_key": "client-key", "base_url": target.endpoint,
    })
    assert saved.status_code == 200
    access = application_access(target, frontend_di, control)
    monkeypatch.setattr(frontend_di.router_http, "access", access)

    async def preview() -> JsonObject:
        response = await frontend_client.get(f"{KEYS}/project-models", headers=auth_headers)
        assert response.status_code == 200
        rows = require_json_array(parse_json_object(response.content)["items"], "projects")
        return require_json_object(require_json_object(rows[0])["byok"])

    try:
        assert not await preview()
        _ = await AIModelRecord.set(item)
        async with sdk(application_url, secret) as client:
            assert not await preview()
            assert not (await client.models.list()).data
            item.availability_status = "available"
            _ = await AIModelRecord.set(item)
            offers = require_json_array((await preview())["test/chat"], "methods")
            assert require_json_object(offers[0])["context_length"] == 131072
            assert (await client.models.retrieve("test/chat")).to_dict()["context_length"] == 131072
            other = RouterTarget(
                company_id=record.company_id, project_id="support", user_id=record.created_by,
                model_id="test/chat", methods=["responses"], revision="second", provider="custom:lab",
                provider_model="upstream", endpoint=target.endpoint, egress="direct",
            )
            await attach_chat_provider(frontend_client, auth_headers, other)
            access.deployment.routes = [target, other]
            offers = require_json_array((await preview())["test/chat"], "methods")
            assert [require_json_object(o)["context_length"] for o in offers] == [131072, None]
            model = (await client.models.retrieve("test/chat")).to_dict()
            assert model["allowed_methods"] == ["chat/completions", "responses"]
            assert "context_length" not in model
            assert not sends
    finally:
        _ = await AIModelRecord.delete_by_id(item.ai_model_id)


@pytest.mark.parametrize("mode", ["byok", "managed"])
@pytest.mark.usefixtures("openai_chat_deployment")
async def test_application_key_lifecycle(
    frontend_client: AsyncClient, auth_headers: dict[str, str], frontend_di: FrontendDi, monkeypatch: pytest.MonkeyPatch,
    application_url: str, router_control_url: Router, control: RouterControl, mode: str, auth_principal: Principal,
) -> None:
    url = application_url
    origin, sends, _ = router_control_url
    managed = mode == "managed"
    grant = policy(mode)
    if managed:
        grant["daily_limit_rub"] = "1"
    target = RouterTarget(
        company_id=auth_principal.company_id, project_id="support", user_id=auth_principal.user_id,
        model_id="test/chat", methods=["chat/completions"], revision="rev-1",
        provider="openai" if managed else "custom:lab", provider_model="upstream", endpoint=origin + "/v1", egress="direct",
        maximum_token_rub=Decimal(1) if managed else None,
    )
    access = application_access(target, frontend_di, control)
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    ready = await frontend_client.post(f"{CONTROL}/ready", json={}, headers={"x-linnex-service": TEST_ROUTER_CONTROL_TOKEN})
    assert ready.status_code == 200
    await attach_chat_provider(frontend_client, auth_headers, target)

    async def chat_offer(expected_check: str = "within_limit") -> str:
        preview = await frontend_client.get(f"{KEYS}/project-models", headers=auth_headers)
        assert preview.status_code == 200
        rows = require_json_array(parse_json_object(preview.content)["items"], "projects")
        project = next(row for row in map(require_json_object, rows) if row["project_id"] == "support")
        offers = require_json_array(require_json_object(project[mode])["test/chat"], "offers")
        offer = next(row for row in map(require_json_object, offers) if row["method"] == "chat/completions")
        assert offer["project_check"] == expected_check
        return str(offer["offer_id"])

    original_offer = await chat_offer()
    created = await frontend_client.post(KEYS, headers=auth_headers, json={
        "router_issuance_id": str(uuid4()), "router_offers": [original_offer],
        "name": "Support", "scopes": ["router:invoke"], "router_policy": grant,
    })
    assert created.status_code == 200
    body = parse_json_object(created.content)
    key_id, secret = body["key_id"], body["secret"]
    if managed:
        budget = require_json_object(body["router_budget"], "initial budget")
        assert budget["remaining_rub"] == "1" and budget["charged_rub"] == budget["held_rub"] == "0"
    else:
        assert body.get("router_budget") is None
    assert isinstance(key_id, str) and isinstance(secret, str) and secret.startswith("lnxr_")
    record = await ApiKeyRecord.get(key_id)
    assert record and await ApiKeyRecord.active_by_hash(record.key_hash) is None
    listed = await frontend_client.get(KEYS, headers=auth_headers)
    assert listed.status_code == 200 and secret not in listed.text and record.key_hash not in listed.text
    assert "support" in listed.text and key_id in listed.text
    if managed:
        _ = await post_test_movement(record.company_id, 10)
        await BillingResourcePrice.replace_catalog(record.company_id, {"llm": {"*": 0.001}})
    async with sdk(url, secret) as client:
        with pytest.raises(PermissionDeniedError):
            _ = await client.chat.completions.create(
                model="test/chat", messages=[{"role": "user", "content": "hello"}],
                extra_body={"fallback_models": ["another-project/model"]},
            )
        assert not sends

        async def ask(model: str = "test/chat", *, retry: str = "first") -> str:
            result = await client.chat.completions.with_raw_response.create(
                extra_headers={"Idempotency-Key": retry}, model=model, messages=[{"role": "user", "content": "token-price"}],
            )
            return result.headers["x-request-id"]

        for change in (
            {"company_id": "other"}, {"user_id": "other"}, {"project_id": "other"},
            {"provider": "custom:lab" if managed else "openai", "maximum_token_rub": None if managed else Decimal(1)},
            {"methods": ["responses"]}, {"egress": "proxy"},
        ):
            access.deployment.routes = [target.model_copy(update=change)]
            assert not (await client.models.list()).data
            with pytest.raises(PermissionDeniedError):
                _ = await ask()
        if managed:
            blocked = AIModelRecord(
                provider="openai", model_id=key_id, capabilities=(AICapability.LLM_CHAT,),
                payload={"endpoints": ["chat/completions"]},
            )
            access.deployment.routes = [target.model_copy(update={"provider_model": blocked.model_id})]
            assert not (await client.models.list()).data
            try:
                _ = await AIModelRecord.set(blocked)
                assert [item.id for item in (await client.models.list()).data] == ["test/chat"]
                blocked.availability_status = "disabled"
                _ = await AIModelRecord.set(blocked)
                assert not (await client.models.list()).data
                with pytest.raises(PermissionDeniedError):
                    _ = await ask()
                assert not sends
            finally:
                _ = await AIModelRecord.delete_by_id(blocked.ai_model_id)
        access.deployment.routes = [
            target.model_copy(update={"project_id": "other", "revision": "foreign"}),
            target.model_copy(update={"methods": ["responses"]}), target,
        ]
        preview = await frontend_client.get(f"{KEYS}/project-models?limit=1&offset=1", headers=auth_headers)
        assert preview.status_code == 200
        snapshot_models = parse_json_object(preview.content)
        assert snapshot_models["total"] == 2
        project = require_json_object(require_json_array(snapshot_models["items"], "projects")[0])
        methods = require_json_array(require_json_object(project[mode])["test/chat"], "methods")
        responses_offer = require_json_object(methods[0])["offer_id"]
        assert original_offer != responses_offer
        budget_view = require_json_object(project["budget"])
        assert budget_view["project_id"] == "support" and budget_view["revision"] == 0
        assert snapshot_models["items"] == [{
            "budget": budget_view,
            "project_id": "support", mode: {"test/chat": [
                {"offer_id": responses_offer, "publication": None, "method": "responses", "provider": target.provider, "byok_task": None, "image_parameters": None,
                 "context_length": None, "maximum_token_rub": "1" if managed else None, "maximum_usd": None,
                 "project_check": "within_limit", "provider_label": "OpenAI" if managed else "Lab"},
                {"offer_id": original_offer, "publication": None, "method": "chat/completions", "provider": target.provider, "byok_task": None, "image_parameters": None,
                 "context_length": None, "maximum_token_rub": "1" if managed else None, "maximum_usd": None,
                 "project_check": "within_limit", "provider_label": "OpenAI" if managed else "Lab"},
            ]},
            "byok" if managed else "managed": {},
        }]
        assert not any(value in preview.text for value in (secret, TEST_ROUTER_CONTROL_TOKEN, origin, "client-key", "provider-key"))
        models = (await client.models.list()).data
        assert [model.id for model in models] == ["test/chat"]
        assert models[0].to_dict()["allowed_methods"] == ["chat/completions"]
        assert models[0].to_dict()["capabilities"] == ["llm_chat"]
        assert "custom:lab" not in models[0].model_dump_json()
        assert (await client.models.retrieve("test/chat")).to_dict() == models[0].to_dict()
        with pytest.raises(PermissionDeniedError):
            _ = await client.embeddings.create(model="test/chat", input="example")
        with pytest.raises(PermissionDeniedError):
            _ = await ask("test/other")
        issuer = await User.get(record.created_by)
        company = await Company.get(record.company_id)
        assert issuer and company
        for query, status, previous in (
            (User.objects.filter(user_id=issuer.user_id), UserStatus.BANNED, issuer.status),
            (Company.objects.filter(company_id=company.company_id), "suspended", company.status),
        ):
            try:
                _ = await query.update(status=status)
                with pytest.raises(PermissionDeniedError):
                    _ = await ask()
                with pytest.raises(PermissionDeniedError):
                    _ = await client.models.list()
            finally:
                _ = await query.update(status=previous)
        if not managed:
            for name in ("other", "upstream"):
                updated_model = await frontend_client.patch(f"{CUSTOM}/lab", headers=auth_headers, json={
                    "model_by_capability": {"llm_chat": name},
                })
                assert updated_model.status_code == 200
                if name == "other":
                    with pytest.raises(PermissionDeniedError):
                        _ = await ask()
                    assert not (await client.models.list()).data
        assert not sends
        async def competing_attempt() -> str | None:
            try:
                return await ask()
            except APIStatusError as conflict:
                assert conflict.status_code == 409 and conflict.code == "operation_already_admitted"
                return None

        attempts = await gather(*(competing_attempt() for _ in range(8)))
        operation_id, = [value for value in attempts if value is not None]
        assert attempts.count(None) == 7
        assert sends == (["Bearer provider-key"] if managed else ["Bearer client-key"])
        operation = await RouterOperation.get(operation_id)
        assert operation and operation.state == "settled" and operation.principal_id == key_id
        assert len(operation.connection_revision) == 64
        assert operation.charged_rub == (Decimal("0.105") if managed else 0)
        activity = await frontend_client.get(f"{KEYS}/project-activity?project_id=support", headers=auth_headers)
        assert activity.status_code == 200
        receipts = [require_json_object(row) for row in require_json_array(parse_json_object(activity.content)["items"])]
        assert receipts[0]["operation_id"] == operation_id and receipts[0]["billing_mode"] == mode
        assert Decimal(str(receipts[0]["charged_rub"])) == operation.charged_rub
        assert receipts[0]["state"] == "settled" and Decimal(str(receipts[0]["held_rub"])) == 0
        assert not {"network_path", "connection_revision", "receipt", "principal_id", "tariff"} & receipts[0].keys()
        lookup = f"{KEYS}/project-activity?operation_id={operation.operation_id}&project_id="
        match = await frontend_client.get(lookup + "support", headers=auth_headers)
        assert match.json()["items"] == receipts
        scoped = await frontend_client.get(lookup + f"support&key_id={key_id}", headers=auth_headers)
        assert scoped.json()["key_id"] == key_id and scoped.json()["items"] == receipts
        invalid_key = await frontend_client.get(lookup + "support&key_id=lnxr_invalid", headers=auth_headers)
        assert invalid_key.status_code == 422
        assert not activity.json()["has_more"] and activity.json()["next_cursor"] is None
        for invalid in ("", f"&operation_id={operation.operation_id}"):
            bad_page = await frontend_client.get(
                f"{KEYS}/project-activity?project_id=support&cursor=invalid{invalid}", headers=auth_headers,
            )
            assert bad_page.status_code in (400, 422)
        other = await frontend_client.get(lookup + "other", headers=auth_headers)
        assert other.json()["items"] == []
        with pytest.raises(APIStatusError) as repeated:
            _ = await ask()
        assert repeated.value.status_code == 409 and repeated.value.code == "operation_already_admitted"
        if managed:
            assert access.llm.openai is not None
            access.llm.openai.api_key = "rotated"
        else:
            changed = await frontend_client.patch(f"{CUSTOM}/lab", headers=auth_headers, json={"api_key": "rotated"})
            assert changed.status_code == 200
        with pytest.raises(APIStatusError) as rotated_key:
            _ = await ask()
        assert rotated_key.value.status_code == 409 and rotated_key.value.code == "operation_conflict"
        assert len(sends) == 1
        refreshed = await frontend_client.get(KEYS, headers=auth_headers)
        assert refreshed.status_code == 200
        items = parse_json_object(refreshed.content)["items"]
        assert isinstance(items, list) and len(items) == 1
        item = require_json_object(items[0])
        assert item["last_used"] and item["key_id"] == key_id
        if managed:
            budget = require_json_object(item["router_budget"])
            assert Decimal(str(budget["charged_rub"])) == Decimal("0.105")
            assert Decimal(str(budget["held_rub"])) == 0
            assert Decimal(str(budget["remaining_rub"])) == Decimal("0.895")
            with pytest.raises(APIStatusError) as refused:
                _ = await ask(retry="second")
            assert refused.value.status_code == 402 and refused.value.code == "key_daily_limit_exceeded"
        else:
            assert item.get("router_budget") is None
        projects = await frontend_client.get(f"{KEYS}/project-limits", headers=auth_headers)
        assert projects.status_code == 200
        initial = parse_json_object(projects.content)
        assert initial["total"] == 1
        rows = initial["items"]
        assert isinstance(rows, list) and require_json_object(rows[0])["revision"] == 0
        deleted = await frontend_client.delete(f"{KEYS}/{key_id}", headers=auth_headers)
        assert deleted.status_code == 200
        with pytest.raises(AuthenticationError):
            _ = await client.models.list()
        with pytest.raises(AuthenticationError):
            _ = await ask()
        assert len(sends) == 1

    history = await frontend_client.get(f"{KEYS}/project-limits", headers=auth_headers)
    assert parse_json_object(history.content)["items"] == rows
    # A fresh key must inherit today's spend and admissions even if the original was revoked.
    limits = {
        "project_id": "support", "revision": 0, "managed_daily_limit_rub": "1", "byok_daily_requests": 1,
    }
    before_limit = await chat_offer()
    updated = await frontend_client.put(f"{KEYS}/project-limits", headers=auth_headers, json=limits)
    assert updated.status_code == 200
    snapshot = parse_json_object(updated.content)
    assert snapshot["revision"] == 1 and snapshot["byok_remaining"] == int(managed)
    stale = await frontend_client.put(f"{KEYS}/project-limits", headers=auth_headers, json=limits)
    assert stale.status_code == 409
    async def check_projects() -> None:
        projects = await frontend_client.get(f"{KEYS}/project-limits", headers=auth_headers)
        assert projects.status_code == 200
        page = parse_json_object(projects.content)
        assert page["total"] == 1 and page["items"] == [snapshot]

    await check_projects()
    expected_check = "project_daily_limit_exceeded" if managed else "project_byok_quota_exceeded"
    replacement_offer = await chat_offer(expected_check)
    assert replacement_offer != before_limit and before_limit != original_offer
    stale_key = await frontend_client.post(KEYS, headers=auth_headers, json={
        "router_issuance_id": str(uuid4()), "router_offers": [original_offer], "name": "Stale", "scopes": ["router:invoke"], "router_policy": policy(mode),
    })
    assert stale_key.status_code == 409
    assert parse_json_object((await frontend_client.get(KEYS, headers=auth_headers)).content)["total"] == 0
    rotated = await frontend_client.post(KEYS, headers=auth_headers, json={
        "router_issuance_id": str(uuid4()), "router_offers": [replacement_offer],
        "name": "Replacement", "scopes": ["router:invoke"], "router_policy": policy(mode),
    })
    assert rotated.status_code == 200
    replacement = parse_json_object(rotated.content)
    for app_id, expected in ((replacement["key_id"], []), (key_id, receipts)):
        scoped = await frontend_client.get(lookup + f"support&key_id={app_id}", headers=auth_headers)
        assert scoped.json()["items"] == expected
    await check_projects()
    token = replacement["secret"]
    assert isinstance(token, str)
    async with sdk(url, token) as replacement_client:
        with pytest.raises(APIStatusError) as exhausted:
            _ = await replacement_client.chat.completions.create(
                model="test/chat", messages=[{"role": "user", "content": "token-price"}],
                extra_headers={"Accept-Language": "ru"},
            )
        assert exhausted.value.code == expected_check
        assert exhausted.value.status_code == (402 if managed else 429)
        assert exhausted.value.response.headers["x-should-retry"] == "false"
        assert "проект" in exhausted.value.message and "00:00 UTC" in exhausted.value.message
        assert len(sends) == 1

    for invalid in (0, 1.5, True, "5", -1, 2147483648):
        failed = await frontend_client.put(f"{KEYS}/project-limits", headers=auth_headers, json={
            **limits, "revision": 1, "byok_daily_requests": invalid,
        })
        assert failed.status_code in (400, 422)
    cleared = await frontend_client.put(f"{KEYS}/project-limits", headers=auth_headers, json={
        **limits, "revision": 1, "byok_daily_requests": None, "managed_daily_limit_rub": None,
    })
    assert cleared.status_code == 200
    snapshot = parse_json_object(cleared.content)
    assert snapshot["revision"] == 2 and snapshot["byok_remaining"] is None
    assert require_json_object(snapshot["managed"])["remaining_rub"] is None
    await check_projects()
    past_end = await frontend_client.get(f"{KEYS}/project-limits?offset=1", headers=auth_headers)
    page = parse_json_object(past_end.content)
    assert page["total"] == 1 and page["items"] == []


def test_reference_limits_are_inclusive_and_require_measured_dimensions() -> None:
    rule = {"min": 1, "max": 3, "min_edge": 256, "max_pixels": 16777216}
    limits = image_parameters({"image_parameters": {"input_references": rule}}, editing=True)
    assert limits is not None
    call = RouterCall(
        operation_id=uuid4(), request_digest="a" * 64, idempotency_digest=None, endpoint="images/edits",
        api_version=None, model="test/image", fields=["image"], stream=False, body_bytes=512, max_tokens=None,
        pricing_dimensions={"input_images": 2, "images": 1, "smallest_input_edge": 256, "largest_input_pixels": 16777216},
    )
    call.check_image_parameters(limits)
    for name, wrong, code in (
        ("smallest_input_edge", 255, "image_edge_too_short"),
        ("largest_input_pixels", 16777217, "image_pixel_limit_exceeded"),
    ):
        current = call.pricing_dimensions.pop(name)
        with pytest.raises(UnsupportedImageParameter) as missing:
            call.check_image_parameters(limits)
        assert missing.value.code == code
        call.pricing_dimensions[name] = wrong
        with pytest.raises(UnsupportedImageParameter) as invalid:
            call.check_image_parameters(limits)
        assert invalid.value.code == code
        call.pricing_dimensions[name] = current
    for invalid_limit in (False, 0, -1, "256", 2**53):
        assert image_parameters({"image_parameters": {
            "input_references": {**rule, "min_edge": invalid_limit},
        }}, editing=True) is None


async def test_managed_image_catalog_and_billing(
    auth_headers: dict[str, str], frontend_di: FrontendDi, usd_rub_rate: ExchangeRate,
    admission_gateway: tuple[str, RoutePublisher | None], publication_release: str,
    application_url: str, router_control_url: Router, control: RouterControl, monkeypatch: pytest.MonkeyPatch,
) -> None:
    origin, sends, _ = router_control_url
    model = "test/image"
    owner, secret = await seed_application_key(auth_headers, {
        **policy("managed"), "grants": {model: ["images/generations", "images/edits"]},
    })
    _ = await Company.objects.filter(company_id=owner.company_id).update(
        tariff_plan=TariffPlan.BASIC, monthly_budget=0,
    )
    await fund_test_company(owner.company_id, 10)
    item = AIModelRecord(provider="openrouter", model_id=f"image-{uuid4().hex}", capabilities=(AICapability.IMAGE_EDIT,))
    target = RouterTarget(
        company_id=owner.company_id, project_id="support", user_id=owner.created_by,
        model_id=model, methods=["images/generations", "images/edits"], revision="image-v1", provider=item.provider,
        provider_model=item.model_id, endpoint=origin + "/v1", egress="direct", maximum_usd=Decimal("0.02"),
    )
    access = application_access(target, frontend_di, control)
    access.llm.openrouter = OpenRouterProviderConfig(api_key="provider-key", base_url=target.endpoint)
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    planned, access.publisher = admission_gateway
    if access.publisher:
        access.catalog_revision = publication_release
        await access.publish_catalog(owner.key_id)
    async with sdk(planned if access.publisher else application_url, secret) as client:
        async def generate() -> str:
            result = await client.images.with_raw_response.generate(
                model=model, prompt="landscape", n=2, size="1024x1024", quality="high", response_format="b64_json",
            )
            return result.headers["x-request-id"]

        assert not (await client.models.list()).data
        try:
            _ = await AIModelRecord.set(item)
            if access.publisher:
                await access.publish_catalog(owner.key_id)
            assert not (await client.models.list()).data
            with pytest.raises(PermissionDeniedError):
                _ = await generate()
            assert not sends
            item.capabilities = (AICapability.IMAGE_GEN, AICapability.IMAGE_EDIT)
            item.payload["image_parameters"] = {
                "n": {"type": "range", "min": 1, "max": 2},
                "size": {"type": "boolean"},
                "quality": {"type": "enum", "values": ["high"], "internal": "omit"},
                "input_references": {"type": "range", "min": 0, "max": 3, "min_edge": 1, "max_pixels": 1},
            }
            _ = await AIModelRecord.set(item)
            if access.publisher:
                await access.publish_catalog(owner.key_id)
            metadata = (await client.models.retrieve(model)).to_dict()
            assert metadata["capabilities"] == ["image_gen", "image_edit"]
            assert metadata["image_edit_parameters"] == {
                "image": {"type": "range", "min": 1, "max": 3, "min_edge": 1, "max_pixels": 1},
                "n": {"type": "range", "min": 1, "max": 2},
                "size": {"type": "boolean"},
                "quality": {"type": "enum", "values": ["high"]},
            }
            assert metadata["image_parameters"] == {
                "n": {"type": "range", "min": 1, "max": 2},
                "size": {"type": "boolean"},
                "quality": {"type": "enum", "values": ["high"]},
            }
            for invalid in ({"n": 3}, {"quality": "medium"}, {"aspect_ratio": "1:1"},
                            {"resolution": "1K", "size": "1024x1024"}, {"seed": 1}, {"size": "x1024"}):
                with pytest.raises(BadRequestError) as rejected:
                    _ = await client.images.generate(model=model, prompt="landscape", extra_body=invalid)
                assert rejected.value.code == "unsupported_image_parameter"
            assert not sends
            operation = await RouterOperation.get(await generate())
            assert sends == ["Bearer provider-key"]
            assert operation and operation.state == "settled" and operation.tariff
            assert operation.tariff["rate_id"] == usd_rub_rate.rate_id
            assert operation.held_rub == 0 and operation.charged_rub == Decimal("1.23")
            company = await Company.get(owner.company_id)
            assert company and company.balance == Decimal("8.77")
            source = ("source.png", PNG, "image/png")
            with pytest.raises(BadRequestError):
                _ = await client.images.edit(model=model, prompt="edit", image=source, mask=source)
            with pytest.raises(BadRequestError):
                _ = await client.images.edit(model=model, prompt="edit", image=[source] * 4)
            assert len(sends) == 1
            item.payload["image_parameters"] = {
                "input_references": {"type": "range", "min": 1, "max": 3, "min_edge": 256},
            }
            _ = await AIModelRecord.set(item)
            if access.publisher:
                await access.publish_catalog(owner.key_id)
            with pytest.raises(BadRequestError) as too_small:
                _ = await client.images.edit(model=model, prompt="retouch", image=[source, source])
            assert too_small.value.code == "image_edge_too_short"
            assert len(sends) == 1
            item.payload["image_parameters"] = {
                "input_references": {"type": "range", "min": 1, "max": 3, "min_edge": 1, "max_pixels": 1},
            }
            _ = await AIModelRecord.set(item)
            if access.publisher:
                await access.publish_catalog(owner.key_id)
            edited = await client.images.with_raw_response.edit(model=model, prompt="retouch", image=[source, source])
            edit_operation = await RouterOperation.get(edited.headers["x-request-id"])
            assert edit_operation and edit_operation.state == "settled" and edit_operation.endpoint == "images/edits"
            assert edit_operation.charged_rub == Decimal("1.23")
            assert sends == ["Bearer provider-key"] * 2
        finally:
            _ = await AIModelRecord.delete_by_id(item.ai_model_id)


async def test_managed_usd_from_project_to_settlement(
    auth_headers: dict[str, str], frontend_di: FrontendDi, usd_rub_rate: ExchangeRate,
    admission_gateway: tuple[str, RoutePublisher | None], publication_release: str,
    application_url: str, router_control_url: Router, control: RouterControl, monkeypatch: pytest.MonkeyPatch,
) -> None:
    origin, sends, _ = router_control_url
    record, secret = await seed_application_key(auth_headers, policy("managed"))
    _ = await Company.objects.filter(company_id=record.company_id).update(
        tariff_plan=TariffPlan.BASIC, monthly_budget=0,
    )
    await fund_test_company(record.company_id, 10)
    target = RouterTarget(
        company_id=record.company_id, project_id="support", user_id=record.created_by,
        model_id="test/chat", methods=["chat/completions"], revision="usd-v1", provider="openrouter",
        provider_model="upstream", endpoint=origin + "/v1", egress="direct", maximum_usd=Decimal("0.01"),
    )
    access = application_access(target, frontend_di, control)
    access.llm.openrouter = OpenRouterProviderConfig(api_key="provider-key", base_url=target.endpoint)
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    planned, access.publisher = admission_gateway
    if access.publisher:
        access.catalog_revision = publication_release
        await access.publish_catalog(record.key_id)
    async with sdk(planned if access.publisher else application_url, secret) as client:
        async def ask() -> str:
            result = await client.chat.completions.with_raw_response.create(
                extra_headers={"Idempotency-Key": "usd-1"}, model="test/chat",
                messages=[{"role": "user", "content": "private question"}],
            )
            return result.headers["x-request-id"]

        operation = await RouterOperation.get(await ask())
        with pytest.raises(APIStatusError) as repeated:
            _ = await ask()
        assert repeated.value.status_code == 409 and repeated.value.code == "operation_already_admitted"
    assert sends == ["Bearer provider-key"]
    assert operation and operation.state == "settled" and operation.receipt and operation.tariff
    assert operation.tariff["rate_id"] == usd_rub_rate.rate_id
    assert Decimal(str(operation.tariff["multiplier"])) == Decimal("1.25")
    usage = require_json_object(operation.receipt["usage"])
    assert require_json_object(usage["prompt_tokens_details"])["cached_tokens"] == 80
    assert operation.held_rub == 0 and operation.charged_rub == Decimal("0.0001")
    company = await Company.get(record.company_id)
    assert company and company.balance == Decimal("9.9999")


@pytest.mark.parametrize("adapter", ["anthropic", "gemini"])
async def test_native_byok_connection(
    frontend_client: AsyncClient, auth_headers: dict[str, str], frontend_di: FrontendDi,
    application_url: str, router_control_url: Router, control: RouterControl, monkeypatch: pytest.MonkeyPatch,
    adapter: RouterAdapter,
) -> None:
    origin, sends, _ = router_control_url
    claude = adapter == "anthropic"
    model = "test/opus" if claude else "custom-gemini"
    methods: list[RouterMethod] = ["messages"] if claude else ["generateContent", "streamGenerateContent"]
    record, secret = await seed_application_key(auth_headers, {**policy("byok"), "grants": {model: methods}},
    )
    target = RouterTarget(
        company_id=record.company_id, project_id="support", user_id=record.created_by,
        model_id=model, methods=methods, revision="native-v1", provider="custom:lab", custom_adapter=adapter,
        provider_model="upstream", endpoint=origin + ("/v1" if claude else "/v1beta"), egress="direct",
    )
    for wrong in ("openai_compatible", "gemini" if claude else "anthropic", "typo"):
        with pytest.raises(ValidationError):
            _ = RouterTarget.model_validate({**target.model_dump(), "custom_adapter": wrong})
    if not claude:
        with pytest.raises(ValidationError, match="Invalid Gemini model"):
            _ = RouterTarget.model_validate({**target.model_dump(), "provider_model": "bad/path"})
    await attach_chat_provider(frontend_client, auth_headers, target)
    monkeypatch.setattr(frontend_di.router_http, "access", application_access(target, frontend_di, control))
    async with sdk(application_url, secret) as client:
        assert (await client.models.retrieve(model)).to_dict()["allowed_methods"] == methods
    for stream in (False, True):
        if claude:
            headers = {"x-api-key": secret, "anthropic-version": "2023-06-01"}
            async with AsyncClient(base_url=application_url, headers=headers, trust_env=False) as native:
                result = await native.post("messages", json=claude_payload("normal", stream=stream))
        else:
            async with gemini(application_url, secret) as native:
                result = await native.post(STREAM if stream else GENERATE, json=gemini_payload("normal"))
        assert result.status_code == 200 and "opaque-sig" in result.text
        assert secret not in result.text and "client-key" not in result.text
        operation = await RouterOperation.get(result.headers["x-request-id"])
        assert operation and operation.receipt and operation.state == "settled"
        assert operation.principal_id == record.key_id and operation.cost_origin == "company"
        assert operation.held_rub == operation.charged_rub == 0
        (check_claude_usage if claude else check_gemini_usage)(operation.receipt)
    assert sends == ["client-key", "client-key"]


async def test_custom_media_connection_lifecycle(
    frontend_client: AsyncClient, auth_headers: dict[str, str], frontend_di: FrontendDi,
    application_url: str, router_control_url: Router, control: RouterControl, monkeypatch: pytest.MonkeyPatch,
) -> None:
    origin, sends, _ = router_control_url
    endpoint = origin + "/v1"
    capabilities = ["embedding", "rerank", "image_gen", "image_edit", "voice_stt", "voice_tts"]
    methods: list[RouterMethod] = [
        "embeddings", "rerank", "images/generations", "images/edits", "audio/transcriptions", "audio/speech",
    ]
    saved = await frontend_client.post(CUSTOM, headers=auth_headers, json={
        "id": "media", "label": "Media", "base_url": endpoint, "api_key": "client-key",
        "capabilities": capabilities, "rerank_path": "/rerank",
        "model_by_capability": dict.fromkeys(capabilities, "upstream"),
    })
    assert saved.status_code == 200
    model = "lab/media"
    record, secret = await seed_application_key(auth_headers, {**policy("byok"), "grants": {model: methods}},
    )
    target = RouterTarget(
        company_id=record.company_id, project_id="support", user_id=record.created_by,
        model_id=model, methods=methods, revision="media-v1", provider="custom:media",
        provider_model="upstream", endpoint=endpoint, egress="direct",
    )
    monkeypatch.setattr(frontend_di.router_http, "access", application_access(target, frontend_di, control))
    async with sdk(application_url, secret) as client:
        metadata = (await client.models.retrieve(model)).to_dict()
        assert metadata["allowed_methods"] == methods
        assert metadata["capabilities"] == capabilities
        assert "custom:media" not in str(metadata)
        embedded = await client.embeddings.create(model=model, input="example", encoding_format="float")
        assert embedded.data[0].embedding == [0.5, 0.25]
        ranked = require_json_object(await client.post(
            "/rerank", cast_to=object, body={"model": model, "query": "order", "passages": ["first", "second"]},
        ))
        assert ranked["scores"] == [0.9, 0.1]
        generated = await client.images.generate(model=model, prompt="landscape", n=2, size="1024x1024")
        assert generated.data and len(generated.data) == 2
        edited = await client.images.edit(
            model=model, prompt="private task", n=1,
            image=("private.png", PNG, "image/png"), mask=("private-mask.png", PNG, "image/png"),
        )
        assert edited.data and edited.data[0].b64_json == "dGVzdA=="
        transcript = await client.audio.transcriptions.create(
            model=model, language="ru", prompt="example audio", file=("private.wav", WAV, "audio/wav"),
        )
        assert transcript.text == "Привет"
        audio = await client.audio.speech.create(model=model, input="Привет", voice="alloy", response_format="wav")
        assert audio.content == b"RIFFtestWAVE"
        removed = await frontend_client.delete(f"{CUSTOM}/media", headers=auth_headers)
        assert removed.status_code == 200
        assert not (await client.models.list()).data
        with pytest.raises(PermissionDeniedError):
            _ = await client.embeddings.create(model=model, input="example", encoding_format="float")
    assert sends == ["Bearer client-key"] * len(methods)
    projects = await frontend_client.get(f"{KEYS}/project-limits", headers=auth_headers)
    rows = parse_json_object(projects.content)["items"]
    assert isinstance(rows, list) and len(rows) == 1
    project = require_json_object(rows[0])
    assert project["byok_admissions"] == len(methods)
    assert Decimal(str(require_json_object(project["managed"])["charged_rub"])) == 0


@pytest.mark.parametrize("change", [
    {"grants": {" a": ["responses"]}}, {"grants": {}}, {"grants": {"*": ["responses"]}}, {"grants": {"a": []}},
    {"grants": {"a": ["responses", "responses"]}}, {"grants": {"a": ["unknown"]}},
    {"models": ["test/chat"], "methods": ["responses"]},
    {"project_id": ""}, {"daily_limit_rub": 1},
])
async def test_invalid_policy(
    frontend_client: AsyncClient, auth_headers: dict[str, str], change: JsonObject,
) -> None:
    response = await frontend_client.post(KEYS, headers=auth_headers, json={
        "name": "Invalid", "scopes": ["router:invoke"], "router_policy": {**policy("byok"), **change},
    })
    assert response.status_code in (400, 422)


@pytest.mark.parametrize("change", ["withdraw", "revoke", "pause"])
@pytest.mark.usefixtures("openai_chat_deployment")
async def test_authority_change_during_network_selection(
    frontend_client: AsyncClient, auth_headers: dict[str, str], frontend_di: FrontendDi,
    control: RouterControl, change: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from core.ai.router_access import RouterAccessDenied
    from core.ai.router_identity import InvalidRouterKey

    record, secret = await seed_application_key(auth_headers, policy("managed"))
    _ = await post_test_movement(record.company_id, 10)
    target = RouterTarget(
        company_id=record.company_id, project_id="support", user_id=record.created_by,
        model_id="test/chat", methods=["chat/completions"], revision="rev-1", provider="openai", provider_model="upstream",
        endpoint="https://example.test/v1", egress="proxy", maximum_token_rub=Decimal(1),
    )
    access = application_access(target, frontend_di, control)
    control.egress.policy.providers[target.provider] = "proxy"
    access.proxy = ProxyConfig(enabled=True, proxies=["https://old.test", "https://new.test"])
    fastest = control.egress.preference.fastest

    async def rotate(scope: str, routes: list[str], *, reserve_probe: bool) -> list[str] | None:
        selected = await fastest(scope, routes, reserve_probe=reserve_probe)
        if change == "withdraw":
            access.proxy.proxies = ["https://new.test"]
        elif change == "pause":
            paused = await frontend_client.put(
                f"{KEYS}/{record.key_id}/pause", headers=auth_headers, json={"paused": True, "revision": 0},
            )
            assert paused.status_code == 200
        else:
            revoked = await frontend_client.delete(f"{KEYS}/{record.key_id}", headers=auth_headers)
            assert revoked.status_code == 200
        return selected

    monkeypatch.setattr(control.egress.preference, "fastest", rotate)
    call = RouterCall(
        operation_id=uuid4(), request_digest="c" * 64, idempotency_digest=None, endpoint="chat/completions",
        api_version=None, model="test/chat", fields=["model"], stream=False,
        pricing_dimensions={}, body_bytes=100, max_tokens=None,
    )
    with pytest.raises(RouterAccessDenied if change == "withdraw" else InvalidRouterKey):
        _ = await access.admit(await application_identity(access, secret), call, AdmissionTiming())
    if change != "revoke":
        after = await ApiKeyRecord.get(record.key_id)
        assert after is not None and after.last_used == record.last_used
    assert await RouterOperation.get(str(call.operation_id)) is None
    assert await RouterOperation.held_for_company(record.company_id) == 0


@pytest.mark.parametrize("reason", ["revoked", "demoted", "expired", "paused"])
@pytest.mark.usefixtures("openai_chat_deployment")
async def test_lost_authority_does_not_strand_a_reservation(
    frontend_client: AsyncClient, auth_headers: dict[str, str], frontend_di: FrontendDi,
    control: RouterControl, reason: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from core.ai.router_identity import InvalidRouterKey
    from core.authz import AuthzDenied

    record, secret = await seed_application_key(auth_headers, policy("managed"))
    key_id = record.key_id
    assert record.router_policy
    _ = await post_test_movement(record.company_id, 10)
    await BillingResourcePrice.replace_catalog(record.company_id, {"llm": {"*": 0.001}})
    target = RouterTarget(
        company_id=record.company_id, project_id="support", user_id=record.created_by,
        model_id="test/chat", methods=["chat/completions"], revision="rev-1", provider="openai", provider_model="upstream",
        endpoint="https://example.test/v1", egress="direct", maximum_token_rub=Decimal(1),
    )
    call = RouterCall(
        operation_id=uuid4(), request_digest="a" * 64, idempotency_digest=None,
        endpoint="chat/completions", api_version=None, model="test/chat", fields=["model", "messages"],
        stream=False, pricing_dimensions={}, body_bytes=100, max_tokens=None,
    )
    access = application_access(target, frontend_di, control)
    admitted, _ = await access.admit(await application_identity(access, secret), call, AdmissionTiming())
    assert admitted.held_rub == 1
    if reason == "revoked":
        response = await frontend_client.delete(f"{KEYS}/{key_id}", headers=auth_headers)
        assert response.status_code == 200
    elif reason == "paused":
        paused = await frontend_client.put(
            f"{KEYS}/{key_id}/pause", headers=auth_headers, json={"paused": True, "revision": 0},
        )
        assert paused.status_code == 200
    elif reason == "expired":
        _ = await ApiKeyRecord.objects.filter(key_id=key_id).update(
            router_policy={**record.router_policy, "expires_at": "2020-01-01T00:00:00Z"},
        )
    elif reason == "demoted":
        await set_test_company_member_roles(
            frontend_di.authz_service, company_id=record.company_id, user_id=record.created_by, roles=["member"],
        )
        blocked = await frontend_client.put(
            f"{KEYS}/{key_id}/pause", headers=auth_headers, json={"paused": True, "revision": 0},
        )
        assert blocked.status_code == 403
        listed = await frontend_client.get(KEYS, headers=auth_headers)
        assert listed.status_code == 200
        page = parse_json_object(listed.content)
        assert page["items"] == [] and page["total"] == 0
        change = await frontend_client.put(f"{KEYS}/project-limits", headers=auth_headers, json={
            "project_id": "support", "revision": 0, "byok_daily_requests": 10, "managed_daily_limit_rub": None,
        })
        assert change.status_code == 403
        projects = await frontend_client.get(f"{KEYS}/project-limits", headers=auth_headers)
        assert projects.status_code == 403
        catalogs = await frontend_client.get(f"{KEYS}/project-models", headers=auth_headers)
        assert catalogs.status_code == 403
    error = AuthzDenied if reason == "demoted" else InvalidRouterKey
    with pytest.raises(error):
        _ = await access.catalog(await application_identity(access, secret))
    retry = call.model_copy(update={"operation_id": uuid4()})
    with pytest.raises(error):
        _ = await access.admit(await application_identity(access, secret), retry, AdmissionTiming())
    assert await RouterOperation.get(str(retry.operation_id)) is None
    access.deployment.draining = True
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    service = {"x-linnex-service": TEST_ROUTER_CONTROL_TOKEN}
    for action in ("ready", "catalog", "admit", "reconnect"):
        reply = await frontend_client.post(f"{CONTROL}/{action}", headers=service, json={})
        assert reply.status_code == 503
    receipt = RouterReceipt(operation_id=call.operation_id, outcome="rejected", usage=None)
    for _attempt in range(2):
        ack = await frontend_client.post(f"{CONTROL}/finish", headers=service, json=receipt.model_dump(mode="json"))
        assert ack.status_code == 200 and parse_json_object(ack.content)["recorded"] is True
    released = await RouterOperation.get(str(call.operation_id))
    assert released
    assert released.state == "rejected" and released.held_rub == 0 and released.usage_id is None


async def test_router_projects_cross_page_and_concurrent_edit(
    frontend_client: AsyncClient, auth_headers: dict[str, str],
) -> None:
    endpoint = f"{KEYS}/project-limits"
    for index in reversed(range(201)):
        saved = await frontend_client.put(endpoint, headers=auth_headers, json={
            "project_id": f"project-{index:03}", "revision": 0,
            "managed_daily_limit_rub": "0.00000001", "byok_daily_requests": index + 1,
        })
        assert saved.status_code == 200

    seen: list[str] = []
    for offset in (0, 200):
        response = await frontend_client.get(endpoint, params={"offset": offset}, headers=auth_headers)
        assert response.status_code == 200
        page = parse_json_object(response.content)
        assert page["total"] == 201
        rows = page["items"]
        assert isinstance(rows, list) and len(rows) == min(200, 201 - offset)
        for entry in rows:
            row = require_json_object(entry)
            assert row["byok_remaining"] == len(seen) + 1
            assert Decimal(str(require_json_object(row["managed"])["remaining_rub"])) == Decimal("1e-8")
            seen.append(str(row["project_id"]))
    assert seen == [f"project-{index:03}" for index in range(201)]
    responses = await gather(*(frontend_client.put(endpoint, headers=auth_headers, json={
        "project_id": seen[-1], "revision": 1, "managed_daily_limit_rub": "0.00000002", "byok_daily_requests": quota,
    }) for quota in (15, 25)))
    assert sorted(response.status_code for response in responses) == [200, 409]
    winner = next(response for response in responses if response.status_code == 200)
    current = await frontend_client.get(endpoint, params={"offset": 200}, headers=auth_headers)
    snapshot = parse_json_object(winner.content)
    assert snapshot["revision"] == 2 and Decimal(str(snapshot["managed_daily_limit_rub"])) == Decimal("2e-8")
    assert parse_json_object(current.content)["items"] == [snapshot]


@pytest.mark.parametrize("profile", ["single", "shared-project", "version", "companies"])
@pytest.mark.parametrize("delivery", ["dynamic", "published", "direct"])
async def test_byok_local_load(
    router_binary_sha256: str, delivery: str, probe_url: str, publication_release: str,
    frontend_client: AsyncClient, auth_principal: Principal, frontend_di: FrontendDi, profile: str,
    router_control_url: Router, control: RouterControl, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    import json
    import sys

    from scripts.testing.paths import RUN_DIR
    from tests.router.probe_traces import ProbeTraces

    published = delivery != "dynamic"
    direct = delivery == "direct"
    companies = profile == "companies"
    key_count = 4 if profile in ("shared-project", "companies") else 1
    traces = ProbeTraces(frontend_di.router_http, direct=direct)
    monkeypatch.setattr(frontend_di.router_http, "handle", traces.handle)
    origin, sends, _ = router_control_url
    auth_headers = auth_principal.headers
    target = RouterTarget(
        company_id=auth_principal.company_id, project_id="support", user_id=auth_principal.user_id,
        model_id="test/chat", methods=["chat/completions"], revision="probe-v1", provider="custom:lab",
        provider_model="upstream", endpoint=origin + "/v1", egress="direct",
    )
    owners = [auth_principal]
    if companies:
        for _ in range(key_count - 1):
            owners.append(await seed_principal(frontend_di, unique_id=uuid4().hex))
    access = application_access(target, frontend_di, control)
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    upstream_keys: list[str] = []
    routes: list[RouterTarget] = []
    for slot, owner in enumerate(owners):
        route = target.model_copy(update={"user_id": owner.user_id, "company_id": owner.company_id})
        credential = f"tenant-key-{slot}" if companies else "client-key"
        await attach_chat_provider(frontend_client, owner.headers, route, key=credential)
        upstream_keys.append(credential)
        routes.append(route)
    access.deployment.routes = routes
    grant = policy("byok")
    if profile == "version":
        first, second = _published_pair(target)
        await attach_chat_provider(frontend_client, auth_headers, second, key="unused-key")
        access.deployment.routes = [second, first]
        publication = access.deployment.publication(
            (target.company_id, target.user_id, target.project_id, target.cost_origin), target.model_id,
        )
        assert publication
        grant["publications"] = {target.model_id: publication.publication_id}
    issued = [
        await seed_application_key(owners[i % len(owners)].headers, grant, name=f"Probe {i}") for i in range(key_count)
    ]
    if published:
        access.catalog_revision = publication_release
        for record, _ in issued:
            await access.publish_catalog(record.key_id)
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "tests.router.load_probe", stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(70 if companies else 40):
            data, _ = await process.communicate(json.dumps({
                "multi_company": companies,
                "url": probe_url,
                "provider": target.endpoint, "keys": [secret for _, secret in issued],
            }).encode())
    finally:
        if process.returncode is None:
            process.terminate()
            _ = await process.wait()
    assert process.returncode == 0
    report = parse_json_object(data)
    traces.annotate(report)
    assert all(f'"{name}":' not in json.dumps(report) for name in ("started", "ended", "operation_id"))
    assert report["key_count"] == key_count
    assert all(secret not in str(report) for _, secret in issued)
    assert all(value not in str(report) for value in [*upstream_keys, "client-key", "unused-key"])
    suffix = "" if profile == "single" else f"-{profile}"
    if published:
        suffix += "-" + delivery
    report["direct_receipts"] = direct
    report["published"] = published
    report["router_binary_sha256"] = router_binary_sha256
    _ = (RUN_DIR / f"router-local-load{suffix}.json").write_text(json.dumps(report), encoding="utf-8")
    runs = report["runs"]
    assert isinstance(runs, list) and len(runs) == (16 if companies else 18)
    samples = 32 if companies else 12
    expected: Counter[str] = Counter()
    initial = report["initial_metrics"]
    assert isinstance(initial, str)
    counts = _router_counts(initial)
    admitted = 0
    for entry in runs:
        run = require_json_object(entry)
        assert require_json_object(run["warmup"])["status"] == "200"
        assert run["statuses"] == {"200": samples}
        if run["router"]:
            admitted += samples + 1
            expected[upstream_keys[0]] += 1
            expected.update({key: samples // len(owners) for key in upstream_keys})
            snapshot = run["cumulative_metrics"]
            assert isinstance(snapshot, str)
            stages = ("identity", "roles", "egress", "key_lock", "company_lock", "resolve", "reserve", "commit")
            means = require_json_object(run["stage_mean_ms"])
            observed = _router_counts(snapshot)
            assert observed["router_receipts_direct_total"] == (admitted if direct else 0)
            assert observed["router_receipts_deferred_total"] == observed["router_receipt_storage_errors_total"] == 0
            for metric in ("admission", "upstream_headers", "confirmation", *(f"admission_{stage}" for stage in stages)):
                duration = means[metric]
                assert isinstance(duration, float) and duration >= 0
                name = f"router_{metric}_seconds_count"
                assert observed[name] == counts[name] + admitted, metric
            assert "127.0.0.1" not in snapshot and all(owner.company_id not in snapshot for owner in owners)
            assert all(record.key_id not in snapshot for record, _ in issued)
    assert admitted == (264 if companies else 117)
    assert Counter(sends) == Counter({"Bearer " + key: count for key, count in expected.items()}) + Counter({
        "Bearer client-key": admitted,
    })
    for record, _ in issued:
        updated = await ApiKeyRecord.get(record.key_id)
        assert updated and updated.last_used is not None
    for i, (owner, key) in enumerate(zip(owners, upstream_keys, strict=True)):
        projects = await frontend_client.get(f"{KEYS}/project-limits", headers=owner.headers)
        rows = parse_json_object(projects.content)["items"]
        assert isinstance(rows, list) and require_json_object(rows[0])["byok_admissions"] == expected[key]
        if companies or key_count == 1:
            assert await RouterOperation.objects.filter(
                company_id=owner.company_id, project_id="support", principal_id=issued[i][0].key_id,
                state="settled", cost_origin="company", held_rub=0, charged_rub=0,
            ).count() == expected[key]
