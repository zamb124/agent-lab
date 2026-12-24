"""Company and System network rules projected onto the deployment's transport envelope."""

from pydantic import TypeAdapter

from core.ai.providers.specs import CUSTOM_PROVIDER_REF_PREFIX
from core.config.models import ProxyConfig
from core.config.router_egress import ProviderEgress, RouterEgressPolicy
from core.http.proxy_pool import approved_proxies
from core.models.identity_models import SYSTEM_COMPANY_ID, Company

_MODES = TypeAdapter(dict[str, ProviderEgress])


def has_permitted_proxy(proxy: ProxyConfig, policy: RouterEgressPolicy, *, secure_destination: bool) -> bool:
    return proxy.enabled and bool(approved_proxies(
        proxy.proxies, secure_destination=secure_destination, allow_http_connect=policy.allow_http_connect,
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
