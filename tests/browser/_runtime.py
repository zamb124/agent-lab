"""Сборка BrowserRuntimeFacade для тестов с реальными зависимостями (Redis, S3 files_service)."""

from __future__ import annotations

import importlib
import os

from fastapi import FastAPI

from apps.browser.config import get_browser_settings
from apps.browser.models.types import BrowserRuntimeSettingsView, ContextSignature
from apps.browser.services.runtime_facade import BrowserRuntimeFacade
from core.authz.factory import build_authz_service
from core.clients.redis_client import RedisClient
from core.config import get_settings
from core.documents.tree_service import DocumentTreeService
from core.files.service import FilesService


def build_test_facade(view: BrowserRuntimeSettingsView) -> BrowserRuntimeFacade:
    """
    Собрать фасад с теми же зависимостями, что и BrowserDi: RedisClient для состояния
    сессий и FilesService (S3) для артефактов. URL берутся из конфигурации сервиса.
    """
    settings = get_browser_settings()
    redis_url = settings.database.redis_url
    shared_url = settings.database.shared_url
    if not redis_url:
        raise ValueError("database.redis_url обязателен для тестового фасада browser")
    if not shared_url:
        raise ValueError("database.shared_url обязателен для тестового фасада browser")
    redis_client = RedisClient(redis_url)
    files_service = FilesService(
        files_route_segment="browser",
        tree=DocumentTreeService(build_authz_service(get_settings().openfga)),
    )
    return BrowserRuntimeFacade(view, redis_client=redis_client, files_service=files_service)


def crawl_signature() -> ContextSignature:
    return ContextSignature(
        proxy_policy="",
        shared_storage_key=None,
        anti_bot_tier="white",
        stealth_init_version="v1",
        locale="en-US",
        timezone_id="UTC",
        user_agent=None,
        page_mode="crawl",
        permissions_fingerprint="p",
    )


def build_browser_app(*, cdp_url: str, reset_e2e: bool = False) -> FastAPI:
    if reset_e2e:
        for key in (
            "BROWSER__E2E_CDP_URL",
            "BROWSER__E2E_LIGHTPANDA",
            "BROWSER__E2E_LIGHTPANDA_CDP_URL",
        ):
            os.environ.pop(key, None)
    os.environ["BROWSER__CDP_URL"] = cdp_url

    from apps.browser.config import reset_browser_settings

    reset_browser_settings()

    import apps.browser.main as browser_main

    return importlib.reload(browser_main).app


def browser_cdp_url() -> str:
    cdp = os.environ.get("BROWSER_E2E_CDP_URL", "").strip()
    if cdp:
        return cdp
    cdp = os.environ.get("BROWSER__E2E_CDP_URL", "").strip()
    if cdp:
        return cdp
    cdp = os.environ.get("BROWSER__CDP_URL", "").strip()
    if not cdp:
        raise RuntimeError(
            "Не задан CDP URL: BROWSER_E2E_CDP_URL (рекомендуется) или BROWSER__CDP_URL"
        )
    return cdp
