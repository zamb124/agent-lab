"""Public HTML requests must not depend on a working Browser."""

from dataclasses import replace

from apps.frontend.config import get_frontend_settings
from apps.frontend.seo.pages import PUBLIC_PAGES
from apps.frontend.services.seo_snapshot_service import SeoSnapshotService
from core.clients.browser_fetch_client import BrowserFetchClient
from core.clients.redis_client import RedisClient
from core.clients.service_client import ServiceClient


async def test_snapshot_cache_priority_and_locale_isolation(
    platform_redis_client: RedisClient, unique_id: str,
) -> None:
    settings = get_frontend_settings()
    service = SeoSnapshotService(BrowserFetchClient(ServiceClient()), platform_redis_client, settings)
    page = replace(PUBLIC_PAGES[0], path=unique_id)
    version = settings.server.deployment_version or "dev"
    fresh = f"seo:snap:{version}:ru:{unique_id}"
    stale = f"seo:snapstale:ru:{unique_id}"
    assert await service.snapshot_html(page, "ru") is None
    assert await platform_redis_client.set(stale, "previous", ttl=60)
    assert await service.snapshot_html(page, "ru") == "previous"
    assert await platform_redis_client.set(fresh, "current", ttl=60)
    assert await service.snapshot_html(page, "ru") == "current"
    assert await service.snapshot_html(page, "en") is None
