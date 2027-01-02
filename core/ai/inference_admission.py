"""Resolve credentials or a local placement and reserve an authorized inference operation."""

import hmac
from typing import NamedTuple
from urllib.parse import quote, urlencode
from uuid import UUID

from linnex_native import inference_digest, rerank_scope, trusted_router_url

from core.ai.company_settings.schema import CompanyAIProviders
from core.ai.inference_contracts import (
    KINDS,
    Intent,
    Method,
    dimension_probe,
    json_body,
)
from core.ai.platform_config import require_ai_platform
from core.ai.provider_balances import (
    BalanceConnection,
    balance_connection,
    company_balance_connection,
    free_limit_connections,
)
from core.ai.providers import (
    BOTHUB_PRICING_URL,
    EMBEDDING_PROVIDER_SLUGS,
    HUGGINGFACE_HUB_MODELS_URL,
    LLM_PROVIDER_DEFAULT_MODELS_URLS,
    PROVIDER_INFERENCE,
    PUBLIC_MODEL_CATALOGS,
    ROUTER_CATALOG_METHODS,
    AICapability,
)
from core.ai.resolver import resolve_ai_model
from core.ai.router_access import RouterAccessDenied, RouterApplicationAccess
from core.ai.router_identity import InvalidRouterKey
from core.ai.router_network import network_policy
from core.billing.router import RouterAdmission
from core.capabilities.tokens import verify_execution_claims
from core.clients.speech_provider_catalog import cloud_ru_stt_model_ids, cloud_ru_tts_model_ids
from core.config import get_settings
from core.config.llm_openai_compat import (
    embedding_probe_base_url,
    first_provider_api_key,
    llm_provider_block,
    normalize_openai_v1_base_url,
    provider_catalog_urls,
    resolve_provider_api_key_for_openai_compatible_calls,
    resolve_provider_openai_v1_base_url,
    yandex_provider_http_headers,
)
from core.config.models import LLMConfig, YandexLLMProviderConfig
from core.config.router_egress import ProviderEgress
from core.http.router_egress import ConnectionPlan
from core.models.identity_models import SYSTEM_COMPANY_ID, Company
from core.models.inference_model import InferenceModel
from core.models.router_operation import RouterOperation
from core.provider_balances import balance_company
from core.types import JsonObject


def _connection_headers(values: JsonObject) -> JsonObject:
    headers: JsonObject = {}
    for name, value in values.items():
        field = name.lower()
        if (field not in {"x-tenant", "x-folder-id", "openai-project", "openai-organization", "http-referer", "x-title"}
                or field in headers or not isinstance(value, str) or not value.isascii() or not value.isprintable()):
            raise RouterAccessDenied
        headers[field] = value
    return headers


def _speech_connection(intent: UnitTarget, providers: CompanyAIProviders) -> tuple[str, str, JsonObject]:
    speech = get_settings().voice
    if intent.method == "audio/transcriptions":
        capability = AICapability.VOICE_STT
        profile, config, models = providers.voice_stt, speech.stt.cloud_ru, cloud_ru_stt_model_ids()
    elif intent.method == "audio/speech":
        capability = AICapability.VOICE_TTS
        profile, config, models = providers.voice_tts, speech.tts.cloud_ru, cloud_ru_tts_model_ids()
    else:
        raise RouterAccessDenied
    selected = None
    if profile and profile.provider == intent.provider:
        selected = resolve_ai_model(capability, providers=providers)
    if intent.byok != bool(selected and selected.cost_origin == "company"):
        raise RouterAccessDenied
    if intent.provider == "cloud_ru":
        if not config.enabled or intent.model not in {*models, config.model} or not trusted_router_url(config.base_url):
            raise RouterAccessDenied
        key = selected.api_key if selected and intent.byok else config.api_key
        return config.base_url, _bearer(key), {}
    if (not selected or not intent.byok or not intent.provider.startswith("custom:")
            or selected.model != intent.model or not selected.base_url):
        raise RouterAccessDenied
    endpoint = f"{selected.base_url.rstrip('/')}/{intent.method}"
    if not trusted_router_url(endpoint):
        raise RouterAccessDenied
    return endpoint, _bearer(selected.api_key), _connection_headers(selected.headers)


def _attribution(llm: LLMConfig, provider: str, headers: JsonObject) -> None:
    if provider == "openrouter" and (cfg_router := llm.openrouter):
        if cfg_router.site_url.strip():
            _ = headers.setdefault("http-referer", cfg_router.site_url.strip())
        if cfg_router.site_name.strip():
            _ = headers.setdefault("x-title", cfg_router.site_name.strip())


async def external_path(
    access: RouterApplicationAccess, intent: Intent | UnitTarget, target: JsonObject, *, catalog: bool = False,
) -> tuple[ConnectionPlan, ProviderEgress]:
    endpoint = target.pop("endpoint")
    if not isinstance(endpoint, str):
        raise RouterAccessDenied
    routing = await network_policy(access.control.egress.policy, intent.company)
    network = routing.egress_for(intent.provider, endpoint)
    if network == "blocked":
        raise RouterAccessDenied
    approved = access.proxy.proxies if access.proxy.enabled else []
    catalog_provider = intent.provider if catalog else None
    plan = await access.control.egress.plan(
        endpoint, network, approved, catalog_provider=catalog_provider, prebind=True, publishing=isinstance(intent, UnitTarget),
    )
    path = plan.path
    target["destination"] = {"endpoint": endpoint, "egress": plan.egress}
    if plan.alternate is not None:
        target["alternate"] = plan.alternate
        if path.alternate_direct:
            target["direct_backup"] = True
    if plan.connect_backup is not None:
        target["connect_backup"] = plan.connect_backup
    # The executor already has the only permitted alternate. Do not issue a second admission.
    path.can_replace = False
    if isinstance(intent, UnitTarget) or intent.purpose != "execute":
        access.verify_transport(endpoint, plan, catalog_provider=catalog_provider if network == "proxy" else None)
    return plan, network


async def catalog_target(access: RouterApplicationAccess, intent: Intent | UnitTarget) -> JsonObject:
    """Only a named catalog section may select a GET. All connection details belong to control."""
    provider, section = intent.provider, intent.model
    llm = access.llm
    try:
        cfg = llm_provider_block(llm, provider)
        if cfg is None or provider not in LLM_PROVIDER_DEFAULT_MODELS_URLS:
            raise RouterAccessDenied
        headers: JsonObject = {}
        if isinstance(cfg, YandexLLMProviderConfig):
            for name, value in yandex_provider_http_headers(cfg).items():
                headers[name.lower()] = value
        elif provider not in PUBLIC_MODEL_CATALOGS:
            headers["authorization"] = _bearer(first_provider_api_key(cfg))
        _attribution(llm, provider, headers)
        base, models = provider_catalog_urls(provider, cfg)
        params: dict[str, str] = {}
        match provider, section:
            case "bothub", "pricing" if models == LLM_PROVIDER_DEFAULT_MODELS_URLS[provider]:
                url = BOTHUB_PRICING_URL
            case "openrouter", "catalog" | "rerank":
                url = models
                params = {"output_modalities": "rerank" if section == "rerank" else "text,image"}
            case "openrouter", "images" | "embeddings":
                url = f"{base}/{section}/models"
            case "openrouter", "benchmarks":
                url = f"{base}/benchmarks"
                params = {"source": "artificial-analysis"}
            case "huggingface", "feature-extraction":
                url = HUGGINGFACE_HUB_MODELS_URL
                params = {"inference_provider": "hf-inference", "pipeline_tag": "feature-extraction", "limit": "40"}
            case _, "catalog":
                url = models
            case _:
                raise RouterAccessDenied
    except ValueError as exc:
        raise RouterAccessDenied from exc
    endpoint, _, configured_query = url.partition("?")
    if not trusted_router_url(endpoint) or "#" in configured_query:
        raise RouterAccessDenied
    target: JsonObject = {
        "endpoint": endpoint, "headers": headers,
        "query": "&".join(filter(None, (configured_query, urlencode(params)))),
    }
    if section == "pricing":
        target["catalog_profile"] = "bothub_pricing"
    elif provider in ROUTER_CATALOG_METHODS:
        target["catalog_profile"] = provider
    _ = await external_path(access, intent, target, catalog=True)
    return target


def probe_target(intent: Intent | UnitTarget) -> JsonObject:
    """Catalog probes are fixed system requests and never use company credentials."""
    if intent.provider not in EMBEDDING_PROVIDER_SLUGS or intent.byok or intent.method != "embeddings":
        raise RouterAccessDenied
    llm = require_ai_platform().llm
    feature_extraction = intent.provider == "huggingface"
    try:
        key = resolve_provider_api_key_for_openai_compatible_calls(llm, intent.provider)
        base = embedding_probe_base_url(llm, intent.provider)
        if feature_extraction:
            model = quote(intent.model, safe="")
            endpoint = f"{base}/hf-inference/models/{model}/pipeline/feature-extraction"
        else:
            endpoint = f"{base}/embeddings"
    except ValueError as exc:
        raise RouterAccessDenied from exc
    if not trusted_router_url(endpoint):
        raise RouterAccessDenied
    headers: JsonObject = {}
    _attribution(llm, intent.provider, headers)
    return {"probe": "feature-extraction" if feature_extraction else "embeddings",
            "endpoint": endpoint, "authorization": _bearer(key), "model": intent.model, "headers": headers}


async def balance_target(
    access: RouterApplicationAccess, intent: Intent | UnitTarget, connection: BalanceConnection, profile: str,
) -> JsonObject:
    target: JsonObject = {
        "endpoint": connection.endpoint, "query": "", "headers": {"authorization": _bearer(connection.key)},
        "catalog_profile": profile,
    }
    if not trusted_router_url(connection.endpoint):
        raise RouterAccessDenied
    _ = await external_path(access, intent, target)
    return target


def _bearer(key: str | None) -> str:
    if not key or not key.isascii() or not key.isprintable() or any(c.isspace() for c in key):
        raise RouterAccessDenied
    return f"Bearer {key}"


def _text_connection(intent: UnitTarget, providers: CompanyAIProviders) -> tuple[str, str, JsonObject]:
    """Resolve against the authoritative company profile. Never accept a destination from the request."""
    if intent.method not in ("embeddings", "rerank"):
        raise RouterAccessDenied
    capability = AICapability.EMBEDDING if intent.method == "embeddings" else AICapability.RERANK
    selected = resolve_ai_model(capability, providers=providers)
    if (selected is None or intent.provider != selected.provider or intent.model != selected.model
            or intent.byok != (selected.cost_origin == "company")):
        raise RouterAccessDenied
    platform = require_ai_platform()
    headers = _connection_headers(selected.headers)
    _attribution(platform.llm, intent.provider, headers)
    key = selected.api_key
    if capability == AICapability.EMBEDDING:
        cfg = platform.rag.embedding
        base = selected.base_url
        if not intent.byok and intent.provider == cfg.provider:
            base = normalize_openai_v1_base_url(cfg.api.base_url) if cfg.api.base_url else None
            pg = platform.rag.providers.get("pgvector")
            if pg and pg.embedding_api_key not in (None, "", "YOUR_EMBEDDING_API_KEY", "YOUR_OPENROUTER_API_KEY"):
                key = pg.embedding_api_key
        base = (base or resolve_provider_openai_v1_base_url(platform.llm, intent.provider)).rstrip("/")
        endpoint = base if base.endswith("/embeddings") else f"{base}/embeddings"
    else:
        if selected.metadata.get("enabled") is not True:
            raise RouterAccessDenied
        endpoint = selected.endpoint_url or (
            resolve_provider_openai_v1_base_url(platform.llm, intent.provider).rstrip("/") + "/rerank"
        )
    if not trusted_router_url(endpoint):
        raise RouterAccessDenied
    if not intent.byok and not key:
        key = resolve_provider_api_key_for_openai_compatible_calls(platform.llm, intent.provider)
    return endpoint, _bearer(key), headers


class UnitTarget(NamedTuple):
    company: str
    method: Method
    provider: str
    model: str
    byok: bool


def unit_connection(intent: UnitTarget, providers: CompanyAIProviders, project: str) -> tuple[str, JsonObject]:
    """The control adapter and the publisher must derive the same cache and connection revision."""
    if intent.method in ("audio/transcriptions", "audio/speech"):
        endpoint, authorization, headers = _speech_connection(intent, providers)
    else:
        endpoint, authorization, headers = _text_connection(intent, providers)
    identity = json_body({"endpoint": endpoint, "provider": intent.provider, "model": intent.model,
                          "headers": headers, "byok": intent.byok, "project": project, "company": intent.company})
    generation = hmac.digest(authorization.encode(), identity, "sha256").hex()
    external: JsonObject = {"headers": headers, "endpoint": endpoint, "authorization": authorization,
                "adapter": "openrouter" if intent.provider == "openrouter" else "openai_compatible",
                "model": intent.model}
    return generation, external


async def admit_inference(access: RouterApplicationAccess, token: str, call: JsonObject) -> JsonObject:
    project = access.deployment.inference_project
    if not project:
        raise RouterAccessDenied
    try:
        intent = verify_execution_claims(token, Intent)
    except ValueError as exc:
        raise InvalidRouterKey from exc
    if intent.publication is not None and (
        intent.purpose not in ("execute", "cache") or intent.method != "rerank"
        or intent.byok or intent.provider != PROVIDER_INFERENCE
    ):
        raise RouterAccessDenied
    if call != {"method": intent.method, "digest": intent.digest}:
        raise RouterAccessDenied
    # User chat must have a signed Router turn with a free-pool grant and receipt.
    if intent.method == "chat/completions" or intent.purpose == "warmup" or intent.target_revision is not None:
        raise RouterAccessDenied
    if intent.method == "balance" or intent.purpose in ("balance", "free_limits"):
        if (intent.method != "balance" or intent.purpose not in ("balance", "free_limits")
                or intent.units is not None or intent.target_generation is not None
                or intent.digest != inference_digest("application/json", json_body({"model": intent.model}))):
            raise RouterAccessDenied
        profile = f"balance_{intent.provider}"
        if intent.purpose == "free_limits":
            if (intent.byok or intent.provider != "openrouter" or intent.company != SYSTEM_COMPANY_ID
                    or intent.principal != intent.purpose):
                raise RouterAccessDenied
            connection = next((c for c in free_limit_connections(access.llm) if c.revision == intent.model), None)
            if connection is None:
                raise RouterAccessDenied
            profile = "balance_openrouter_free"
        elif intent.byok:
            owner = await balance_company(access.authz, intent.company, intent.principal)
            if owner is None:
                raise RouterAccessDenied
            try:
                connection = company_balance_connection(
                    CompanyAIProviders.from_metadata(owner.metadata), intent.provider, intent.model,
                )
            except ValueError as exc:
                raise RouterAccessDenied from exc
            if connection is None:
                raise RouterAccessDenied
        else:
            if intent.company != SYSTEM_COMPANY_ID or intent.principal != intent.purpose:
                raise RouterAccessDenied
            connection = balance_connection(access.llm, intent.provider)
            if not isinstance(connection, BalanceConnection) or intent.model != connection.revision:
                raise RouterAccessDenied
        target = await balance_target(access, intent, connection, profile)
        return {"attempt": intent.attempt, "catalog": target}
    if intent.purpose not in ("execute", "cache") and (
        intent.company != SYSTEM_COMPANY_ID or intent.principal != intent.purpose
    ):
        raise RouterAccessDenied
    if intent.method == "models" or intent.purpose == "discovery":
        if (intent.method != "models" or intent.purpose != "discovery" or intent.byok
                or intent.units is not None or intent.target_generation is not None
                or intent.digest != inference_digest("application/json", json_body({"model": intent.model}))):
            raise RouterAccessDenied
        if intent.provider == PROVIDER_INFERENCE:
            raise RouterAccessDenied
        return {"attempt": intent.attempt, "catalog": await catalog_target(access, intent)}
    if intent.purpose == "probe":
        if (intent.provider == PROVIDER_INFERENCE or intent.units is not None or intent.target_generation is not None
                or intent.digest != inference_digest("application/json", json_body(dimension_probe(intent.model)))):
            raise RouterAccessDenied
        probe = probe_target(intent)
        _ = await external_path(access, intent, probe)
        return {"attempt": intent.attempt, "external": probe}
    grants = None
    if intent.purpose in ("execute", "cache"):
        grants = await access.authorize_inference(intent.company, intent.principal, intent.publication)
    pinned = intent.purpose == "execute" and intent.method == "rerank"
    if not pinned and intent.target_generation is not None:
        raise RouterAccessDenied
    generation = revision = ""
    path = access.control.egress.inference_path()
    external: JsonObject | None = None
    endpoint = ""
    mode: ProviderEgress | None = None
    transport: ConnectionPlan | None = None
    profile = None
    if intent.provider != PROVIDER_INFERENCE:
        company = await Company.get(intent.company)
        if company is None:
            raise RouterAccessDenied
        profile = CompanyAIProviders.from_metadata(company.metadata)
        if (intent.purpose not in ("execute", "cache")
                or (intent.method in ("audio/transcriptions", "audio/speech") and intent.purpose != "execute")):
            raise RouterAccessDenied
        target_spec = UnitTarget(intent.company, intent.method, intent.provider, intent.model, intent.byok)
        generation, external = unit_connection(target_spec, profile, project)
        revision = generation
        external["units"] = intent.units
        endpoint = str(external["endpoint"])
    elif intent.byok:
        raise RouterAccessDenied
    else:
        row = await InferenceModel.by_api_model_id(intent.model)
        if row is None or row.kind != KINDS[intent.method] or not row.routable or not row.generation:
            raise RouterAccessDenied
        generation = row.generation
        revision = row.artifact_revision or ""
    if intent.purpose == "cache":
        if grants is None:
            raise RouterAccessDenied
        await grants.verify()
        if intent.expired() or intent.method != "rerank" or intent.digest != inference_digest("application/json", json_body({"model": intent.model})):
            raise RouterAccessDenied
        scope = rerank_scope(intent.company, project, intent.model, generation, revision)
        return {"attempt": intent.attempt, "cache": {"generation": generation, "scope": scope}}
    if pinned and intent.target_generation is not None and intent.target_generation != generation:
        raise RouterAccessDenied
    grant: JsonObject = {"attempt": intent.attempt}
    if external is not None:
        transport, mode = await external_path(access, intent, external)
        path = transport.path
        grant["external"] = external
    else:
        grant["local"] = {"generation": generation, "revision": revision}
    if intent.purpose == "execute":
        if grants is None or intent.units is None or not revision:
            raise RouterAccessDenied
        request = RouterAdmission(
            operation_id=UUID(hex=intent.attempt), request_digest=intent.digest, endpoint=intent.method,
            model_id=intent.model, user_id=intent.principal, principal_id=f"inference:{intent.principal}",
            company_id=intent.company, project_id=project, connection_revision=generation,
            cost_origin="company" if intent.byok else "platform", inference_units=intent.units,
            unit_provider=(
                PROVIDER_INFERENCE if external is None else
                "cloud_ru" if intent.provider == "cloud_ru" and intent.method in ("audio/transcriptions", "audio/speech")
                else "external"
            ),
        )

        authority = grants

        def bind(company: Company) -> tuple[RouterAdmission, None]:
            if authority.publication is not None:
                authority.check(company)
            if company.status != "active" or intent.expired():
                raise RouterAccessDenied
            if profile is not None and profile != CompanyAIProviders.from_metadata(company.metadata):
                raise RouterAccessDenied
            return request, None

        async def verify_network(_operation: RouterOperation, _value: None) -> None:
            current = await network_policy(access.control.egress.policy, intent.company)
            if transport is None or current.egress_for(intent.provider, endpoint) != mode:
                raise RouterAccessDenied
            access.verify_transport(endpoint, transport)

        operation, _ = await access.control.admit(
            intent.company, path, bind, lock_principal=grants.lock,
            before_commit=verify_network if external is not None else None,
        )
        grant["operation_id"] = operation.operation_id
    return grant
