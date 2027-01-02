"""The same chat pipeline for paid and customer-owned workflow routes."""

import asyncio
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import httpx2
import pytest
from pydantic import SecretStr

from apps.flows.di import FlowsDi
from apps.frontend.di import FrontendDi
from apps.frontend.services.router_catalog import refresh_catalogs
from core.ai.company_settings.schema import CompanyAIProviders
from core.ai.free_pool import PLATFORM_FREE_MODEL_SOURCE
from core.ai.llm_config import router_connection_id
from core.ai.models import AIModelRecord, ResolvedAIModel
from core.ai.platform_config import require_ai_platform
from core.ai.providers import AICapability
from core.ai.resolver import resolve_ai_model
from core.ai.router_control import RouterControl
from core.ai.router_flow import FlowTurn, ProxyScope, ProxyTurn, RouterTurn
from core.ai.router_publication import RoutePublisher
from core.ai.router_routes import (
    FlowPoolGrant,
    PublicFlowGrant,
    RouterDeployment,
    RouterTarget,
    resolve_connection,
)
from core.authz.company_grants import CompanyGrants
from core.capabilities import tokens
from core.clients.image_gen import ImageGenClient, ImageGenSpec
from core.clients.llm.billing import LLMClientBilling
from core.clients.llm.candidate_cooldown import CandidateCooldownStore
from core.clients.llm.client import LLMClient
from core.clients.redis_client import RedisClient
from core.config.models import (
    CailaProviderConfig,
    GoogleLLMProviderConfig,
    ImageGenConfig,
    LLMConfig,
    OpenRouterProviderConfig,
)
from core.files.object_store.principals import SystemPrincipal
from core.identity.embed_sessions import public_embed_execution
from core.internal_context_headers import (
    HEADER_PUBLICATION,
    HEADER_USER_ID,
    build_internal_context_headers,
    parse_internal_context_headers,
)
from core.models.billing_models import TariffPlan, UsageRecord
from core.models.billing_resource_price import BillingResourcePrice
from core.models.embed_models import EmbedConfig, EmbedStatus
from core.models.exchange_rate import ExchangeRate
from core.models.identity_models import Company
from core.models.router_operation import RouterOperation
from core.types import JsonObject, parse_json_object
from core.utils.time import utcnow
from core.utils.tokens import get_token_service
from tests.fixtures.auth import seed_principal
from tests.fixtures.financial import fund_test_company
from tests.fixtures.messages import text_message
from tests.fixtures.platform_redis_stores import FreeCatalog
from tests.fixtures.router_billing import service
from tests.router.application import CUSTOM, application_access, attach_chat_provider
from tests.router.client import Router, published_identity, running_router, wait_publication_ready
from tests.router.free import setup_pool
from tests.router.media import PNG


def test_workflow_lookup_requires_the_authorized_payer() -> None:
    managed = RouterTarget(
        company_id="cmp", project_id="office", user_id="owner", flow_id="agent",
        model_id="upstream", methods=["chat/completions"], revision="first",
        provider="openrouter", provider_model="upstream", endpoint="https://openrouter.ai/api/v1",
        egress="direct", maximum_usd=Decimal("0.01"),
    )
    byok = RouterTarget.model_validate({**managed.model_dump(), "byok_task": AICapability.LLM_CHAT, "maximum_usd": None})
    images = RouterTarget.model_validate({
        **byok.model_dump(), "byok_task": "image_gen", "methods": ["images/generations"],
    })
    deployment = RouterDeployment(service_token=SecretStr("x" * 32), network="test", routes=[managed, byok, images])
    for target in (managed, byok, images):
        assert deployment.flow_routes(
            "cmp", "owner", "agent", target.cost_origin, "openrouter", "upstream", target.methods[0],
        ) == (target,)
    assert not deployment.flow_routes("cmp", "owner", "agent", "platform", "openrouter", "upstream", "images/generations")
    llm = LLMConfig(openrouter=OpenRouterProviderConfig(api_key="platform-key", base_url=managed.endpoint))
    platform = router_connection_id("openrouter", "platform-key")
    assert resolve_connection(managed, CompanyAIProviders(), llm, connection=platform)
    assert resolve_connection(byok, CompanyAIProviders(), llm, connection=platform) is None
    with pytest.raises(ValueError, match="Ambiguous Router workflow grant"):
        _ = RouterDeployment(service_token=deployment.service_token, network="test", routes=[byok, byok])
    with pytest.raises(ValueError, match="Invalid built-in BYOK task"):
        _ = RouterTarget.model_validate({**images.model_dump(), "byok_task": "llm_chat"})
    with pytest.raises(ValueError, match="built-in Caila"):
        _ = RouterTarget.model_validate({
            **managed.model_dump(), "provider": "custom:lab", "maximum_usd": None, "custom_adapter": "caila",
        })


def test_company_connections_disambiguate_identical_provider_model_and_key() -> None:
    endpoint = "https://openrouter.ai/api/v1"
    override = {"provider": "openrouter", "model": "same", "base_url": endpoint, "api_key_encrypted": "sealed"}
    providers = CompanyAIProviders.model_validate({"llm_chat": override, "llm_codegen": override})
    tasks = (AICapability.LLM_CHAT, AICapability.LLM_CODEGEN)
    targets = [
        RouterTarget(
            company_id="cmp", project_id="office", user_id="owner", flow_id="agent", model_id="same",
            methods=["chat/completions"], revision="first", byok_task=task, provider="openrouter",
            provider_model="same", endpoint=endpoint, egress="direct",
        )
        for task in tasks
    ]
    deployment = RouterDeployment(service_token=SecretStr("x" * 32), network="test", routes=targets)
    group = deployment.flow_routes("cmp", "owner", "agent", "company", "openrouter", "same", "chat/completions")
    for task, expected in zip(tasks, targets, strict=True):
        selection = resolve_ai_model(task, providers=providers)
        assert selection and selection.connection_id and selection.api_key is None
        matches = [t for t in group if resolve_connection(t, providers, LLMConfig(), connection=selection.connection_id)]
        assert matches == [expected]


@pytest.mark.parametrize("scope", [
    None,
    ProxyScope(kind="office_editor", namespace="docs", resource_id="office"),
    ProxyScope(kind="execution", namespace="docs", resource_id="office"),
    ProxyScope(kind="evaluation", namespace="docs", resource_id="office"),
    ProxyScope(kind="sandbox_codegen", namespace="docs", resource_id="office"),
    ProxyScope(kind="text_transform", namespace="docs", resource_id="office"),
    ProxyScope(kind="image_transform", namespace="docs", resource_id="office"),
    ProxyScope(kind="note_markdown", namespace="docs", resource_id="notes"),
    ProxyScope(kind="file_vision", namespace="docs", resource_id="read_file"),
])
@pytest.mark.parametrize(("mode", "provider"), [
    ("managed", "openrouter"), ("builtin", "openrouter"), ("builtin", "caila"), ("custom", "custom:lab"),
])
async def test_workflow_payer_and_receipt(
    scope: ProxyScope | None, mode: str, provider: str, frontend_client: httpx2.AsyncClient,
    frontend_di: FrontendDi, usd_rub_rate: ExchangeRate,
    admission_gateway: tuple[str, RoutePublisher | None], publication_release: str,
    router_control_url: Router, control: RouterControl, monkeypatch: pytest.MonkeyPatch,
    platform_redis_client: RedisClient, unique_id: str,
) -> None:
    assert usd_rub_rate.rate == 80
    origin, sends, _ = router_control_url
    principal = await seed_principal(frontend_di, unique_id=unique_id)
    managed = mode == "managed"
    builtin = mode == "builtin"
    initial = 10 if managed else 0
    _ = await Company.objects.filter(company_id=principal.company_id).update(
        tariff_plan=TariffPlan.BASIC, monthly_budget=0,
    )
    await fund_test_company(principal.company_id, initial)
    target = RouterTarget(
        company_id=principal.company_id, project_id="office", user_id=principal.user_id,
        flow_id="office" if scope is None else None, proxy_scope=scope,
        model_id="upstream", methods=["chat/completions"], revision="first",
        provider=provider, provider_model="upstream",
        byok_task=AICapability.LLM_CHAT if builtin else None,
        endpoint=origin + "/v1", egress="direct", maximum_usd=Decimal("0.01") if managed else None,
    )
    access = application_access(target, frontend_di, control)
    application_url, access.publisher = admission_gateway
    access.catalog_revision = publication_release
    if provider == "caila":
        assert target.adapter == "caila"
        access.llm.caila = CailaProviderConfig(base_url=target.endpoint)
    else:
        access.llm.openrouter = OpenRouterProviderConfig(api_key="provider-key", base_url=target.endpoint)

    async def save_builtin() -> None:
        url = "/frontend/api/settings/ai-providers"
        company = await Company.get(principal.company_id)
        assert company
        profile = CompanyAIProviders.from_metadata(company.metadata)
        binding = profile.llm_chat
        ref = binding.connection_ref if binding else None
        change: JsonObject = {
            "provider": target.provider, "company_id": principal.company_id, "action": "save",
            "label": "Office", "api_key": "client-key",
        }
        if ref:
            change.update(ref=ref, expected=profile.connections[ref].version)
        else:
            change["base_url"] = target.endpoint
        response = await frontend_client.put(f"{url}/connections", headers=principal.headers, json=change)
        assert response.status_code == 200 and "client-key" not in response.text
        if ref:
            return  # Rotating the shared key must invalidate the old turn without rebinding the task.
        company = await Company.get(principal.company_id)
        assert company
        connections = CompanyAIProviders.from_metadata(company.metadata).connections
        ref, = (key for key, row in connections.items() if row.label == "Office")
        response = await frontend_client.put(f"{url}/llm_chat", headers=principal.headers, json={
            "provider": target.provider, "model": target.provider_model, "connection_ref": ref,
        })
        assert response.status_code == 200

    if builtin:
        await save_builtin()
        sibling = RouterTarget.model_validate({**target.model_dump(), "byok_task": "llm_codegen"})
        access.deployment = RouterDeployment(
            service_token=access.deployment.service_token, network="test", routes=[sibling, target],
        )
    elif not managed:
        await attach_chat_provider(frontend_client, principal.headers, target)
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    async def selected_connection() -> str:
        if managed:
            return router_connection_id(target.provider, "provider-key")
        company = await Company.get(principal.company_id)
        assert company is not None
        providers = CompanyAIProviders.from_metadata(company.metadata)
        if builtin:
            resolved = resolve_ai_model(AICapability.LLM_CHAT, providers=providers)
            assert resolved and resolved.connection_id and resolved.api_key is None and resolved.cost_origin == "company"
            return resolved.connection_id
        custom = providers.find_custom("lab")
        return router_connection_id(target.provider, custom.api_key_encrypted)

    async def selected_client() -> LLMClient:
        return LLMClient(
            model=target.model_id, connection_id=await selected_connection(), base_url=target.endpoint,
            llm_provider=target.runtime_provider, cooldowns=CandidateCooldownStore(platform_redis_client),
            billing=LLMClientBilling(cost_origin=target.cost_origin),
        )

    client = await selected_client()
    scheduled = FlowTurn(
        url=application_url, company_id=principal.company_id, initiator=principal.user_id,
        executor=principal.user_id, flow_id="office", branch_id="main", session_id="office:ctx",
        task_id="task", context_id="ctx", execution_branch="run", schedule=1,
        node_id="chat", activity_id="first", iteration=1, purpose="chat",
    )

    proxy = ProxyTurn(
        url=application_url, company_id=principal.company_id, initiator=principal.user_id,
        scope=scope or ProxyScope(kind="office_editor", namespace="docs", resource_id="office"),
        request_digest="a" * 64,
    )
    first = scheduled if scope is None else proxy
    assert not access.deployment.projects_for(principal.company_id, principal.user_id)

    async def send(turn: RouterTurn) -> None:
        events = [event async for event in client.stream(
            [text_message("question")], flow_turn=turn,
        )]
        assert len(events) > 1

    async def compete() -> int:
        try:
            await send(first)
        except httpx2.HTTPStatusError as exc:
            return exc.response.status_code
        return 200

    if access.publisher is None:
        with monkeypatch.context() as clock_patch:
            lock = CompanyGrants.lock
            reached = False

            async def expire_under_lock(grants: CompanyGrants) -> None:
                nonlocal reached
                await lock(grants)
                reached = True
                after_expiry = tokens.execution_token_exp(600)
                clock_patch.setattr(tokens, "time", SimpleNamespace(time=lambda: after_expiry))

            clock_patch.setattr(CompanyGrants, "lock", expire_under_lock)
            assert await compete() == 403 and reached
            assert not sends
            assert not await RouterOperation.objects.filter(company_id=principal.company_id).exists()
    else:
        assert await compete() == 403
        assert await access.publish_turn(target)
        assert not await access.publish_turn(target)

    since = utcnow()
    if scope is None:
        if managed and access.publisher:
            client = LLMClient(
                model=target.model_id, connection_id=router_connection_id(target.provider, "rotated"),
                base_url=target.endpoint, llm_provider=target.runtime_provider,
                cooldowns=CandidateCooldownStore(platform_redis_client), billing=LLMClientBilling(cost_origin=target.cost_origin),
            )
        elif managed:
            access.llm.openrouter = OpenRouterProviderConfig(api_key="rotated", base_url=target.endpoint)
        elif builtin:
            await save_builtin()
        else:
            # Even saving the same key produces a new encrypted connection generation.
            changed = await frontend_client.patch(
                f"{CUSTOM}/lab", headers=principal.headers, json={"api_key": "client-key"},
            )
            assert changed.status_code == 200
        async with principal.context():
            assert await compete() == 403
        assert sends == []
        assert not await UsageRecord.list_unordered_since(principal.company_id, since)
        company = await Company.get(principal.company_id)
        assert company is not None and company.balance == initial
        if managed:
            access.llm.openrouter = OpenRouterProviderConfig(api_key="provider-key", base_url=target.endpoint)
        elif access.publisher:
            assert await access.publish_turn(target)
        client = await selected_client()
    async with principal.context():
        attempts = await asyncio.gather(*(compete() for _ in range(6)))
        assert sorted(attempts) == [200, 409, 409, 409, 409, 409]
        with pytest.raises(httpx2.HTTPStatusError) as repeated:
            await send(first)
        assert repeated.value.response.status_code == 409
        forbidden: list[RouterTurn] = [
            proxy if scope is None else scheduled,
            replace(scheduled, flow_id="other", session_id="other:ctx"),
        ]
        if scope is not None:
            for change in (
                {"kind": "execution" if scope.kind == "office_editor" else "office_editor"},
                {"resource_id": "other"}, {"namespace": "other"},
            ):
                forbidden.append(replace(proxy, scope=scope.model_copy(update=change)))
        for wrong in forbidden:
            with pytest.raises(httpx2.HTTPStatusError) as denied:
                await send(wrong)
            assert denied.value.response.status_code == 403
        request: JsonObject = {"model": "upstream", "stream": True, "messages": [{"role": "user", "content": "hello"}]}
        assert client.connection_id
        _, headers = first.authorize(
            request, provider=client.llm_provider, model=client.model, source="explicit",
            cost_origin=target.cost_origin, connection=client.connection_id, attempt=0, endpoint=target.endpoint,
        )
        request["messages"] = [{"role": "user", "content": "changed"}]
        async with httpx2.AsyncClient(trust_env=False) as http:
            altered = await http.post(application_url + "/chat/completions", headers=headers, json=request)
            assert altered.status_code == 401
    assert sends == ["Bearer provider-key" if managed else "Bearer client-key"]
    rows = await UsageRecord.list_unordered_since(principal.company_id, since)
    assert len(rows) == 1
    row = rows[0]
    assert row.span_id and row.rule_id == "router:inference" and row.metadata["cost_origin"] == target.cost_origin
    operation = await RouterOperation.get(row.span_id)
    assert operation and operation.usage_id == row.usage_id
    assert operation.principal_id.startswith((scope.kind if scope else "flows") + ":")
    assert operation.held_rub == 0 and operation.charged_rub == (Decimal("0.0001") if managed else 0)
    company = await Company.get(principal.company_id)
    assert company and company.balance == (Decimal("9.9999") if managed else 0)


@pytest.mark.parametrize("mode", ["managed", "native", "builtin", "native_byok"])
async def test_signed_images_require_correct_method_and_persist_once(
    mode: str, di: FlowsDi, frontend_di: FrontendDi, usd_rub_rate: ExchangeRate,
    admission_gateway: tuple[str, RoutePublisher | None], publication_release: str,
    frontend_client: httpx2.AsyncClient,
    router_control_url: Router, control: RouterControl, monkeypatch: pytest.MonkeyPatch, unique_id: str,
) -> None:
    assert usd_rub_rate.rate == 80
    origin, sends, _ = router_control_url
    principal = await seed_principal(frontend_di, unique_id=unique_id)
    _ = await Company.objects.filter(company_id=principal.company_id).update(
        tariff_plan=TariffPlan.BASIC, monthly_budget=0,
    )
    await fund_test_company(principal.company_id, 10)
    native, builtin = mode in ("native", "native_byok"), mode in ("builtin", "native_byok")
    item = AIModelRecord(provider="google" if native else "openrouter", model_id=f"image-{unique_id}",
                         capabilities=(AICapability.IMAGE_GEN,))
    target = RouterTarget(
        company_id=principal.company_id, project_id="media", user_id=principal.user_id, flow_id="art",
        model_id=item.model_id, methods=["generateContent" if native else "images/generations"], revision="images",
        provider=item.provider, provider_model=item.model_id, endpoint=origin + ("/v1beta" if native else "/v1"), egress="direct",
        byok_task=AICapability.IMAGE_GEN if builtin else None,
        maximum_usd=Decimal("0.02") if mode == "managed" else None, maximum_token_rub=Decimal(1) if mode == "native" else None,
    )
    access = application_access(target, frontend_di, control)
    application_url, access.publisher = admission_gateway
    access.catalog_revision = publication_release
    if native and builtin:
        edit_target = RouterTarget.model_validate({**target.model_dump(), "byok_task": "image_edit"})
        access.deployment = RouterDeployment(
            service_token=access.deployment.service_token, network="test", routes=[target, edit_target],
        )
        # No platform Google credentials or image tariff are needed with company connections.
        access.llm.google = None
        monkeypatch.setattr(require_ai_platform().llm, "google", None)
    elif native:
        await BillingResourcePrice.replace_catalog(principal.company_id, {"llm": {"*": 0.001}})
        access.llm.google = GoogleLLMProviderConfig(api_key="provider-key", native_base_url=target.endpoint)
        monkeypatch.setattr(require_ai_platform().llm, "google", access.llm.google)
    else:
        access.llm.openrouter = OpenRouterProviderConfig(api_key="provider-key", base_url=target.endpoint)
        monkeypatch.setattr(require_ai_platform().llm, "openrouter", access.llm.openrouter)
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    turn = FlowTurn(
        url=application_url, company_id=principal.company_id, initiator=principal.user_id,
        executor=principal.user_id, flow_id="art", branch_id="main", session_id="art:ctx",
        task_id="task", context_id="ctx", execution_branch="run", schedule=1,
        node_id="image", activity_id="first", iteration=1, purpose="image",
    )
    client = ImageGenClient(di.llm_runtime, ImageGenConfig(enabled=True, model=item.ai_model_id, timeout=15))
    if builtin:
        saved = await frontend_client.put("/frontend/api/settings/ai-providers/image_gen", headers=principal.headers, json={
            "provider": item.provider, "model": item.model_id, "base_url": target.endpoint, "api_key": "image-key",
        })
        assert saved.status_code == 200
        owner = await Company.get(principal.company_id)
        assert owner is not None
        resolved = resolve_ai_model(AICapability.IMAGE_GEN, providers=CompanyAIProviders.from_metadata(owner.metadata))
        assert resolved and resolved.connection_id and resolved.cost_origin == "company" and resolved.api_key is None
    else:
        resolved = ResolvedAIModel(
            capability=AICapability.IMAGE_GEN, provider=item.provider, model=item.model_id, base_url=target.endpoint,
        )
    item.payload["image_parameters"] = {"size": {"type": "boolean"}}
    spec = (ImageGenSpec(prompt="landscape", count=2) if native
            else ImageGenSpec(prompt="signed landscape", size="1024x1024"))
    try:
        _ = await AIModelRecord.set(item)
        if access.publisher:
            assert await access.publish_turn(target)
        async with principal.context():
            with pytest.raises(httpx2.HTTPStatusError) as denied:
                _ = await client.generate(spec, turn=replace(turn, purpose="chat"), resolved=resolved)
            assert denied.value.response.status_code == 403 and not sends
            generated = await client.generate(spec, turn=turn, resolved=resolved)
            assert len(generated.file_ids) == spec.count
            if native:
                assert generated.text == "caption"
            record = await di.files_service.get(generated.file_ids[0])
            try:
                assert record.content_type == "image/png"
                assert await di.files_service.read_bytes(record, SystemPrincipal(company_id=principal.company_id)) == PNG
                with pytest.raises(httpx2.HTTPStatusError) as repeated:
                    _ = await client.generate(spec, turn=turn, resolved=resolved)
                assert repeated.value.response.status_code == 409
                if native:
                    edit = ImageGenSpec(prompt="landscape", references=(record.file_id,))
                    editing = resolved.model_copy(update={"capability": AICapability.IMAGE_EDIT})
                    next_turn = replace(turn, iteration=2)
                    with pytest.raises(ValueError, match="reference file not found"):
                        _ = await client.edit(edit, turn=replace(next_turn, company_id="another"), resolved=editing)
                    assert sends == ["image-key" if builtin else "provider-key"] * 2
                    with pytest.raises(httpx2.HTTPStatusError) as blocked:
                        _ = await client.edit(edit, turn=next_turn, resolved=editing)
                    assert blocked.value.response.status_code == 403
                    item.capabilities += (AICapability.IMAGE_EDIT,)
                    _ = await AIModelRecord.set(item)
                    if builtin:
                        # An edit cannot reuse the signed generation key, even with the same model and URL.
                        with pytest.raises(httpx2.HTTPStatusError) as wrong_task:
                            _ = await client.edit(edit, turn=next_turn, resolved=editing)
                        assert wrong_task.value.response.status_code == 403 and len(sends) == 2
                        saved = await frontend_client.put(
                            "/frontend/api/settings/ai-providers/image_edit", headers=principal.headers,
                            json={"provider": "google", "model": item.model_id, "base_url": target.endpoint, "api_key": "edit-key"},
                        )
                        assert saved.status_code == 200
                        owner = await Company.get(principal.company_id)
                        assert owner
                        editing = resolve_ai_model(
                            AICapability.IMAGE_EDIT, providers=CompanyAIProviders.from_metadata(owner.metadata),
                        )
                        assert editing and editing.connection_id != resolved.connection_id
                    if access.publisher:
                        assert await refresh_catalogs(access) >= 1
                    edited = await client.edit(edit, turn=next_turn, resolved=editing)
                    assert edited.text == "caption"
                    _ = await di.files_service.delete(edited.file_ids[0])
            finally:
                for file_id in generated.file_ids:
                    _ = await di.files_service.delete(file_id)
        company = await Company.get(principal.company_id)
        assert company
        if builtin:
            assert sends == (["image-key", "image-key", "edit-key"] if native else ["Bearer image-key"])
            assert company.balance == 10
        else:
            assert sends == (["provider-key"] * 3 if native else ["Bearer provider-key"])
            assert company.balance == Decimal("9.991" if native else "8.77")
    finally:
        _ = await AIModelRecord.delete_by_id(item.ai_model_id)


@pytest.mark.parametrize("admission_gateway", ["control", "isolated"], indirect=True)
@pytest.mark.parametrize("free", [False, True], ids=["managed", "free"])
async def test_guest_requires_live_publication_and_exact_workflow_grant(
    frontend_client: httpx2.AsyncClient, frontend_di: FrontendDi, usd_rub_rate: ExchangeRate,
    admission_gateway: tuple[str, RoutePublisher | None], publication_release: str,
    router_control_url: Router, control: RouterControl, monkeypatch: pytest.MonkeyPatch,
    platform_redis_client: RedisClient, unique_id: str, free: bool, free_catalog: FreeCatalog, platform_free_cache_key: str,
) -> None:
    """A visitor spends only the published project. No company membership or sponsor credentials."""
    assert usd_rub_rate.rate == 80
    origin, sends, _ = router_control_url
    principal = await seed_principal(frontend_di, unique_id=unique_id)
    _ = await Company.objects.filter(company_id=principal.company_id).update(
        tariff_plan=TariffPlan.BASIC, monthly_budget=0,
    )
    if not free:
        await fund_test_company(principal.company_id, 10)
    publication = await EmbedConfig.create_if_missing(EmbedConfig(
        embed_id=f"embed_{unique_id}", company_id=principal.company_id, flow_id="office", branch_id="main",
        name="Public question", presentation="page", created_by=principal.user_id,
    ))
    issued = await frontend_client.post(
        "/frontend/api/public/embed-page/session",
        json={"embed_id": publication.embed_id, "origin": str(frontend_client.base_url).rstrip("/")},
    )
    assert issued.status_code == 200
    signed = parse_json_object(issued.content)["token"]
    assert isinstance(signed, str)
    token = get_token_service().validate_token(signed)
    assert token is not None
    scope = public_embed_execution(token)
    assert scope is not None and scope.visitor_id != principal.user_id
    headers = build_internal_context_headers(
        company_id=principal.company_id, user_id=token.user_id, session_id=scope.session_id, publication=scope,
    )
    verified = parse_internal_context_headers(headers)
    assert verified and verified.publication == scope
    for altered in (
        {**headers, HEADER_USER_ID: principal.user_id},
        {**headers, HEADER_PUBLICATION: headers[HEADER_PUBLICATION] + "A"},
        {k: v for k, v in headers.items() if k != HEADER_PUBLICATION},
    ):
        with pytest.raises(ValueError, match="signature"):
            _ = parse_internal_context_headers(altered)
    application_url, publisher = admission_gateway
    pools: list[FlowPoolGrant] = []
    routes: list[RouterTarget] = []
    provider, key = ("requesty", "free-key") if free else ("openrouter", "provider-key")
    if free:
        pools.append(FlowPoolGrant(
            company_id=principal.company_id, user_id=principal.user_id, flow_id="office", project_id="office", egress="direct",
        ))
        _ = await setup_pool(
            pools[0], provider, origin, platform_free_cache_key, free_catalog, frontend_di, control,
            platform_redis_client, application_url, monkeypatch,
        )
        access = frontend_di.router_http.access
        assert access is not None
    else:
        routes.append(RouterTarget(
            company_id=principal.company_id, project_id="office", user_id=principal.user_id,
            flow_id="office", model_id="upstream", methods=["chat/completions"], revision="first",
            provider=provider, provider_model="upstream", endpoint=origin + "/v1", egress="direct",
            maximum_usd=Decimal("0.01"),
        ))
        access = application_access(routes[0], frontend_di, control)
        access.llm.openrouter = OpenRouterProviderConfig(api_key=key, base_url=routes[0].endpoint)
        monkeypatch.setattr(frontend_di.router_http, "access", access)
    access.publisher = publisher
    access.catalog_revision = publication_release
    client = LLMClient(
        model="upstream", connection_id=router_connection_id(provider, key), base_url=origin + "/v1", llm_provider=provider,
        llm_source=PLATFORM_FREE_MODEL_SOURCE if free else "explicit",
        cooldowns=CandidateCooldownStore(platform_redis_client), billing=LLMClientBilling(cost_origin="platform"),
    )
    turn = FlowTurn(
        url=application_url, company_id=principal.company_id, initiator=token.user_id, executor=token.user_id,
        flow_id="office", branch_id="main", session_id="office:ctx", task_id="task", context_id="ctx",
        execution_branch="run", schedule=1, node_id="chat", activity_id="first", iteration=1,
        purpose="chat", publication=scope,
    )

    async def submit(trial: FlowTurn) -> int:
        try:
            events = [event async for event in client.stream([text_message("question")], flow_turn=trial)]
            assert len(events) > 1
        except httpx2.HTTPStatusError as exc:
            return exc.response.status_code
        return 200

    async with principal.context():
        assert await submit(turn) == 403
        grant = PublicFlowGrant(
            embed_id=scope.embed_id, issuer=scope.issuer, flow_id=scope.flow_id, branch_id="main",
            company_id=principal.company_id, project_id="office", user_id=principal.user_id, payment="free" if free else "platform",
        )
        for invalid in ({"payment": "company"}, {"payment": "platform" if free else "free"}, {"project_id": "unrelated"}):
            with pytest.raises(ValueError):
                _ = RouterDeployment(
                    service_token=access.deployment.service_token, network="test", routes=routes, flow_pools=pools,
                    public_flows=[grant.model_copy(update=invalid)],
                )
        access.deployment = RouterDeployment(
            service_token=access.deployment.service_token, network="test", routes=routes, flow_pools=pools, public_flows=[grant],
        )
        if access.publisher:
            assert await refresh_catalogs(access) >= 1
            if free:
                assert await access.publish_pool(pools[0]) == 0
            else:
                assert not await access.publish_turn(routes[0])
        for invalid_turn in (
            replace(turn, publication=None), replace(turn, executor="another"),
            replace(turn, branch_id="other"), replace(turn, initiator=principal.user_id),
            replace(turn, publication=scope.model_copy(update={"expires_at": utcnow()})),
            replace(turn, publication=scope.model_copy(update={"session_id": "unrelated"})),
            replace(turn, publication=scope.model_copy(update={"issuer": "unrelated"})),
        ):
            assert await submit(invalid_turn) == 403
        assert not sends
        assert await submit(turn) == 200
        assert await submit(turn) == 409
        operation = await RouterOperation.objects.filter(company_id=principal.company_id).get()
        assert operation.user_id == scope.visitor_id and operation.project_id == "office"
        assert operation.charged_rub == (0 if free else Decimal("0.0001"))
        if free:
            assert operation.tariff == {"source": "platform_free", "provider": provider}
        publication.status = EmbedStatus.DISABLED
        _ = await EmbedConfig.set(publication)
        assert await submit(replace(turn, schedule=2)) == 403
        publication.status = EmbedStatus.ACTIVE
        _ = await EmbedConfig.set(publication)
        assert await submit(replace(turn, schedule=3)) == 403
        company = await Company.get(principal.company_id)
        assert company and token.user_id not in company.members
        assert len(sends) == 1


@pytest.mark.parametrize("network", ["direct", "proxy_then_direct"])
async def test_cold_turn_replicas_share_admission_and_recheck_grants(
    network: str, frontend_di: FrontendDi, usd_rub_rate: ExchangeRate, application_url: str,
    router_executable: Path, receipt_dsn: str, publication_release: str, router_control_url: Router,
    control: RouterControl, refused_proxy: str, monkeypatch: pytest.MonkeyPatch, unique_id: str,
) -> None:
    assert usd_rub_rate.rate == 80
    origin, sends, _ = router_control_url
    principal = await seed_principal(frontend_di, unique_id=unique_id)
    _ = await Company.objects.filter(company_id=principal.company_id).update(tariff_plan=TariffPlan.BASIC, monthly_budget=0)
    await fund_test_company(principal.company_id, 10)
    target = RouterTarget(
        company_id=principal.company_id, project_id="office", user_id=principal.user_id,
        flow_id="office", model_id="upstream", methods=["chat/completions"], revision="first",
        provider="openrouter", provider_model="upstream", endpoint=origin + "/v1", egress="direct",
        maximum_usd=Decimal("0.01"),
    )
    access = application_access(target, frontend_di, control)
    access.llm.openrouter = OpenRouterProviderConfig(api_key="provider-key", base_url=target.endpoint)
    if network == "proxy_then_direct":
        control.egress.policy.providers["openrouter"] = "proxy_then_direct"
        access.proxy.enabled = True
        access.proxy.proxies = [refused_proxy]
    env, publisher = published_identity(publication_release)
    access.catalog_revision = publication_release
    access.publisher = publisher
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    assert await access.publish_turn(target)
    turn = FlowTurn(
        url=application_url, company_id=principal.company_id, initiator=principal.user_id,
        executor=principal.user_id, flow_id="office", branch_id="main", session_id="office:ctx",
        task_id="task", context_id="ctx", execution_branch="run", schedule=1,
        node_id="chat", activity_id="first", iteration=1, purpose="chat",
    )

    async with (
        running_router(router_executable, None, identity=env, receipt_dsn=receipt_dsn, isolate_to=origin) as (first, _),
        running_router(router_executable, None, identity=env, receipt_dsn=receipt_dsn, isolate_to=origin) as (second, _),
        httpx2.AsyncClient(trust_env=False) as http,
    ):
        async def submit(url: str, step: FlowTurn, *, attempt: int = 0, reject: bool = False) -> int:
            request: JsonObject = {
                "model": "upstream", "stream": True, "stream_options": {"include_usage": True},
                "messages": [{"role": "user", "content": "question"}],
            }
            if reject:
                request["fixture_status"] = 429
            body, headers = step.authorize(
                request,
                provider="openrouter", model=target.model_id, source="explicit", cost_origin="platform",
                connection=router_connection_id("openrouter", "provider-key"), attempt=attempt, endpoint=target.endpoint,
            )
            response = await http.post(url + "/chat/completions", headers=headers, content=body)
            if response.status_code == 200:
                assert "[DONE]" in response.text
            return response.status_code

        health = first.removesuffix("/v1") + "/ready/turns"
        _ = await asyncio.gather(wait_publication_ready(http, first), wait_publication_ready(http, second))
        assert await submit(first, turn, attempt=1) == 409
        assert not sends
        results = await asyncio.gather(*(submit(url, turn) for url in (first, second) * 4))
        assert sorted(results) == [200] + [409] * 7
        assert await submit(application_url, turn) == 409
        assert await submit(second, turn, attempt=1) == 409
        operation = await RouterOperation.objects.filter(company_id=principal.company_id).get()
        assert operation.state == "settled" and operation.charged_rub == Decimal("0.0001")
        assert operation.network_path and operation.network_path.get("proxy") is None
        if network == "proxy_then_direct":
            assert operation.network_path.get("failed_proxy") and operation.network_path.get("can_replace") is False
        retry = replace(turn, schedule=2)
        assert await submit(first, retry, reject=True) == 429
        rejected = await RouterOperation.objects.filter(company_id=principal.company_id, state="rejected").get()
        assert rejected.tariff == operation.tariff and rejected.held_rub == 0
        # A re-publication changes what a fresh turn costs. The retry keeps the original price.
        control.billing = service(multiplier=2.5)
        for plan in (TariffPlan.FREE, TariffPlan.BASIC):
            _ = await Company.objects.filter(company_id=principal.company_id).update(tariff_plan=plan)
        assert await submit(second, retry, attempt=1) == 403
        assert await access.publish_turn(target)
        assert await submit(second, retry, attempt=1) == 200
        assert await submit(first, retry, attempt=1) == 409
        assert await submit(second, replace(turn, schedule=3)) == 200
        settled = await RouterOperation.objects.filter(company_id=principal.company_id, state="settled").all()
        assert sorted(op.charged_rub for op in settled if op.charged_rub is not None) == [
            Decimal("0.0001"), Decimal("0.0001"), Decimal("0.0002"),
        ]
        _ = await Company.objects.filter(company_id=principal.company_id).update(status="suspended")
        assert (await http.get(health)).status_code == 503
        assert await submit(second, replace(turn, schedule=4)) == 403
        assert sends == ["Bearer provider-key"] * 4
