"""Ставит Redis-хранилища процесса, если тест не открыл DI.

Хранилища живут в стеке: DI теста кладёт свой экземпляр сверху и снимает его
на выходе, этот фикстурный экземпляр остаётся для кода вне приложения.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio

from core.ai.platform_config import ai_platform_config, install_ai_platform, reset_ai_platform
from core.clients.redis_client import RedisClient
from core.clients.voice_resolver import (
    VoiceResolver,
    install_voice_resolver,
    reset_voice_resolver,
)
from core.config import get_settings
from core.events.redis_client import (
    PlatformEventsRedis,
    install_platform_events_redis,
    reset_platform_events_redis,
)
from core.files.reader.extract_cache import (
    FileExtractCache,
    file_extract_cache_is_installed,
    install_file_extract_cache,
    reset_file_extract_cache,
)
from core.http.egress_route_preference import (
    EgressRoutePreference,
    install_egress_route_preference,
    reset_egress_route_preference,
)
from core.platform_brand.resolver import (
    BrandResolver,
    install_brand_resolver,
    reset_brand_resolver,
)
from core.push.channels import (
    build_push_channels,
    install_push_channels,
    reset_push_channels,
)
from core.tasks.push_notifications import (
    PushNotificationStore,
    install_push_notification_store,
    reset_push_notification_store,
)
from core.tasks.session_lock import SessionLockStore, install_session_lock, reset_session_lock
from core.utils.invite_tokens import (
    InviteTokenService,
    install_invite_token_service,
    reset_invite_token_service,
)
from core.utils.tokens import TokenService, install_token_service, reset_token_service


@pytest_asyncio.fixture
async def platform_free_cache_key(
    unique_id: str, monkeypatch: pytest.MonkeyPatch, platform_redis_client: RedisClient,
) -> AsyncIterator[str]:
    """One isolated catalog shared by the real refresher, resolver and admission service."""
    key = f"llm:platform:free_models:test:{unique_id}"
    monkeypatch.setattr("core.ai.free_pool.PLATFORM_FREE_MODELS_CACHE_KEY", key)
    try:
        yield key
    finally:
        _ = await platform_redis_client.delete(key)


@pytest_asyncio.fixture(scope="session")
async def platform_redis_client() -> AsyncIterator[RedisClient]:
    client = RedisClient(get_settings().database.redis_url)
    try:
        yield client
    finally:
        await client.close()


@pytest_asyncio.fixture(autouse=True)
async def platform_redis_stores(platform_redis_client: RedisClient) -> AsyncIterator[None]:
    if file_extract_cache_is_installed():
        yield
        return
    settings = get_settings()
    client = platform_redis_client
    install_file_extract_cache(FileExtractCache(client))
    install_egress_route_preference(EgressRoutePreference(client, settings.proxy))
    install_push_notification_store(PushNotificationStore(client))
    install_session_lock(SessionLockStore(client))
    events_redis = PlatformEventsRedis(settings.database, settings.events)
    install_platform_events_redis(events_redis)
    install_voice_resolver(VoiceResolver(settings.voice, settings.database))
    install_ai_platform(
        ai_platform_config(settings.llm, settings.rag, settings.server, settings.image_gen)
    )
    install_token_service(TokenService(settings.auth))
    install_invite_token_service(InviteTokenService(settings.auth, client))
    channels = build_push_channels(settings)
    install_push_channels(channels)
    install_brand_resolver(
        BrandResolver(
            platform_brands=settings.platform_brands,
            primary_platform_domain=settings.primary_platform_domain,
            auth=settings.auth,
            push=settings.push,
            server=settings.server,
        )
    )
    try:
        yield
    finally:
        reset_push_channels()
        reset_invite_token_service()
        reset_token_service()
        reset_ai_platform()
        reset_brand_resolver()
        reset_voice_resolver()
        await events_redis.aclose()
        reset_platform_events_redis()
        reset_session_lock()
        reset_push_notification_store()
        reset_egress_route_preference()
        reset_file_extract_cache()
        await channels.aclose()
