"""
Фабрика BrowserContext без глобального переиспользования.
"""

from __future__ import annotations

from dataclasses import replace
from hashlib import sha256

from playwright.async_api import ProxySettings

from apps.browser.models.types import (
    BrowserContextHandle,
    BrowserHandle,
    BrowserPage,
    BrowserStorageState,
    ContextSignature,
    TargetClosedError,
)
from apps.browser.services.crawl_proxy import CrawlProxy, proxy_settings
from apps.browser.services.playwright_stealth import apply_stealth_to_context
from core.config import ProxyConfig
from core.http.proxy_pool import ProxyPool, approved_proxies


def _playwright_transport_gone(exc: BaseException) -> bool:
    """
    Playwright/CDP уже оборван (движок упал, закрыл сокет): close() не обязан повторно бросать.
    """
    if isinstance(exc, TargetClosedError):
        return True
    msg = str(exc).lower()
    return any(
        part in msg
        for part in (
            "connection closed",
            "closed while reading",
            "target closed",
            "browser has been closed",
            "websocket",
        )
    )


async def _safe_page_close(page: BrowserPage) -> None:
    try:
        await page.close()
    except Exception as exc:
        if _playwright_transport_gone(exc):
            return
        raise


async def _safe_context_close(context: BrowserContextHandle) -> None:
    try:
        await context.close()
    except Exception as exc:
        if _playwright_transport_gone(exc):
            return
        raise


class ContextFactory:
    """
    Фабрика BrowserContext, ориентированная на строгую изоляцию.

    Мотивация:
    - Создание BrowserContext дорогое, а большинство задач повторяют одинаковый
      профиль (proxy/ua/locale/storage policy).
    - Runtime использует модель "одна бизнес-сессия = один BrowserContext":
      переиспользование контекста между сессиями отключено.

    Связи:
    - Используется `PageLeaseManager` для создания контекстов и вкладок (page).
    - Опирается на `ContextSignature` как каноничный ключ изоляции контекста.

    Важно про границу ответственности:
    - Этот класс не хранит кэш и не знает про `session_id`.
    - Политика "какой контекст принадлежит какой сессии" находится в `PageLeaseManager`.

    Инварианты:
    - `create_context()` создаёт новый BrowserContext.
    - Закрытие (`close_page/close_context`) не должно падать на "transport gone".

    Переиспользование:
    - Стоит: когда нужна строгая изоляция выполнения.
    """
    def __init__(self, *, proxy: ProxyConfig | None = None, crawl_proxy: CrawlProxy | None = None) -> None:
        self._proxy: ProxyConfig = proxy if proxy is not None else ProxyConfig()
        self._crawl_proxy: CrawlProxy | None = crawl_proxy
        self._pool: ProxyPool = ProxyPool()

    def _routes(self, endpoint: str) -> dict[str, ProxySettings | None]:
        policy = self._proxy
        if policy.browser == "blocked":
            return {}
        if policy.browser == "direct":
            return {self._route_id(endpoint, "direct"): None}
        if not policy.enabled:
            return {}
        return {
            self._route_id(endpoint, key): proxy_settings(route)
            for key, route in approved_proxies(policy.proxies).items()
            if route.server.startswith("https://")
        }

    @staticmethod
    def _route_id(endpoint: str, identity: str) -> str:
        return sha256(f"{endpoint}\0{identity}".encode()).hexdigest()

    def permits(self, endpoint: str, signature: ContextSignature) -> bool:
        if self._crawl_proxy is not None and signature.page_mode == "crawl" and self._proxy.browser == "direct":
            return True
        return signature.route_id in self._routes(endpoint)

    async def route(
        self, browser: BrowserHandle, endpoint: str, signature: ContextSignature,
        *, restore_signature_hash: str | None = None, initial_url: str | None = None,
    ) -> tuple[str, ProxySettings | None]:
        """Restore only the original approved route, independently of its current rank."""
        routes = self._routes(endpoint)
        if not routes:
            raise ValueError("Browser has no permitted network route")
        if self._proxy.browser == "direct" and self._crawl_proxy is not None and signature.page_mode == "crawl":
            proxy = await self._crawl_proxy.select(browser, endpoint, initial_url=initial_url)
            if proxy is not None:
                server = proxy.get("server")
                if not server:
                    raise ValueError("Missing browser proxy server")
                routes = {self._route_id(endpoint, server): proxy}
        if restore_signature_hash is not None:
            for route_id, proxy in routes.items():
                if replace(signature, route_id=route_id).stable_hash() == restore_signature_hash:
                    return route_id, proxy
            raise ValueError("Session state belongs to another browser route or context")
        selected = self._pool.routes(endpoint, list(routes), 1)[0]
        return selected, routes[selected]

    async def create_context(
        self,
        browser: BrowserHandle,
        proxy: ProxySettings | None,
        signature: ContextSignature,
        storage_state: BrowserStorageState | None,
    ) -> BrowserContextHandle:
        context = await browser.new_context(
            locale=signature.locale,
            timezone_id=signature.timezone_id,
            proxy=proxy,
            user_agent=signature.user_agent,
            storage_state=storage_state,
            service_workers="block",
        )
        try:
            await apply_stealth_to_context(context, signature)
        except BaseException:
            await self.close_context(context)
            raise
        return context

    async def create_page(self, context: BrowserContextHandle) -> BrowserPage:
        return await context.new_page()

    async def close_page(self, page: BrowserPage) -> None:
        await _safe_page_close(page)

    async def close_context(self, context: BrowserContextHandle) -> None:
        await _safe_context_close(context)
