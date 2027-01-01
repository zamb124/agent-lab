"""One network policy for Router admission and visibility of the free catalog."""

from functools import lru_cache
from typing import ClassVar, Literal, Self

from linnex_native import (
    normalized_http_origin,
    restrict_router_mode,
    router_choices,
    trusted_router_url,
)
from pydantic import ConfigDict, Field, PrivateAttr, StrictBool, TypeAdapter, model_validator

from core.ai.providers.specs import (
    BALANCE_ENDPOINTS,
    HUGGINGFACE_HUB_MODELS_URL,
    LLM_PROVIDER_DEFAULT_BASE_URLS,
    LLM_PROVIDER_DEFAULT_MODELS_URLS,
    validate_provider_ref,
)
from core.models.base import StrictBaseModel

type ProviderEgress = Literal["direct", "proxy", "direct_then_proxy", "proxy_then_direct", "blocked"]
_MODE = TypeAdapter(ProviderEgress)
_CHOICES = TypeAdapter(tuple[ProviderEgress, ...])


@lru_cache(maxsize=10)
def _choices(mode: ProviderEgress, flexible: bool) -> tuple[ProviderEgress, ...]:
    return _CHOICES.validate_python(router_choices(mode, flexible))


_PROVIDER_ORIGINS = {
    normalized_http_origin(url): provider
    for urls in (BALANCE_ENDPOINTS, LLM_PROVIDER_DEFAULT_BASE_URLS, LLM_PROVIDER_DEFAULT_MODELS_URLS,
                 {"huggingface": HUGGINGFACE_HUB_MODELS_URL})
    for provider, url in urls.items()
}


class RouterEgressPolicy(StrictBaseModel):
    """Network rules are independent of grants and credentials supplied by the deployment."""

    model_config: ClassVar[ConfigDict] = ConfigDict(str_strip_whitespace=False)

    allow_http_connect: StrictBool = False
    http_connect_catalogs: list[str] = Field(default_factory=list)
    http_connect_providers: list[str] = Field(default_factory=list)
    providers: dict[str, ProviderEgress] = Field(default_factory=dict)
    flexible_providers: list[str] = Field(default_factory=list)
    proxy_origins: list[str] = Field(default_factory=list)
    _proxy_origins: set[str] = PrivateAttr(default_factory=set)

    def mode_for(self, provider: str) -> ProviderEgress:
        return self.providers.get(provider, "blocked")

    def permits_http_connect(self, catalog_provider: str | None = None, *, endpoint: str = "") -> bool:
        """A provider exception applies only to its registered HTTPS origins, never to arbitrary URLs."""
        if self.allow_http_connect:
            return True
        if self.http_connect_providers and endpoint.startswith("https://"):
            owner = _PROVIDER_ORIGINS.get(normalized_http_origin(endpoint))
            if owner and owner in self.http_connect_providers and self.mode_for(owner) == "proxy":
                return True
        return (
            catalog_provider is not None and catalog_provider in self.http_connect_catalogs
            and self.mode_for(catalog_provider) == "proxy"
        )

    def choices(self, provider: str) -> tuple[ProviderEgress, ...]:
        """Only deployment-approved destinations allow choosing both transports."""
        return _choices(self.mode_for(provider), provider in self.flexible_providers)

    def scoped(self, overrides: dict[str, ProviderEgress]) -> Self:
        if not overrides:
            return self
        modes = self.providers.copy()
        flexible = set(self.flexible_providers)
        for provider, requested in overrides.items():
            modes[provider] = requested if requested in self.choices(provider) else "blocked"
            if requested in ("direct", "proxy", "blocked"):
                flexible.discard(provider)
        return self.model_copy(update={"providers": modes, "flexible_providers": sorted(flexible)})

    def egress_for(
        self, provider: str, endpoint: str, grant: Literal["direct", "proxy"] = "direct",
    ) -> ProviderEgress:
        """A deployment restriction applies to every caller, including discovery and Free."""
        policy = self.mode_for(provider)
        if policy == "blocked":
            return "blocked"
        origin = normalized_http_origin(endpoint)
        owner = _PROVIDER_ORIGINS.get(origin)
        effective = restrict_router_mode(
            policy, owner is None or owner == provider, grant == "proxy" or origin in self._proxy_origins,
        )
        return _MODE.validate_python(effective)

    @model_validator(mode="after")
    def validate_policy(self) -> Self:
        for provider in self.providers:
            if validate_provider_ref(provider, allowed_platform=tuple(LLM_PROVIDER_DEFAULT_BASE_URLS)) != provider:
                raise ValueError("Expected a canonical Router provider")
        if (len(set(self.flexible_providers)) != len(self.flexible_providers)
                or any(key not in self.providers for key in self.flexible_providers)):
            raise ValueError("Flexible Router providers must be unique configured destinations")
        for kind, names in (("catalogs", self.http_connect_catalogs), ("providers", self.http_connect_providers)):
            if len(set(names)) != len(names) or any(
                name not in LLM_PROVIDER_DEFAULT_MODELS_URLS or self.mode_for(name) != "proxy" for name in names
            ):
                raise ValueError(f"HTTP CONNECT {kind} must be unique proxy-only built-in providers")
        self._proxy_origins = set()
        for origin in self.proxy_origins:
            if not trusted_router_url(origin) or origin != normalized_http_origin(origin):
                raise ValueError("Expected canonical Router origin including port")
            if origin in self._proxy_origins:
                raise ValueError("Duplicate Router proxy origin")
            self._proxy_origins.add(origin)
        return self
