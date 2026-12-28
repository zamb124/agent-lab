"""Локальная DB-IP с двумя странами для настоящего конвейера входа."""

import gzip
from collections.abc import Iterator
from contextlib import contextmanager
from ipaddress import IPv4Network
from pathlib import Path

from core.config import get_settings, set_settings
from core.config.models import GeoIpConfig
from core.geoip.resolver import reset_geoip_resolver


@contextmanager
def regional_login(tmp_path: Path) -> Iterator[None]:
    path = tmp_path / "login.csv.gz"
    with gzip.open(path, "wt", encoding="ascii") as output:
        output.write(
            "8.8.8.8,8.8.8.8,US\n"
            "77.88.8.8,77.88.8.8,RU\n"
            "99.0.0.0,99.255.255.255,ZZ\n"
            "2001:4860:4860::8888,2001:4860:4860::8888,US\n"
            "2a02:6b8::1,2a02:6b8::1,RU\n"
        )
    original = get_settings()
    auth = original.auth.model_copy(update={
        "foreign_login_mode": "disabled_in_ru",
        "trusted_proxy_networks": [IPv4Network("127.0.0.1/32"), IPv4Network("10.0.0.0/24")],
    })
    reset_geoip_resolver()
    set_settings(original.model_copy(update={"auth": auth, "geoip": GeoIpConfig(enabled=True, db_path=str(path))}))
    try:
        yield
    finally:
        set_settings(original)
        reset_geoip_resolver()
