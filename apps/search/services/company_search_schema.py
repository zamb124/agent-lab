"""Public projection of company search settings."""

from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict

from core.search.company_settings import SearchCredentialSource
from core.search.providers import ExternalSearchProvider


class CompanySearchProviderView(BaseModel):
    """Настройки провайдера для UI компании: ключ замаскирован, платформенный слой — флагами."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    provider_id: ExternalSearchProvider
    enabled: bool
    credential_source: SearchCredentialSource
    configured: bool
    key_masked: str | None = None
    base_url: str | None = None
    timeout_seconds: float | None = None
    platform_enabled: bool
    platform_base_url: str | None = None
    platform_key_configured: bool
    depth: Literal["fast", "standard", "deep"] | None = None
    search_depth: Literal["basic", "advanced"] | None = None
    topic: Literal["general", "news", "finance"] | None = None
    include_answer: bool | None = None


class CompanySearchProvidersResponse(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    provider_order: list[ExternalSearchProvider]
    providers: list[CompanySearchProviderView]
