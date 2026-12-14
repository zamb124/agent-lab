"""Один Sandbox для запуска программ, инструментов и редактора."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from apps.sandbox.api.v1 import router
from apps.sandbox.config import SandboxSettings, get_sandbox_settings
from apps.sandbox.di import (
    SandboxDi,
    configure_file_reader_asset_persist,
    configure_file_reader_text_transform,
)
from apps.sandbox.guest.services.farm_service import GuestFarmService
from apps.sandbox.guest.services.slots import ensure_docker_network
from core.app import create_service_app
from core.clients.redis_client import RedisClient
from core.di import recipe
from core.logging import get_logger
from core.utils.background import run_with_log_context

logger = get_logger(__name__)


async def guest_reaper(
    farm_service: GuestFarmService,
    redis_client: RedisClient,
    settings: SandboxSettings,
) -> AsyncIterator[None]:
    farm = settings.sandbox_guest
    if farm.max_concurrent_builds != 1:
        raise RuntimeError(
            f"sandbox_guest.max_concurrent_builds must be 1, got {farm.max_concurrent_builds}"
        )
    await redis_client.connect()
    if not await redis_client.ping():
        raise RuntimeError("sandbox guest requires Redis")
    if farm.executor == "docker":
        await ensure_docker_network()
    # docker build — дочерний процесс фермы и умирает вместе с ней: каждая
    # BUILDING-запись на старте мертва, а её redis-лок (TTL сутки) блокировал
    # бы все будущие сборки. Помечаем прерванными и освобождаем лок.
    swept = await farm_service.sweep_interrupted_builds()
    if swept > 0:
        logger.info("sandbox_guest.interrupted_builds_swept", count=swept)
    interval = farm.reaper_interval_seconds

    async def _reaper_loop() -> None:
        while True:
            await asyncio.sleep(interval)
            await farm_service.reap()

    task = run_with_log_context(
        _reaper_loop(),
        name="sandbox_guest.reaper",
        background_kind="polling",
    )
    logger.info("sandbox_guest.reaper_started")
    try:
        yield
    finally:
        _ = task.cancel()


app = create_service_app(
    "sandbox",
    SandboxSettings,
    SandboxDi,
    database="shared_url",
    routers=[router],
    lifecycle=(
        configure_file_reader_asset_persist,
        configure_file_reader_text_transform,
        recipe(guest_reaper),
    ),
    cors_origins=["*"],
    title="Platform Sandbox",
    description="Program execution, capabilities and language tools",
    version="1.0.0",
    api_version="v1",
    include_auth_middleware=False,
    include_tracing_lifecycle=True,
    include_platform_lifecycle=False,
    include_platform_routers=False,
    mount_repo_documentation=False,
    include_platform_pwa=False,
    documentation_gateway_prefix="sandbox",
)


if __name__ == "__main__":
    from core.app.server import serve

    serve("sandbox", "apps.sandbox.main:app", get_sandbox_settings())
