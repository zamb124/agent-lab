"""Flows Worker (очередь ``flows_worker``).

Запуск: taskiq worker apps.flows.worker:worker_app
"""

# ruff: noqa: E402, I001

from apps.flows.config import FlowSettings
from apps.flows.config import set_settings as set_flow_settings
from core.config.loader import load_merged_config
from core.files.urls import resolve_files_route_segment, set_files_route_segment
from core.tasks.logging_init import setup_worker_logging_early

_merged_flows = load_merged_config(service_name="flows", silent=True)
_flow_worker_settings = FlowSettings.model_validate(_merged_flows)
setup_worker_logging_early("flows_worker", logging_config=_flow_worker_settings.logging)
set_flow_settings(_flow_worker_settings)
_segment = resolve_files_route_segment("flows_worker")
set_files_route_segment(_segment)

import os
import socket
from collections.abc import AsyncIterator

from apps.flows.di import FlowsDi, bind_browser_preview_sessions
from apps.flows.src.services.platform_event_consumer import PlatformEventConsumerService
from apps.flows.src.tasks.dispatch import run_flow_dispatch_relay
from apps.flows.src.tools.authz_gate import bound_tool_authz_gate
from apps.worker_manifest.runtime import wire_worker
from core.clients.redis_client import RedisClient
from core.di import recipe
from core.files.reader.lifecycle import configure_file_reader
from core.logging import get_logger
from core.tasks.worker_bootstrap import build_worker, connect_redis_with_backoff
from core.utils.background import finish_background_task, run_with_log_context

logger = get_logger(__name__)

broker = wire_worker("flows_worker")


async def connect_flows_worker_redis(redis_client: RedisClient) -> None:
    await connect_redis_with_backoff(redis_client, service_name="flows_worker")


async def run_flows_platform_events(
    platform_event_consumer_service: PlatformEventConsumerService,
) -> AsyncIterator[None]:
    consumer = platform_event_consumer_service.build_group_consumer(
        consumer_name=f"{socket.gethostname()}-{os.getpid()}",
    )
    consumer_task = run_with_log_context(
        consumer.run(),
        name="platform_events.flows_consumer",
        background_kind="startup",
    )
    logger.info("worker.platform_events_consumer_started", service="flows_worker")
    yield
    await finish_background_task(consumer_task)


worker_app = build_worker(
    broker,
    service_name="flows_worker",
    queue="flows_worker",
    settings=_flow_worker_settings,
    di_class=FlowsDi,
    database="flows_url",
    lifecycle=(
        bind_browser_preview_sessions,
        recipe(bound_tool_authz_gate),
        recipe(configure_file_reader),
        recipe(connect_flows_worker_redis),
        recipe(run_flows_platform_events),
        recipe(run_flow_dispatch_relay),
    ),
)

__all__ = ["worker_app"]
