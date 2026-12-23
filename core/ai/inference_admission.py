"""Exchange a signed platform operation for a short-lived, generation-bound permit."""

import hmac
from hashlib import sha256
from urllib.parse import quote, urlencode
from uuid import UUID

from core.ai.company_settings.schema import CompanyAIProviders
from core.ai.inference_contracts import (
    KINDS,
    Intent,
    Permit,
    dimension_probe,
    json_body,
    wire_digest,
)
from core.ai.platform_config import require_ai_platform
from core.ai.providers import (
    EMBEDDING_PROVIDER_SLUGS,
    HUGGINGFACE_HUB_MODELS_URL,
    LLM_PROVIDER_DEFAULT_BASE_URLS,
    LLM_PROVIDER_DEFAULT_MODELS_URLS,
    PROVIDER_INFERENCE,
    PUBLIC_MODEL_CATALOGS,
    ROUTER_CATALOG_METHODS,
    AICapability,
)
from core.ai.resolver import resolve_ai_model
from core.ai.router_access import InvalidRouterKey, RouterAccessDenied, RouterApplicationAccess
from core.billing.router import RouterAdmission
from core.capabilities.tokens import (
    execution_token_exp,
    issue_execution_token,
    verify_execution_claims,
)
from core.clients.speech_provider_catalog import cloud_ru_stt_model_ids, cloud_ru_tts_model_ids
from core.config import get_settings
from core.config.llm_openai_compat import (
    first_provider_api_key,
    llm_provider_block,
    normalize_openai_v1_base_url,
    resolve_provider_api_key_for_openai_compatible_calls,
    resolve_provider_openai_v1_base_url,
    yandex_llm_openai_root_from_provider_cfg,
    yandex_provider_http_headers,
)
from core.config.models import LLMConfig, YandexLLMProviderConfig
from core.http.router_egress import NetworkPath, router_proxy_urls, trusted_router_url
from core.models.identity_models import SYSTEM_COMPANY_ID, Company
from core.models.inference_model import InferenceModel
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


def _speech_connection(intent: Intent, providers: CompanyAIProviders) -> tuple[str, str, JsonObject]:
    if intent.purpose != "execute" or intent.target_generation is not None:
        raise RouterAccessDenied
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


async def _external_path(access: RouterApplicationAccess, provider: str, target: JsonObject) -> NetworkPath:
    endpoint = target.pop("endpoint")
    if not isinstance(endpoint, str):
        raise RouterAccessDenied
    network = access.deployment.egress_for(provider, endpoint)
    if network == "blocked":
        raise RouterAccessDenied
    approved = access.proxy.proxies if access.proxy.enabled else []
    path, egress = await access.control.egress.select(endpoint, approved if network == "proxy" else None)
    # Never serialize a bare URL that an older, direct-only executor could use.
    target["destination"] = {"endpoint": endpoint, "egress": egress}
    if network == "direct_then_proxy" and router_proxy_urls(approved):
        alternate, target["alternate"] = await access.control.egress.select(endpoint, approved)
        path.alternate_proxy = alternate.proxy
    # The executor already has the only permitted alternate. Do not issue a second admission.
    path.can_replace = False
    return path


async def _catalog_connection(access: RouterApplicationAccess, intent: Intent) -> JsonObject:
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
            base = yandex_llm_openai_root_from_provider_cfg(cfg)
        else:
            if provider not in PUBLIC_MODEL_CATALOGS:
                headers["authorization"] = _bearer(first_provider_api_key(cfg))
            base = (cfg.base_url or "").strip().rstrip("/")
        _attribution(llm, provider, headers)
        models = (cfg.models_url or "").strip() or (
            f"{base}/models" if base else LLM_PROVIDER_DEFAULT_MODELS_URLS[provider]
        )
        params: dict[str, str] = {}
        match provider, section:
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
    if provider in ROUTER_CATALOG_METHODS:
        target["catalog_profile"] = provider
    _ = await _external_path(access, provider, target)
    return target


def _probe_connection(intent: Intent) -> JsonObject:
    """Catalog probes are fixed system requests and never use company credentials."""
    if intent.provider not in EMBEDDING_PROVIDER_SLUGS or intent.byok or intent.method != "embeddings":
        raise RouterAccessDenied
    llm = require_ai_platform().llm
    feature_extraction = intent.provider == "huggingface"
    try:
        key = resolve_provider_api_key_for_openai_compatible_calls(llm, intent.provider)
        if feature_extraction:
            model = quote(intent.model, safe="")
            origin = LLM_PROVIDER_DEFAULT_BASE_URLS["huggingface"].removesuffix("/v1")
            endpoint = f"{origin}/hf-inference/models/{model}/pipeline/feature-extraction"
        else:
            base = resolve_provider_openai_v1_base_url(llm, intent.provider)
            endpoint = f"{base.rstrip('/')}/embeddings"
    except ValueError as exc:
        raise RouterAccessDenied from exc
    if not trusted_router_url(endpoint):
        raise RouterAccessDenied
    headers: JsonObject = {}
    _attribution(llm, intent.provider, headers)
    return {"probe": "feature-extraction" if feature_extraction else "embeddings",
            "endpoint": endpoint, "authorization": _bearer(key), "model": intent.model, "headers": headers}


def _bearer(key: str | None) -> str:
    if not key or not key.isascii() or not key.isprintable() or any(c.isspace() for c in key):
        raise RouterAccessDenied
    return f"Bearer {key}"


def _text_connection(intent: Intent, providers: CompanyAIProviders) -> tuple[str, str, JsonObject]:
    """Resolve against the authoritative company profile. Never accept a destination from the request."""
    if intent.method not in ("embeddings", "rerank") or intent.purpose not in ("execute", "cache"):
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


async def admit_inference(access: RouterApplicationAccess, token: str, call: JsonObject) -> JsonObject:
    project = access.deployment.inference_project
    if not project:
        raise RouterAccessDenied
    try:
        intent = verify_execution_claims(token, Intent)
    except ValueError as exc:
        raise InvalidRouterKey from exc
    if call != {"method": intent.method, "digest": intent.digest}:
        raise RouterAccessDenied
    if intent.purpose not in ("execute", "cache") and (
        intent.company != SYSTEM_COMPANY_ID or intent.principal != intent.purpose
    ):
        raise RouterAccessDenied
    if intent.method == "models" or intent.purpose == "discovery":
        if (intent.method != "models" or intent.purpose != "discovery" or intent.byok
                or intent.units is not None or intent.target_generation is not None
                or intent.digest != wire_digest("application/json", json_body({"model": intent.model}))):
            raise RouterAccessDenied
        if intent.provider != PROVIDER_INFERENCE:
            return {"attempt": intent.attempt, "catalog": await _catalog_connection(access, intent)}
        if intent.model != "catalog":
            raise RouterAccessDenied
    if intent.purpose == "probe" and intent.digest != wire_digest("application/json", json_body(dimension_probe(intent.model))):
        raise RouterAccessDenied
    if intent.purpose in ("execute", "cache"):
        await access.authorize_inference(intent.company, intent.principal)
    pinned = intent.purpose == "execute" and intent.method == "rerank"
    if not pinned and intent.purpose != "warmup" and intent.target_generation is not None:
        raise RouterAccessDenied
    generation = revision = ""
    path = access.control.egress.inference_path()
    external: JsonObject | None = None
    profile = None
    if intent.provider != PROVIDER_INFERENCE:
        if intent.purpose == "probe":
            probe = _probe_connection(intent)
            _ = await _external_path(access, intent.provider, probe)
            return {"attempt": intent.attempt, "external": probe}
        company = await Company.get(intent.company)
        if company is None:
            raise RouterAccessDenied
        profile = CompanyAIProviders.from_metadata(company.metadata)
        if intent.method in ("audio/transcriptions", "audio/speech"):
            endpoint, authorization, headers = _speech_connection(intent, profile)
        else:
            endpoint, authorization, headers = _text_connection(intent, profile)
        identity = json_body({"endpoint": endpoint, "provider": intent.provider, "model": intent.model,
                              "headers": headers, "byok": intent.byok, "project": project, "company": intent.company})
        generation = revision = hmac.digest(authorization.encode(), identity, "sha256").hex()
        external = {"headers": headers, "endpoint": endpoint, "authorization": authorization, "units": intent.units,
                    "adapter": "openrouter" if intent.provider == "openrouter" else "openai_compatible",
                    "model": intent.model}
    elif intent.byok:
        raise RouterAccessDenied
    elif intent.method != "models":
        if intent.purpose == "probe" and intent.method != "embeddings":
            raise RouterAccessDenied
        row = await InferenceModel.by_api_model_id(intent.model)
        if row is not None and intent.purpose == "warmup":
            row = row.for_warmup(intent.target_generation)
        status = "warming" if intent.purpose == "warmup" else "ready"
        if row is None or row.kind != KINDS[intent.method] or row.status != status or not row.generation:
            raise RouterAccessDenied
        if status == "ready" and not row.routable:
            raise RouterAccessDenied
        generation = row.generation
        revision = row.artifact_revision or ""
    if intent.purpose == "cache":
        if intent.method != "rerank" or intent.digest != wire_digest("application/json", json_body({"model": intent.model})):
            raise RouterAccessDenied
        scope = sha256(json_body({
            "company": intent.company, "project": project, "model": intent.model,
            "generation": generation, "revision": revision,
        })).hexdigest()
        return {"cache": {"generation": generation, "scope": scope}}
    if pinned and intent.target_generation is not None and intent.target_generation != generation:
        raise RouterAccessDenied
    grant: JsonObject = {"attempt": intent.attempt}
    if external is not None:
        path = await _external_path(access, intent.provider, external)
        grant["external"] = external
    else:
        grant["permit"] = issue_execution_token(Permit(
            exp=min(intent.exp, execution_token_exp(15)), audience="inference.execute", intent=intent,
            generation=generation, revision=revision,
        ))
    if intent.purpose == "execute":
        if intent.units is None or not revision:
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

        def bind(company: Company) -> tuple[RouterAdmission, None]:
            if company.status != "active":
                raise RouterAccessDenied
            if profile is not None and profile != CompanyAIProviders.from_metadata(company.metadata):
                raise RouterAccessDenied
            return request, None

        operation, _ = await access.control.admit(intent.company, path, bind)
        grant["operation_id"] = operation.operation_id
    return grant
