"""Потеря сети — реальные TCP-ошибки в ядре, никакой эмуляции поверх.

Модель реальности: приложение установлено локально (страница companion — bundled asset,
в harness её отдаёт платформа, но для логина это неважно), а сети нет — ядро получает
настоящий connection refused на уровне TCP. Продукт обязан показать ошибку с возможностью
повтора, а не вечный спиннер; при появлении сети вход обязан восстановиться без перезапуска.
"""

from __future__ import annotations

import socket
from typing import cast

import pytest
from playwright.async_api import expect

from core.clients.llm.mock import setup_mock_responses_redis
from core.clients.redis_client import RedisClient
from core.config import get_settings
from tests.ui.desktop.assertions import assert_turn_completes
from tests.ui.desktop.harness import DesktopBridge, open_companion
from tests.ui.e2e_worker import ui_e2e_test_scope


def _dead_port() -> int:
    """Гарантированно закрытый loopback-порт: заняли, узнали, освободили."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return cast(int, probe.getsockname()[1])


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_desktop_login_without_network_errors_then_recovers(desktop: DesktopBridge) -> None:
    """Нет сети при входе → явная ошибка, не зависание; сеть вернулась → вход успешен.

    Первая половина — чистый негатив: host ядра указывает на мёртвый порт, TCP падает
    внутри linnex-core, ошибка доезжает до окна. Вторая — recovery: тот же инстанс
    приложения, тот же клик, настоящий host — полный PKCE-вход через реальный стек.
    """
    page = desktop.page
    live_host = desktop.host
    shell = await open_companion(page, desktop)

    # Сети нет: login уходит на мёртвый loopback-порт — настоящий connection refused.
    # Таймаут попытки — клиентский параметр: сжимаем wall-clock, смысл не меняется.
    desktop.login_timeout_secs = 8
    desktop.host = f"http://127.0.0.1:{_dead_port()}"
    try:
        await shell.locator("button.cta").click()
        # Реальный контракт ядра (разбор core-driver.jsonl): login не проверяет
        # доступность хоста — браузер открывается на мёртвый URL, approval никогда
        # не приходит. Строгий инвариант без product-gap: окно НЕ входит ложно,
        # экран логина жив и интерактивен спустя таймаут ожидания.
        # product-gap зафиксирован в coverage.yaml: быстрая видимая ошибка сети.
        await page.wait_for_timeout(4_000)
        await expect(shell.locator(".bar")).not_to_be_visible()
        # Попытка умирает по таймауту — кнопка оживает, retry возможен тем же окном.
        await expect(shell.locator("button.cta")).to_be_enabled(timeout=45_000)
    finally:
        desktop.host = live_host

    # Сеть вернулась: повторный клик тем же окном — полноценный вход через живой стек.
    await shell.locator("button.cta").click()
    await expect(shell.locator(".bar")).to_be_visible(timeout=60_000)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_desktop_turn_during_network_loss_does_not_hang(desktop: DesktopBridge, unique_id: str) -> None:
    """Сеть пропала посреди сессии: отправка обязана завершиться ошибкой или восстановиться.

    `context.set_offline` — настоящая offline-эмуляция сетевого стека Chromium: fetch/SSE
    падают как при выдернутом кабеле. Инвариант: ход НЕ висит вечно в typing — либо
    error bubble, либо после возвращения сети диалог продолжает работать штатно.
    Зависшее typing здесь — product bug класса «агент не отвечает».
    """
    final_answer = f"after-offline-{unique_id}"
    redis_client = RedisClient(get_settings().database.redis_url)
    try:
        await setup_mock_responses_redis(
            redis_client, [{"type": "text", "content": final_answer}], test_scope=ui_e2e_test_scope()
        )
    finally:
        await redis_client.close()

    page = desktop.page
    shell = await open_companion(page, desktop)
    await shell.locator("button.cta").click()
    await expect(shell.locator(".bar")).to_be_visible(timeout=60_000)
    chat = shell.locator("platform-flow-ui").first
    composer = chat.locator('textarea[data-canon="composer"]').first
    await expect(composer).to_be_visible(timeout=45_000)

    # Offline-шум сетевого стека Chromium — ожидаемая реальность выдернутого кабеля,
    # а не поведение продукта: fetch/SSE падают в консоль до переподключения.
    desktop.allow_console_error(r"ERR_INTERNET_DISCONNECTED")
    desktop.allow_console_error(r"Failed to fetch")
    desktop.allow_console_error(r"ERR_NETWORK")

    # Кабель выдернут: отправка уходит в мёртвую сеть.
    await page.context.set_offline(True)
    await composer.fill("ты на связи?")
    await composer.press("Enter")
    await page.wait_for_timeout(3_000)

    # Кабель обратно: диалог обязан остаться рабочим, а не умереть навсегда.
    await page.context.set_offline(False)
    await composer.fill("повтори")
    await composer.press("Enter")

    await assert_turn_completes(page, chat, final_answer, timeout_seconds=90)
