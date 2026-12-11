"""Redis-хранилища, у которых нет конструктора-потребителя.

Kit собирает их из Redis процесса и секции настроек. ``open_di`` ставит их
на время жизни процесса; вызов без открытого DI падает.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

from core.clients.llm.mock import get_global_mock_llm, get_or_create_global_mock_llm
from core.clients.redis_client import RedisClient
from core.config.models import DatabaseConfig
from core.config.testing import is_testing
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
async def bind_mock_llm_redis(database: DatabaseConfig) -> AsyncIterator[None]:
    """TESTING: привязка процессного MockLLM к Redis — очереди ``mock_llm_redis`` и capture.

    Без привязки мок в сервисном процессе немой: отвечает дефолтом, не видит
    ``mock_llm:responses:<scope>`` и не пишет capture. До унификации исполнения
    LLM-вызовы capability жили в flows (привязка была вручную в main); фабрика
    ставит recipe каждому сервису — одинаково в sandbox и везде.

    Клиент свой, а не DI-графовый: sandbox и часть лёгких сервисов не несут
    RedisClient в графе, а мок нужен в любом процессе, где звучит LLM. Соединение
    ленивое — вне TESTING recipe пуст. Мок реестра один на процесс (``mock-gpt-4`` —
    TESTING подменяет любую модель): если привязка уже есть (pytest поднимает
    несколько приложений в одном процессе) — повторная не нужна.
    """
    if not is_testing() or get_global_mock_llm("mock-gpt-4") is not None:
        yield
        return
    if database.redis_url.strip() == "":
        raise ValueError("bind_mock_llm_redis: database.redis_url is required in TESTING")
    client = RedisClient(database.redis_url)
    _ = get_or_create_global_mock_llm("mock-gpt-4", redis_client=client)
    try:
        yield
    finally:
        await client.close()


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
