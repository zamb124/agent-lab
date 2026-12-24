"""
Конфигурация сервиса browser (Browser Runtime).
"""

from __future__ import annotations

from typing import ClassVar, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from apps.browser.models.types import BrowserRuntimeSettingsView
from apps.browser.services.crawl_proxy import CrawlProxy, proxy_settings
from core.config import BaseSettings
from core.config.service_settings import ServiceSettingsCache
from core.http.proxy_pool import approved_proxies


class BrowserRuntimeIntegrationConfig(BaseModel):
    """
    Конфигурация Browser Runtime, из которой собирается рабочий фасад сервиса.

    Мотивация:
    - Держать все runtime-переключатели в одном месте и валидировать их на старте.
    - Разделить transport-настройки, lifecycle параметры и выбор backend-а.

    Связи:
    - Читается `BrowserSettings` и преобразуется в `BrowserRuntimeSettingsView`.
    - Определяет CDP endpoint-ы и backend адаптера control API.

    Состояние:
    - Набор pydantic-полей с валидацией диапазонов и допустимых значений.

    Инварианты:
    - Неизвестные поля запрещены (`extra="forbid"`).
    - `default_page_ttl_sec` и `warm_idle_sec` валидируются на неотрицательные границы.
    - `control_backend` ограничен перечислением поддержанных реализаций.

    Переиспользование:
    - Стоит: для всех окружений (dev/test/prod), где нужен единый контракт настроек.
    """
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    default_endpoint_key: str = Field(default="default")
    cdp_url: str = Field(default="")
    crawl_probe_url: str = ""
    crawl_pool_enabled: bool = False
    cdp_endpoints: dict[str, str] = Field(default_factory=dict)
    default_page_ttl_sec: int = Field(default=300, ge=60)
    warm_idle_sec: int = Field(default=300, ge=0)
    reaper_interval_sec: int = Field(default=60, ge=5)
    max_contexts: int = Field(default=50, ge=0)
    session_state_ttl_sec: int = Field(default=3600, ge=60)
    init_scripts_version: str = Field(default="v1")
    control_backend: Literal["playwright", "browser_use", "agent_browser"] = Field(
        default="playwright",
    )
    crawl_fetch_max_inflight: int = Field(default=5, ge=1)


class BrowserSettings(BaseSettings):
    """
    Корневой settings-объект сервиса browser.

    Связи:
    - Создаётся в `get_browser_settings` через общий загрузчик конфигурации.
    - Передаётся в BrowserDi и далее преобразуется в runtime view.

    Состояние:
    - Содержит секцию `browser` с runtime-параметрами.

    Инварианты:
    - `browser` всегда присутствует (даже при дефолтной инициализации).

    Мотивация:
    - Подключить browser runtime к общей платформенной схеме загрузки настроек.

    Переиспользование:
    - Стоит: как единый settings-класс сервиса browser.
    """
    # Only the test-stack probe consumes ambient proxy settings.
    https_proxy: SecretStr | None = Field(default=None, exclude=True, repr=False)
    no_proxy: str = Field(default="", exclude=True, repr=False)

    browser: BrowserRuntimeIntegrationConfig = Field(
        default_factory=BrowserRuntimeIntegrationConfig,
    )


@runtime_checkable
class HasBrowserRuntimeConfig(Protocol):
    """
    Минимальный типовой контракт для функций, которым нужен доступ к `settings.browser`.

    Связи:
    - Используется `settings_to_runtime_view` для типобезопасного доступа к полям runtime.

    Инварианты:
    - Реализация обязана иметь атрибут `browser` типа `BrowserRuntimeIntegrationConfig`.

    Мотивация:
    - Ослабить типовую связанность helper-функций с конкретным классом settings.

    Переиспользование:
    - Стоит: в helper-функциях, которым важен только доступ к `browser`.
    """
    browser: BrowserRuntimeIntegrationConfig


_settings_cache = ServiceSettingsCache("browser", BrowserSettings)
get_browser_settings = _settings_cache.get
reset_browser_settings = _settings_cache.reset


def settings_to_runtime_view(settings: HasBrowserRuntimeConfig) -> BrowserRuntimeSettingsView:
    cfg = settings.browser
    endpoints = dict(cfg.cdp_endpoints)
    if cfg.cdp_url:
        endpoints[cfg.default_endpoint_key] = cfg.cdp_url
    if len(endpoints) == 0:
        raise ValueError(
            "CDP endpoint is not set: specify browser.cdp_url or browser.cdp_endpoints "
            + "(for example ENV BROWSER__CDP_URL)."
        )
    if cfg.default_endpoint_key not in endpoints:
        raise ValueError(
            f"default_endpoint_key={cfg.default_endpoint_key!r} is missing from browser.cdp_endpoints"
        )
    empty_keys = sorted(key for key, value in endpoints.items() if not value)
    if len(empty_keys) > 0:
        joined = ", ".join(empty_keys)
        raise ValueError(f"Empty CDP URL for endpoint(s): {joined}")
    return BrowserRuntimeSettingsView(
        default_endpoint_key=cfg.default_endpoint_key,
        cdp_urls_by_endpoint=endpoints,
        default_page_ttl_sec=cfg.default_page_ttl_sec,
        warm_idle_sec=cfg.warm_idle_sec,
        init_scripts_version=cfg.init_scripts_version,
        control_backend=cfg.control_backend,
        reaper_interval_sec=cfg.reaper_interval_sec,
        max_contexts=cfg.max_contexts,
        session_state_ttl_sec=cfg.session_state_ttl_sec,
        crawl_fetch_max_inflight=cfg.crawl_fetch_max_inflight,
    )


def crawl_proxy(settings: BrowserSettings) -> CrawlProxy | None:
    probe = settings.browser.crawl_probe_url
    policy = settings.proxy
    if not settings.testing or not probe or policy.browser != "direct":
        return None
    if (policy.enabled or settings.browser.crawl_pool_enabled) and policy.proxies:
        routes = approved_proxies(policy.proxies, allow_http_connect=policy.router.allow_http_connect)
    elif settings.https_proxy is not None:
        routes = approved_proxies([settings.https_proxy.get_secret_value()], allow_http_connect=True)
    else:
        return None
    if not routes:
        raise ValueError("Invalid browser test proxy")
    return CrawlProxy(probe, {key: proxy_settings(route, settings.no_proxy) for key, route in routes.items()})
