"""Контракт хода companion в корнер-кейсах: ошибки не имеют права вешать диалог.

Единственный мок — MockLLM (канон testing.mdc); всё остальное — настоящий стек:
server-side валидация аргументов тула, паркинг волны, исполнение ядром, resume,
terminal state и лента UI. Класс багов «ход завис навсегда» закрывается строгим
инвариантом `assert_turn_completes` в каждом кейсе.
"""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

import pytest
from playwright.async_api import expect

from tests.ui.desktop.assertions import assert_turn_completes
from tests.ui.desktop.harness import (
    WORKSPACE_SKILL,
    DesktopBridge,
    open_companion,
    open_signed_in_chat,
)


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
    await desktop.mock_llm_redis([
        # path отсутствует вовсе + постороннее поле: двойное нарушение модели LocalReadArgs.
        {"type": "tool_call", "tool": "local_read", "args": {"bogus": 1, "offset": "не-число"}},
        {"type": "text", "content": final_answer},
    ])
    _, chat, composer = await open_signed_in_chat(desktop)
    await composer.fill("прочитай файл")
    await composer.press("Enter")

    await assert_turn_completes(desktop.page, chat, final_answer, timeout_seconds=60)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_desktop_turn_survives_unknown_tool(desktop: DesktopBridge, unique_id: str) -> None:
    """LLM галлюцинирует несуществующий tool — сервер отвечает ошибкой, ход закрывается."""
    final_answer = f"unknown-tool-final-{unique_id}"
    await desktop.mock_llm_redis([
        WORKSPACE_SKILL,
        {"type": "tool_call", "tool": "local_teleport", "args": {"where": "mars"}},
        {"type": "text", "content": final_answer},
    ])
    _, chat, composer = await open_signed_in_chat(desktop)
    await composer.fill("телепортируй файл")
    await composer.press("Enter")

    await assert_turn_completes(desktop.page, chat, final_answer, timeout_seconds=60)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_desktop_turn_survives_local_tool_jail_error(desktop: DesktopBridge, unique_id: str) -> None:
    """Валидный вызов, но путь вне workspace — ошибка исполнения возвращается модели, ход закрыт."""
    final_answer = f"jail-error-final-{unique_id}"
    await desktop.mock_llm_redis([
        WORKSPACE_SKILL,
        {"type": "tool_call", "tool": "local_read", "args": {"path": "../../etc/passwd"}},
        {"type": "text", "content": final_answer},
    ])
    _, chat, composer = await open_signed_in_chat(desktop)
    await composer.fill("прочитай ../etc/passwd")
    await composer.press("Enter")

    await assert_turn_completes(desktop.page, chat, final_answer, timeout_seconds=90)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_desktop_turn_surfaces_model_error(desktop: DesktopBridge) -> None:
    """Модель падает с ошибкой (недоступна) — ход обязан завершиться ошибкой, не вечным typing.

    Инъекция через каноническую границу LLM: malformed queued-ответ заставляет MockLLM
    поднять исключение внутри вызова — ровно там, где real-провайдер бросает при 500/timeout.
    Дальше идёт настоящий путь: llm_node → failed terminal → SSE → `.bubble.error` в окне.
    Если продукт здесь зависает или молчит — это и есть баг класса «агент не отвечает».
    """
    # tool_call без имени тула — MockLLM обязан бросить ValueError по своему контракту.
    await desktop.mock_llm_redis([{"type": "tool_call", "args": {"path": "x"}}])
    _, chat, composer = await open_signed_in_chat(desktop)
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
@pytest.mark.timeout(180)
async def test_desktop_second_turn_settles_cleanly(desktop: DesktopBridge, unique_id: str) -> None:
    """Два обычных хода подряд в одном диалоге — второй завершается чисто, без вечного typing.

    Базовый контракт multi-turn без единого инструмента: optimistic `pending` второго
    сообщения обязан схлопнуться в serverный ход, typing погаснуть, оба ответа видеться
    в ленте в порядке следования. Изолирует класс багов рендеринга многоходовых диалогов
    от механики cancel/инструментов: если красный здесь — баг общий для всех multi-turn.
    """
    first_answer = f"first-{unique_id}"
    second_answer = f"second-{unique_id}"
    await desktop.mock_llm_redis([
        {"type": "text", "content": first_answer},
        {"type": "text", "content": second_answer},
    ])
    _, chat, composer = await open_signed_in_chat(desktop)
    await composer.fill("первый вопрос")
    await composer.press("Enter")
    await assert_turn_completes(desktop.page, chat, first_answer, timeout_seconds=90)

    await composer.fill("второй вопрос")
    await composer.press("Enter")
    await assert_turn_completes(desktop.page, chat, second_answer, timeout_seconds=90)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_desktop_local_tool_without_workspace_closes_turn(desktop: DesktopBridge, unique_id: str) -> None:
    """Чат без выбранной папки: local_* возвращают агенту структурированную ошибку, ход закрывается.

    Инвариант 7 desktop.mdc: чат работает без папки. Ядро (wave.rs) отвечает
    агенту ошибкой «workspace folder is not selected» вместо исполнения — модель
    восстанавливается текстовым ответом, UI не висит. Намеренно НЕ вызываем
    set_workspace: состояние по умолчанию — папка не выбрана.
    """
    final_answer = f"no-workspace-final-{unique_id}"
    await desktop.mock_llm_redis([
        WORKSPACE_SKILL,
        {"type": "tool_call", "tool": "local_write", "args": {"path": "x.txt", "content": "x"}},
        {"type": "text", "content": final_answer},
    ])
    page = desktop.page
    shell = await open_companion(page, desktop)
    await shell.locator("button.cta").click()
    await expect(shell.locator(".bar")).to_be_visible(timeout=60_000)
    # Папка не выбрана: под полем ввода доступен выбор папки — это часть контракта.
    await expect(shell.get_by_role("button", name="Выбрать папку")).to_be_visible(timeout=15_000)
    chat = shell.locator("platform-flow-ui").first
    composer = chat.locator('textarea[data-canon="composer"]').first
    await expect(composer).to_be_visible(timeout=45_000)
    await composer.fill("запиши файл x.txt")
    await composer.press("Enter")

    await assert_turn_completes(desktop.page, chat, final_answer, timeout_seconds=60)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_desktop_submit_during_typing_is_not_lost(desktop: DesktopBridge, unique_id: str) -> None:
    """Submit во время typing блокируется, текст не теряется: после хода — отправляется.

    Контракт композера единый для кнопки и Enter: пока ход активен (turnActive/
    streaming), отправка блокируется и набранный текст ОСТАЁТСЯ в composer. До
    фикса Enter обходил disabled-кнопку: клиент бросал «a turn is already
    streaming», а поле уже было очищено — сообщение терялось молча.
    """
    first_answer = f"typing-first-{unique_id}"
    second_answer = f"typing-second-{unique_id}"
    await desktop.mock_llm_redis([
        {"type": "text", "content": first_answer},
        {"type": "text", "content": second_answer},
    ])
    _, chat, composer = await open_signed_in_chat(desktop)
    await composer.fill("первый вопрос")
    await composer.press("Enter")
    # Ход активен (typing): Enter не отправляет, текст остаётся в composer.
    await expect(chat.locator(".typing")).to_be_visible(timeout=30_000)
    await composer.fill("второй вопрос")
    await composer.press("Enter")
    await expect(composer).to_have_value("второй вопрос")

    await assert_turn_completes(desktop.page, chat, first_answer, timeout_seconds=90)
    # Ход завершён — тот же непотерянный текст уходит вторым сообщением.
    await composer.press("Enter")
    await expect(composer).to_have_value("")
    await assert_turn_completes(desktop.page, chat, second_answer, timeout_seconds=90)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_desktop_workspace_folder_deleted_closes_turn(desktop: DesktopBridge, unique_id: str) -> None:
    """Папка удалена из-под выбранного workspace: ход закрывается, UI не висит.

    Папка выбрана, затем удалена с диска (сценарий «между запусками», в harness
    достаточно удаления mid-session: jail строится заново на каждую волну).
    Ядро обязано вернуть агенту ошибку вместо исполнения — модель отвечает
    текстом, ход доезжает до terminal.
    """
    final_answer = f"deleted-folder-final-{unique_id}"
    await desktop.mock_llm_redis([
        WORKSPACE_SKILL,
        {"type": "tool_call", "tool": "local_write", "args": {"path": "x.txt", "content": "x"}},
        {"type": "text", "content": final_answer},
    ])
    _, chat, composer = await open_signed_in_chat(desktop)
    # Папка удалена из-под выбранного workspace — честное удаление с диска.
    shutil.rmtree(desktop.workspace)

    await composer.fill("запиши файл x.txt")
    await composer.press("Enter")

    await assert_turn_completes(desktop.page, chat, final_answer, timeout_seconds=60)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_stop_running_desktop_shell(desktop: DesktopBridge, unique_id: str) -> None:
    """Реальная команда в дочернем процессе, остановка из чата, следующий ход в той же сессии."""
    pause = "Start-Sleep -Seconds 8" if sys.platform == "win32" else "sleep 8"
    command = f"echo running > started.txt; {pause}; echo late > forbidden.txt"
    await desktop.mock_llm_redis([
        WORKSPACE_SKILL,
        {"type": "tool_call", "tool": "local_shell", "args": {"command": command, "timeout_seconds": 30}},
        {"type": "text", "content": "late-output-must-not-arrive"},
    ])
    shell, chat, composer = await open_signed_in_chat(desktop)
    desktop.permission_mode = "allow_all"
    await composer.fill("Запусти команду на этом компьютере")
    await composer.press("Enter")
    if sys.platform == "win32":
        await shell.locator(".approval .card button.allow").click(timeout=45_000)
    await expect(chat.locator(".client-tools-waiting")).to_contain_text(desktop.device_name, timeout=45_000)
    for _ in range(100):
        if (desktop.workspace / "started.txt").exists():
            break
        await desktop.page.wait_for_timeout(50)
    assert (desktop.workspace / "started.txt").exists()
    await chat.locator("flow-ui-task-controls button.task-run-control").click()
    await expect(chat.locator(".client-tools-waiting")).not_to_be_visible(timeout=5_000)
    await expect(chat.locator("flow-ui-task-controls button.task-run-control")).not_to_be_visible(timeout=10_000)
    answer = f"next-turn-{unique_id}"
    await desktop.mock_llm_redis([{"type": "text", "content": answer}])
    await composer.fill("Продолжим")
    await composer.press("Enter")
    await assert_turn_completes(desktop.page, chat, answer, timeout_seconds=60)
    await desktop.page.wait_for_timeout(8_100)
    assert not (desktop.workspace / "forbidden.txt").exists()
    await expect(chat).not_to_contain_text("late-output-must-not-arrive")


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_desktop_cancel_turn_interrupts_wave(desktop: DesktopBridge, unique_id: str) -> None:
    """Пользователь останавливает ход посреди исполнения волны — волна умирает, диалог жив.

    Отмена идёт единственным каноничным путём: кнопка stop в flow-ui → A2A `tasks/cancel` →
    terminal canceled в леджере. Сценарий — активное исполнение: в allow_all волна пишет
    файлы один за другим, пользователь жмёт stop после первого. Инварианты: typing снят,
    незавершённые write никогда не исполняются (зомби-окно даёт сам follow-up ход),
    диалог продолжает отвечать.
    """
    followup_answer = f"after-cancel-{unique_id}"
    await desktop.mock_llm_redis([
        WORKSPACE_SKILL,
        {"type": "tool_call", "tool": "local_write", "args": {"path": "wave-1.txt", "content": "1"}},
        {"type": "tool_call", "tool": "local_write", "args": {"path": "wave-2.txt", "content": "2"}},
        {"type": "tool_call", "tool": "local_write", "args": {"path": "wave-3.txt", "content": "3"}},
        {"type": "text", "content": "не должно доехать"},
    ])
    _, chat, composer = await open_signed_in_chat(desktop)
    desktop.permission_mode = "allow_all"
    await composer.fill("создай три файла")
    await composer.press("Enter")

    # Ждём первый write — волна реально исполняется; кнопка stop активна.
    stop = chat.locator("flow-ui-task-controls button.task-run-control")
    await expect(stop).to_be_visible(timeout=30_000)
    for _ in range(120):
        if (desktop.workspace / "wave-1.txt").exists():
            break
        await desktop.page.wait_for_timeout(500)
    assert (desktop.workspace / "wave-1.txt").exists(), "волна не начала исполняться"
    await stop.click()

    # Инвариант 1: ход терминален — typing снят, не вечное ожидание.
    typing = chat.locator('[data-canon="typing"], .typing')
    await expect(typing.first).not_to_be_visible(timeout=30_000)
    # Инвариант 2: отмена убила волну — хвост write не исполняется. Зомби-окно 8с покрывает
    # два полных цикла волны (pump → execute → commit → resume в соседних тестах — 2-4с):
    # сломанная отмена за это время неизбежно продолжила бы очередь.
    for _ in range(16):
        assert not (desktop.workspace / "wave-2.txt").exists(), (
            "отменённая волна не имеет права исполняться"
        )
        await desktop.page.wait_for_timeout(500)
    assert not (desktop.workspace / "wave-3.txt").exists(), "зомби-волна дошла до wave-3"
    # Инвариант 3: диалог не заклинен — следующее сообщение получает ответ. Re-queue после
    # доказанного зомби-окна: остаток FIFO заменяется, follow-up не наследует хвост волны.
    await desktop.mock_llm_redis([{"type": "text", "content": followup_answer}])
    await composer.fill("ты ещё здесь?")
    await composer.press("Enter")
    await assert_turn_completes(desktop.page, chat, followup_answer, timeout_seconds=90)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_desktop_reload_during_wave_keeps_state(desktop: DesktopBridge, unique_id: str) -> None:
    """Перезагрузка окна во время исполнения волны — durable state, ничего не теряется.

    Пользователь закрыл/обновил окно пока волна исполнялась: ядро живёт своим процессом,
    сервер держит леджер. После reload окно обязано восстановить сессию и показать
    финальный ответ — история durable, а не привязана к lifetime страницы.
    """
    final_answer = f"reload-final-{unique_id}"
    await desktop.mock_llm_redis([
        WORKSPACE_SKILL,
        {"type": "tool_call", "tool": "local_write", "args": {"path": "durable.txt", "content": "durable"}},
        {"type": "text", "content": final_answer},
    ])
    _, chat, composer = await open_signed_in_chat(desktop)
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


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_desktop_selects_previous_chat(desktop: DesktopBridge, unique_id: str) -> None:
    """Новый чат отделён от старого. Выбор из каталога переживает перезапуск окна."""
    question = f"Первый диалог {unique_id}"
    answer = f"Ответ {unique_id}"
    await desktop.mock_llm_redis([{"type": "text", "content": answer}])
    shell, chat, composer = await open_signed_in_chat(desktop)
    await composer.fill(question)
    await composer.press("Enter")
    await assert_turn_completes(desktop.page, chat, answer, timeout_seconds=60)
    panel = shell.locator("flow-ui-workspace")
    first = panel.get_by_title(question, exact=True)
    await expect(first).to_have_attribute("aria-current", "page", timeout=15_000)
    await panel.locator('platform-button[data-action="reset-context"]').click()
    await expect(chat.locator(".bubble.assistant")).to_have_count(0)
    await expect(first).not_to_have_attribute("aria-current", "page")
    await panel.get_by_role("searchbox").fill(unique_id)
    await first.click()
    await expect(chat.locator(".bubble.assistant", has_text=answer)).to_be_visible(timeout=15_000)
    await expect(first).to_have_attribute("aria-current", "page")
    _ = await desktop.page.reload(wait_until="domcontentloaded")
    await expect(chat.locator(".bubble.assistant", has_text=answer)).to_be_visible(timeout=30_000)
    await expect(first).to_have_attribute("aria-current", "page")
    await expect(panel.locator(".folder")).to_have_text(desktop.workspace.name)
    assert not [message for message in desktop.console_messages if message.startswith("pageerror:")]


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_desktop_compare_documents_draft(
    desktop: DesktopBridge, tmp_path: Path, unique_id: str
) -> None:
    """Два документа без выбора рабочей папки. Подсказка оставляет время уточнить запрос."""
    answer = f"Проверка сроков {unique_id}"
    await desktop.mock_llm_redis([{"type": "text", "content": answer}])
    shell = await open_companion(desktop.page, desktop)
    await shell.locator("button.cta").click()
    chat = shell.locator("platform-flow-ui").first
    composer = chat.locator('textarea[data-canon="composer"]').first
    await expect(chat.get_by_role("button", name="Написать письмо")).to_be_visible(timeout=60_000)
    original, update = tmp_path / "Договор.txt", tmp_path / "Дополнение.md"
    _ = original.write_text("Доставка до 15 ноября.", encoding="utf-8")
    _ = update.write_text("Доставка до 20 ноября.", encoding="utf-8")
    async with desktop.page.expect_file_chooser() as chosen:
        await chat.get_by_role("button", name="Прикрепить файлы").click()
    await (await chosen.value).set_files([original, update])
    await chat.get_by_role("button", name="Сравнить файлы").click()
    await expect(composer).to_be_focused()
    await expect(composer).to_have_value(re.compile("Сравни вложения"))
    chips = chat.locator(".composer .composer-file-chip")
    await expect(chips).to_have_count(2)
    await expect(chat.locator(".bubble.user")).to_have_count(0)
    question = " Покажи, как изменился срок доставки."
    await desktop.page.keyboard.insert_text(question)
    await composer.press("Enter")
    await assert_turn_completes(desktop.page, chat, answer, timeout_seconds=60)
    await expect(chat.locator(".bubble.user")).to_have_count(1)
    await expect(chat.locator(".bubble.user")).to_contain_text(question.strip())
    await expect(chips).to_have_count(0)
    files = chat.locator("flow-ui-files-panel")
    await files.locator("button.trigger").click()
    for document in (original, update):
        await expect(files.locator("button.file-row", has_text=document.name)).to_be_visible()
    await files.locator("button.file-row", has_text=update.name).click()
    preview = shell.locator(".workspace-document")
    await expect(preview.get_by_text("Доставка до 20 ноября.", exact=False).first).to_be_visible(
        timeout=15_000
    )
    await preview.locator(".document-close").click()
    await expect(preview).not_to_be_visible()
    await expect(chat.locator(".bubble.assistant", has_text=answer)).to_be_visible()
