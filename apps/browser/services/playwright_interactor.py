"""
Playwright-реализация BrowserInteractor (§17).
"""

from __future__ import annotations

import asyncio
from typing import Literal

from apps.browser.models.types import (
    SELECTOR_PREFIX,
    BrowserAcquireRequest,
    BrowserAcquireResult,
    BrowserContextHandle,
    BrowserFetchRequest,
    BrowserFetchResult,
    BrowserPage,
    BrowserRuntimeSettingsView,
    ContextSignature,
    SessionStateBlob,
)
from apps.browser.services.cdp_pool import CDPConnectionPool
from apps.browser.services.page_html_capture import capture_settled_value
from apps.browser.services.page_lease_manager import PageLeaseManager
from apps.browser.services.session_store import SessionStateStore, origin_from_url
from core.files.create_spec import FileCreateSpec, FilePostCreate, FileSourceKind, FileSourceRef
from core.files.registry import default_retention_for_source
from core.files.service import FilesService


class PlaywrightBrowserInteractor:
    """
    Реализация `BrowserInteractor` поверх Playwright + CDP.

    Мотивация:
    - Сконцентрировать все "браузерные действия" в одном слое: acquire/fetch/state/release.
    - Спрятать детали Playwright от API и adapter-слоя, оставив стабильный контракт.

    Связи:
    - Получает Browser из `CDPConnectionPool`.
    - Делегирует выдачу/освобождение page в `PageLeaseManager`.
    - Сохраняет и восстанавливает состояние через `SessionStateStore`.

    Состояние:
    - Ссылки на pool/store/lease manager и runtime-настройки.

    Инварианты:
    - Acquire всегда использует валидный endpoint из настроек.
    - `fetch` принимает только поддержанные `wait_policy`.
    - Произвольный пользовательский код не исполняется внутри browser runtime.

    Что именно переиспользуется:
    - Browser transport переиспользуется через `CDPConnectionPool` (по endpoint).
    - BrowserContext закреплён за `session_id` через `PageLeaseManager` (одна сессия -> один контекст).
      Переиспользование контекста между разными сессиями отключено.
    - Page не переиспользуется автоматически: на каждый lease выдаётся новая вкладка в контексте сессии.

    Переиспользование:
    - Стоит: как default interactor для CDP-движков (Lightpanda/Chromium) и control API.
    - Не стоит: если нужен альтернативный движок/протокол; тогда лучше реализовать
      новый interactor под тот же `BrowserInteractor` контракт.
    """
    def __init__(
        self,
        *,
        pool: CDPConnectionPool,
        session_store: SessionStateStore,
        lease_manager: PageLeaseManager,
        settings: BrowserRuntimeSettingsView,
        files_service: FilesService,
    ) -> None:
        self._pool: CDPConnectionPool = pool
        self._store: SessionStateStore = session_store
        self._leases: PageLeaseManager = lease_manager
        self._settings: BrowserRuntimeSettingsView = settings
        self._files_service: FilesService = files_service

    def _cdp_url(self, endpoint_key: str) -> str:
        urls = self._settings.cdp_urls_by_endpoint
        if endpoint_key not in urls:
            raise KeyError(f"No CDP URL for endpoint_key={endpoint_key}")
        url = urls[endpoint_key]
        if not url:
            raise ValueError(f"Empty CDP URL for endpoint_key={endpoint_key}")
        return url

    async def acquire(self, req: BrowserAcquireRequest) -> BrowserAcquireResult:
        cdp_url = self._cdp_url(req.endpoint_key)
        browser = await self._pool.acquire_browser(req.endpoint_key, cdp_url)
        blob: SessionStateBlob | None = None
        if req.restore_state_key is not None:
            blob = await self._store.get(req.restore_state_key)
            _ = origin_from_url(blob.current_url)
        _context, page, cold_start = await self._leases.lease_page(
            browser,
            req.endpoint_key,
            req.context_signature,
            req.session_id,
            storage_state=blob.storage_state if blob is not None else None,
            restore_signature_hash=blob.context_signature_hash if blob is not None else None,
            initial_url=req.initial_url if blob is None else blob.current_url,
            session_mode=req.session_mode,
            page_ttl_sec=self._settings.default_page_ttl_sec,
            warm_idle_sec=self._settings.warm_idle_sec,
        )
        if blob is not None:
            try:
                _ = await page.goto(blob.current_url, wait_until="domcontentloaded", timeout=req.timeout_ms)
                await self._apply_session_storage(page, blob)
            except (Exception, asyncio.CancelledError):
                await self._leases.release_page(page, warm_idle_sec=0, session_mode_override="restore")
                raise
        return BrowserAcquireResult(
            page=page,
            context=page.context,
            browser_id=req.endpoint_key,
            cold_start=cold_start,
            endpoint_key=req.endpoint_key,
            context_signature_hash=(await self._leases.context_signature_for_context(_context)).stable_hash(),
        )

    async def fetch(self, page: BrowserPage, req: BrowserFetchRequest) -> BrowserFetchResult:
        wait_policy = req.wait_policy
        timeout = req.navigation_timeout_ms
        state: Literal["domcontentloaded", "networkidle"] = "domcontentloaded"
        css = None
        if wait_policy.startswith(SELECTOR_PREFIX):
            css = wait_policy[len(SELECTOR_PREFIX) :]
            if not css:
                raise ValueError("wait_policy selector: non-empty CSS is required")
        elif wait_policy == "networkidle":
            state = "networkidle"
        elif wait_policy != "domcontentloaded":
            raise ValueError(
                f"Unknown wait_policy: {wait_policy} "
                + "(expected domcontentloaded, networkidle, selector:...)"
            )

        response = await page.goto(req.url, wait_until=state, timeout=timeout)
        if css is not None:
            _ = await page.wait_for_selector(css, timeout=timeout)
        final_url = page.url
        status_code: int | None = None
        response_headers: dict[str, str] = {}
        if response is not None:
            status_code = response.status
            response_headers = dict(response.headers)

        html = await capture_settled_value(
            page,
            capture=page.content,
            navigation_timeout_ms=timeout,
            state=state,
        )

        shot_ref: str | None = None
        pdf_ref: str | None = None
        snap_ref: str | None = None
        if req.screenshot:
            shot_bytes = await page.screenshot(
                type="png",
                full_page=False,
                timeout=5_000,
                animations="disabled",
            )
            shot_ref = await self._store_artifact(
                data=shot_bytes,
                original_name="page.png",
                content_type="image/png",
                final_url=final_url,
            )
        if req.capture_pdf:
            pdf_bytes = await page.pdf()
            pdf_ref = await self._store_artifact(
                data=pdf_bytes,
                original_name="page.pdf",
                content_type="application/pdf",
                final_url=final_url,
            )
        if req.snapshot:
            snap_ref = await self._store_artifact(
                data=html.encode("utf-8"),
                original_name="snapshot.html",
                content_type="text/html",
                final_url=final_url,
            )

        return BrowserFetchResult(
            final_url=final_url,
            status_code=status_code,
            response_headers=response_headers,
            html=html,
            screenshot_ref=shot_ref,
            pdf_ref=pdf_ref,
            snapshot_ref=snap_ref,
            anti_bot_signals={},
        )

    async def _store_artifact(
        self,
        *,
        data: bytes,
        original_name: str,
        content_type: str,
        final_url: str,
    ) -> str:
        """
        Сохранить артефакт навигации (скриншот/pdf/html) в S3 и вернуть file_id.

        Локальные пути не возвращаем: file_id — платформенная retrievable-ссылка,
        которую вызывающие сервисы/агенты читают через файловый API.
        """
        spec = FileCreateSpec(
            source_kind=FileSourceKind.GENERATED_EPHEMERAL,
            source_ref=FileSourceRef(),
            retention=default_retention_for_source(FileSourceKind.GENERATED_EPHEMERAL),
            post_create=FilePostCreate(is_public=False),
            metadata={"source": "browser_fetch", "final_url": final_url},
        )
        record = await self._files_service.create(
            spec=spec,
            data=data,
            original_name=original_name,
            content_type=content_type,
        )
        return record.file_id

    async def save_state(self, context: BrowserContextHandle, shared_storage_key: str) -> str:
        pages = context.pages
        if len(pages) == 0:
            raise RuntimeError("No pages in the context to save state")
        page = pages[0]
        signature: ContextSignature = await self._leases.context_signature_for_context(context)
        return await self._store.capture_from(
            context,
            page,
            shared_storage_key=shared_storage_key,
            context_signature=signature,
        )

    @staticmethod
    async def _apply_session_storage(page: BrowserPage, blob: SessionStateBlob) -> None:
        origin = origin_from_url(page.url)
        entries = blob.session_storage_by_origin.get(origin)
        if not entries:
            return
        await page.evaluate(
            """({origin, entries}) => {
                if (window.location.origin !== origin) return;
                for (const [k, v] of Object.entries(entries)) {
                    sessionStorage.setItem(k, v);
                }
            }""",
            {"origin": origin, "entries": entries},
        )

    async def release(self, page: BrowserPage) -> None:
        await self._leases.release_page(
            page,
            warm_idle_sec=self._settings.warm_idle_sec,
        )
