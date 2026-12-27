"""Runtime-пререндер публичных страниц: DSD-снапшоты через apps/browser + Redis-кэш.

Снапшот — это ответ всем (не только ботам): краулеры и LLM-боты получают
полный HTML с контентом, JSON-LD и hreflang, пользователи — мгновенный
first paint с последующей lit-гидратацией.

Ключ кэша включает ``deployment_version`` — выкат нового бандла автоматически
инвалидирует снапшоты без ручной чистки. При недоступности browser-сервиса
возвращается ``None`` и ``serve_spa`` отдаёт обычную оболочку (fail-open).
"""

from __future__ import annotations

import asyncio

from apps.frontend.config import FrontendSettings
from apps.frontend.seo.pages import (
    PUBLIC_PAGES,
    SEO_LOCALES,
    PublicPage,
    SeoLocale,
    localized_marketing_path,
)
from apps.frontend.seo.postprocess import postprocess_snapshot
from apps.frontend.seo.validate_page import page_errors
from core.clients.browser_fetch_client import BrowserFetchClient
from core.clients.redis_client import RedisClient
from core.logging import get_logger
from core.platform_brand.resolver import (
    platform_public_base_url,
    resolve_brand_or_primary,
    resolve_seo_base_url,
)

logger = get_logger(__name__)

# Маркер: serve_spa по этому query-параметру отдаёт оболочку, не снапшот —
# без него пререндер пошёл бы в собственный endpoint и зациклился.
SNAPSHOT_BYPASS_PARAM = "spa_shell"

_SNAPSHOT_TTL_SECONDS = 6 * 60 * 60
# Stale-слой живёт намного дольше свежего ключа: при истечении TTL,
# холодном выкате или фейле рендера краулер получает последний удачный
# DSD-контент, а не оболочку — классический stale-while-revalidate.
_SNAPSHOT_STALE_TTL_SECONDS = 7 * 24 * 60 * 60
# Одна попытка на страницу в минуту для всех реплик. Срок длиннее таймаута Browser.
_SNAPSHOT_RETRY_SECONDS = 60
_WARMUP_INTERVAL_SECONDS = 60 * 60
_WARMUP_REFRESH_TTL_FLOOR = _SNAPSHOT_TTL_SECONDS // 2
_SNAPSHOT_NAV_TIMEOUT_MS = 30_000
_SNAPSHOT_SERVICE_TIMEOUT_SECONDS = 45.0
# i18n-бандлы и API грузятся fetch/xhr — блокируем только не влияющее на DOM.
_SNAPSHOT_BLOCK_RESOURCES = ["image", "media", "font", "eventsource", "websocket", "manifest"]


class SeoSnapshotService:
    def __init__(
        self,
        browser_fetch_client: BrowserFetchClient,
        redis_client: RedisClient,
        frontend_settings: FrontendSettings,
    ) -> None:
        self._browser: BrowserFetchClient = browser_fetch_client
        self._redis: RedisClient = redis_client
        self._settings: FrontendSettings = frontend_settings

    @staticmethod
    def _normalized(path: str) -> str:
        """Сегмент ключа для пути: ``""`` (корень) → ``root``."""
        stripped = path.strip("/")
        return stripped if stripped else "root"

    def _cache_key(self, path: str, locale: str) -> str:
        version = self._settings.server.deployment_version
        version_key = version if version else "dev"
        return f"seo:snap:{version_key}:{locale}:{self._normalized(path)}"

    def _stale_key(self, path: str, locale: str) -> str:
        return f"seo:snapstale:{locale}:{self._normalized(path)}"

    def _fetch_url(self, path: str, locale: SeoLocale) -> str:
        localized = localized_marketing_path(path, locale)
        suffix = f"/{localized}" if localized else "/"
        return f"{platform_public_base_url().rstrip('/')}{suffix}?{SNAPSHOT_BYPASS_PARAM}=1"

    async def snapshot_html(self, page: PublicPage, locale: SeoLocale) -> str | None:
        """Публичный запрос только читает кэш. Весь рендер принадлежит прогреву."""
        try:
            async with asyncio.timeout(0.25):
                html = await self._redis.get(self._cache_key(page.path, locale))
                source = "fresh"
                if not html:
                    html = await self._redis.get(self._stale_key(page.path, locale))
                    source = "stale" if html else "miss"
        except Exception as exc:
            logger.warning("seo.snapshot.cache_get_failed", error=str(exc))
            return None
        logger.info("seo.snapshot.served", path=page.path, locale=locale, source=source)
        return html or None

    async def _render_store(self, page: PublicPage, locale: SeoLocale) -> None:
        """Живой рендер → postprocess → запись свежего и stale ключей."""
        try:
            response = await self._browser.fetch_html(
                self._fetch_url(page.path, locale),
                timeout_ms=_SNAPSHOT_NAV_TIMEOUT_MS,
                service_timeout_seconds=_SNAPSHOT_SERVICE_TIMEOUT_SECONDS,
                locale="en-US" if locale == "en" else "ru-RU",
                wait_selector=page.wait_selector,
                html_capture="dsd",
                block_resource_types=list(_SNAPSHOT_BLOCK_RESOURCES),
            )
        except Exception as exc:
            logger.warning(
                "seo.snapshot.fetch_failed",
                path=page.path,
                locale=locale,
                error=str(exc),
            )
            return
        try:
            base = resolve_seo_base_url()
            html = postprocess_snapshot(
                response.html,
                page=page,
                locale=locale,
                brand=resolve_brand_or_primary(None),
                seo_base_url=base,
            )
            # Не затираем последний удачный снимок при сбое локализации или рендера.
            errors = page_errors(html, base, page.path, locale)
            if errors:
                raise ValueError(", ".join(errors[:5]))
        except Exception as exc:
            logger.warning(
                "seo.snapshot.postprocess_failed",
                path=page.path,
                locale=locale,
                error=str(exc),
            )
            return
        for key, ttl in (
            (self._stale_key(page.path, locale), _SNAPSHOT_STALE_TTL_SECONDS),
            (self._cache_key(page.path, locale), _SNAPSHOT_TTL_SECONDS),
        ):
            if not await self._redis.set(key, html, ttl=ttl):
                logger.warning("seo.snapshot.cache_set_failed", path=page.path, locale=locale)
                return
        logger.info("seo.snapshot.wrote", path=page.path, locale=locale, bytes=len(html))

    async def _warmup_pass(
        self, pending: list[tuple[PublicPage, SeoLocale]]
    ) -> list[tuple[PublicPage, SeoLocale]]:
        keys = [self._cache_key(page.path, locale) for page, locale in pending]
        ttls = await self._redis.ttl_batch(keys)
        for (page, locale), key, ttl in zip(pending, keys, ttls, strict=True):
            if ttl >= _WARMUP_REFRESH_TTL_FLOOR:
                continue
            try:
                if await self._redis.set_nx(f"{key}:warming", "1", ttl_seconds=_SNAPSHOT_RETRY_SECONDS):
                    await self._render_store(page, locale)
            except Exception as exc:
                logger.warning(
                    "seo.snapshot.warmup_page_failed",
                    path=page.path,
                    locale=locale,
                    error=str(exc),
                )
        remaining = await self._redis.ttl_batch(keys)
        missed: list[tuple[PublicPage, SeoLocale]] = []
        for (page, locale), ttl in zip(pending, remaining, strict=True):
            if ttl < _WARMUP_REFRESH_TTL_FLOOR:
                missed.append((page, locale))
            logger.info(
                "seo.snapshot.age", path=page.path, locale=locale,
                age_seconds=_SNAPSHOT_TTL_SECONDS - ttl if ttl >= 0 else None,
            )
        return missed

    async def _warmup_cycle(self) -> bool:
        """Один цикл прогрева: весь реестр + повтор по промахам после паузы."""
        pending: list[tuple[PublicPage, SeoLocale]] = [
            (page, locale) for page in PUBLIC_PAGES for locale in SEO_LOCALES
        ]
        total = len(pending)
        missed = await self._warmup_pass(pending)
        if missed:
            await asyncio.sleep(_SNAPSHOT_RETRY_SECONDS)
            missed = await self._warmup_pass(missed)
        if missed:
            logger.error("seo.snapshot.warmup_failed", failed=len(missed), total=total)
            return False
        logger.info("seo.snapshot.warmup_ok", warmed=total)
        return True

    async def warmup_public_pages(self) -> None:
        """Один фоновый цикл на процесс, повтор по промахам с ограничением частоты."""
        while True:
            ready = False
            try:
                ready = await self._warmup_cycle()
            except Exception as exc:
                logger.error(
                    "seo.snapshot.warmup_cycle_failed",
                    **{"exception.type": type(exc).__name__},
                    error=str(exc),
                )
            await asyncio.sleep(_WARMUP_INTERVAL_SECONDS if ready else 5 * _SNAPSHOT_RETRY_SECONDS)
