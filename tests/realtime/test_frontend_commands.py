"""Live Centrifugo RPC + REST identity для всех FRONTEND_OPERATIONS.

Hop как у SPA: SESSION JWT → Centrifugo :19000 `platform.event` → bus :9025
→ `POST /frontend/api/internal/realtime/command` → тот же `op_*`. REST — Granian :9004.

Мутации настроек компании (AI-провайдеры, тариф, embed, roster) идут от
одноразового principal со своей компанией, чтобы не трогать `system`, на котором
держатся остальные тесты стека.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import re
import secrets
import uuid
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from typing import Literal

import pytest
from httpx2 import AsyncClient

from apps.frontend.di import FrontendDi
from apps.frontend.models.account_deletion_request import AccountDeletionRequest
from apps.frontend.realtime.command_router import FRONTEND_OPERATIONS
from core.ai.models import AIModelRecord
from core.ai.providers import AICapability
from core.authz.models import AuthzObject, AuthzSubject, AuthzTuple
from core.authz.types import AuthzRelation
from core.files.company_storage_service import CompanyStorageService
from core.models.api_key import ApiKeyRecord
from core.models.billing_resource_price import PLATFORM_PRICE_COMPANY_ID, BillingResourcePrice
from core.models.identity_models import Company, UserBadge
from core.models.inference_model import InferenceModel
from core.types import JsonObject, JsonValue, parse_json_object, require_json_object
from core.utils.time import format_instant
from tests.fixtures.ai_provider_defaults import make_test_company
from tests.fixtures.auth import Principal, seed_principal
from tests.fixtures.flow_graphs import dialog_graph
from tests.fixtures.s3 import ensure_bucket
from tests.realtime.contracts import (
    CommandResult,
    CommandSession,
    empty_payload,
    event_payload,
    expect_json,
    row_by_marker,
)
from tests.router.application import policy, seed_application_key

_API = "/frontend/api"
_FLOWS_API = "/flows/api/v1"
_LOCAL_MODELS = f"{_API}/ai-router/models"
_PATH_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
_TRANSPORT_MARKER = re.compile(r"[\s\-_](?:ws|rest|WS|REST)[-_]")
_VOLATILE_KEYS = frozenset(
    {
        "created_at",
        "updated_at",
        "created_by",
        "expires_at",
        "last_seen_at",
        "paired_at",
        "last_used",
        "request_id",
        "trace_id",
    }
)
_PUBLIC_HOST = "localhost:9004"
_PUBLIC_ORIGIN = f"http://{_PUBLIC_HOST}"

PayloadStrategy = Literal["body", "body_minus_path", "query", "none", "body_key"]
CompareMode = Literal["normalized", "marker_row", "succeeded_only"]
PrincipalKind = Literal["system", "throwaway"]


@dataclass
class LiveCtx:
    frontend: AsyncClient
    flows: AsyncClient
    frontend_di: FrontendDi
    principal: Principal
    unique_id: str
    suffix: str
    cleanup: AsyncExitStack
    marker: str | None = None

    @property
    def headers(self) -> dict[str, str]:
        return self.principal.headers

    def token(self) -> str:
        return f"{self.suffix}-{self.unique_id}"


SetupFn = Callable[[LiveCtx], Awaitable[JsonObject]]


@dataclass(frozen=True)
class RestMirror:
    method: str
    url: str
    strategy: PayloadStrategy
    body_key: str | None = None
    drop: frozenset[str] = field(default_factory=frozenset)
    statuses: tuple[int, ...] = (200, 201, 202)


@dataclass(frozen=True)
class OpCase:
    rest: RestMirror
    setup: SetupFn
    same_resource: bool
    compare: CompareMode = "normalized"
    principal: PrincipalKind = "system"
    marker_key: str = "name"
    volatile: frozenset[str] = field(default_factory=frozenset)
    expect: Literal["succeeded", "failed"] = "succeeded"


def _payload(**values: JsonValue) -> SetupFn:
    async def setup(ctx: LiveCtx) -> JsonObject:
        _ = ctx
        return dict(values)

    return setup


# --- seeding -------------------------------------------------------------------------


async def _seed_member(ctx: LiveCtx, *, roles: list[str]) -> str:
    member = await seed_principal(
        ctx.frontend_di, unique_id=ctx.token(), company_id=ctx.principal.company_id, roles=roles
    )
    return member.user_id


async def _seed_target_company(ctx: LiveCtx) -> Company:
    company_id = f"live-target-{ctx.token()}"
    company = make_test_company(
        company_id=company_id,
        name=f"Live target {ctx.token()}",
        owner_user_id="seed_owner",
        members={"seed_owner": ["owner", "admin"]},
    )
    company.subdomain = company_id
    _ = await Company.set(company)
    return company


async def _create_flow(ctx: LiveCtx) -> str:
    flow_id = f"live-frontend-flow-{ctx.token()}"
    body = dialog_graph(name=f"Live frontend flow {ctx.token()}", flow_id=flow_id)
    response = await ctx.flows.post(f"{_FLOWS_API}/flows/", headers=ctx.headers, json=body)
    _ = expect_json(response, ok=(200, 201), label="flow_create")
    return flow_id


def _embed_body(ctx: LiveCtx, flow_id: str) -> JsonObject:
    return {
        "name": f"Live embed {ctx.token()}",
        "flow_id": flow_id,
        "branch_id": "default",
        "allowed_origins": [],
    }


async def _create_embed(ctx: LiveCtx) -> JsonObject:
    flow_id = await _create_flow(ctx)
    response = await ctx.frontend.post(f"{_API}/embed/configs", headers=ctx.headers, json=_embed_body(ctx, flow_id))
    created = expect_json(response, ok=(200,), label="embed_create")
    ctx.marker = str(created["embed_id"])
    return created


async def _create_api_key(ctx: LiveCtx) -> str:
    response = await ctx.frontend.post(
        f"{_API}/api-keys", headers=ctx.headers, json={"name": f"Live key {ctx.token()}", "scopes": ["agents:read"]}
    )
    created = expect_json(response, ok=(200,), label="api_key_create")
    key_id = str(created["key_id"])
    ctx.marker = key_id
    return key_id


async def _create_namespace(ctx: LiveCtx, *, name: str | None = None) -> str:
    resolved_name = name if name is not None else f"live-ns-{ctx.token()}"
    response = await ctx.frontend.post(
        f"{_API}/namespaces", headers=ctx.headers, json={"name": resolved_name, "description": "identity"}
    )
    _ = expect_json(response, ok=(200, 201), label="namespace_create")
    ctx.marker = resolved_name
    return resolved_name


async def _custom_provider_body(ctx: LiveCtx) -> JsonObject:
    """Тело custom-провайдера; id уникален на transport, чтобы create шёл дважды."""
    return {
        "id": f"live-{ctx.token()}",
        "label": f"Live custom {ctx.token()}",
        "base_url": "https://example.invalid/v1",
        "api_key": "live-secret",
        "capabilities": ["llm_chat"],
        "model_by_capability": {"llm_chat": "live-model"},
    }


async def _create_custom_provider(ctx: LiveCtx) -> str:
    body = await _custom_provider_body(ctx)
    response = await ctx.frontend.post(f"{_API}/settings/ai-providers/custom", headers=ctx.headers, json=body)
    _ = expect_json(response, ok=(200,), label="custom_provider_create")
    return str(body["id"])


async def _get(ctx: LiveCtx, path: str) -> JsonObject:
    response = await ctx.frontend.get(f"{_API}{path}", headers=ctx.headers)
    return expect_json(response, ok=(200,), label=f"GET {path}")


# --- setups ----------------------------------------------------------------------------


async def _setup_company_settings_update(ctx: LiveCtx) -> JsonObject:
    return {"name": f"Live frontend company {ctx.unique_id}"}


async def _setup_badges_list(ctx: LiveCtx) -> JsonObject:
    user_id = await _seed_member(ctx, roles=["viewer"])
    badge = await UserBadge.bind(
        company_id=ctx.principal.company_id,
        code=f"list-{ctx.token()}",
        user_id=user_id,
    )
    ctx.marker = badge.badge_id
    return {"user_id": user_id, "limit": 200, "offset": 0}


async def _setup_badges_bind(ctx: LiveCtx) -> JsonObject:
    return {
        "user_id": await _seed_member(ctx, roles=["viewer"]),
        "code": f"bind-{ctx.token()}",
    }


async def _setup_badges_unbind(ctx: LiveCtx) -> JsonObject:
    user_id = await _seed_member(ctx, roles=["viewer"])
    badge = await UserBadge.bind(
        company_id=ctx.principal.company_id,
        code=f"unbind-{ctx.token()}",
        user_id=user_id,
    )
    return {"badge_id": badge.badge_id}


async def _setup_team_list(ctx: LiveCtx) -> JsonObject:
    ctx.marker = ctx.principal.user_id
    # Roster system растёт от накопленных тестовых пользователей: дефолтная
    # страница 200 отрезает поздние ключи jsonb — запрашиваем максимум контракта.
    return {"limit": 1000, "offset": 0}


async def _setup_team_update(ctx: LiveCtx) -> JsonObject:
    if ctx.marker is None:
        ctx.marker = await _seed_member(ctx, roles=["viewer"])
    return {"user_id": ctx.marker, "roles": ["developer"]}


async def _setup_team_remove(ctx: LiveCtx) -> JsonObject:
    return {"user_id": await _seed_member(ctx, roles=["viewer"])}


async def _setup_router_limits(ctx: LiveCtx) -> JsonObject:
    return {
        "project_id": f"project-{ctx.token()}", "revision": 0,
        "managed_daily_limit_rub": "1.00000001", "byok_daily_requests": None,
    }


async def _setup_router_projects(ctx: LiveCtx) -> JsonObject:
    response = await ctx.frontend.put(
        f"{_API}/api-keys/project-limits", headers=ctx.headers, json=await _setup_router_limits(ctx),
    )
    ctx.marker = str(expect_json(response, ok=(200,), label="router_limits")["project_id"])
    return {"limit": 200, "offset": 0}


async def _setup_api_keys_list(ctx: LiveCtx) -> JsonObject:
    _ = await _create_api_key(ctx)
    return {"limit": 200, "offset": 0}


async def _setup_api_key_create(ctx: LiveCtx) -> JsonObject:
    return {"name": f"Live key {ctx.token()}", "scopes": ["agents:read"]}


async def _setup_api_key_update(ctx: LiveCtx) -> JsonObject:
    return {"key_id": await _create_api_key(ctx), "name": "Live key renamed"}


async def _setup_api_key_pause(ctx: LiveCtx) -> JsonObject:
    key, _ = await seed_application_key(ctx.headers, policy("byok"))
    return {"key_id": key.key_id, "paused": True, "revision": key.revision}


async def _setup_api_key_rotate(ctx: LiveCtx) -> JsonObject:
    key, _ = await seed_application_key(ctx.headers, policy("byok"))
    return {"key_id": key.key_id, "mode": "immediate", "revision": key.revision}


async def _setup_key_archive(ctx: LiveCtx) -> JsonObject:
    key, _ = await seed_application_key(ctx.headers, policy("byok"))
    response = await ctx.frontend.delete(f"{_API}/api-keys/{key.key_id}", headers=ctx.headers)
    assert response.is_success
    ctx.marker = key.key_id
    return {"limit": 20, "offset": 0}


async def _setup_api_key_history(ctx: LiveCtx) -> JsonObject:
    key, _ = await seed_application_key(ctx.headers, policy("byok"))
    return {"key_id": key.key_id}


async def _setup_api_key_remove(ctx: LiveCtx) -> JsonObject:
    return {"key_id": await _create_api_key(ctx)}


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _desktop_auth_approve_body(ctx: LiveCtx, challenge: str) -> JsonObject:
    return {
        "handoff_state": f"live-state-{ctx.token()}",
        "code_challenge": challenge,
        "device_name": f"Live device {ctx.token()}",
        "callback_port": 18432,
    }


async def _setup_desktop_auth_approve(ctx: LiveCtx) -> JsonObject:
    _, challenge = _pkce_pair()
    return _desktop_auth_approve_body(ctx, challenge)


async def _setup_desktop_auth_exchange(ctx: LiveCtx) -> JsonObject:
    """Каждому транспорту — свой одноразовый код: обмен сжигает handoff."""
    verifier, challenge = _pkce_pair()
    response = await ctx.frontend.post(
        f"{_API}/desktop-auth/approve", headers=ctx.headers, json=_desktop_auth_approve_body(ctx, challenge)
    )
    approved = expect_json(response, ok=(200,), label="desktop_auth_approve")
    return {"handoff_code": approved["handoff_code"], "code_verifier": verifier}


async def _setup_namespaces_list(ctx: LiveCtx) -> JsonObject:
    _ = await _create_namespace(ctx, name=f"0live-ns-{ctx.token()}")
    return {"limit": 200, "offset": 0}


async def _setup_namespace_create(ctx: LiveCtx) -> JsonObject:
    return {"name": f"live-ns-{ctx.token()}", "description": "identity"}


async def _setup_slug_check(ctx: LiveCtx) -> JsonObject:
    return {"slug": f"live-slug-{ctx.unique_id}"}



async def _setup_system_access_grant(ctx: LiveCtx) -> JsonObject:
    company = await _seed_target_company(ctx)
    return {"company_id": company.company_id, "role": "viewer"}


async def _setup_system_access_revoke(ctx: LiveCtx) -> JsonObject:
    company = await _seed_target_company(ctx)
    response = await ctx.frontend.post(
        f"{_API}/companies/{company.company_id}/system-access", headers=ctx.headers, json={"role": "viewer"}
    )
    _ = expect_json(response, ok=(200,), label="system_access_grant")
    return {"company_id": company.company_id}


async def _setup_explorer_by_user(ctx: LiveCtx) -> JsonObject:
    return {"user_id": ctx.principal.user_id}


def _flow_object_key(ctx: LiveCtx, flow_id: str) -> str:
    return AuthzObject.flow(flow_id, company_id=ctx.principal.company_id).object_key


async def _setup_explorer_by_object(ctx: LiveCtx) -> JsonObject:
    return {"object_type": "flow", "object_key": _flow_object_key(ctx, await _create_flow(ctx))}


async def _setup_explorer_why(ctx: LiveCtx) -> JsonObject:
    return {
        "user_id": ctx.principal.user_id,
        "object_type": "flow",
        "object_key": _flow_object_key(ctx, await _create_flow(ctx)),
    }


async def _setup_explorer_revoke(ctx: LiveCtx) -> JsonObject:
    flow_id = await _create_flow(ctx)
    subject_id = f"live-explorer-{ctx.token()}"
    await ctx.frontend_di.authz_service.write(
        [
            AuthzTuple(
                subject=AuthzSubject.user(subject_id),
                relation=AuthzRelation.VIEWER,
                obj=AuthzObject.flow(flow_id, company_id=ctx.principal.company_id),
            )
        ]
    )
    return {
        "object_type": "flow",
        "object_key": _flow_object_key(ctx, flow_id),
        "relation": "viewer",
        "subject_kind": "user",
        "subject_id": subject_id,
    }


async def _setup_plan_change(ctx: LiveCtx) -> JsonObject:
    """Смена на другой тариф: повтор текущего отклоняется как ws_invalid_payload."""
    subscription = await _get(ctx, "/billing/subscription")
    current = str(subscription["plan"])
    return {"plan": "basic" if current != "basic" else "premium"}


async def _setup_balance_grant(ctx: LiveCtx) -> JsonObject:
    company = await _seed_target_company(ctx)
    return {"operation_id": str(uuid.uuid4()), "company_id": company.company_id, "amount": 1.0, "note": "identity"}


async def _setup_company_resolve(ctx: LiveCtx) -> JsonObject:
    return {"q": ctx.principal.company_id}


def _price_catalog_without_tools(catalog: JsonObject) -> JsonObject:
    return {category: prices for category, prices in catalog.items() if category != "tool"}


async def _restore_prices_after_command(ctx: LiveCtx, company_id: str) -> None:
    if ctx.suffix == "ws":
        # A PUT of the effective prices materializes defaults as overrides, even when the totals do not change.
        previous = await BillingResourcePrice.catalog_for_company(company_id)
        _ = ctx.cleanup.push_async_callback(BillingResourcePrice.replace_catalog, company_id, previous)


async def _setup_prices_update(ctx: LiveCtx) -> JsonObject:
    await _restore_prices_after_command(ctx, PLATFORM_PRICE_COMPANY_ID)
    prices = await _get(ctx, "/platform-billing/prices")
    return {"catalog": _price_catalog_without_tools(require_json_object(prices["effective"], "prices.effective"))}


async def _setup_company_id(ctx: LiveCtx) -> JsonObject:
    return {"company_id": ctx.principal.company_id}


async def _setup_settlement_rules_update(ctx: LiveCtx) -> JsonObject:
    rules = await _get(ctx, f"/platform-billing/settlement-rules/{ctx.principal.company_id}")
    return {"company_id": ctx.principal.company_id, "document": require_json_object(rules["document"], "rules")}


async def _setup_company_prices_update(ctx: LiveCtx) -> JsonObject:
    await _restore_prices_after_command(ctx, ctx.principal.company_id)
    prices = await _get(ctx, f"/platform-billing/prices/company/{ctx.principal.company_id}")
    return {
        "company_id": ctx.principal.company_id,
        "catalog": _price_catalog_without_tools(require_json_object(prices["effective"], "prices.effective")),
    }


async def _setup_trace_tree(ctx: LiveCtx) -> JsonObject:
    return {"trace_id": f"{ctx.unique_id}{uuid.uuid4().hex}"[:32]}


async def _seed_catalog_model(ctx: LiveCtx) -> str:
    model_id = f"live/identity-{ctx.unique_id}"
    _ = await AIModelRecord.set(
        AIModelRecord(
            provider="openrouter",
            model_id=model_id,
            capabilities=(AICapability.LLM_CHAT,),
            input_modalities=("text",),
            output_modalities=("text",),
            context_length=262144,
            supported_parameters=("tools",),
            is_free=True,
            free_reason="zero_price_catalog",
            payload={"name": "Live identity model"},
        )
    )
    return model_id


async def _setup_score_upsert(ctx: LiveCtx) -> JsonObject:
    return {
        "provider": "openrouter",
        "model_id": await _seed_catalog_model(ctx),
        "capability": "llm_chat",
        "enabled": True,
        "editorial_prior": 0.0,
        "note": "identity",
    }


async def _setup_score_delete(ctx: LiveCtx) -> JsonObject:
    payload = await _setup_score_upsert(ctx)
    response = await ctx.frontend.put(f"{_API}/platform/llm-model-scores", headers=ctx.headers, json=payload)
    _ = expect_json(response, ok=(200,), label="score_upsert")
    return {"capability": payload["capability"], "provider": payload["provider"], "model_id": payload["model_id"]}


_VOICE_CAPABILITY_PAYLOAD: JsonObject = {"capability": "voice_tts", "provider": "inference"}


async def _setup_capability_remove(ctx: LiveCtx) -> JsonObject:
    response = await ctx.frontend.put(
        f"{_API}/settings/ai-providers/voice_tts", headers=ctx.headers, json={"provider": "inference"}
    )
    _ = expect_json(response, ok=(200,), label="capability_put")
    return {"capability": "voice_tts"}


async def _setup_provider_connection(ctx: LiveCtx) -> JsonObject:
    return {"company_id": ctx.principal.company_id, "action": "save", "provider": "openrouter",
            "api_key": "test-key", "label": ctx.token()}


async def _setup_llm_context_remove(ctx: LiveCtx) -> JsonObject:
    response = await ctx.frontend.put(f"{_API}/settings/ai-providers/llm-context", headers=ctx.headers, json={"mode": "window"})
    _ = expect_json(response, ok=(200,), label="llm_context_put")
    return {}


async def _setup_custom_update(ctx: LiveCtx) -> JsonObject:
    return {"provider_id": await _create_custom_provider(ctx), "label": "Live custom renamed"}


async def _setup_custom_remove(ctx: LiveCtx) -> JsonObject:
    return {"provider_id": await _create_custom_provider(ctx)}


async def _setup_embed_create(ctx: LiveCtx) -> JsonObject:
    return _embed_body(ctx, await _create_flow(ctx))


async def _setup_embed_list(ctx: LiveCtx) -> JsonObject:
    _ = await _create_embed(ctx)
    return {"limit": 200, "offset": 0}


async def _setup_embed_id(ctx: LiveCtx) -> JsonObject:
    created = await _create_embed(ctx)
    return {"embed_id": created["embed_id"]}


async def _setup_embed_update(ctx: LiveCtx) -> JsonObject:
    created = await _create_embed(ctx)
    return {"embed_id": created["embed_id"], "name": "Live embed renamed"}


async def _setup_embed_code(ctx: LiveCtx) -> JsonObject:
    created = await _create_embed(ctx)
    return {"embed_id": created["embed_id"], "public_origin": _PUBLIC_ORIGIN}


async def _seed_deletion_request(ctx: LiveCtx) -> JsonObject:
    email = f"delete-{ctx.token()}@example.test"
    await AccountDeletionRequest.submit(email)
    row = await AccountDeletionRequest.objects.filter(email=email).get_or_none()
    assert row is not None
    ctx.marker = row.request_id
    _ = ctx.cleanup.push_async_callback(AccountDeletionRequest.delete_by_id, row.request_id)
    return {
        "request_id": row.request_id, "resolution": "not_verified", "identity_verified": False,
        "evidence_sha256": "a" * 64, "response_sha256": "b" * 64,
    }


async def _setup_deletion_queue(ctx: LiveCtx) -> JsonObject:
    _ = await _seed_deletion_request(ctx)
    return {"limit": 200}


async def _setup_lead_requests(ctx: LiveCtx) -> JsonObject:
    response = await ctx.frontend.post(
        f"{_API}/leads",
        json={
            "contact_name": f"Live {ctx.token()}",
            "email": f"live-{ctx.unique_id}@test.local",
            "headcount_range": "50_199",
            "interested_products": ["agents"],
        },
    )
    created = expect_json(response, ok=(200,), label="lead_create")
    ctx.marker = str(created["lead_request_id"])
    return {"limit": 200}


_EXT_S3 = "http://127.0.0.1:19003"
_EXT_KEY = "extadmin"
_EXT_SECRET = "extadminsecret"


def _storage_body(*, name: str, bucket: str) -> JsonObject:
    return {
        "name": name,
        "provider": "seaweedfs",
        "endpoint_url": _EXT_S3,
        "region_name": "us-east-1",
        "bucket_name": bucket,
        "path_style": True,
        "access_key_id": _EXT_KEY,
        "secret_access_key": _EXT_SECRET,
    }


async def _setup_storage_probe(ctx: LiveCtx) -> JsonObject:
    _ = ctx
    await ensure_bucket(_EXT_S3, _EXT_KEY, _EXT_SECRET, "ext-a")
    body = _storage_body(name="probe", bucket="ext-a")
    del body["name"]
    return body


async def _setup_storage_create(ctx: LiveCtx) -> JsonObject:
    await ensure_bucket(_EXT_S3, _EXT_KEY, _EXT_SECRET, "ext-a")
    return _storage_body(name=f"live-{ctx.token()}", bucket="ext-a")


async def _create_live_storage(ctx: LiveCtx, *, bucket: str, name: str) -> str:
    await ensure_bucket(_EXT_S3, _EXT_KEY, _EXT_SECRET, bucket)
    row = await CompanyStorageService().create(
        ctx.principal.company_id,
        name=name,
        provider="seaweedfs",
        endpoint_url=_EXT_S3,
        region_name="us-east-1",
        bucket_name=bucket,
        path_style=True,
        access_key_id=_EXT_KEY,
        secret_access_key=_EXT_SECRET,
    )
    return row.storage_id


async def _setup_storage_rotate(ctx: LiveCtx) -> JsonObject:
    storage_id = await _create_live_storage(ctx, bucket="ext-a", name=f"rotate-{ctx.token()}")
    return {
        "storage_id": storage_id,
        "access_key_id": _EXT_KEY,
        "secret_access_key": _EXT_SECRET,
    }


async def _setup_storage_delete(ctx: LiveCtx) -> JsonObject:
    storage_id = await _create_live_storage(ctx, bucket="ext-a", name=f"delete-{ctx.token()}")
    return {"storage_id": storage_id}


async def _setup_storage_route(ctx: LiveCtx) -> JsonObject:
    storage_id = await _create_live_storage(ctx, bucket="ext-a", name=f"route-{ctx.unique_id}")
    return {"storage_id": storage_id, "source_kind": "mail_message"}


async def _setup_storage_migration_start(ctx: LiveCtx) -> JsonObject:
    source = await _create_live_storage(ctx, bucket="ext-a", name=f"src-{ctx.token()}")
    target = await _create_live_storage(ctx, bucket="ext-b", name=f"dst-{ctx.token()}")
    return {"source_storage_id": source, "target_storage_id": target}


async def _setup_storage_migration_get(ctx: LiveCtx) -> JsonObject:
    source = await _create_live_storage(ctx, bucket="ext-a", name=f"src-get-{ctx.unique_id}")
    target = await _create_live_storage(ctx, bucket="ext-b", name=f"dst-get-{ctx.unique_id}")
    migration = await CompanyStorageService().start_migration(
        ctx.principal.company_id,
        source_storage_id=source,
        target_storage_id=target,
    )
    return {"storage_migration_id": migration.storage_migration_id}


async def _release_local_model(api_id: str) -> None:
    # Let the placement owner drop its runtime binding before removing the test row.
    async with asyncio.timeout(45):
        while row := await InferenceModel.by_api_model_id(api_id):
            if row.status in {"failed", "deleted"}:
                _ = await row.delete()
                return
            if row.status != "deleting":
                try:
                    _ = await row.request_status("deleting")
                except ValueError:
                    continue  # The worker advanced this generation.
            await asyncio.sleep(0.25)


def _local_model(action: Literal["list", "create", "remove", "retry", "cancel"]) -> SetupFn:
    async def setup(ctx: LiveCtx) -> JsonObject:
        api_id = f"test-rank-{ctx.token()}"
        source = "fixture/rank"
        if action in {"create", "retry"}:
            _ = ctx.cleanup.push_async_callback(_release_local_model, api_id)
        if action == "create":
            return {"kind": "rerank", "api_model_id": api_id, "hf_model_id": source}
        row = InferenceModel(
            model_id=uuid.uuid4().hex, kind="rerank", api_model_id=api_id, hf_model_id=source,
            status="failed", error="warmup_failed",
        )
        if action == "cancel":
            row.status = "ready"
            row.generation = "active"
            row.error = None
            row.candidate_id = uuid.uuid4().hex
            row.candidate_status = "downloading"
            row.candidate = {"hf_model_id": "fixture/next", "params": {}}
        row = await InferenceModel.objects.create(instance=row)
        if action != "retry":
            _ = ctx.cleanup.push_async_callback(row.delete)
        if action == "list":
            ctx.marker = api_id
            return {}
        if action == "cancel":
            return {"model_id": row.model_id, "candidate_id": row.candidate_id}
        return {"model_id": row.model_id}

    return setup


_CASES: dict[str, OpCase] = {
    "frontend/local_models/list_requested": OpCase(
        RestMirror("GET", _LOCAL_MODELS, "none"), _local_model("list"), True, "marker_row", marker_key="api_model_id",
    ),
    "frontend/local_models/create_requested": OpCase(
        RestMirror("POST", _LOCAL_MODELS, "body"), _local_model("create"), False, volatile=frozenset({"model_id"}),
    ),
    "frontend/local_models/remove_requested": OpCase(
        RestMirror("DELETE", _LOCAL_MODELS + "/{model_id}", "none"), _local_model("remove"), False,
        volatile=frozenset({"model_id"}),
    ),
    "frontend/local_models/retry_requested": OpCase(
        RestMirror("POST", _LOCAL_MODELS + "/{model_id}/retry", "none"), _local_model("retry"), False,
        volatile=frozenset({"model_id"}),
    ),
    "frontend/local_models/cancel_requested": OpCase(
        RestMirror("POST", _LOCAL_MODELS + "/{model_id}/replacements/{candidate_id}/cancel", "none"),
        _local_model("cancel"), False, volatile=frozenset({"model_id"}),
    ),
    "frontend/dashboard/stats_requested": OpCase(
        RestMirror("GET", f"{_API}/dashboard/stats", "none"), empty_payload, True, "succeeded_only"
    ),
    "frontend/provider_balances/list_requested": OpCase(
        RestMirror("GET", f"{_API}/settings/provider-balances", "none"), empty_payload, True, "succeeded_only"
    ),
    "frontend/company_settings/get_requested": OpCase(
        RestMirror("GET", f"{_API}/settings/company", "none"), empty_payload, True, principal="throwaway"
    ),
    "frontend/company_settings/update_requested": OpCase(
        RestMirror("PATCH", f"{_API}/settings/company", "body"),
        _setup_company_settings_update,
        True,
        principal="throwaway",
    ),
    "frontend/team/list_requested": OpCase(
        RestMirror("GET", f"{_API}/team/members", "query"), _setup_team_list, True, "marker_row", marker_key="user_id"
    ),
    "frontend/team/update_requested": OpCase(
        RestMirror("PATCH", f"{_API}/team/members/{{user_id}}", "body_minus_path"),
        _setup_team_update,
        True,
        principal="throwaway",
    ),
    "frontend/team/remove_requested": OpCase(
        RestMirror("DELETE", f"{_API}/team/members/{{user_id}}", "none"),
        _setup_team_remove,
        False,
        principal="throwaway",
        volatile=frozenset({"user_id", "message"}),
    ),
    "frontend/invites/generate_requested": OpCase(
        RestMirror("POST", f"{_API}/invites/generate", "body"), _payload(role="developer"), True, "succeeded_only"
    ),
    "frontend/router_project_activity/load_requested": OpCase(
        RestMirror("GET", f"{_API}/api-keys/project-activity", "query"),
        _payload(project_id="support"), True, principal="throwaway",
    ),
    "frontend/router_project_models/list_requested": OpCase(
        RestMirror("GET", f"{_API}/api-keys/project-models", "query"),
        _payload(limit=200, offset=0), True, principal="throwaway",
    ),
    "frontend/router_project_limits/list_requested": OpCase(
        RestMirror("GET", f"{_API}/api-keys/project-limits", "query"),
        _setup_router_projects,
        True,
        "marker_row",
        principal="throwaway",
        marker_key="project_id",
    ),
    "frontend/router_project_limits/update_requested": OpCase(
        RestMirror("PUT", f"{_API}/api-keys/project-limits", "body"),
        _setup_router_limits,
        False,
        principal="throwaway",
        volatile=frozenset({"project_id"}),
    ),
    "frontend/api_keys/list_requested": OpCase(
        RestMirror("GET", f"{_API}/api-keys", "query"),
        _setup_api_keys_list,
        True,
        "marker_row",
        principal="throwaway",
        marker_key="key_id",
    ),
    "frontend/api_keys/create_requested": OpCase(
        RestMirror("POST", f"{_API}/api-keys", "body"),
        _setup_api_key_create,
        False,
        principal="throwaway",
        volatile=frozenset({"key_id", "secret", "key_prefix"}),
    ),
    "frontend/api_keys/update_requested": OpCase(
        RestMirror("PATCH", f"{_API}/api-keys/{{key_id}}", "body_minus_path"),
        _setup_api_key_update,
        True,
        principal="throwaway",
    ),
    "frontend/api_keys/rotate_requested": OpCase(
        RestMirror("POST", f"{_API}/api-keys/{{key_id}}/rotation", "body_minus_path"),
        _setup_api_key_rotate,
        False,
        principal="throwaway",
        volatile=frozenset({"key_id", "key_prefix", "secret"}),
    ),
    "frontend/api_keys/archive_requested": OpCase(
        RestMirror("GET", f"{_API}/api-keys/archive", "query"), _setup_key_archive,
        True, "marker_row", principal="throwaway", marker_key="key_id",
    ),
    "frontend/api_keys/history_requested": OpCase(
        RestMirror("GET", f"{_API}/api-keys/history", "query"), _setup_api_key_history, True, principal="throwaway",
    ),
    "frontend/api_keys/pause_requested": OpCase(
        RestMirror("PUT", f"{_API}/api-keys/{{key_id}}/pause", "body_minus_path"),
        _setup_api_key_pause,
        False,
        principal="throwaway",
        volatile=frozenset({"key_id", "key_prefix"}),
    ),
    "frontend/api_keys/remove_requested": OpCase(
        RestMirror("DELETE", f"{_API}/api-keys/{{key_id}}", "none"),
        _setup_api_key_remove,
        False,
        principal="throwaway",
        volatile=frozenset({"key_id"}),
    ),
    "frontend/desktop_auth/approve_requested": OpCase(
        RestMirror("POST", f"{_API}/desktop-auth/approve", "body"),
        _setup_desktop_auth_approve,
        True,
        principal="throwaway",
        volatile=frozenset({"handoff_code", "redirect_url"}),
    ),
    "frontend/desktop_auth/exchange_requested": OpCase(
        RestMirror("POST", f"{_API}/desktop-auth/exchange", "body"),
        _setup_desktop_auth_exchange,
        False,
        principal="throwaway",
        volatile=frozenset({"api_key"}),
    ),
    "frontend/namespaces/list_requested": OpCase(
        RestMirror("GET", f"{_API}/namespaces", "query"), _setup_namespaces_list, True, "marker_row"
    ),
    "frontend/namespaces/create_requested": OpCase(
        RestMirror("POST", f"{_API}/namespaces", "body"), _setup_namespace_create, False
    ),
    "frontend/namespaces/personal_requested": OpCase(
        RestMirror("GET", f"{_API}/namespaces/me/personal", "none"), empty_payload, True
    ),
    "frontend/companies/slug_check_requested": OpCase(
        RestMirror("POST", f"{_API}/companies/check-slug", "body"), _setup_slug_check, True
    ),
    "frontend/companies/system_access_grant_requested": OpCase(
        RestMirror("POST", f"{_API}/companies/{{company_id}}/system-access", "body_minus_path"),
        _setup_system_access_grant,
        True,
    ),
    "frontend/companies/system_access_revoke_requested": OpCase(
        RestMirror("DELETE", f"{_API}/companies/{{company_id}}/system-access", "none"),
        _setup_system_access_revoke,
        False,
        volatile=frozenset({"company_id"}),
    ),
    "frontend/authz_explorer/by_user_requested": OpCase(
        RestMirror("GET", f"{_API}/authz/explorer/by-user", "query"), _setup_explorer_by_user, True, "succeeded_only"
    ),
    "frontend/authz_explorer/by_object_requested": OpCase(
        RestMirror("GET", f"{_API}/authz/explorer/by-object", "query"),
        _setup_explorer_by_object,
        True,
        "succeeded_only",
    ),
    "frontend/authz_explorer/why_requested": OpCase(
        RestMirror("GET", f"{_API}/authz/explorer/why", "query"), _setup_explorer_why, True
    ),
    "frontend/authz_explorer/objects_requested": OpCase(
        RestMirror("GET", f"{_API}/authz/explorer/objects", "query"), _payload(q="live", object_type=None), True, "succeeded_only"
    ),
    "frontend/authz_explorer/revoke_requested": OpCase(
        RestMirror("POST", f"{_API}/authz/explorer/revoke", "body"), _setup_explorer_revoke, False
    ),
    "frontend/billing/quotes_requested": OpCase(
        RestMirror("GET", f"{_API}/billing/quotes", "none"), empty_payload, True, principal="throwaway"
    ),
    "frontend/billing/subscription_requested": OpCase(
        RestMirror("GET", f"{_API}/billing/subscription", "none"), empty_payload, True, principal="throwaway"
    ),
    "frontend/billing/usage_requested": OpCase(
        RestMirror("GET", f"{_API}/billing/usage", "none"), empty_payload, True, principal="throwaway"
    ),
    "frontend/billing/plan_change_requested": OpCase(
        RestMirror("PATCH", f"{_API}/billing/plan", "body"),
        _setup_plan_change,
        False,
        "succeeded_only",
        principal="throwaway",
    ),
    "frontend/billing/payment_history_requested": OpCase(
        RestMirror("GET", f"{_API}/billing/history", "query"), empty_payload, True, principal="throwaway"
    ),
    "frontend/platform_billing/companies_overview_requested": OpCase(
        RestMirror("GET", f"{_API}/platform-billing/companies-billing-overview", "query"),
        _payload(limit=50, offset=0),
        True,
        "succeeded_only",
    ),
    "frontend/platform_billing/balance_grant_requested": OpCase(
        RestMirror("POST", f"{_API}/platform-billing/balance-grant", "body"),
        _setup_balance_grant,
        True,
        "succeeded_only",
    ),
    "frontend/platform_billing/company_resolve_requested": OpCase(
        RestMirror("GET", f"{_API}/platform-billing/company-resolve", "query"), _setup_company_resolve, True
    ),
    "frontend/platform_billing/facet_companies_requested": OpCase(
        RestMirror("GET", f"{_API}/platform-billing/facets/billing-companies", "query"),
        _payload(q="sys", limit=20),
        True,
        "succeeded_only",
    ),
    "frontend/platform_billing/prices_requested": OpCase(
        RestMirror("GET", f"{_API}/platform-billing/prices", "none"), empty_payload, True
    ),
    "frontend/platform_billing/prices_update_requested": OpCase(
        RestMirror("PUT", f"{_API}/platform-billing/prices", "body_key", body_key="catalog"),
        _setup_prices_update,
        True,
    ),
    "frontend/platform_billing/default_settlement_rules_requested": OpCase(
        RestMirror("GET", f"{_API}/platform-billing/default-settlement-rules", "none"), empty_payload, True
    ),
    "frontend/platform_billing/settlement_rules_requested": OpCase(
        RestMirror("GET", f"{_API}/platform-billing/settlement-rules/{{company_id}}", "none"), _setup_company_id, True
    ),
    "frontend/platform_billing/settlement_rules_update_requested": OpCase(
        RestMirror("PUT", f"{_API}/platform-billing/settlement-rules/{{company_id}}", "body_key", body_key="document"),
        _setup_settlement_rules_update,
        True,
    ),
    "frontend/platform_billing/company_prices_requested": OpCase(
        RestMirror("GET", f"{_API}/platform-billing/prices/company/{{company_id}}", "none"),
        _setup_company_id,
        True,
        # storage_override — shared Redis state: параллельный company_prices_update
        # на другом xdist-воркере может записать его между WS и REST вызовами.
        volatile=frozenset({"storage_override"}),
    ),
    "frontend/platform_billing/company_prices_update_requested": OpCase(
        RestMirror("PUT", f"{_API}/platform-billing/prices/company/{{company_id}}", "body_key", body_key="catalog"),
        _setup_company_prices_update,
        True,
    ),
    "frontend/platform_billing/facet_usage_types_requested": OpCase(
        RestMirror("GET", f"{_API}/platform-billing/facets/usage-types", "query"),
        _payload(q="ll", limit=20),
        True,
        "succeeded_only",
    ),
    "frontend/platform_billing/facet_resource_names_requested": OpCase(
        RestMirror("GET", f"{_API}/platform-billing/facets/resource-names", "query"),
        _payload(q="gp", limit=20),
        True,
        "succeeded_only",
    ),
    "frontend/platform_billing/usage_report_requested": OpCase(
        RestMirror("GET", f"{_API}/platform-billing/usage-report", "query"),
        _payload(limit=20, offset=0),
        True,
        "succeeded_only",
    ),
    "frontend/platform_tracing/facet_companies_requested": OpCase(
        RestMirror("GET", f"{_API}/platform-tracing/facets/companies", "query"), _payload(q="sys", limit=20), True, "succeeded_only"
    ),
    "frontend/platform_tracing/facet_users_requested": OpCase(
        RestMirror("GET", f"{_API}/platform-tracing/facets/users", "query"), _payload(q="test", limit=20), True, "succeeded_only"
    ),
    "frontend/platform_tracing/facet_services_requested": OpCase(
        RestMirror("GET", f"{_API}/platform-tracing/facets/services", "query"), _payload(q="fr", limit=20), True, "succeeded_only"
    ),
    "frontend/platform_tracing/facet_event_types_requested": OpCase(
        RestMirror("GET", f"{_API}/platform-tracing/facets/event-types", "query"), _payload(q="fl", limit=20), True, "succeeded_only"
    ),
    "frontend/platform_tracing/facet_namespaces_requested": OpCase(
        RestMirror("GET", f"{_API}/platform-tracing/facets/namespaces", "query"), _payload(q="li", limit=20), True, "succeeded_only"
    ),
    "frontend/platform_tracing/facet_operations_requested": OpCase(
        RestMirror("GET", f"{_API}/platform-tracing/facets/operations", "query"), _payload(q="op", limit=20), True, "succeeded_only"
    ),
    "frontend/platform_tracing/spans_requested": OpCase(
        RestMirror("GET", f"{_API}/platform-tracing/spans", "query"), _payload(limit=5), True, "succeeded_only"
    ),
    "frontend/platform_tracing/trace_tree_requested": OpCase(
        RestMirror("GET", f"{_API}/platform-tracing/traces/{{trace_id}}", "none"), _setup_trace_tree, True
    ),
    "frontend/llm_model_scores/list_requested": OpCase(
        RestMirror("GET", f"{_API}/platform/llm-model-scores", "none"), empty_payload, True, "succeeded_only"
    ),
    "frontend/llm_model_scores/upsert_requested": OpCase(
        RestMirror("PUT", f"{_API}/platform/llm-model-scores", "body"),
        _setup_score_upsert,
        True,
        volatile=frozenset({"cache_rescore", "cooldown_seconds", "availability", "error_class", "error_text", "http_status"}),
    ),
    "frontend/llm_model_scores/delete_requested": OpCase(
        RestMirror("DELETE", f"{_API}/platform/llm-model-scores/{{capability}}/{{provider}}/{{model_id}}", "none"),
        _setup_score_delete,
        False,
        volatile=frozenset({"cache_rescore"}),
    ),
    # Обход внешних провайдеров зависит от сети: сверяем границу — не-system компания получает `forbidden`.
    "frontend/llm_model_scores/decide_spend_requested": OpCase(
        RestMirror("PUT", f"{_API}/platform/llm-model-scores/spend", "body"),
        _payload(provider="openrouter", version="0" * 64, confirmation=None),
        True,
        principal="throwaway",
        expect="failed",
    ),
    "frontend/llm_model_scores/refresh_cache_requested": OpCase(
        RestMirror("POST", f"{_API}/platform/llm-model-scores/refresh-cache", "none"),
        empty_payload,
        True,
        principal="throwaway",
        expect="failed",
    ),
    "frontend/llm_model_scores/probe_providers_requested": OpCase(
        RestMirror("POST", f"{_API}/platform/llm-model-scores/probe-providers", "none"),
        empty_payload,
        True,
        principal="throwaway",
        expect="failed",
    ),
    "frontend/ai_providers/snapshot_requested": OpCase(
        RestMirror("GET", f"{_API}/settings/ai-providers", "none"), _payload(public_host=_PUBLIC_HOST), True, principal="throwaway"
    ),
    "frontend/ai_providers/llm_context_update_requested": OpCase(
        RestMirror("PUT", f"{_API}/settings/ai-providers/llm-context", "body"), _payload(mode="window"), True, principal="throwaway"
    ),
    "frontend/ai_providers/llm_context_remove_requested": OpCase(
        RestMirror("DELETE", f"{_API}/settings/ai-providers/llm-context", "none"),
        _setup_llm_context_remove,
        False,
        principal="throwaway",
    ),
    "frontend/ai_providers/connection_change_requested": OpCase(
        RestMirror("PUT", f"{_API}/settings/ai-providers/connections", "body"),
        _setup_provider_connection, False, principal="throwaway",
    ),
    "frontend/ai_providers/network_update_requested": OpCase(
        RestMirror("PUT", f"{_API}/settings/ai-providers/network", "body"),
        _payload(provider="aitunnel", expected=None, mode=None), True, principal="throwaway",
    ),
    "frontend/ai_providers/capability_update_requested": OpCase(
        RestMirror("PUT", f"{_API}/settings/ai-providers/{{capability}}", "body_minus_path"),
        _payload(**_VOICE_CAPABILITY_PAYLOAD),
        True,
        principal="throwaway",
    ),
    "frontend/ai_providers/capability_remove_requested": OpCase(
        RestMirror("DELETE", f"{_API}/settings/ai-providers/{{capability}}", "none"),
        _setup_capability_remove,
        False,
        principal="throwaway",
    ),
    "frontend/ai_providers/custom_create_requested": OpCase(
        RestMirror("POST", f"{_API}/settings/ai-providers/custom", "body"),
        _custom_provider_body,
        False,
        principal="throwaway",
    ),
    "frontend/ai_providers/custom_update_requested": OpCase(
        RestMirror("PATCH", f"{_API}/settings/ai-providers/custom/{{provider_id}}", "body_minus_path"),
        _setup_custom_update,
        True,
        principal="throwaway",
    ),
    "frontend/ai_providers/custom_remove_requested": OpCase(
        RestMirror("DELETE", f"{_API}/settings/ai-providers/custom/{{provider_id}}", "none"),
        _setup_custom_remove,
        False,
        principal="throwaway",
    ),
    "frontend/ai_providers/resolved_requested": OpCase(
        RestMirror("GET", f"{_API}/settings/ai-providers/resolved", "none"), empty_payload, True, principal="throwaway"
    ),
    "frontend/embed_configs/create_requested": OpCase(
        RestMirror("POST", f"{_API}/embed/configs", "body"),
        _setup_embed_create,
        False,
        principal="throwaway",
        volatile=frozenset({"embed_id"}),
    ),
    "frontend/embed_configs/list_requested": OpCase(
        RestMirror("GET", f"{_API}/embed/configs", "query"),
        _setup_embed_list,
        True,
        "marker_row",
        principal="throwaway",
        marker_key="embed_id",
    ),
    "frontend/embed_configs/item_requested": OpCase(
        RestMirror("GET", f"{_API}/embed/configs/{{embed_id}}", "none"), _setup_embed_id, True, principal="throwaway"
    ),
    "frontend/embed_configs/update_requested": OpCase(
        RestMirror("PATCH", f"{_API}/embed/configs/{{embed_id}}", "body_minus_path"),
        _setup_embed_update,
        True,
        principal="throwaway",
    ),
    "frontend/embed_configs/remove_requested": OpCase(
        RestMirror("DELETE", f"{_API}/embed/configs/{{embed_id}}", "none"),
        _setup_embed_id,
        False,
        principal="throwaway",
    ),
    "frontend/embed_configs/code_requested": OpCase(
        RestMirror("GET", f"{_API}/embed/configs/{{embed_id}}/code", "none"), _setup_embed_code, True,         principal="throwaway"
    ),
    "frontend/company_storages/list_requested": OpCase(
        RestMirror("GET", f"{_API}/company-storages", "none"),
        empty_payload,
        True,
        "succeeded_only",
        principal="throwaway",
    ),
    "frontend/company_storages/probe_requested": OpCase(
        RestMirror("POST", f"{_API}/company-storages/probe", "body"),
        _setup_storage_probe,
        True,
        "succeeded_only",
        principal="throwaway",
    ),
    "frontend/company_storages/create_requested": OpCase(
        RestMirror("POST", f"{_API}/company-storages", "body"),
        _setup_storage_create,
        False,
        "succeeded_only",
        principal="throwaway",
    ),
    "frontend/company_storages/rotate_credentials_requested": OpCase(
        RestMirror("POST", f"{_API}/company-storages/rotate", "body"),
        _setup_storage_rotate,
        True,
        "succeeded_only",
        principal="throwaway",
    ),
    "frontend/company_storages/delete_requested": OpCase(
        RestMirror("POST", f"{_API}/company-storages/delete", "body"),
        _setup_storage_delete,
        False,
        "succeeded_only",
        principal="throwaway",
    ),
    "frontend/company_storage_routes/set_requested": OpCase(
        RestMirror("POST", f"{_API}/company-storages/routes", "body"),
        _setup_storage_route,
        True,
        principal="throwaway",
        volatile=frozenset({"updated_at"}),
    ),
    "frontend/company_storage_migrations/start_requested": OpCase(
        RestMirror("POST", f"{_API}/company-storages/migrations", "body"),
        _setup_storage_migration_start,
        False,
        "succeeded_only",
        principal="throwaway",
    ),
    "frontend/company_storage_migrations/get_requested": OpCase(
        RestMirror("POST", f"{_API}/company-storages/migrations/get", "body"),
        _setup_storage_migration_get,
        True,
        "succeeded_only",
        principal="throwaway",
    ),
    "frontend/badges/list_requested": OpCase(
        RestMirror("GET", f"{_API}/team/badges", "query"),
        _setup_badges_list,
        True,
        "marker_row",
        principal="throwaway",
        marker_key="badge_id",
    ),
    "frontend/badges/bind_requested": OpCase(
        RestMirror("POST", f"{_API}/team/badges", "body"),
        _setup_badges_bind,
        False,
        principal="throwaway",
        volatile=frozenset({"badge_id"}),
    ),
    "frontend/badges/unbind_requested": OpCase(
        RestMirror("DELETE", f"{_API}/team/badges/{{badge_id}}", "none"),
        _setup_badges_unbind,
        False,
        principal="throwaway",
        volatile=frozenset({"badge_id"}),
    ),
    "frontend/deletion_requests/list_requested": OpCase(
        RestMirror("GET", f"{_API}/deletion-requests", "query", statuses=(200,)),
        _setup_deletion_queue, True, "marker_row", marker_key="request_id",
    ),
    "frontend/deletion_requests/close_requested": OpCase(
        RestMirror("POST", f"{_API}/deletion-requests/close", "body", statuses=(204,)),
        _seed_deletion_request, False,
    ),
    "frontend/lead_requests/list_requested": OpCase(
        RestMirror("GET", f"{_API}/lead-requests", "query"),
        _setup_lead_requests,
        True,
        "marker_row",
        marker_key="lead_request_id",
    ),
}


# --- runner -----------------------------------------------------------------------------


_normalize = CommandResult(_VOLATILE_KEYS, _TRANSPORT_MARKER, "-x-").normalize


def _query_value(value: JsonValue) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (str, int, float)):
        return str(value)
    raise AssertionError(f"query param must be scalar, got {type(value).__name__}")


def _error_identity(payload: JsonObject) -> tuple[JsonValue, JsonValue]:
    return payload.get("error_code"), payload.get("error_detail")


async def _rest_command(
    *, client: AsyncClient, principal: Principal, rest: RestMirror, payload: JsonObject, expect_error: bool = False
) -> JsonObject:
    path_params = {key: _query_value(payload[key]) for m in _PATH_PLACEHOLDER.finditer(rest.url) if (key := m.group(1))}
    url = rest.url.format(**path_params)
    json_body: JsonValue | None = None
    query: dict[str, str] | None = None
    if rest.strategy == "body":
        json_body = {k: v for k, v in payload.items() if k not in rest.drop}
    elif rest.strategy == "body_minus_path":
        json_body = {k: v for k, v in payload.items() if k not in path_params and k not in rest.drop}
    elif rest.strategy == "body_key":
        if rest.body_key is None:
            raise AssertionError("body_key strategy requires body_key")
        json_body = payload[rest.body_key]
    elif rest.strategy == "query":
        query = {k: _query_value(v) for k, v in payload.items() if k not in path_params and v is not None}
    # REST derives public URLs from Host. WS receives the same origin in its payload.
    headers = {**principal.headers, "Host": _PUBLIC_HOST}
    response = await client.request(rest.method, url, headers=headers, json=json_body, params=query)
    if expect_error:
        assert response.status_code >= 400, f"REST {rest.method} {url} ожидал ошибку, получил {response.status_code}"
        return parse_json_object(response.content)
    return expect_json(response, ok=rest.statuses, label=f"REST {rest.method} {url}")


def test_acceptance_requires_original_http_session() -> None:
    assert "frontend/companies/create_requested" not in FRONTEND_OPERATIONS
    assert "frontend/billing/topup_requested" not in FRONTEND_OPERATIONS
    assert not any(key.startswith("frontend/agreements/") for key in FRONTEND_OPERATIONS)


def test_every_frontend_operation_has_live_case() -> None:
    missing = sorted(set(FRONTEND_OPERATIONS) - set(_CASES))
    extra = sorted(set(_CASES) - set(FRONTEND_OPERATIONS))
    assert not missing, f"нет live-кейса для {missing}"
    assert not extra, f"лишние live-кейсы {extra}"


@pytest.mark.asyncio
@pytest.mark.timeout(180)
@pytest.mark.parametrize("canonical_type", sorted(_CASES))
async def test_frontend_op_ws_rest_identical(
    canonical_type: str,
    command_cleanup: AsyncExitStack,
    system_commands: CommandSession,
    frontend_service: None,
    flows_service: None,
    realtime_service: None,
    frontend_client_http: AsyncClient,
    flows_client_http: AsyncClient,
    frontend_di: FrontendDi,
    unique_id: str,
) -> None:
    _ = frontend_service, flows_service, realtime_service
    case = _CASES[canonical_type]
    session = system_commands
    if case.principal == "throwaway":
        owner = await seed_principal(frontend_di, unique_id=unique_id)
        session = CommandSession(owner, system_commands.clients)
    principal = session.principal

    def make_ctx(suffix: str) -> LiveCtx:
        return LiveCtx(
            frontend=frontend_client_http,
            flows=flows_client_http,
            frontend_di=frontend_di,
            principal=principal,
            unique_id=unique_id,
            suffix=suffix,
            cleanup=command_cleanup,
        )

    ws_ctx = make_ctx("ws")
    ws_payload = await case.setup(ws_ctx)
    ws_event = await session.send(canonical_type=canonical_type, payload=ws_payload, timeout_sec=60.0)
    ws_result = event_payload(ws_event)
    if case.expect == "failed":
        assert str(ws_event["type"]).endswith("_failed"), f"WS {canonical_type} ожидал _failed, получил {ws_event['type']}"
        rest_error = await _rest_command(
            client=frontend_client_http, principal=principal, rest=case.rest, payload=ws_payload, expect_error=True
        )
        assert _error_identity(ws_result) == _error_identity(rest_error), (
            f"WS != REST failure для {canonical_type}\nWS: {ws_result}\nREST: {rest_error}"
        )
        return
    assert str(ws_event["type"]).endswith("_succeeded"), (
        f"WS {canonical_type} вернул {ws_event['type']}: {ws_event.get('payload')}"
    )
    if case.same_resource:
        rest_payload = ws_payload
        rest_marker = ws_ctx.marker
    else:
        rest_ctx = make_ctx("rest")
        rest_payload = await case.setup(rest_ctx)
        rest_marker = rest_ctx.marker
    rest_result = await _rest_command(
        client=frontend_client_http, principal=principal, rest=case.rest, payload=rest_payload
    )
    if canonical_type.startswith("frontend/local_models/") and not case.same_resource:
        for payload, result in ((ws_payload, ws_result), (rest_payload, rest_result)):
            model_id = result["model_id"]
            assert isinstance(model_id, str) and model_id
            row = await InferenceModel.require(model_id)
            if "model_id" in payload:
                assert model_id == payload["model_id"]
            else:
                assert row.api_model_id == result["api_model_id"] == payload["api_model_id"]
            if canonical_type == "frontend/local_models/remove_requested":
                assert row.status in {"deleting", "deleted"}
            elif canonical_type == "frontend/local_models/cancel_requested":
                assert result["candidate_id"] is None and row.candidate is None
                assert row.generation == result["generation"] == "active"
            else:
                assert result["status"] == "pending" and result["error"] is None
    if canonical_type == "frontend/deletion_requests/close_requested":
        for marker in (ws_ctx.marker, rest_marker):
            assert marker and await AccountDeletionRequest.get(marker) is None
    if case.compare == "succeeded_only":
        return
    if case.compare == "marker_row":
        if rest_marker is None:
            raise AssertionError("marker_row compare requires marker")
        ws_result = row_by_marker(ws_result, case.marker_key, rest_marker)
        rest_result = row_by_marker(rest_result, case.marker_key, rest_marker)
    if canonical_type in {
        "frontend/api_keys/create_requested",
        "frontend/api_keys/update_requested",
        "frontend/api_keys/pause_requested",
        "frontend/api_keys/rotate_requested",
        "frontend/api_keys/list_requested",
    }:
        # Каждая команда проверяется по своей строке до исключения volatile-полей.
        for result in (ws_result, rest_result):
            key_id = result["key_id"]
            assert isinstance(key_id, str)
            row = await ApiKeyRecord.get(key_id)
            assert row is not None
            assert result["created_at"] == format_instant(row.created_at)
            assert result["last_used"] == (format_instant(row.last_used) if row.last_used else None)
            assert result["paused"] == row.paused and result["revision"] == row.revision
            if canonical_type == "frontend/api_keys/pause_requested":
                assert row.paused and row.revision == 1
            assert not {"key_hash", "previous_hash"}.intersection(result)
            assert ("secret" in result) == (canonical_type in {
                "frontend/api_keys/create_requested", "frontend/api_keys/rotate_requested",
            })
    assert _normalize(ws_result, case.volatile) == _normalize(rest_result, case.volatile), (
        f"WS != REST для {canonical_type}\nWS: {ws_result}\nREST: {rest_result}"
    )
