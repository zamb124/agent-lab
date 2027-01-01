"""Read-only customer-facing unit prices. A quote never admits or settles an operation."""

from datetime import timedelta
from decimal import Decimal
from typing import Literal

from core.ai.company_settings import CompanyAIProviders, override_cost_origin
from core.ai.company_settings.resolver import resolve_company_llm
from core.ai.models import AIModelRecord
from core.ai.providers import (
    LINNEX_LLM_PROVIDER,
    LLM_CAPABILITIES,
    RERANK_PROVIDER_SLUGS,
    AICapability,
    platform_provider_specs_for_capability,
)
from core.billing.default_settlement_rules import default_settlement_rules_document
from core.billing.model_pricing import ModelTariff, unit_total
from core.billing.router import UsdConversion, is_free_local_retrieval
from core.billing.service import BillingService
from core.billing.settlement_rules import SettlementRule, SettlementRulesDocument
from core.clients.speech_provider_catalog import STT_TTS_PROVIDER_IDS, VAD_PROVIDER_IDS
from core.config.models import RAGConfig, SpeechProvidersConfig
from core.models import StrictBaseModel
from core.models.identity_models import Company
from core.models.sandbox_month import SandboxAllowance, SandboxMonth
from core.rag.search_options_resolver import resolve_platform_search_options
from core.search.company_settings import CompanySearchProviders
from core.search.providers import SEARCH_ACCOUNTS, ExternalSearchProvider

type PriceKey = Literal[
    "room", "recording", "capture", "stt", "tts", "vad", "embedding", "rerank",
    "input", "output", "cache_read", "cache_write", "cache_write_5m", "cache_write_1h",
    "cache_write_30m", "cache_write_12h", "usd", "sandbox", "tinyfish", "linkup", "serper", "tavily",
]


class BillingRate(StrictBaseModel):
    key: PriceKey
    state: Literal["paid", "free", "external", "unavailable", "included", "disabled"]
    amount: str | None
    example_quantity: int | None
    example_total: str | None


type ModelPaymentRoute = Literal["free", "byok", "managed", "unavailable"]


def _model_routes(settings: CompanyAIProviders) -> dict[str, ModelPaymentRoute]:
    """Resolve the default only for a step that actually inherits its model. Never expose connection settings."""
    routes: dict[str, ModelPaymentRoute] = {}
    for capability in LLM_CAPABILITIES:
        try:
            model = resolve_company_llm(
                capability, providers=settings, include_platform_default=True, include_company_fallbacks=False,
            )
        except (ValueError, KeyError):
            routes[capability.value] = "unavailable"
            continue
        if model is None:
            routes[capability.value] = "unavailable"
        elif model.cost_origin == "company":
            routes[capability.value] = "byok"
        elif model.provider == LINNEX_LLM_PROVIDER:
            routes[capability.value] = "free"
        else:
            routes[capability.value] = "managed"
    return routes


class RetrievalStages(StrictBaseModel):
    semantic: bool
    rerank: bool


class BillingQuotes(StrictBaseModel):
    usd_conversion: UsdConversion | None
    default_retrieval: RetrievalStages
    company_id: str
    company_name: str
    user_id: str
    plan: str
    currency: Literal["RUB"]
    rates: list[BillingRate]
    provider_options: dict[str, list[BillingRate]]
    rerank_models: dict[str, dict[str, BillingRate]]
    speech_sources: dict[str, str]
    sandbox_remaining_ms: int
    model_routes: dict[str, ModelPaymentRoute]


def _rate(
    key: PriceKey, amount: Decimal | None = None, quantity: int | None = None, *,
    external: bool = False, included: bool = False, disabled: bool = False,
) -> BillingRate:
    if external or disabled or amount is None or not amount.is_finite() or amount < 0:
        return BillingRate(
            key=key, state="external" if external else "disabled" if disabled else "unavailable",
            amount=None, example_quantity=None, example_total=None,
        )
    return BillingRate(
        key=key, state="included" if included else "free" if amount == 0 else "paid",
        amount=format(amount, "f"), example_quantity=quantity,
        example_total=format(unit_total(amount, quantity), "f") if quantity is not None else None,
    )


def _standard_charge(
    rules: SettlementRulesDocument | None, defaults: SettlementRulesDocument, operation: str, *, prefix: bool = False,
) -> bool:
    """Custom conditions or multiple charges need an actual execution context to resolve."""
    if rules is None:
        return True

    def applies(rule: SettlementRule) -> bool:
        exact, start = rule.match.operation_name_equals, rule.match.operation_name_prefix
        if exact and exact != operation and not (prefix and exact.startswith(operation)):
            return False
        return not start or operation.startswith(start) or (prefix and start.startswith(operation))

    def relevant(document: SettlementRulesDocument) -> list[SettlementRule]:
        return [rule for rule in document.rules if rule.enabled and applies(rule)]

    return rules.application_mode == defaults.application_mode and relevant(rules) == relevant(defaults)


async def company_quotes(
    billing: BillingService, *, company: Company, user_id: str, voice: SpeechProvidersConfig,
    rag: RAGConfig, max_rate_age: timedelta,
) -> BillingQuotes:
    """One company, one effective catalog. Return no raw price book, keys, overrides or balances."""
    catalog = await billing.get_effective_resource_base_prices_for_company(company.company_id)
    rules = await billing.stored_settlement_rules(company.company_id)
    allowance = await SandboxMonth.allowance(company.company_id)
    try:
        tariff = await billing.capture_model_tariff(company.tariff_plan, max_age=max_rate_age)
    except ValueError:
        # A missing exchange rate does not invalidate RUB-denominated quotes.
        tariff = None
    # Only public model choices may appear in a selector. A private pricing rule is not a catalog entry.
    models = catalog.get("rerank", {}).keys() - {"*", "byok"}
    candidates = await AIModelRecord.catalog_entries_by_id_unordered({
        f"{provider}:{model}" for provider in RERANK_PROVIDER_SLUGS for model in models
    })
    return quote_catalog(
        billing, company=company, user_id=user_id, voice=voice, rag=rag, catalog=catalog,
        rerank_choices=tuple(
            (entry.provider, entry.model_id) for entry in candidates.values() if entry.supports(AICapability.RERANK)
        ),
        rules=rules, allowance=allowance, tariff=tariff,
    )


def quote_catalog(
    billing: BillingService, *, company: Company, user_id: str, voice: SpeechProvidersConfig, rag: RAGConfig,
    catalog: dict[str, dict[str, float]], rules: SettlementRulesDocument | None,
    allowance: SandboxAllowance, tariff: ModelTariff | None, rerank_choices: tuple[tuple[str, str], ...] = (),
) -> BillingQuotes:
    """Project a single effective catalog. No I/O or platform lookups inside resource pricing."""
    plan = company.tariff_plan
    settings = CompanyAIProviders.from_metadata(company.metadata)
    search = CompanySearchProviders.from_metadata(company.metadata)
    defaults = default_settlement_rules_document()

    def unit(category: str, name: str) -> Decimal | None:
        return billing.catalog_unit(catalog, plan, category, name)

    def charge(key: PriceKey, resource: str, quantity: int) -> BillingRate:
        # A missing LiveKit price must never inherit the diagnostic livekit:* zero.
        rule = next(r for r in defaults.rules if r.resource_name == resource)
        operation = rule.match.operation_name_equals
        category, name = resource.split(":", 1)
        if not operation or not _standard_charge(rules, defaults, operation):
            return _rate(key)
        if category == "livekit" and name not in catalog.get(category, {}):
            return _rate(key)
        return _rate(key, unit(category, name), quantity)

    def speech_unit(kind: Literal["stt", "tts", "vad"], provider: str) -> BillingRate:
        if kind != "vad" and not _standard_charge(rules, defaults, f"{kind}.{provider}"):
            return _rate(kind)
        quantity = {"stt": 120, "tts": 1000, "vad": 1}[kind]
        return _rate(kind, unit(kind, provider), quantity)

    speech_sources: dict[str, str] = {}

    def speech(kind: Literal["stt", "tts", "vad"], provider: str) -> BillingRate:
        profile = settings.speech_profile(kind)
        selected = profile.provider if profile else provider
        if selected in (VAD_PROVIDER_IDS if kind == "vad" else STT_TTS_PROVIDER_IDS):
            speech_sources[kind] = selected
        if profile and override_cost_origin(profile) == "company":
            return _rate(kind, external=True)
        return speech_unit(kind, selected)

    def retrieval_unit(kind: Literal["embedding", "rerank"], provider: str, model: str) -> BillingRate:
        endpoint = "embeddings" if kind == "embedding" else "rerank"
        if is_free_local_retrieval(provider, endpoint):
            return _rate(kind, Decimal(0), 1000)
        operation = "rag.embed" if kind == "embedding" else f"rerank.{model}" if model != "*" else "rerank."
        if not _standard_charge(rules, defaults, operation, prefix=model == "*"):
            return _rate(kind)
        return _rate(kind, unit(kind, model), 1000)

    def retrieval(kind: Literal["embedding", "rerank"]) -> BillingRate:
        profile = settings.embedding if kind == "embedding" else settings.rerank
        rerank = settings.rerank
        if kind == "rerank" and not (rerank.enabled if rerank else rag.reranker.enabled):
            return _rate(kind, disabled=True)
        if profile and override_cost_origin(profile) == "company":
            return _rate(kind, external=True)
        if kind == "embedding":
            provider = settings.embedding.provider if settings.embedding else rag.embedding.provider
            return retrieval_unit(kind, provider, "*")
        provider = rerank.provider if rerank else rag.reranker.provider
        model = rerank.model if rerank else rag.reranker.api.model if rag.reranker.api else None
        if not provider or not model:
            return _rate(kind)
        return retrieval_unit(kind, provider, model)

    search_prices: dict[ExternalSearchProvider, BillingRate] = {
        key: charge(key, f"search:{key}", 1) for key in SEARCH_ACCOUNTS
    }
    rates = [
        charge("room", "livekit:room_minute", 20),
        charge("recording", "livekit:egress_composite_minute", 20),
        charge("capture", "livekit:egress_segmented_minute", 10),
        speech("stt", voice.stt.provider),
        speech("tts", voice.tts.provider),
        speech("vad", voice.vad.provider),
        retrieval("embedding"),
        retrieval("rerank"),
        *(_rate(key, external=True) if search.provider(key).credential_source == "company" else price
          for key, price in search_prices.items()),
        _rate("sandbox", Decimal(str(allowance.price_per_second)), included=allowance.remaining_ms > 0),
    ]
    model_priced = _standard_charge(rules, defaults, "llm.", prefix=True)
    if model_priced and "*" in catalog.get("llm", {}):
        tokens = billing.token_tariff(plan, catalog)
        rates.extend([
            _rate("input", tokens.input_rub, 1000), _rate("output", tokens.output_rub, 1000),
            _rate("cache_read", tokens.cache_read_rub, 1000), _rate("cache_write", tokens.cache_write_rub, 1000),
        ])
        cache_prices: tuple[tuple[PriceKey, Decimal | None], ...] = (
            ("cache_write_5m", tokens.cache_write_5m_rub), ("cache_write_1h", tokens.cache_write_1h_rub),
            ("cache_write_30m", tokens.cache_write_30m_rub), ("cache_write_12h", tokens.cache_write_12h_rub),
        )
        for key, price in cache_prices:
            if price is not None:
                rates.append(_rate(key, price, 1000))
    else:
        rates.extend([_rate("input"), _rate("output")])
    conversion = None
    usd_unit = None
    if tariff is not None and model_priced:
        if tariff.plan != plan:
            raise ValueError("USD quote and company tariff plans differ")
        conversion = UsdConversion.model_validate(tariff, from_attributes=True)
        usd_unit = tariff.charge(Decimal(1))
    rates.append(_rate("usd", usd_unit))
    provider_options = {
        provider: [speech_unit("stt", provider), speech_unit("tts", provider)]
        for provider in sorted(STT_TTS_PROVIDER_IDS)
    }
    for provider in sorted(VAD_PROVIDER_IDS):
        provider_options.setdefault(provider, []).append(speech_unit("vad", provider))
    provider_options[""] = [
        speech_unit("stt", voice.stt.provider), speech_unit("tts", voice.tts.provider), speech_unit("vad", voice.vad.provider),
    ]
    for kind in ("embedding", "rerank"):
        for spec in platform_provider_specs_for_capability(AICapability(kind)):
            provider_options.setdefault(spec.provider, []).append(retrieval_unit(kind, spec.provider, "*"))
    rerank_models: dict[str, dict[str, BillingRate]] = {}
    for provider, model in rerank_choices:
        rerank_models.setdefault(provider, {})[model] = retrieval_unit("rerank", provider, model)
    options = resolve_platform_search_options(document_indexing=rag.document_indexing)
    return BillingQuotes(
        usd_conversion=conversion,
        default_retrieval=RetrievalStages(
            semantic=options.channels is not None and options.channels.semantic,
            rerank=options.rerank is not False,
        ),
        speech_sources=speech_sources,
        provider_options={**provider_options, **{key: [rate] for key, rate in search_prices.items()}},
        rerank_models=rerank_models,
        company_id=company.company_id, user_id=user_id, company_name=company.name, plan=plan.value,
        currency="RUB", rates=rates, sandbox_remaining_ms=allowance.remaining_ms,
        model_routes=_model_routes(settings),
    )
