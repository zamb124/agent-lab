"""Конфигурация и разделение ресурсов Sandbox."""

import asyncio

import pytest

from core.capabilities.runner_pool import BuildPool
from core.config.base import BaseSettings
from core.config.models import SandboxExecConfig


def test_sandbox_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SANDBOX_EXEC__MAX_CONCURRENT", "4")
    monkeypatch.setenv("SANDBOX_EXEC__BUILD_CONCURRENCY", "1")
    cfg = BaseSettings().sandbox_exec
    assert cfg.max_concurrent == 4
    assert cfg.build_concurrency == 1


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
