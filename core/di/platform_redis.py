"""Redis-хранилища, у которых нет конструктора-потребителя.

Kit собирает их из Redis процесса и секции настроек. ``open_di`` ставит их
на время жизни процесса; вызов без открытого DI падает.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

from core.di.kit import recipe
from core.events.redis_client import (
    PlatformEventsRedis,
    install_platform_events_redis,
    reset_platform_events_redis,
)
from core.files.reader.extract_cache import (
    FileExtractCache,
    install_file_extract_cache,
    reset_file_extract_cache,
)
from core.http.egress_route_preference import (
    EgressRoutePreference,
    install_egress_route_preference,
    reset_egress_route_preference,
)
from core.tasks.push_notifications import (
    PushNotificationStore,
    install_push_notification_store,
    reset_push_notification_store,
)
from core.tasks.session_lock import (
    SessionLockStore,
    install_session_lock,
    reset_session_lock,
)


@recipe
async def bind_platform_redis_stores(
    file_extract_cache: FileExtractCache,
    egress_route_preference: EgressRoutePreference,
    push_notification_store: PushNotificationStore,
    session_lock_store: SessionLockStore,
    platform_events_redis: PlatformEventsRedis,
) -> AsyncIterator[None]:
    install_file_extract_cache(file_extract_cache)
    install_egress_route_preference(egress_route_preference)
    install_push_notification_store(push_notification_store)
    install_session_lock(session_lock_store)
    install_platform_events_redis(platform_events_redis)
    try:
        yield
    finally:
        await platform_events_redis.aclose()
        reset_platform_events_redis()
        reset_session_lock()
        reset_push_notification_store()
        reset_egress_route_preference()
        reset_file_extract_cache()
