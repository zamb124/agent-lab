"""Authenticated account GETs exercise the compiled Router and isolated supplier."""

import json
from datetime import timedelta

import pytest
from fastapi import FastAPI, Request
from oxyde import atomic

from apps.frontend.di import FrontendDi
from core.ai.company_settings import CompanyAIProviders, encrypt_secret
from core.ai.free_pool import PlatformFreeModelsCache, lock_free_candidate
from core.ai.free_spend import FreeSpendDecision, change_free_spend
from core.ai.inference import invoke
from core.ai.models import AIModelRecord, FreeProviderApproval
from core.ai.provider_balances import ai_sources, company_ai_accounts, free_limit_connections
from core.ai.providers import AICapability
from core.ai.providers.specs import BALANCE_ENDPOINTS, LLM_PROVIDER_DEFAULT_BASE_URLS
from core.clients.redis_client import RedisClient
from core.config import BaseSettings, ProxyConfig
from core.config.models import (
    AITunnelProviderConfig,
    BothubProviderConfig,
    CailaProviderConfig,
    DeepInfraProviderConfig,
    HuggingFaceProviderConfig,
    MistralProviderConfig,
    OpenRouterProviderConfig,
    RequestyProviderConfig,
    YandexLLMProviderConfig,
    ZAIProviderConfig,
)
from core.config.router_egress import RouterEgressPolicy
from core.db.advisory_lock import session_advisory_lock
from core.models.router_free_observation import RouterFreeObservation
from core.models.router_operation import RouterOperation
from core.provider_balances import BalanceSource, BlockedBalanceSource
from core.request_scope import CompanyScope
from core.types import JsonObject
from tests.fixtures.auth import seed_principal
from tests.fixtures.emulators import EmulatorServer
from tests.fixtures.platform_redis_stores import FreeCatalog
from tests.router.client import CatalogReader


async def test_slow_provider_probe_cannot_restore_an_old_allowance(unique_id: str) -> None:
    revision = "test-" + unique_id
    now = await RouterOperation.free_observation_time()
    previous = now - timedelta(seconds=1)
    proof = json.dumps({"blocked": True, "limit": 1, "remaining": 1, "observed_at": previous.isoformat()})
    try:
        await RouterFreeObservation.record_free_limits(revision, previous, proof)
        assert json.loads(await RouterFreeObservation.read_free_limits(revision) or "null") == json.loads(proof)
        await RouterFreeObservation.record_free_limits(revision, now, None)
        await RouterFreeObservation.record_free_limits(revision, previous, proof)
        assert await RouterFreeObservation.read_free_limits(revision) is None
        row = await RouterFreeObservation.get(revision)
        assert row and row.observed_at == now and row.proof is None
    finally:
        _ = await RouterFreeObservation.delete_by_id(revision)


async def test_openrouter_automatic_free_requires_every_key_and_live_price(
    catalog_reader: CatalogReader, catalog_router: BaseSettings, emulator_server: EmulatorServer, monkeypatch: pytest.MonkeyPatch,
    platform_free_cache_key: str, platform_redis_client: RedisClient, free_catalog: FreeCatalog, unique_id: str,
) -> None:
    """Signed read via real gateway, catalog publication, selection, admission and opt-out."""
    supplier = FastAPI()
    llm = catalog_router.llm
    cache = PlatformFreeModelsCache(platform_redis_client, catalog_router)
    counters = {"first": 993, "second": 994}
    ceilings = {"first": 1000, "second": 1000}
    caps: dict[str, int | None] = {"first": 0, "second": None}
    calls: list[str] = []
    unavailable = False

    @supplier.get("/v1/key")
    async def key(request: Request) -> JsonObject:
        token = request.headers["authorization"].removeprefix("Bearer ")
        calls.append(token)
        if unavailable and token == "second":
            return {"data": {"limit": 0}}
        return {"data": {
            "limit": caps[token], "limit_remaining": 0, "label": "private",
            "free_model_daily_requests": {
                "used": counters[token], "limit": ceilings[token], "remaining": ceilings[token] - counters[token],
            },
        }}

    provider = "openrouter"
    model = f"vendor/{unique_id}:free"
    assert platform_free_cache_key
    for model_id in (model, model[:-5], model + ":online", "vendor/alias:online:free"):
        await free_catalog.put(AIModelRecord(
            provider=provider, model_id=model_id, capabilities=(AICapability.LLM_CHAT,), context_length=8192,
            input_modalities=("text",), output_modalities=("text",), is_free=True, free_reason="zero_price_catalog",
        ))
    async with session_advisory_lock(catalog_router.database.shared_url, "tests:free_spend", provider, wait_timeout=60):
        assert await FreeProviderApproval.get(provider) is None
        with emulator_server.serve(supplier) as origin:
            monkeypatch.setitem(LLM_PROVIDER_DEFAULT_BASE_URLS, provider, origin + "/v1")
            llm.openrouter = OpenRouterProviderConfig(
                base_url=origin + "/v1", api_key="first", api_keys=["second"], billing_api_key="must-not-leave",
            )
            await catalog_reader(origin, "system")
            one = free_limit_connections(llm)[0]
            refused = await invoke("balance", {"model": one.revision}, timeout=5, purpose="free_limits", provider=provider, byok=True)
            assert refused.status_code == 403 and not calls
            response = await invoke("balance", {"model": one.revision}, timeout=5, purpose="free_limits", provider=provider)
            assert response.json() == {"limit": 1000, "used": 993, "blocked": True}
            await cache.refresh_limits()
            assert calls == ["first", "first", "second"]
            assert (await cache.policies(llm))[provider].spend == "unconfirmed"
            caps["second"] = 0
            await cache.refresh_limits()
            _ = await cache.rescore()
            current = (await cache.policies(llm))[provider]
            assert current.spend == "automatic" and current.daily_remaining is not None
            assert 0 < current.daily_remaining <= 6
            assert current.quota and current.quota.requests_per_day == 1000
            assert [r.id for r in await cache.available_records(llm) if unique_id in r.id] == [model]
            unavailable = True
            await cache.refresh_limits()
            assert (await cache.policies(llm))[provider].spend == "unconfirmed"
            assert not any(r.id == model for r in await cache.read_records(llm))
            unavailable = False
            ceilings["first"], counters["first"] = 50, 0
            await cache.refresh_limits()
            mixed = (await cache.policies(llm))[provider]
            assert mixed.quota and mixed.quota.requests_per_day == 50
            assert mixed.daily_remaining is not None and 0 < mixed.daily_remaining <= 6
            ceilings["first"], counters["first"] = 1000, 993
            await cache.refresh_limits()
            async with atomic(using="shared"):
                policy = await cache.lock_policy(llm, provider, unique_id)
                assert policy.spend == "automatic" and await lock_free_candidate(llm, provider, model, policy)
                _ = await AIModelRecord.objects.filter(provider=provider, model_id=model).update(is_free=False)
                assert not await lock_free_candidate(llm, provider, model, policy)
            assert not any(r.id == model for r in await cache.read_records(llm))
            _ = await AIModelRecord.objects.filter(provider=provider, model_id=model).update(is_free=True)
            counters["first"] = 1000
            await cache.refresh_limits()
            assert (await cache.policies(llm))[provider].upstream_wait > 0
            assert not any(r.id == model for r in await cache.available_records(llm))
            counters["first"] = 998
            await cache.refresh_limits()
            assert any(r.id == model for r in await cache.available_records(llm))
            llm.openrouter.api_keys = ["other"]
            assert not any(r.id == model for r in await cache.read_records(llm))
            llm.openrouter.api_keys = ["second"]
            try:
                await change_free_spend(llm, FreeSpendDecision(
                    provider=provider, version=current.version, confirmation=None,
                ), actor_id=unique_id)
                await cache.refresh_limits()
                assert (await cache.policies(llm))[provider].spend == "unconfirmed"
            finally:
                _ = await FreeProviderApproval.delete_by_id(provider)


async def test_balance_grants_are_account_bound_and_project_only_amounts(
    catalog_reader: CatalogReader, catalog_router: BaseSettings, emulator_server: EmulatorServer, monkeypatch: pytest.MonkeyPatch,
) -> None:
    supplier = FastAPI()
    calls: list[str] = []
    replies: dict[str, JsonObject] = {
        "openrouter": {"data": {"total_credits": 5.3, "total_usage": 5.1}},
        "deepinfra": {"stripe_balance": -10, "recent": 3.25},
        "aitunnel": {"balance": 0, "budget": 99},
        "bothub": {"subscription": {"balance": -28, "creditLimit": 100}},
        "requesty": {"balance": "12.7500"},
        "huggingface": {"balanceUsd": 0.75},
        "mistral": {"api_budget": {"initial_budget": 40, "usage_percentage": 12.5, "currency": "EUR"}},
        "zai": {"success": True, "code": 200, "data": {"availableBalance": 3.25, "balance": 10}},
        "caila/account/balance": {"cloudBalance": 62_500_000_000},
        "yandex/account": {"balance": "-8.50", "currency": "KZT"},
    }

    @supplier.get("/{path:path}")
    async def account(path: str, request: Request) -> JsonObject:
        custom_header = {"mistral": "x-api-key", "caila/account/balance": "mlp-api-key"}.get(path)
        if custom_header:
            assert request.headers[custom_header] == "billing"
            assert "authorization" not in request.headers
        else:
            assert request.headers["authorization"] == "Bearer billing"
        assert not request.query_params
        calls.append(path)
        return {**replies[path], "private": "hidden"}

    llm = catalog_router.llm
    llm.openrouter = OpenRouterProviderConfig(api_key="inference", billing_api_key="billing")
    llm.deepinfra = DeepInfraProviderConfig(api_key="billing")
    llm.aitunnel = AITunnelProviderConfig(api_key="billing")
    llm.bothub = BothubProviderConfig(api_key="billing")
    llm.requesty = RequestyProviderConfig(api_key="inference", billing_api_key="billing")
    llm.huggingface = HuggingFaceProviderConfig(api_key="inference", billing_api_key="billing")
    llm.mistral = MistralProviderConfig(api_key="billing")
    llm.zai = ZAIProviderConfig(api_key="billing")
    llm.caila = CailaProviderConfig(api_key="billing", billing_account_id="account")
    llm.yandex = YandexLLMProviderConfig(billing_iam_token="billing", billing_account_id="account")
    with emulator_server.serve(supplier) as origin:
        for provider in BALANCE_ENDPOINTS:
            monkeypatch.setitem(BALANCE_ENDPOINTS, provider, f"{origin}/{provider}")
        await catalog_reader(origin, "system")
        sources = ai_sources(llm, catalog_router.proxy)
        for provider, amount, unit in (
            ("openrouter", "0.2", "USD"), ("deepinfra", "6.75", "USD"),
            ("aitunnel", "0", "RUB"), ("bothub", "-28", "caps"), ("requesty", "12.7500", "USD"),
            ("huggingface", "0.75", "USD"), ("mistral", "35.0", "EUR"),
            ("zai", "3.25", "USD"), ("caila", "1.25", "RUB"), ("yandex", "-8.50", "KZT"),
        ):
            source = sources[provider]
            assert isinstance(source, BalanceSource)
            response = await source.read()
            assert response.status_code == 200, response.text
            assert "hidden" not in response.text
            result = source.parse(response.content)
            assert (result.amount, result.unit) == (amount, unit)
            assert result.estimated == (provider in ("deepinfra", "mistral"))
            assert result.period_budget == (provider == "mistral")
        llm.openrouter.billing_api_key = "rotated"
        await catalog_reader(origin, "system")
        original_source = sources["openrouter"]
        assert isinstance(original_source, BalanceSource)
        assert (await original_source.read()).status_code == 403
        denied = await invoke("balance", {"model": original_source.revision}, purpose="discovery", provider="openrouter", timeout=5)
        assert denied.status_code == 403
        assert calls == list(replies)


async def test_byok_rechecks_admin_and_current_key(
    catalog_reader: CatalogReader, catalog_router: BaseSettings, emulator_server: EmulatorServer, monkeypatch: pytest.MonkeyPatch,
    frontend_di: FrontendDi, unique_id: str,
) -> None:
    owner = await seed_principal(frontend_di, unique_id=unique_id)
    profile = CompanyAIProviders.model_validate({
        "llm_chat": {"provider": "openrouter", "api_key_encrypted": encrypt_secret("tenant-only")},
        "llm_codegen": {"provider": "openrouter", "base_url": "https://example.org/v1",
                        "api_key_encrypted": encrypt_secret("unrelated")},
    })
    async with owner.context() as context:
        company = context.active_company
        assert company is not None
        await company.replace_ai_providers(profile.to_metadata_dict())
    catalog_router.llm.openrouter = OpenRouterProviderConfig(api_key="platform")
    supplier = FastAPI()
    calls: list[str] = []

    @supplier.get("/credits")
    async def credits(request: Request) -> JsonObject:
        calls.append(request.headers["authorization"])
        return {"data": {"total_credits": 11, "total_usage": 4}}

    with emulator_server.serve(supplier) as origin:
        monkeypatch.setitem(BALANCE_ENDPOINTS, "openrouter", f"{origin}/credits")
        await catalog_reader(origin, owner.company_id)
        for user, expected in (("not-a-member", 403), (owner.user_id, 200)):
            scope = CompanyScope(company_id=owner.company_id, user_id=user)
            restricted = company_ai_accounts(profile, scope, ProxyConfig())
            assert any(isinstance(item.source, BlockedBalanceSource) for item in restricted.values())
            accounts = company_ai_accounts(profile, scope, catalog_router.proxy)
            sources = {item.capability: item.source for item in accounts.values()}
            assert sources["llm_codegen"] == "unsupported"
            source = sources["llm_chat"]
            assert isinstance(source, BalanceSource)
            assert (await source.read()).status_code == expected
        await company.replace_ai_providers({})
        assert (await source.read()).status_code == 403
        assert calls == ["Bearer tenant-only"]


def test_blocked_routes_have_no_request_and_keep_the_connection_revision() -> None:
    settings = BaseSettings(testing=True)
    llm = settings.llm
    llm.openrouter = OpenRouterProviderConfig(api_key="test-key")
    proxy = ProxyConfig(enabled=True, proxies=["http://proxy.test:8080"])
    blocked = ai_sources(llm, proxy)["openrouter"]
    assert isinstance(blocked, BlockedBalanceSource) and blocked.status == "denied"
    proxy.router = RouterEgressPolicy(providers={"openrouter": "proxy"})
    unavailable = ai_sources(llm, proxy)["openrouter"]
    assert isinstance(unavailable, BlockedBalanceSource) and unavailable.status == "unavailable"
    proxy.proxies = ["https://proxy.test:8443"]
    connected = ai_sources(llm, proxy)["openrouter"]
    assert isinstance(connected, BalanceSource)
    assert connected.revision == blocked.revision == unavailable.revision
    llm.openrouter.api_key = "new-key"
    proxy.enabled = False
    rotated = ai_sources(llm, proxy)["openrouter"]
    assert isinstance(rotated, BlockedBalanceSource) and rotated.revision != connected.revision
