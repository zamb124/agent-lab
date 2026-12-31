"""
Фабрика для создания TaskIQ brokers с общими настройками.

Брокеры очередей создаёт ``apps/worker_manifest/runtime.py`` (``create_broker`` на очередь).
"""

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable
from typing import override

from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from taskiq import AckableMessage, TaskiqState
from taskiq.events import TaskiqEvents
from taskiq.middlewares.simple_retry_middleware import SimpleRetryMiddleware
from taskiq_redis import RedisAsyncResultBackend, RedisStreamBroker

from core.config import get_settings
from core.logging import get_logger
from core.logging.setup import setup_logging
from core.tasks.logging_middleware import build_logging_middleware
from core.tasks.registry import TaskSpec, get_task_spec, queue_broker, register_queue_broker
from core.types import JsonValue

logger = get_logger(__name__)
TASK_RESULT_TTL_SECONDS = 3600


class RecoveringStreamBroker(RedisStreamBroker):
    """Reconnect the test consumer on Redis read stalls without restarting active tasks."""

    @override
    async def listen(self) -> AsyncGenerator[AckableMessage, None]:
        # Empty XREADGROUP replies are handled inside taskiq-redis. On quiet
        # queues there may be hours of healthy reads between two failures.
        delays = (0.5, 1.0, 2.0, 4.0, 8.0, 8.0)
        loop = asyncio.get_running_loop()
        failures = 0
        retry_at = 0.0
        while True:
            try:
                async for message in super().listen():
                    failures = 0
                    yield message
                return
            except (RedisTimeoutError, RedisConnectionError) as exc:
                # Authentication and authorization errors also inherit ConnectionError.
                if type(exc) not in (RedisTimeoutError, RedisConnectionError):
                    raise
                # The broker owns pending delivery recovery. Never retry a
                # handler, XADD or XACK here, or swallow shutdown/cancellation.
                now = loop.time()
                if now - retry_at > 60:
                    failures = 0
                failures += 1
                if failures > len(delays):
                    raise
                event = "task.redis_read_timeout" if isinstance(exc, RedisTimeoutError) else "task.redis_disconnected"
                logger.warning(event, queue=self.queue_name, attempt=failures)
                delay = delays[failures - 1]
                retry_at = now + delay
                await asyncio.sleep(delay)


def stream_maxlen_for_queue(queue_name: str) -> int | None:
    settings = get_settings()
    tasks_config = settings.tasks
    if queue_name in tasks_config.stream_maxlen_by_queue:
        return tasks_config.stream_maxlen_by_queue[queue_name]
    return tasks_config.stream_maxlen_default


def create_broker(
    queue_name: str | None = None,
    *,
    service_name: str | None = None,
) -> RedisStreamBroker:
    """
    Создает TaskIQ broker с общими настройками.

    Аргументы:
        queue_name: Имя очереди (Redis Stream). Если None, использует "taskiq" (default).
        service_name: Имя сервиса-инициатора (для service.name в логах задач).
            Если None — берётся из settings.server.name. Используется
            только в качестве дефолта; kiq() обязан передавать
            service_name явно через core.tasks.kicker.with_log_labels().

    Возвращает:
        Настроенный RedisStreamBroker с result_backend и middlewares
    """
    settings = get_settings()
    broker_url = settings.tasks.broker_url
    effective_queue = queue_name or "taskiq"
    effective_service = service_name or settings.server.name

    logger.info(
        "task.broker_created",
        queue=effective_queue,
        broker_url=broker_url,
        service=effective_service,
    )

    result_backend: RedisAsyncResultBackend[JsonValue] = RedisAsyncResultBackend(
        redis_url=broker_url,
        result_ex_time=TASK_RESULT_TTL_SECONDS,
    )

    # Порядок middleware (TaskIQ receiver):
    # - pre_execute: по порядку регистрации — Logging → SimpleRetry (без pre_execute).
    # - on_error: в обратном порядке — SimpleRetry первым (решение о повторной kiq), затем Logging.
    retry_middleware = SimpleRetryMiddleware(
        default_retry_count=settings.tasks.default_retry_count,
        default_retry_label=False,
        no_result_on_retry=True,
    )

    # Ожидание XREADGROUP и задержка Redis при фоновых операциях не должны
    # прерывать выполняющиеся в том же процессе задачи (в т. ч. стримы ответов).
    # RedisStreamBroker.listen claims stale entries for its own consumer
    # and yields them for execution. A second XAUTOCLAIM would reset their idle time.
    broker_type = RecoveringStreamBroker if settings.testing else RedisStreamBroker
    stream_broker = broker_type(
        url=broker_url,
        queue_name=effective_queue,
        maxlen=stream_maxlen_for_queue(effective_queue),
        approximate=True,
        xread_block=2_000,
        xread_count=settings.tasks.stream_read_count,
        socket_timeout=30,
    )

    broker = (
        stream_broker
        .with_result_backend(result_backend)
        .with_middlewares(
            build_logging_middleware(
                queue_name=effective_queue,
                service_name=effective_service,
            ),
            retry_middleware,
        )
    )

    register_queue_broker(effective_queue, broker)

    return broker


def resolve_broker_for_task(task: TaskSpec | str) -> RedisStreamBroker:
    """Брокер очереди задачи. В producer-процессе создаётся kick-only брокер лениво."""
    spec = get_task_spec(task)
    existing = queue_broker(spec.queue)
    if existing is not None:
        if not isinstance(existing, RedisStreamBroker):
            raise TypeError(f"queue {spec.queue!r} broker is not RedisStreamBroker")
        return existing
    return create_broker(queue_name=spec.queue)


def register_worker_events(
    broker: RedisStreamBroker,
    startup_handler: Callable[[TaskiqState], Awaitable[None]],
    shutdown_handler: Callable[[TaskiqState], Awaitable[None]],
    *,
    service_name: str,
) -> None:
    """
    Регистрирует startup/shutdown события для worker и инициализирует
    единое логирование с этим service_name. Вызов setup_logging происходит
    в pre-startup хуке — до пользовательского startup_handler, чтобы
    первая же запись несла service.name.

    Аргументы:
        broker: TaskIQ broker
        startup_handler: Async функция (state: TaskiqState) -> None
        shutdown_handler: Async функция (state: TaskiqState) -> None
        service_name: имя сервиса для service.name в логах (ОБЯЗАТЕЛЬНО)
    """
    if not service_name:
        raise ValueError('register_worker_events: service_name is empty')

    async def _logging_pre_startup(_state: TaskiqState) -> None:
        setup_logging(service_name=service_name)

    _ = broker.on_event(TaskiqEvents.WORKER_STARTUP)(_logging_pre_startup)
    _ = broker.on_event(TaskiqEvents.WORKER_STARTUP)(startup_handler)
    _ = broker.on_event(TaskiqEvents.WORKER_SHUTDOWN)(shutdown_handler)

    logger.info("task.worker_events_registered", service=service_name)
