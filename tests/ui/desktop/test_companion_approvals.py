"""Корнер-кейсы подтверждений и прерываний — реальное ядро, реальные файлы, реальный стек."""

from __future__ import annotations

from pathlib import Path

import pytest
from playwright.async_api import expect

from tests.ui.desktop.assertions import assert_turn_completes
from tests.ui.desktop.harness import (
    WORKSPACE_SKILL,
    DesktopBridge,
    open_signed_in_chat,
)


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
    await desktop.mock_llm_redis([
        WORKSPACE_SKILL,
        {"type": "tool_call", "tool": "local_write", "args": {"path": "expired.txt", "content": "x"}},
        {"type": "text", "content": final_answer},
    ])
    shell, chat, composer = await open_signed_in_chat(desktop)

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
    await desktop.mock_llm_redis([
        WORKSPACE_SKILL,
        {"type": "tool_call", "tool": "local_read", "args": {"path": ".env"}},
        {"type": "text", "content": final_answer},
    ])
    _shell, chat, composer = await open_signed_in_chat(desktop)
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
async def test_desktop_approval_deny_closes_turn(desktop: DesktopBridge, unique_id: str, tmp_path: Path) -> None:
    """Пользователь отклоняет write — волна завершается rejected-исходом, ответ доезжает."""
    final_answer = f"deny-final-{unique_id}"
    await desktop.mock_llm_redis([
        WORKSPACE_SKILL,
        {"type": "tool_call", "tool": "local_write", "args": {"path": "новый.txt", "content": "x"}},
        {"type": "text", "content": final_answer},
    ])
    shell, chat, composer = await open_signed_in_chat(desktop)
    await composer.fill("создай файл")
    await composer.press("Enter")

    card = shell.locator(".approval .card")
    await expect(card).to_be_visible(timeout=45_000)
    await expect(card.locator('[data-kind="added"]')).to_contain_text("+x")
    _ = await card.screenshot(path=tmp_path / "device-write.png", animations="disabled")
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
    await desktop.mock_llm_redis([
        WORKSPACE_SKILL,
        {"type": "tool_call", "tool": "local_write", "args": {"path": "первый.txt", "content": "1"}},
        {"type": "tool_call", "tool": "local_write", "args": {"path": "второй.txt", "content": "2"}},
        {"type": "text", "content": final_answer},
    ])
    shell, chat, composer = await open_signed_in_chat(desktop)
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


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(150)
async def test_stop_whole_task_from_local_approval(desktop: DesktopBridge, unique_id: str) -> None:
    """Отмена всей задачи из диалога не должна продолжать ход ответом «отклонено»."""
    await desktop.mock_llm_redis([
        WORKSPACE_SKILL,
        {"type": "tool_call", "tool": "local_write", "args": {"path": "not-approved.txt", "content": "x"}},
        {"type": "text", "content": "do-not-resume-this-task"},
    ])
    shell, chat, composer = await open_signed_in_chat(desktop)
    await composer.fill("Создай файл")
    await composer.press("Enter")
    dialog = shell.locator("dialog.approval")
    await expect(dialog).to_be_visible(timeout=45_000)
    await expect(dialog.locator("button.deny")).to_be_focused()
    await dialog.locator("button.stop-task").press("Enter")
    await expect(dialog).not_to_be_visible(timeout=5_000)
    await expect(chat.locator("flow-ui-task-controls button.task-run-control")).not_to_be_visible(timeout=10_000)
    assert not (desktop.workspace / "not-approved.txt").exists()
    answer = f"after-stop-{unique_id}"
    await desktop.mock_llm_redis([{"type": "text", "content": answer}])
    await composer.fill("Начнём заново")
    await composer.press("Enter")
    await assert_turn_completes(desktop.page, chat, answer, timeout_seconds=60)
    await expect(chat).not_to_contain_text("do-not-resume-this-task")
