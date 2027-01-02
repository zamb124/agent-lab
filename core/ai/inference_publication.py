"""Publish approved non-chat connections. No user secret is stored outside a sealed binding."""

from core.ai.company_settings.schema import CompanyAIProviders
from core.ai.inference_admission import (
    UnitTarget,
    balance_target,
    catalog_target,
    external_path,
    probe_target,
    unit_connection,
)
from core.ai.inference_contracts import KINDS, Method
from core.ai.provider_balances import (
    BalanceConnection,
    approved_balance_connections,
    balance_connection,
    free_limit_connections,
)
from core.ai.providers import (
    EMBEDDING_PROVIDER_SLUGS,
    LLM_PROVIDER_DEFAULT_MODELS_URLS,
    PROVIDER_INFERENCE,
    AICapability,
)
from core.ai.providers.specs import BALANCE_ENDPOINTS
from core.ai.resolver import resolve_ai_model
from core.ai.router_access import RouterAccessDenied, RouterApplicationAccess
from core.ai.router_publication import RoutePublisher
from core.authz.models import AuthzObject
from core.clients.speech_provider_catalog import cloud_ru_stt_model_ids, cloud_ru_tts_model_ids
from core.config import get_settings
from core.models.identity_models import SYSTEM_COMPANY_ID, Company
from core.models.router_turn import RouterTurnPublication
from core.types import JsonObject, model_json_object

_METHODS: dict[Method, AICapability] = {
    "embeddings": AICapability.EMBEDDING, "rerank": AICapability.RERANK,
    "audio/transcriptions": AICapability.VOICE_STT, "audio/speech": AICapability.VOICE_TTS,
}


def _candidates(company: str, providers: CompanyAIProviders, method: Method) -> set[UnitTarget]:
    targets: set[UnitTarget] = set()
    selected = resolve_ai_model(_METHODS[method], providers=providers)
    if selected and selected.provider and selected.model and selected.provider != PROVIDER_INFERENCE:
        # Voice adapters report the shared "custom" backend. Bind the exact company reference.
        provider = selected.provider
        if method == "audio/speech" and providers.voice_tts:
            provider = providers.voice_tts.provider
        elif method == "audio/transcriptions" and providers.voice_stt:
            provider = providers.voice_stt.provider
        targets.add(UnitTarget(company, method, provider, selected.model, selected.cost_origin == "company"))
    # Flows can explicitly choose any approved Cloud.ru voice model. The same
    # resolver below determines whether each candidate is actually admissible.
    if method in ("audio/transcriptions", "audio/speech"):
        speech = get_settings().voice
        if method == "audio/speech":
            config, models = speech.tts.cloud_ru, cloud_ru_tts_model_ids()
        else:
            config, models = speech.stt.cloud_ru, cloud_ru_stt_model_ids()
        if config.enabled:
            own = bool(selected and selected.provider == "cloud_ru" and selected.cost_origin == "company")
            targets.update(UnitTarget(company, method, "cloud_ru", model, own) for model in {*models, config.model} if model)
    return targets


async def _services(
    access: RouterApplicationAccess, publisher: RoutePublisher, release: str, project: str,
    tenant: str, providers: CompanyAIProviders,
) -> list[JsonObject]:
    """Bind the audience, operation and named section to each service credential."""
    system = tenant == SYSTEM_COMPANY_ID
    result: list[JsonObject] = []

    def store(spec: UnitTarget, purpose: str, target: JsonObject) -> None:
        result.append({
            "model": spec.model, "provider": spec.provider, "method": spec.method, "purpose": purpose,
            "cost_origin": "platform" if system else "company",
            "execution": publisher.seal(
                company=tenant, project=project, principal="service:" + purpose, release=release,
                model=spec.model, method=spec.method, target=spec.provider, revision="v1", material=target,
            ),
        })

    async def account(provider: str, revision: str, connection: BalanceConnection, *, free: bool = False) -> None:
        spec = UnitTarget(tenant, "balance", provider, revision, not system)
        try:
            target = await balance_target(
                access, spec, connection, "balance_openrouter_free" if free else "balance_" + provider,
            )
        except (ValueError, RouterAccessDenied):
            return
        store(spec, "free_limits" if free else "balance", target)

    if not system:
        for provider, revision, connection in approved_balance_connections(providers):
            await account(provider, revision, connection)
        return result

    for provider in BALANCE_ENDPOINTS:
        connection = balance_connection(access.llm, provider)
        if isinstance(connection, BalanceConnection):
            await account(provider, connection.revision, connection)
    for connection in free_limit_connections(access.llm):
        await account("openrouter", connection.revision, connection, free=True)

    for provider in LLM_PROVIDER_DEFAULT_MODELS_URLS:
        extra = {
            "bothub": ("pricing",), "openrouter": ("rerank", "images", "embeddings", "benchmarks"),
            "huggingface": ("feature-extraction",),
        }.get(provider, ())
        for section in ("catalog", *extra):
            spec = UnitTarget(tenant, "models", provider, section, False)
            try:
                store(spec, "discovery", await catalog_target(access, spec))
            except (ValueError, RouterAccessDenied):
                continue
    for provider in EMBEDDING_PROVIDER_SLUGS:
        spec = UnitTarget(tenant, "embeddings", provider, "probe-model", False)
        try:
            probe = probe_target(spec)
            _ = await external_path(access, spec, probe)
        except (ValueError, RouterAccessDenied):
            continue
        store(spec, "probe", probe)
    return result


async def publish_units(access: RouterApplicationAccess, tenant: str) -> bool:
    """Fence the whole tenant profile on both sides of resolution and publish it atomically."""
    project = access.deployment.inference_project
    release, publisher = access.catalog_revision, access.publisher
    if not project or not release or not publisher or access.deployment.draining:
        return False
    publication = RouterTurnPublication(release, tenant, ":units", None)
    stamp = await publication.pending_stamp()
    if stamp is None:
        return False
    company = await Company.get(tenant)
    if company is None or company.status != "active":
        return False
    providers = CompanyAIProviders.from_metadata(company.metadata)
    bindings: JsonObject = {}
    for method in _METHODS:
        try:
            candidates = _candidates(tenant, providers, method)
        except (ValueError, RouterAccessDenied):
            continue
        choices: list[JsonObject] = []
        for spec in sorted(candidates):
            try:
                generation, target = unit_connection(spec, providers, project)
                transport, _ = await external_path(access, spec, target)
            except (ValueError, RouterAccessDenied):
                continue
            origin = "company" if spec.byok else "platform"
            choices.append({
                "provider": spec.provider, "model": spec.model, "cost_origin": origin,
                "generation": generation, "revision": generation, "kind": KINDS[method],
                "path": model_json_object(transport.path),
                "execution": publisher.seal(
                    company=tenant, project=project, principal="inference:" + origin, release=release,
                    model=spec.model, method=method, target=spec.provider, revision=generation, material=target,
                ),
            })
        if choices:
            bindings[method] = choices
    services = await _services(access, publisher, release, project, tenant, providers)
    if services:
        bindings["services" if tenant == SYSTEM_COMPANY_ID else "balance"] = services
    return await publication.publish(
        stamp, selector={}, bindings=bindings, executor="", project=project, delegates=[],
        resource=AuthzObject.company(tenant).fga_id, proof=publisher.readiness_proof(release),
    )
