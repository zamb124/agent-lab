"""Authenticated account GETs exercise the compiled Router and isolated supplier."""

import pytest
from fastapi import FastAPI, Request

from apps.frontend.di import FrontendDi
from core.ai.company_settings import CompanyAIProviders, encrypt_secret
from core.ai.inference import invoke
from core.ai.provider_balances import ai_sources, company_ai_accounts
from core.ai.providers.specs import BALANCE_ENDPOINTS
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
from core.provider_balances import BalanceSource, BlockedBalanceSource
from core.request_scope import CompanyScope
from core.types import JsonObject
from tests.fixtures.auth import seed_principal
from tests.fixtures.emulators import EmulatorServer


async def test_balance_grants_are_account_bound_and_project_only_amounts(
    catalog_router: BaseSettings, emulator_server: EmulatorServer, monkeypatch: pytest.MonkeyPatch,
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
        original_source = sources["openrouter"]
        assert isinstance(original_source, BalanceSource)
        assert (await original_source.read()).status_code == 403
        denied = await invoke("balance", {"model": original_source.revision}, purpose="discovery", provider="openrouter", timeout=5)
        assert denied.status_code == 403
        assert calls == list(replies)


async def test_byok_rechecks_admin_and_current_key(
    catalog_router: BaseSettings, emulator_server: EmulatorServer, monkeypatch: pytest.MonkeyPatch,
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
