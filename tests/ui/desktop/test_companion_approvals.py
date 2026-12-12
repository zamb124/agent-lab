"""Корнер-кейсы подтверждений и прерываний — реальное ядро, реальные файлы, реальный стек."""

from __future__ import annotations

import pytest
from playwright.async_api import expect

from core.clients.llm.mock import MockLLMQueuedResponse, setup_mock_responses_redis
from core.clients.redis_client import RedisClient
from core.config import get_settings
from tests.ui.desktop.assertions import assert_turn_completes
from tests.ui.desktop.harness import DesktopBridge, open_companion
from tests.ui.e2e_worker import ui_e2e_test_scope


SKILL_LOAD: MockLLMQueuedResponse = {
    "type": "tool_call",
    "tool": "load_agent_skill",
    "args": {"agent_skill_id": "desktop-workspace"},
}


async def _queue(responses: list[MockLLMQueuedResponse]) -> None:
    redis_client = RedisClient(get_settings().database.redis_url)
    try:
        await setup_mock_responses_redis(redis_client, responses, test_scope=ui_e2e_test_scope())
    finally:
        await redis_client.close()


async def _chat(desktop: DesktopBridge):
    """Вход + рабочая папка: без workspace волна умирает в ядре до карточки подтверждения."""
    page = desktop.page
    shell = await open_companion(page, desktop)
    await shell.locator("button.cta").click()
    await expect(shell.locator(".bar")).to_be_visible(timeout=60_000)
    _ = await desktop.driver.call({"op": "set_workspace", "path": str(desktop.workspace)})
    chat = shell.locator("platform-flow-ui").first
    await expect(chat).to_be_visible(timeout=45_000)
    composer = chat.locator('textarea[data-canon="composer"]').first
    await expect(composer).to_be_visible(timeout=45_000)
    return shell, chat, composer


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_desktop_approval_expires_without_answer(desktop: DesktopBridge, unique_id: str) -> None:
    """Карточка без ответа истекает: вызов отменяется, модель информирована, ход закрывается.

    Семантика конкурентов (ACP/Claude Code/Cursor): expiry = denial, ничто не висит молча.
    Production — дедлайн 300s в GuiHost, e2e-драйвер сжат до 5s; re-dispatch claim'а (600s)
    остаётся crash-recovery умершего устройства — посреди показа карточки кражи нет (5 << 600).
    """
    final_answer = f"expiry-final-{unique_id}"
    await _queue([
        SKILL_LOAD,
        {"type": "tool_call", "tool": "local_write", "args": {"path": "expired.txt", "content": "x"}},
        {"type": "text", "content": final_answer},
    ])
    shell, chat, composer = await _chat(desktop)

    await composer.fill("создай файл и молчи")
    await composer.press("Enter")

    # Карточка пришла — пользователь молчит (ушёл от компьютера).
    card = shell.locator(".approval .card")
    await expect(card).to_be_visible(timeout=45_000)

    # Дедлайн ядра: карточка снимается событием expiry, вызов отменяется — файл не создан.
    await expect(card).not_to_be_visible(timeout=30_000)
    assert not (desktop.workspace / "expired.txt").exists(), "отменённый вызов не имеет права создать файл"

    # Волна резюмится: модель получает cancelled как данные и закрывает ход финальным ответом.
    await assert_turn_completes(desktop.page, chat, final_answer, timeout_seconds=90)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_desktop_sensitive_file_asks_even_in_allow_all(desktop: DesktopBridge, unique_id: str) -> None:
    """`.env` — sensitive-путь: карточка подтверждения обязана появиться даже в allow_all.

    Инвариант безопасности ядра: confirmation floor для sensitive-path непереходим
    permission-режимом. Проверяем сквозняком: LLM зовёт local_read .env → волна паркуется →
    окно показывает карточку → отказ пользователя → агент получает rejected и завершает ход.
    """
    final_answer = f"sensitive-final-{unique_id}"
    await _queue([
        SKILL_LOAD,
        {"type": "tool_call", "tool": "local_read", "args": {"path": ".env"}},
        {"type": "text", "content": final_answer},
    ])
    _shell, chat, composer = await _chat(desktop)
    desktop.permission_mode = "allow_all"

    await composer.fill("прочитай .env")
    await composer.press("Enter")

    # Карточка пришла в окно несмотря на allow_all — пользователь отказывает.
    card = _shell.locator(".approval .card")
    await expect(card).to_be_visible(timeout=45_000)
    await card.locator("button.deny").click()

    await assert_turn_completes(desktop.page, chat, final_answer, timeout_seconds=90)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_desktop_approval_deny_closes_turn(desktop: DesktopBridge, unique_id: str) -> None:
    """Пользователь отклоняет write — волна завершается rejected-исходом, ответ доезжает."""
    final_answer = f"deny-final-{unique_id}"
    await _queue([
        SKILL_LOAD,
        {"type": "tool_call", "tool": "local_write", "args": {"path": "новый.txt", "content": "x"}},
        {"type": "text", "content": final_answer},
    ])
    shell, chat, composer = await _chat(desktop)
    await composer.fill("создай файл")
    await composer.press("Enter")

    card = shell.locator(".approval .card")
    await expect(card).to_be_visible(timeout=45_000)
    await card.locator("button.deny").click()

    assert not (desktop.workspace / "новый.txt").exists(), "denied write не имеет права создать файл"
    await assert_turn_completes(desktop.page, chat, final_answer, timeout_seconds=90)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_desktop_approve_always_stops_asking(desktop: DesktopBridge, unique_id: str) -> None:
    """«Разрешать всегда» — второй write того же хода исполняется без карточки.

    Реальная цепочка решения: кнопка always шлёт в ядро approve_always → ядро само
    понижает confirmation для последующих вызовов. Инвариант: ровно одна карточка
    на два write, оба файла на диске, ход закрыт ответом.
    """
    final_answer = f"always-final-{unique_id}"
    await _queue([
        SKILL_LOAD,
        {"type": "tool_call", "tool": "local_write", "args": {"path": "первый.txt", "content": "1"}},
        {"type": "tool_call", "tool": "local_write", "args": {"path": "второй.txt", "content": "2"}},
        {"type": "text", "content": final_answer},
    ])
    shell, chat, composer = await _chat(desktop)
    await composer.fill("создай два файла")
    await composer.press("Enter")

    card = shell.locator(".approval .card")
    await expect(card).to_be_visible(timeout=45_000)
    await card.locator("button.always").click()

    # Вторая карточка не должна появиться вовсе — ждём финальный ответ и проверяем диск.
    await assert_turn_completes(desktop.page, chat, final_answer, timeout_seconds=120)
    assert (desktop.workspace / "первый.txt").read_text(encoding="utf-8") == "1"
    assert (desktop.workspace / "второй.txt").read_text(encoding="utf-8") == "2"
    assert not await card.is_visible(), "после approve_always карточка появилась повторно"
