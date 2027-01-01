from __future__ import annotations

from unittest.mock import Mock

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


@pytest.mark.asyncio
async def test_platform_free_models_task_accepts_scheduler_payload() -> None:
    service = _ModelService()
    di = Mock(spec=task_module.Di, llm_models_service=service)
    result = await task_module.refresh_platform_free_models_task(
        schedule_task_id="schedule-1",
        company_id="system",
        system_task="platform_free_models_background_sync",
        di=di,
    )

    assert result == {
        "count": 2,
        "providers": ["openrouter", "bothub"],
        "models": ["openrouter:a:free", "bothub:b:free"],
        "overlay_count": 1,
        "redis_ok": True,
    }
    assert service.calls == 1
