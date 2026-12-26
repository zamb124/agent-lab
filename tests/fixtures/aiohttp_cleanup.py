"""Закрытие незавершённых aiohttp ClientSession в pytest-процессе."""

from __future__ import annotations

import gc
from typing import cast

import aiohttp


async def close_all_open_aiohttp_sessions() -> int:
    """Закрывает все открытые ClientSession, найденные через gc."""
    closed_count = 0
    for obj in cast(list[object], gc.get_objects()):
        # type(obj) is — без isinstance: gc обходит torch-объекты, isinstance даёт FutureWarning.
        if type(obj) is aiohttp.ClientSession and not obj.closed:  # noqa: TID251 - cleanup of third-party SDK sessions
            await obj.close()
            closed_count += 1
    return closed_count
