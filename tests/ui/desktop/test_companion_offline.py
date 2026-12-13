"""Потеря сети — реальные TCP-ошибки в ядре, никакой эмуляции поверх.

Модель реальности: приложение установлено локально (страница companion — bundled asset,
в harness её отдаёт платформа, но для логина это неважно), а сети нет — ядро получает
настоящий connection refused на уровне TCP. Продукт обязан показать ошибку с возможностью
повтора, а не вечный спиннер; при появлении сети вход обязан восстановиться без перезапуска.
"""

from __future__ import annotations

import asyncio
import socket
from typing import cast

import pytest
from playwright.async_api import expect

from apps.flows.src.models.client_tool_dispatch import (
    ClientToolClaimResponse,
    ClientToolReleaseResponse,
)
from tests.ui.desktop.assertions import assert_turn_completes
from tests.ui.desktop.harness import (
    WORKSPACE_SKILL,
    DesktopBridge,
    open_companion,
    open_signed_in_chat,
    queue_responses,
)
from tests.ui.desktop.proxy import TcpProxy, target_of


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
    # Pre-flight probe ядра (login.rs probe_host_reachable) обязан отказать БЫСТРО:
    # никакого открытия браузера на мёртвый URL и минут молчаливого ожидания.
    desktop.login_timeout_secs = 8
    desktop.host = f"http://127.0.0.1:{_dead_port()}"
    try:
        await shell.locator("button.cta").click()
        # Строгий инвариант: явная видимая ошибка за секунды, а не после таймаута.
        # probe — 4с верхняя граница плюс IPC-оборот; 12с запас на сборку example.
        await expect(shell.locator(".banner.notice")).to_be_visible(timeout=12_000)
        await expect(shell.locator(".bar")).not_to_be_visible()
        # Кнопка оживает сразу после быстрой ошибки — retry возможен тем же окном.
        await expect(shell.locator("button.cta")).to_be_enabled(timeout=5_000)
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
    await queue_responses([{"type": "text", "content": final_answer}])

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

@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_desktop_dispatch_survives_platform_outage(desktop: DesktopBridge, unique_id: str) -> None:
    """Веб-задача с привязкой on_device доезжает в выбранную папку после восстановления сети."""
    await _outage(desktop, unique_id, deny=False)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_desktop_denied_web_write_after_outage(
    desktop: DesktopBridge, unique_id: str
) -> None:
    """После отказа на компьютере делегированная из веба запись не выполняется."""
    await _outage(desktop, unique_id, deny=True)


async def _queue_write(file_name: str, contents: str, answer: str) -> None:
    await queue_responses([
        WORKSPACE_SKILL,
        {"type": "tool_call", "tool": "local_write", "args": {"path": file_name, "content": contents}},
        {"type": "text", "content": answer},
    ])


async def _outage(desktop: DesktopBridge, unique_id: str, *, deny: bool) -> None:
    final_answer = f"outage-final-{unique_id}"
    file_name = f"outage-{unique_id}.txt"
    await _queue_write(file_name, "after-outage", final_answer)
    proxy = TcpProxy()
    try:
        proxy_url = await proxy.start(*target_of(desktop.host))
        # Для веб-хода сервер явно передаёт on_device, а не пустую ревизию.
        desktop.shell_device_name = None
        page = desktop.page
        # Папку выбирают в профиле настоящего сервера. Адрес прокси нужен
        # только драйверу на время разрыва, у него отдельный профиль.
        shell, _, composer = await open_signed_in_chat(desktop)
        desktop.permission_mode = "ask" if deny else "allow_all"
        desktop.rewrite_credentials_host(proxy_url)

        proxy.break_network()
        desktop.set_execution_offline(True)
        desktop.allow_console_error(r"chaos: машина offline")
        await composer.fill("запиши файл")
        await composer.press("Enter")
        _ = await asyncio.wait_for(desktop.execution_interrupted.wait(), timeout=45)
        destination = desktop.workspace / file_name
        assert not destination.exists(), "волна исполнилась сквозь разрыв"

        # Восстанавливаем исходный профиль до возобновления фонового исполнения.
        desktop.rewrite_credentials_host(desktop.host)
        proxy.heal_network()
        desktop.set_execution_offline(False)
        if deny:
            approval = shell.locator(".approval")
            await expect(approval).to_contain_text(file_name, timeout=45_000)
            assert not destination.exists()
            await approval.locator(".deny").click()
        _ = await page.reload(wait_until="domcontentloaded")
        shell = page.locator("companion-shell").first
        await expect(shell.locator(".bar")).to_be_visible(timeout=60_000)
        chat = shell.locator("platform-flow-ui").first
        await expect(chat).to_be_visible(timeout=45_000)

        # Финальный ответ — точка синхронизации: он возможен только после результата тула.
        await assert_turn_completes(page, chat, final_answer, timeout_seconds=90)
        if deny:
            assert not destination.exists(), "отказ пользователя проигнорирован"
        else:
            assert destination.read_text(encoding="utf-8") == "after-outage"
    finally:
        await proxy.close()


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
@pytest.mark.parametrize("reload_before_reply", [False, True], ids=["error", "window-reload"])
async def test_desktop_self_bound_wave_recovers_after_executor_death(
    desktop: DesktopBridge, unique_id: str, reload_before_reply: bool
) -> None:
    """После ошибки исполнителя окно освобождает аренду, и фоновый процесс завершает ход."""
    final_answer = f"death-recovery-{unique_id}"
    file_name = f"recovery-{unique_id}.txt"
    await _queue_write(file_name, "recovered", final_answer)

    page = desktop.page
    _, _, composer = await open_signed_in_chat(desktop)
    desktop.permission_mode = "allow_all"

    desktop.set_execution_offline(True)
    desktop.allow_console_error(r"chaos: машина offline")
    desktop.allow_console_error(r"flow-ui")

    await composer.fill("запиши файл")
    if reload_before_reply:
        # Окно исчезает до ответа IPC. Обработчик ошибки в старой странице не выполнится.
        desktop.resume_ipc.clear()
        try:
            await composer.press("Enter")
            _ = await asyncio.wait_for(desktop.execution_interrupted.wait(), timeout=45)
            _ = await page.reload(wait_until="domcontentloaded")
        finally:
            desktop.resume_ipc.set()
    else:
        async with (
            page.expect_response("**/api/v1/client-tools/claim", timeout=45_000) as claimed,
            page.expect_response("**/api/v1/client-tools/release", timeout=45_000) as released,
        ):
            await composer.press("Enter")
            _ = await asyncio.wait_for(desktop.execution_interrupted.wait(), timeout=45)
        claim = await claimed.value
        release = await released.value
        assert claim.ok, await claim.text()
        assert release.ok, await release.text()
        assert ClientToolClaimResponse.model_validate_json(await claim.body()).granted
        assert ClientToolReleaseResponse.model_validate_json(await release.body()).released
    assert not (desktop.workspace / file_name).exists(), "волна исполнилась без живого исполнителя"

    # Crash recovery: pump наблюдает нетронутую self-bound волну дольше grace-окна
    # и исполняет её сам — та же машина, тот же workspace. Без перезапуска приложения.
    desktop.set_execution_offline(False)
    deadline = 45_000
    elapsed = 0
    while not (desktop.workspace / file_name).exists() and elapsed < deadline:
        await page.wait_for_timeout(1_000)
        elapsed += 1_000
    assert (desktop.workspace / file_name).exists(), (
        "self-bound волна не подхвачена pump'ом после гибели исполнителя — stranded"
    )
    assert (desktop.workspace / file_name).read_text(encoding="utf-8") == "recovered"

    # Ход доезжает до финального ответа: reload читает durable-историю — окно как после
    # перезапуска, пользователь видит завершённый ход, а не вечный interrupt.
    _ = await page.reload(wait_until="domcontentloaded")
    shell = page.locator("companion-shell").first
    await expect(shell.locator(".bar")).to_be_visible(timeout=60_000)
    chat = shell.locator("platform-flow-ui").first
    await expect(chat).to_be_visible(timeout=45_000)
    await assert_turn_completes(page, chat, final_answer, timeout_seconds=60)

    errors = [e for e in desktop.unexpected_console_errors() if "chaos" not in e and "flow-ui" not in e]
    assert not errors, errors
