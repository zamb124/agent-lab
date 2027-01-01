"""Company and System network rules projected onto the deployment's transport envelope."""

from typing import Literal

from linnex_native import router_order
from pydantic import TypeAdapter

from core.ai.providers.specs import CUSTOM_PROVIDER_REF_PREFIX
from core.config.models import ProxyConfig
from core.config.router_egress import ProviderEgress, RouterEgressPolicy
from core.http.proxy_pool import approved_proxies
from core.models.identity_models import SYSTEM_COMPANY_ID, Company

_MODES = TypeAdapter(dict[str, ProviderEgress])


def has_permitted_proxy(
    proxy: ProxyConfig, policy: RouterEgressPolicy, *, secure_destination: bool, catalog_provider: str | None = None,
) -> bool:
    return proxy.enabled and bool(approved_proxies(
        proxy.proxies, secure_destination=secure_destination, allow_http_connect=policy.permits_http_connect(catalog_provider),
    ))


async def network_policy(
    deployment: RouterEgressPolicy, company_id: str, *, inherited: bool = False,
) -> RouterEgressPolicy:
    if inherited and company_id == SYSTEM_COMPANY_ID:
        return deployment
    rules = await Company.router_overrides(company_id)
    policy = deployment
    if company_id != SYSTEM_COMPANY_ID:
        # A custom slug is private to its owner, even if another company uses the same name.
        defaults = _MODES.validate_python(rules.get(SYSTEM_COMPANY_ID, {}))
        policy = policy.scoped({k: v for k, v in defaults.items() if not k.startswith(CUSTOM_PROVIDER_REF_PREFIX)})
    return policy if inherited else policy.scoped(_MODES.validate_python(rules.get(company_id, {})))


type RouteAvailability = ProviderEgress | Literal["no_proxy"]


async def scoped_proxy(proxy: ProxyConfig, company_id: str = SYSTEM_COMPANY_ID) -> ProxyConfig:
    policy = await network_policy(proxy.router, company_id)
    return proxy.model_copy(update={"router": policy})


def available_route(proxy: ProxyConfig, provider: str, endpoint: str, *, catalog: bool = False) -> RouteAvailability:
    """Check the first permitted transport. Only Router can authorize a request."""
    mode = proxy.router.egress_for(provider, endpoint)
    order = router_order(mode)
    if order is None:
        return "blocked"
    if "proxy" in order:
        if not has_permitted_proxy(
            proxy, proxy.router, secure_destination=endpoint.startswith("https:"),
            catalog_provider=provider if catalog else None,
        ):
            return "direct" if order[0] == "direct" else "no_proxy"
    return mode
