"""DI процесса realtime: bus PlatformEvent и sweeper просроченных команд."""

from __future__ import annotations

import asyncio
import os
import socket
from collections.abc import AsyncIterator
from typing import Annotated

from apps.realtime.services.bus_service import RealtimeBusService
from apps.realtime.services.notifications import PushConsumer
from core.authz.service import AuthzService
from core.clients.redis_client import RedisClient
from core.config.models import RealtimeConfig
from core.di import http_di, recipe, task_di
from core.di.platform import PlatformDi
from core.events.consumer import PlatformEventGroupConsumer
from core.logging import get_logger
from core.realtime.submit import bind_local_event_ingest, unbind_local_event_ingest
from core.utils.background import finish_background_task, run_with_log_context

logger = get_logger(__name__)


async def _publication_loop(bus_service: RealtimeBusService, interval_seconds: float) -> None:
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            _ = await bus_service.recover_publications()
        except Exception:
            logger.exception("realtime.publication.recovery_failed")


async def _sweep_loop(bus_service: RealtimeBusService, interval_seconds: float) -> None:
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            _ = await bus_service.command_dispatcher.dispatch_stranded()
        except Exception:
            logger.exception("realtime.dispatch_stranded.failed")
        try:
            swept = await bus_service.sweep_expired_commands()
        except Exception:
            logger.exception("realtime.sweeper.failed")
            continue
        if swept:
            logger.info("realtime.sweeper.expired", count=swept)


@recipe
async def command_deadline_sweeper(
    bus_service: RealtimeBusService,
    realtime: RealtimeConfig,
) -> AsyncIterator[None]:
    """Фоновый sweeper и локальный ingest bus на время жизни процесса."""
    bind_local_event_ingest(bus_service.ingest)
    sweeper = run_with_log_context(
        _sweep_loop(bus_service, realtime.sweeper_interval_seconds),
        name="realtime.sweeper",
        background_kind="polling",
    )
    publisher = run_with_log_context(
        _publication_loop(bus_service, realtime.sweeper_interval_seconds),
        name="realtime.publications",
        background_kind="polling",
    )
    try:
        yield
    finally:
        await finish_background_task(publisher)
        await finish_background_task(sweeper)
        await bus_service.command_dispatcher.aclose()
        unbind_local_event_ingest()


@recipe
async def notification_delivery(redis_client: RedisClient, authz_service: AuthzService) -> AsyncIterator[None]:
    consumer = PlatformEventGroupConsumer(
        group="realtime",
        consumer_name=f"{socket.gethostname()}-{os.getpid()}",
        on_event=PushConsumer(redis_client, authz_service).handle_event,
    )
    await consumer.prepare()
    task = run_with_log_context(
        consumer.run(), name="platform_events.realtime_consumer", background_kind="startup",
    )
    try:
        yield
    finally:
        await finish_background_task(task)


class RealtimeDi(PlatformDi):
    bus_service: RealtimeBusService


Di = Annotated[RealtimeDi, http_di(RealtimeDi), task_di(RealtimeDi)]
