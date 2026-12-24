"""Search account reads stay in Search. BYOK never inherits a platform key or destination."""

from functools import partial

import httpx2
from pydantic import BaseModel, StrictFloat, StrictInt

from apps.search.config import (
    SearchIntegrationConfig,
    SearchLinkupConfig,
    SearchSerperConfig,
    SearchTavilyConfig,
    SearchTinyFishConfig,
)
from apps.search.services.company_config import resolve_search_config_for_company
from core.ai.llm_config import router_connection_id
from core.http import ProxyStrategy, get_httpx_client
from core.models.identity_models import Company
from core.provider_balances import (
    BalanceAccount,
    BalanceAmount,
    BalanceSource,
    Source,
    decimal_amount,
)
from core.search.providers import SEARCH_ACCOUNTS, ExternalSearchProvider
from core.utils.http_origin import trusted_router_url


class _Wallet(BaseModel):
    available_balance: str
    currency: str


class _Credits(BaseModel):
    balance: StrictFloat


class _Plan(BaseModel):
    plan_usage: StrictInt
    plan_limit: StrictInt


class _Usage(BaseModel):
    account: _Plan


def _parse(provider: ExternalSearchProvider, body: bytes) -> BalanceAmount:
    if provider == "tinyfish":
        wallet = _Wallet.model_validate_json(body)
        return BalanceAmount(amount=format(decimal_amount(wallet.available_balance), "f"), unit=wallet.currency)
    if provider == "tavily":
        plan = _Usage.model_validate_json(body).account
        if plan.plan_usage < 0 or plan.plan_limit < 0:
            raise ValueError("Negative plan totals")
        return BalanceAmount(amount=str(max(0, plan.plan_limit - plan.plan_usage)), unit="plan_credits")
    credits = _Credits.model_validate_json(body)
    return BalanceAmount(amount=format(decimal_amount(credits.balance), "f"), unit="credits")


async def _read(url: str, headers: dict[str, str], timeout: float) -> httpx2.Response:
    async with get_httpx_client(timeout=timeout, strategy=ProxyStrategy.SMART, follow_redirects=False) as client:
        return await client.get(url, headers=headers)


def search_sources(config: SearchIntegrationConfig, *, byok: bool = False) -> dict[str, Source]:
    sources: dict[str, Source] = {}
    endpoints: dict[ExternalSearchProvider, tuple[
        SearchTinyFishConfig | SearchLinkupConfig | SearchSerperConfig | SearchTavilyConfig, str,
    ]] = {
        "tinyfish": (config.tinyfish, "https://agent.tinyfish.ai/v1/wallet"),
        "linkup": (config.linkup, "/v1/credits/balance"),
        "serper": (config.serper, "/account"),
        "tavily": (config.tavily, "/usage"),
    }
    for provider, (cfg, path) in endpoints.items():
        key = cfg.api_key.strip()
        if not cfg.enabled or not key or key.startswith("YOUR_"):
            sources[provider] = "not_configured"
            continue
        base = cfg.base_url.rstrip("/")
        if (byok or isinstance(cfg, SearchTinyFishConfig)) and base != type(cfg)().base_url:
            sources[provider] = "unsupported"
            continue
        url = path if provider == "tinyfish" else base + path
        if not trusted_router_url(url):
            sources[provider] = "unsupported"
            continue
        headers = {"X-API-Key": key} if provider in ("tinyfish", "serper") else {"Authorization": f"Bearer {key}"}
        sources[provider] = BalanceSource(
            router_connection_id(url, key), partial(_read, url, headers, cfg.timeout_seconds), partial(_parse, provider),
        )
    return sources


def company_search_accounts(company: Company) -> dict[str, BalanceAccount]:
    resolved = resolve_search_config_for_company(platform_config=SearchIntegrationConfig(), company=company)
    sources = search_sources(resolved.config, byok=True)
    return {
        name: BalanceAccount(name, label, sources[name])
        for name, label in SEARCH_ACCOUNTS.items() if resolved.credential_sources[name] == "company"
    }
