"""Quotes must use the company's active price, without any financial effect."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from core.ai.models import AIModelRecord
from core.ai.providers import AICapability
from core.billing.default_settlement_rules import (
    SANDBOX_COMPUTE_RULE,
    default_settlement_rules_document,
)
from core.billing.quotes import BillingQuotes, BillingRate, company_quotes, quote_catalog
from core.billing.service import BillingService
from core.billing.span_billing_settlement import SpanBillingSettlement
from core.config.models import (
    RAGConfig,
    SpeechProvidersConfig,
    default_billing_resource_base_prices,
)
from core.models.billing_models import DEFAULT_TARIFF_PRICES, TariffPlan, UsageRecord
from core.models.billing_resource_price import BillingResourcePrice
from core.models.billing_settlement_rules import BillingSettlementRules
from core.models.exchange_rate import ExchangeRate
from core.models.identity_models import Company
from core.models.sandbox_month import SandboxMonth
from core.rag_indexing_schema import (
    IndexProfileSearchDefaults,
    RerankerSearchDefaults,
    SearchChannelsDefaults,
)
from core.tracing.attributes import ATTR_BILLING_QUANTITY
from core.tracing.models import Span
from tests.fixtures.auth import set_test_company_member_roles
from tests.fixtures.platform_redis_stores import FreeCatalog


async def _quotes(billing: BillingService, company: Company) -> BillingQuotes:
    return await company_quotes(
        billing, company=company, user_id="reader", voice=SpeechProvidersConfig(),
        rag=RAGConfig(), max_rate_age=timedelta(hours=1),
    )


def _rates(snapshot: BillingQuotes) -> dict[str, BillingRate]:
    result = {rate.key: rate for rate in snapshot.rates}
    assert len(result) == len(snapshot.rates)
    return result


@pytest.mark.asyncio
async def test_company_price_isolation_refresh_and_zero(frontend_di, unique_id: str) -> None:
    billing = frontend_di.billing_service
    first = Company(company_id=f"quote_a_{unique_id}", name="Alpha", tariff_plan=TariffPlan.FREE)
    second = Company(company_id=f"quote_b_{unique_id}", name="Beta", tariff_plan=TariffPlan.PREMIUM)
    resource = "livekit:egress_composite_minute"
    try:
        for company, amount in ((first, 0.123456), (second, 0.654321)):
            await billing.save_resource_price_catalog(
                company.company_id, {"livekit": {"egress_composite_minute": amount}},
            )
        for company in (first, second, first):
            snapshot = await _quotes(billing, company)
            assert (snapshot.company_id, snapshot.company_name, snapshot.plan, snapshot.user_id) == (
                company.company_id, company.name, company.tariff_plan.value, "reader",
            )
            rates = _rates(snapshot)
            recording = rates["recording"]
            unit = await billing.get_resource_cost_for_company(company, resource)
            assert recording.state == "paid"
            assert float(recording.amount) == unit
            assert Decimal(recording.example_total) == Decimal(recording.amount) * 20
            assert await BillingSettlementRules.for_scope(company.company_id) is None
            assert not (await UsageRecord.admin_search_by_timestamp_desc(company_id=company.company_id)).items
        before = _rates(await _quotes(billing, second))["recording"]
        await billing.save_resource_price_catalog(first.company_id, {"livekit": {"egress_composite_minute": 0}})
        changed = _rates(await _quotes(billing, first))["recording"]
        assert changed.state == "free" and Decimal(changed.amount) == 0
        assert _rates(await _quotes(billing, second))["recording"] == before
    finally:
        for company in (first, second):
            await BillingResourcePrice.replace_catalog(company.company_id, {})


@pytest.mark.asyncio
async def test_quote_includes_actual_plan_multiplier_once_and_never_uses_diagnostic_wildcard(unique_id: str) -> None:
    company = Company(company_id=unique_id, name="Plan", tariff_plan=TariffPlan.BASIC)
    billing = BillingService(
        tariff_prices={TariffPlan.BASIC: {
            "livekit": {"*": 9.0, "room_minute": 1.25}, "search": {"*": 2.0}, "billing": {"rub": 1.4},
        }},
        resource_base_prices={"livekit": {"*": 0.0, "room_minute": 0.4}, "search": {"*": 0.05}},
    )
    rates = _rates(quote_catalog(
        billing, company=company, user_id="reader", voice=SpeechProvidersConfig(), rag=RAGConfig(),
        catalog=billing.get_static_resource_base_prices(), rules=None,
        allowance=await SandboxMonth.allowance(unique_id), tariff=None,
    ))
    assert rates["usd"].state == "unavailable"
    assert Decimal(rates["room"].amount) == Decimal("0.5")
    assert Decimal(rates["tinyfish"].amount) == Decimal("0.1")
    assert rates["recording"].state == "unavailable"
    assert rates["recording"].amount is None and rates["recording"].example_total is None
    assert rates["capture"].state == "unavailable"
    assert rates["input"].state == "unavailable"


@pytest.mark.asyncio
async def test_usd_terms_match_the_captured_tariff_and_stale_rate_never_becomes_a_free_offer(
    frontend_di, usd_rub_rate: ExchangeRate, unique_id: str,
) -> None:
    billing = frontend_di.billing_service
    for plan in (TariffPlan.FREE, TariffPlan.BASIC, TariffPlan.PREMIUM):
        company = Company(company_id=unique_id, name="FX", tariff_plan=plan)
        snapshot = await _quotes(billing, company)
        tariff = await billing.capture_model_tariff(plan, max_age=timedelta(hours=1))
        terms = snapshot.usd_conversion
        assert terms is not None
        assert terms.rate_date == usd_rub_rate.effective_on.isoformat()
        assert terms.rub_per_usd == Decimal(str(usd_rub_rate.rate))
        assert terms.multiplier == Decimal(str(billing.managed_usd_multiplier(plan)))
        assert Decimal(_rates(snapshot)["usd"].amount) == tariff.charge(Decimal(1))
        assert Decimal(_rates(snapshot)["usd"].amount) == terms.rub_per_usd * terms.multiplier
        assert "rate_id" not in snapshot.model_dump_json()
        stale = await company_quotes(
            billing, company=company, user_id="reader", voice=SpeechProvidersConfig(),
            rag=RAGConfig(), max_rate_age=timedelta(microseconds=1),
        )
        assert stale.usd_conversion is None
        assert _rates(stale)["usd"].state == "unavailable"
        assert _rates(stale)["usd"].amount is None
        assert _rates(stale)["input"] == _rates(snapshot)["input"]
        assert _rates(stale)["recording"] == _rates(snapshot)["recording"]


@pytest.mark.asyncio
async def test_catalog_model_is_priced_for_its_provider_and_company_only(
    frontend_di, free_catalog: FreeCatalog, unique_id: str,
) -> None:
    billing = frontend_di.billing_service
    first = Company(company_id=f"quote_a_{unique_id}", name="Alpha")
    second = Company(company_id=f"quote_b_{unique_id}", name="Beta")
    await free_catalog.put(AIModelRecord(provider="cloud_ru", model_id=unique_id, capabilities=(AICapability.RERANK,)))
    await free_catalog.put(AIModelRecord(provider="openrouter", model_id=unique_id, capabilities=(AICapability.EMBEDDING,)))
    try:
        for company, amount in ((first, 0), (second, 0.006)):
            await BillingResourcePrice.replace_catalog(company.company_id, {"rerank": {unique_id: amount, "*": 0.1}})
        for company in (first, second, first):
            snapshot = await _quotes(billing, company)
            assert unique_id not in snapshot.rerank_models.get("openrouter", {})
            rate = snapshot.rerank_models["cloud_ru"][unique_id]
            assert rate.state == ("free" if company == first else "paid")
            assert float(rate.amount) == await billing.get_resource_cost_for_company(company, f"rerank:{unique_id}")
    finally:
        for company in (first, second):
            await BillingResourcePrice.replace_catalog(company.company_id, {})


@pytest.mark.asyncio
async def test_retrieval_options_respect_local_routes_wildcard_and_model_prices(unique_id: str) -> None:
    company = Company(company_id=unique_id, name="Retrieval", tariff_plan=TariffPlan.BASIC)
    billing = BillingService(tariff_prices=DEFAULT_TARIFF_PRICES, resource_base_prices=default_billing_resource_base_prices())
    rag = RAGConfig()
    rag.document_indexing.search_defaults = IndexProfileSearchDefaults(
        channels=SearchChannelsDefaults(semantic=False, lexical=True), reranker=RerankerSearchDefaults(enabled=False),
    )
    catalog = billing.get_static_resource_base_prices()
    catalog.update({"embedding": {"*": 0.0234}, "rerank": {"*": 0.0005, "extra": 0.004, "promo": 0}})
    snapshot = quote_catalog(
        billing, company=company, user_id="reader", voice=SpeechProvidersConfig(), rag=rag,
        catalog=catalog, rules=None, allowance=await SandboxMonth.allowance(unique_id), tariff=None,
        rerank_choices=(("cloud_ru", "extra"), ("cloud_ru", "promo")),
    )
    assert snapshot.default_retrieval.model_dump() == {"semantic": False, "rerank": False}
    for key, provider in (("embedding", "openai"), ("rerank", "cloud_ru")):
        local, = (r for r in snapshot.provider_options["inference"] if r.key == key)
        assert local == _rates(snapshot)[key]
        assert local.state == "free" and Decimal(local.amount) == 0
        remote, = (r for r in snapshot.provider_options[provider] if r.key == key)
        assert remote.state == "paid"
        assert Decimal(remote.amount) == billing.catalog_unit(catalog, company.tariff_plan, key, "*")
    assert set(snapshot.rerank_models) == {"cloud_ru"}
    prices = snapshot.rerank_models["cloud_ru"]
    assert prices["promo"].state == "free" and Decimal(prices["promo"].amount) == 0
    assert Decimal(prices["extra"].amount) == billing.catalog_unit(catalog, company.tariff_plan, "rerank", "extra")
    assert Decimal(prices["extra"].example_total) == Decimal(prices["extra"].amount) * 1000


@pytest.mark.asyncio
async def test_inherited_model_prices_are_scoped_by_company_and_capability(frontend_di, unique_id: str) -> None:
    billing = frontend_di.billing_service
    first = Company(company_id=f"quote_a_{unique_id}", name="Alpha")
    second = Company(company_id=f"quote_b_{unique_id}", name="Beta", metadata={"ai_providers": {
        "llm_chat": {"provider": "openai", "model": "gpt-4o", "api_key_encrypted": "private-ciphertext"},
        "llm_summarize": {"provider": "openai", "model": "gpt-4o"},
    }})
    defaults = await _quotes(billing, first)
    assert defaults.model_routes["llm_chat"] == defaults.model_routes["llm_summarize"] == "free"
    custom = await _quotes(billing, second)
    assert custom.model_routes["llm_chat"] == "byok"
    assert custom.model_routes["llm_summarize"] == "managed"
    assert "private-ciphertext" not in custom.model_dump_json()
    assert "gpt-4o" not in custom.model_dump_json()
    assert (await _quotes(billing, first)).model_routes == defaults.model_routes


@pytest.mark.asyncio
async def test_quote_matches_active_voice_profile_and_never_projects_credentials(unique_id: str) -> None:
    company = Company(company_id=unique_id, name="Voice", metadata={"search_providers": {
        "serper": {"credential_source": "company", "api_key_encrypted": "private-ciphertext"},
    }, "ai_providers": {
        "voice_stt": {"provider": "cloud_ru"},
        "voice_tts": {"provider": "cloud_ru", "api_key_encrypted": "private-ciphertext"},
    }})
    billing = BillingService(tariff_prices=DEFAULT_TARIFF_PRICES, resource_base_prices=default_billing_resource_base_prices())
    try:
        await BillingResourcePrice.replace_catalog(unique_id, {
            "stt": {"cloud_ru": 0.012345, "inference": 0.0}, "tts": {"cloud_ru": 0.0025},
            "embedding": {"*": 9.9}, "rerank": {"private-rate-name": 0.55},
        })
        snapshot = await _quotes(billing, company)
        rates = _rates(snapshot)
        assert "private-ciphertext" not in snapshot.model_dump_json()
        assert rates["serper"].state == "external"
        assert snapshot.provider_options["serper"][0].state == "paid"
        assert "metadata" not in snapshot.model_dump_json()
        assert "private-rate-name" not in snapshot.model_dump_json()
        assert rates["tts"].state == "external" and rates["tts"].amount is None
        assert rates["stt"].state == "paid"
        assert rates["stt"] == snapshot.provider_options["cloud_ru"][0]
        assert snapshot.provider_options["inference"][0].state == "free"
        assert snapshot.speech_sources["tts"] == "cloud_ru"
        assert snapshot.provider_options["cloud_ru"][1].state == "paid"
        assert float(snapshot.provider_options["cloud_ru"][1].amount) == await billing.get_resource_cost_for_company(
            company, "tts:cloud_ru",
        )
        assert snapshot.provider_options[""][0] == snapshot.provider_options[SpeechProvidersConfig().stt.provider][0]
        assert float(rates["stt"].amount) == await billing.get_resource_cost_for_company(company, "stt:cloud_ru")
        assert rates["embedding"].state == rates["rerank"].state == "free"
        assert rates["sandbox"].state == "included"
        assert snapshot.sandbox_remaining_ms > 0
    finally:
        await BillingResourcePrice.replace_catalog(unique_id, {})


@pytest.mark.asyncio
async def test_modified_settlement_rule_cannot_offer_a_false_price(frontend_di, unique_id: str) -> None:
    company = Company(company_id=unique_id, name="Custom")
    billing = frontend_di.billing_service
    rules = default_settlement_rules_document()
    recording = next(rule for rule in rules.rules if rule.resource_name == "livekit:egress_composite_minute")
    recording.quantity_from = "const:20"
    for rule in rules.rules:
        if rule.resource_name in ("stt:*", "llm:*"):
            rule.enabled = False
    await billing.save_settlement_rules_document_for_company(company.company_id, rules)
    snapshot = await _quotes(billing, company)
    rates = _rates(snapshot)
    assert snapshot.usd_conversion is None
    assert rates["usd"].state == "unavailable"
    assert rates["recording"].state == "unavailable"
    assert rates["room"].state == "paid"
    assert rates["stt"].state == rates["input"].state == "unavailable"



@pytest.mark.asyncio
async def test_every_settlement_resource_has_a_customer_rate(frontend_di, unique_id: str) -> None:
    company = Company(company_id=unique_id, name="Coverage")
    rates = _rates(await _quotes(frontend_di.billing_service, company))
    expected = {
        "billing:rub": {"usd"},
        "llm:*": {"input", "output", "cache_read", "cache_write"},
        "embedding:*": {"embedding"}, "rerank:*": {"rerank"},
        "stt:*": {"stt"}, "tts:*": {"tts"},
        "livekit:room_minute": {"room"},
        "livekit:egress_composite_minute": {"recording"},
        "livekit:egress_segmented_minute": {"capture"},
        "sandbox:millisecond": {"sandbox"},
        "search:linkup": {"linkup"}, "search:serper": {"serper"},
        "search:tinyfish": {"tinyfish"}, "search:tavily": {"tavily"},
    }
    rules = [*default_settlement_rules_document().rules, SANDBOX_COMPUTE_RULE]
    # The wildcard is for LiveKit diagnostics. Only usage spans enter settlement.
    assert {rule.resource_name for rule in rules if rule.enabled} == expected.keys() | {"livekit:*"}
    for resource, keys in expected.items():
        assert keys <= rates.keys(), resource
    assert "vad" in rates  # Router operation outside span settlement.


@pytest.mark.asyncio
@pytest.mark.parametrize(("key", "resource", "operation"), [
    ("room", "room_minute", "livekit.room.session_usage"),
    ("recording", "egress_composite_minute", "livekit.egress.composite_usage"),
    ("capture", "egress_segmented_minute", "livekit.egress.segmented_usage"),
])
async def test_shown_example_matches_settled_usage(
    frontend_di, system_user_id: str, unique_id: str, key: str, resource: str, operation: str,
) -> None:
    billing = frontend_di.billing_service
    company = Company(
        company_id=unique_id, name="Metered call", owner_user_id=system_user_id,
        tariff_plan=TariffPlan.BASIC, balance=100.0,
    )
    await Company.set(company)
    await set_test_company_member_roles(
        frontend_di.authz_service, company_id=unique_id, user_id=system_user_id, roles=["owner"],
    )
    try:
        await billing.save_resource_price_catalog(unique_id, {"livekit": {resource: 0.0735}})
        shown = _rates(await _quotes(billing, company))[key]
        assert shown.state == "paid" and shown.example_quantity and shown.example_total
        span = Span(
            span_id=f"quote_{unique_id}", trace_id=unique_id, operation_name=operation,
            service_name="sync", start_time=datetime.now(UTC), user_id=system_user_id, company_id=unique_id,
            attributes={ATTR_BILLING_QUANTITY: shown.example_quantity},
        )
        assert await billing.settle_pending_span_in_job(
            span=span, settlement=SpanBillingSettlement(), rules_doc=default_settlement_rules_document(),
        ) == 1
        records = (await UsageRecord.admin_search_by_timestamp_desc(company_id=unique_id)).items
        assert len(records) == 1
        assert records[0].resource_name == f"livekit:{resource}"
        assert records[0].quantity == shown.example_quantity
        assert records[0].cost == Decimal(str(shown.example_total))
        after = await Company.get(unique_id)
        assert after and after.balance == 100 - Decimal(str(shown.example_total))
    finally:
        await BillingResourcePrice.replace_catalog(unique_id, {})
