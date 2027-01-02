"""Account reads. Only Router control decrypts BYOK credentials against the current profile."""

from dataclasses import dataclass, field
from decimal import localcontext
from functools import partial

from pydantic import Field

from core.ai.company_settings import decrypt_secret
from core.ai.company_settings.schema import (
    CompanyAIProviders,
)
from core.ai.inference import invoke
from core.ai.llm_config import router_connection_id
from core.ai.providers import (
    LLM_PROVIDER_DEFAULT_BASE_URLS,
    LLM_PROVIDER_DEFAULT_MODELS_URLS,
    OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER,
    provider_display_name,
)
from core.ai.providers.specs import BALANCE_ENDPOINTS, CUSTOM_PROVIDER_REF_PREFIX
from core.ai.router_network import available_route
from core.config.llm_openai_compat import (
    collect_provider_api_keys,
    llm_provider_block,
    normalize_llm_api_key,
    provider_catalog_urls,
)
from core.config.models import (
    CailaProviderConfig,
    DeepInfraProviderConfig,
    HuggingFaceProviderConfig,
    LLMConfig,
    OpenRouterProviderConfig,
    ProxyConfig,
    RequestyProviderConfig,
    YandexLLMProviderConfig,
)
from core.models import StrictBaseModel
from core.provider_balances import (
    BalanceAccount,
    BalanceAmount,
    BalanceSource,
    BlockedBalanceSource,
    InactiveSource,
    Source,
    decimal_amount,
)
from core.request_scope import CompanyScope


@dataclass(frozen=True)
class BalanceConnection:
    endpoint: str
    key: str = field(repr=False)

    @property
    def revision(self) -> str:
        return router_connection_id(self.endpoint, self.key)


def free_limit_connections(llm: LLMConfig) -> list[BalanceConnection]:
    """Only platform inference keys on the canonical account and catalog origins."""
    provider = "openrouter"
    cfg = llm.openrouter
    base = LLM_PROVIDER_DEFAULT_BASE_URLS[provider]
    if cfg is None or provider_catalog_urls(provider, cfg) != (base, LLM_PROVIDER_DEFAULT_MODELS_URLS[provider]):
        return []
    return [BalanceConnection(f"{base}/key", key) for key in collect_provider_api_keys(cfg)]


def balance_connection(
    llm: LLMConfig, provider: str,
) -> BalanceConnection | InactiveSource:
    if provider not in OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER:
        return "unsupported"
    cfg = llm_provider_block(llm, provider)
    if cfg is None:
        return "not_configured"
    keys = collect_provider_api_keys(cfg)
    if provider not in BALANCE_ENDPOINTS:
        return "unsupported" if keys else "not_configured"
    if not cfg.base_url or cfg.base_url.rstrip("/") != LLM_PROVIDER_DEFAULT_BASE_URLS[provider]:
        return "unsupported"
    endpoint = BALANCE_ENDPOINTS[provider]
    if isinstance(cfg, CailaProviderConfig):
        if not keys:
            return "not_configured"
        if not cfg.billing_account_id:
            return "billing_required"
        return BalanceConnection(f"{endpoint}/{cfg.billing_account_id}/balance", keys[0])
    if isinstance(cfg, YandexLLMProviderConfig):
        token = normalize_llm_api_key(cfg.billing_iam_token)
        if not cfg.billing_account_id or not token:
            return "billing_required" if keys else "not_configured"
        return BalanceConnection(f"{endpoint}/{cfg.billing_account_id}", token)
    if isinstance(cfg, (
        OpenRouterProviderConfig, DeepInfraProviderConfig, HuggingFaceProviderConfig, RequestyProviderConfig,
    )):
        billing_key = normalize_llm_api_key(cfg.billing_api_key)
        if billing_key:
            return BalanceConnection(endpoint, billing_key)
    if not keys:
        return "not_configured"
    return BalanceConnection(endpoint, keys[0])


class _Account(StrictBaseModel):
    # Router strips provider profiles, payment details and any other account metadata.
    credit: str
    used: str
    currency: str = Field(pattern=r"^([A-Z]{3}|caps)$")


def _amount(provider: str, body: bytes) -> BalanceAmount:
    account = _Account.model_validate_json(body)
    with localcontext() as context:
        context.prec = 40
        credit, used = decimal_amount(account.credit), decimal_amount(account.used)
        if provider == "caila":
            remaining = credit / 50_000_000_000
        elif provider == "mistral":
            if credit < 0 or not 0 <= used <= 100:
                raise ValueError("Invalid period budget")
            remaining = credit * (100 - used) / 100
        else:
            remaining = credit - used
    return BalanceAmount(
        amount=format(remaining, "f"), unit=account.currency, estimated=provider in ("deepinfra", "mistral"),
        period_budget=provider == "mistral",
    )


def _source(
    proxy: ProxyConfig, provider: str, endpoint: str | None, revision: str, scope: CompanyScope | None = None,
) -> Source:
    if not endpoint:
        return "unsupported"
    route = available_route(proxy, provider, endpoint)
    if route == "blocked":
        return BlockedBalanceSource(revision, "denied")
    if route == "no_proxy":
        return BlockedBalanceSource(revision, "unavailable")
    return BalanceSource(
        revision,
        partial(invoke, "balance", {"model": revision}, purpose="balance", provider=provider,
                byok=scope is not None, balance_scope=scope, timeout=95),
        partial(_amount, provider),
    )


def manual_balance_statuses(llm: LLMConfig) -> dict[str, InactiveSource]:
    """Only Router control has the complete key inventory for accounts with no billing API."""
    return {
        provider: status for provider in OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER
        if provider not in BALANCE_ENDPOINTS and isinstance(status := balance_connection(llm, provider), str)
    }


def ai_sources(llm: LLMConfig, proxy: ProxyConfig) -> dict[str, Source]:
    sources: dict[str, Source] = {}
    for provider in OPENAI_COMPATIBLE_LLM_PROVIDER_ORDER:
        connection = balance_connection(llm, provider)
        if isinstance(connection, str):
            sources[provider] = connection
            continue
        sources[provider] = _source(proxy, provider, connection.endpoint, connection.revision)
    return sources


@dataclass(frozen=True)
class _CompanyConnection:
    provider: str
    label: str
    capability: str | None
    encrypted: str = field(repr=False)
    base_url: str | None
    ref: str

    @property
    def endpoint(self) -> str | None:
        # Account IDs belong to the payer. Never inherit platform IDs for company keys.
        default = LLM_PROVIDER_DEFAULT_BASE_URLS.get(self.provider)
        if not default or self.provider in ("yandex", "caila") or (self.base_url or default).rstrip("/") != default:
            return None
        return BALANCE_ENDPOINTS.get(self.provider)


def _company_connections(profile: CompanyAIProviders) -> dict[str, _CompanyConnection]:
    accounts: dict[str, _CompanyConnection] = {}
    for ref, connection in profile.connections.items():
        provider = connection.provider
        tasks = profile.connection_tasks(ref)
        label = provider_display_name(provider)
        if label != connection.label:
            label = f"{label} · {connection.label}"
        revision = router_connection_id(f"balance/{ref}/{provider}", connection.api_key_encrypted)
        accounts[revision] = _CompanyConnection(
            provider, label, tasks[0] if len(tasks) == 1 else None,
            connection.api_key_encrypted, connection.base_url, ref,
        )
    for custom in profile.custom_providers:
        ref = f"{CUSTOM_PROVIDER_REF_PREFIX}{custom.id}"
        revision = custom.connection_id
        provider = next((name for name, url in LLM_PROVIDER_DEFAULT_BASE_URLS.items()
                         if url == custom.base_url.rstrip("/")), ref)
        accounts[revision] = _CompanyConnection(provider, custom.label, None, custom.api_key_encrypted, custom.base_url, ref)
    return accounts


def company_ai_accounts(profile: CompanyAIProviders, scope: CompanyScope, proxy: ProxyConfig) -> dict[str, BalanceAccount]:
    return {
        revision: BalanceAccount(
            item.provider, item.label, _source(proxy, item.provider, item.endpoint, revision, scope),
            item.capability, item.ref,
        )
        for revision, item in _company_connections(profile).items()
    }


def approved_balance_connections(profile: CompanyAIProviders) -> list[tuple[str, str, BalanceConnection]]:
    """Only company connections with an approved balance endpoint can be published."""
    return [
        (item.provider, revision, BalanceConnection(endpoint, decrypt_secret(item.encrypted)))
        for revision, item in _company_connections(profile).items() if (endpoint := item.endpoint)
    ]


def company_balance_connection(
    profile: CompanyAIProviders, provider: str, revision: str,
) -> BalanceConnection | None:
    item = _company_connections(profile).get(revision)
    if not item or item.provider != provider or not item.endpoint:
        return None
    return BalanceConnection(item.endpoint, decrypt_secret(item.encrypted))
