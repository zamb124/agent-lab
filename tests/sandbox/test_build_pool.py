"""Конфигурация и разделение ресурсов Sandbox."""

import asyncio

import pytest

from apps.sandbox.services.pool import BuildPool
from core.config.base import BaseSettings
from core.config.models import SandboxExecConfig


def test_sandbox_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SANDBOX_EXEC__BUILD_TIMEOUT_SECONDS", "123")
    monkeypatch.setenv("SANDBOX_EXEC__BUILD_CONCURRENCY", "1")
    monkeypatch.setenv("SANDBOX_EXEC__WARM_CAPACITY", "3")
    monkeypatch.setenv("SANDBOX_EXEC__WARM_IDLE_SECONDS", "5")
    cfg = BaseSettings().sandbox_exec
    assert cfg.build_timeout_seconds == 123
    assert cfg.build_concurrency == 1
    assert cfg.warm_capacity == 3
    assert cfg.warm_idle_seconds == 5


@pytest.mark.asyncio
async def test_build_pool_limits_distinct_artifacts() -> None:
    pool = BuildPool(SandboxExecConfig(build_concurrency=1))
    async with pool.slots:
        assert pool.slots.locked()
    assert not pool.slots.locked()


@pytest.mark.asyncio
async def test_build_lock_shared_only_for_same_artifact() -> None:
    pool = BuildPool(SandboxExecConfig())
    async with pool.lock("a"):
        assert pool.lock("a").locked()
        assert not pool.lock("b").locked()
    assert not pool.lock("a").locked()


@pytest.mark.asyncio
async def test_cancel_waiter_releases_no_extra_slot() -> None:
    pool = BuildPool(SandboxExecConfig(build_concurrency=1))
    async with pool.slots:
        waiter = asyncio.create_task(pool.slots.acquire())
        await asyncio.sleep(0)
        _ = waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            _ = await waiter
        assert pool.slots.locked()
