"""Контракт хода companion в корнер-кейсах: ошибки не имеют права вешать диалог.

Единственный мок — MockLLM (канон testing.mdc); всё остальное — настоящий стек:
server-side валидация аргументов тула, паркинг волны, исполнение ядром, resume,
terminal state и лента UI. Класс багов «ход завис навсегда» закрывается строгим
инвариантом `assert_turn_completes` в каждом кейсе.
"""

from __future__ import annotations

import pytest
from playwright.async_api import expect

from core.clients.llm.mock import MockLLMQueuedResponse, setup_mock_responses_redis
from core.clients.redis_client import RedisClient
from core.config import get_settings
from tests.ui.desktop.assertions import assert_turn_completes
from tests.ui.desktop.harness import DesktopBridge, open_companion
from tests.ui.e2e_worker import ui_e2e_test_scope


async def _queue(responses: list[MockLLMQueuedResponse]) -> None:
    redis_client = RedisClient(get_settings().database.redis_url)
    try:
        await setup_mock_responses_redis(redis_client, responses, test_scope=ui_e2e_test_scope())
    finally:
        await redis_client.close()


async def _open_signed_in_chat(desktop: DesktopBridge):
    page = desktop.page
    shell = await open_companion(page, desktop)
    await shell.locator("button.cta").click()
    await expect(shell.locator(".bar")).to_be_visible(timeout=60_000)
    _ = await desktop.driver.call({"op": "set_workspace", "path": str(desktop.workspace)})
    chat = shell.locator("platform-flow-ui").first
    await expect(chat).to_be_visible(timeout=45_000)
    composer = chat.locator('textarea[data-canon="composer"]').first
    await expect(composer).to_be_visible(timeout=45_000)
    return chat, composer


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_desktop_turn_survives_invalid_tool_arguments(desktop: DesktopBridge, unique_id: str) -> None:
    """LLM вызывает local_read с невалидными аргументами — ход завершается ответом, не зависанием.

    Цепочка реальная: pydantic `extra="forbid"`/`min_length` на сервере → структурированная
    ошибка тула обратно в модель → финальный текст → terminal. Зависание здесь —
    регрессия класса «агент не отвечает».
    """
    final_answer = f"invalid-args-final-{unique_id}"
    await _queue([
        # path отсутствует вовсе + постороннее поле: двойное нарушение модели LocalReadArgs.
        {"type": "tool_call", "tool": "local_read", "args": {"bogus": 1, "offset": "не-число"}},
        {"type": "text", "content": final_answer},
    ])
    chat, composer = await _open_signed_in_chat(desktop)
    await composer.fill("прочитай файл")
    await composer.press("Enter")

    await assert_turn_completes(desktop.page, chat, final_answer, timeout_seconds=60)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_desktop_turn_survives_unknown_tool(desktop: DesktopBridge, unique_id: str) -> None:
    """LLM галлюцинирует несуществующий tool — сервер отвечает ошибкой, ход закрывается."""
    final_answer = f"unknown-tool-final-{unique_id}"
    await _queue([
        {"type": "tool_call", "tool": "local_teleport", "args": {"where": "mars"}},
        {"type": "text", "content": final_answer},
    ])
    chat, composer = await _open_signed_in_chat(desktop)
    await composer.fill("телепортируй файл")
    await composer.press("Enter")

    await assert_turn_completes(desktop.page, chat, final_answer, timeout_seconds=60)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_desktop_turn_survives_local_tool_jail_error(desktop: DesktopBridge, unique_id: str) -> None:
    """Валидный вызов, но путь вне workspace — ошибка исполнения возвращается модели, ход закрыт."""
    final_answer = f"jail-error-final-{unique_id}"
    await _queue([
        {"type": "tool_call", "tool": "local_read", "args": {"path": "../../etc/passwd"}},
        {"type": "text", "content": final_answer},
    ])
    chat, composer = await _open_signed_in_chat(desktop)
    await composer.fill("прочитай ../etc/passwd")
    await composer.press("Enter")

    await assert_turn_completes(desktop.page, chat, final_answer, timeout_seconds=90)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
@pytest.mark.xfail(
    strict=True,
    reason=(
        "product-bug: падение модели оставляет ход висящим без терминальной ошибки "
        + "(evidence: A2A тишина 92с, пиксельная копия инцидента на failure.png). "
        + "Фикс — llm_node error path; после починки xfail strict взорвётся XPASS."
    ),
)
async def test_desktop_turn_surfaces_model_error(desktop: DesktopBridge) -> None:
    """Модель падает с ошибкой (недоступна) — ход обязан завершиться ошибкой, не вечным typing.

    Инъекция через каноническую границу LLM: malformed queued-ответ заставляет MockLLM
    поднять исключение внутри вызова — ровно там, где real-провайдер бросает при 500/timeout.
    Дальше идёт настоящий путь: llm_node → failed terminal → SSE → `.bubble.error` в окне.
    Если продукт здесь зависает или молчит — это и есть баг класса «агент не отвечает».
    """
    # tool_call без имени тула — MockLLM обязан бросить ValueError по своему контракту.
    await _queue([{"type": "tool_call", "args": {"path": "x"}}])
    chat, composer = await _open_signed_in_chat(desktop)
    await composer.fill("привет")
    await composer.press("Enter")

    error_bubble = chat.locator(".bubble.error")
    typing = chat.locator('[data-canon="typing"], .typing')
    # Инвариант 1: ошибка видна пользователю — не тишина.
    await expect(error_bubble.first).to_be_visible(timeout=90_000)
    # Инвариант 2: индикатор typing снят — ход не висит вечно.
    await expect(typing.first).not_to_be_visible(timeout=30_000)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
@pytest.mark.xfail(
    strict=True,
    reason=(
        "product-bug: ход не durable при обрыве SSE — после reload волна никогда не "
        + "паркуется сервером (dispatched:0 на 90с evidence). durable ledger обязан "
        + "переживать переподключение; после починки xfail strict взорвётся XPASS."
    ),
)
async def test_desktop_reload_during_wave_keeps_state(desktop: DesktopBridge, unique_id: str) -> None:
    """Перезагрузка окна во время исполнения волны — durable state, ничего не теряется.

    Пользователь закрыл/обновил окно пока волна исполнялась: ядро живёт своим процессом,
    сервер держит леджер. После reload окно обязано восстановить сессию и показать
    финальный ответ — история durable, а не привязана к lifetime страницы.
    """
    final_answer = f"reload-final-{unique_id}"
    await _queue([
        {"type": "tool_call", "tool": "local_write", "args": {"path": "durable.txt", "content": "durable"}},
        {"type": "text", "content": final_answer},
    ])
    chat, composer = await _open_signed_in_chat(desktop)
    desktop.permission_mode = "allow_all"
    await composer.fill("создай durable.txt")
    await composer.press("Enter")

    # Волна пошла — окно перезагружается посреди хода.
    await desktop.page.wait_for_timeout(1_500)
    _ = await desktop.page.reload(wait_until="domcontentloaded")

    # После reload: сессия восстановлена без повторного логина, ответ доехал.
    shell = desktop.page.locator("companion-shell").first
    await expect(shell.locator(".bar")).to_be_visible(timeout=60_000)
    chat = shell.locator("platform-flow-ui").first
    await expect(chat).to_be_visible(timeout=45_000)
    await assert_turn_completes(desktop.page, chat, final_answer, timeout_seconds=90)
