"""Доступность внешних способов входа пользователя платформы."""

from ipaddress import IPv4Address, IPv6Address, ip_address

from core.config.models import AuthConfig, GeoIpConfig
from core.geoip import get_geoip_resolver
from core.logging import get_logger
from core.models.identity_models import AuthProvider

logger = get_logger(__name__)

DOMESTIC_PROVIDERS = frozenset({AuthProvider.YANDEX, AuthProvider.VK, AuthProvider.SBER})


def _address(value: str) -> IPv4Address | IPv6Address:
    address = ip_address(value.strip())
    if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


def foreign_login_allowed(
    auth: AuthConfig, geoip: GeoIpConfig, *, peer_host: str | None, forwarded_for: list[str]
) -> bool:
    """Учитываем только подтверждённую зарубежную сеть. Цепочка прокси идёт от сервера к клиенту."""
    if auth.foreign_login_mode != "disabled_in_ru" or not geoip.enabled or not peer_host:
        return False
    try:
        address = _address(peer_host)
        if any(address in network for network in auth.trusted_proxy_networks):
            if len(forwarded_for) != 1:
                return False
            for hop in reversed(forwarded_for[0].split(",")):
                address = _address(hop)
                if not any(address in network for network in auth.trusted_proxy_networks):
                    break
            else:
                return False
    except ValueError:
        return False

    if not address.is_global or address.is_multicast:
        return False
    try:
        country = get_geoip_resolver(geoip).country_of(str(address))
    except (OSError, EOFError, ValueError):
        logger.error("auth.geoip_unavailable")
        return False
    return (
        len(country) == 2 and country.isascii() and country.isalpha()
        and country.isupper() and country not in {"RU", "ZZ"}
    )
