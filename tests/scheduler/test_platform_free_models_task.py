from __future__ import annotations

import pytest

import apps.idle.tasks.platform_free_models_tasks as task_module
from core.types import JsonObject


class _ModelService:
    def __init__(self) -> None:
        self.calls: int = 0

    async def refresh_free_pool(self, *, scheduled: bool) -> JsonObject:
        assert scheduled
        self.calls += 1
        return {
            "count": 2,
            "providers": ["openrouter", "bothub"],
            "models": ["openrouter:a:free", "bothub:b:free"],
            "overlay_count": 1,
            "redis_ok": True,
        }


class _TaskDi:
    llm_models_service = _ModelService()


@pytest.mark.asyncio
async def test_platform_free_models_task_accepts_scheduler_payload() -> None:
    result = await task_module.refresh_platform_free_models_task(
        schedule_task_id="schedule-1",
        company_id="system",
        system_task="platform_free_models_background_sync",
        di=_TaskDi(),
    )

    assert result == {
        "count": 2,
        "providers": ["openrouter", "bothub"],
        "models": ["openrouter:a:free", "bothub:b:free"],
        "overlay_count": 1,
        "redis_ok": True,
    }
    assert _TaskDi.llm_models_service.calls == 1
