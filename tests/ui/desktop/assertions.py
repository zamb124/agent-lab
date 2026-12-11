"""Строгие инварианты хода companion: каждый ответ — terminal + видимый + без ошибок.

Класс багов «сообщение ушло, ответа нет» закрывается только связкой условий:
terminal `TASK_STATE_COMPLETED` в A2A-кадрах, видимый текст в ленте, погасший
typing indicator, пустые error-bubbles. Одного DOM-ожидания мало — UI мог не
отрисовать пришедший ответ; одного terminal мало — ход мог завершиться без
текста для пользователя.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import cast

import pytest
from playwright.async_api import Locator, Page

from core.types import JsonObject
from tests.ui.desktop.harness import a2a_probe_entries


def contains_completed_state(value: object) -> bool:
    """Кадр или вложенная структура несёт terminal `TASK_STATE_COMPLETED`."""
    if isinstance(value, dict):
        mapping = cast(dict[object, object], value)
        if mapping.get("state") == "TASK_STATE_COMPLETED":
            return True
        return any(contains_completed_state(item) for item in mapping.values())
    if isinstance(value, list):
        items = cast(list[object], value)
        return any(contains_completed_state(item) for item in items)
    return False


async def assert_turn_completes(
    page: Page,
    chat: Locator,
    expected_text: str,
    *,
    timeout_seconds: float = 30.0,
) -> None:
    """Ответ виден пользователю, ход достиг terminal, лента без ошибок, typing погас.

    Падение несёт последние кадры probe, видимые assistant/error bubbles и
    typing state — этого достаточно, чтобы отличить backend без terminal от UI,
    который получил ответ, но не отрисовал его.
    """
    deadline = time.monotonic() + timeout_seconds
    answer_visible = False
    completed = False
    entries: list[JsonObject] = []
    while time.monotonic() < deadline:
        assistant_texts = await chat.locator(".bubble.assistant").all_inner_texts()
        answer_visible = any(expected_text in text for text in assistant_texts)
        entries = await a2a_probe_entries(page)
        completed = any(contains_completed_state(entry) for entry in entries)
        typing_count = await chat.locator(".typing").count()
        if answer_visible and completed and typing_count == 0:
            break
        await asyncio.sleep(0.2)
    else:
        typing_count = await chat.locator(".typing").count()

    error_texts = await chat.locator(".bubble.error").all_inner_texts()
    if answer_visible and completed and typing_count == 0 and not error_texts:
        return

    assistant_texts = await chat.locator(".bubble.assistant").all_inner_texts()
    probe_dump = json.dumps(entries[-30:], ensure_ascii=False, indent=2)
    pytest.fail(
        "assistant turn did not settle strictly: "
        + f"answer_visible={answer_visible}, completed={completed}, "
        + f"typing_count={typing_count}, error_texts={error_texts!r}, "
        + f"assistant_texts={assistant_texts!r}, probe_tail={probe_dump[-12000:]}"
    )
