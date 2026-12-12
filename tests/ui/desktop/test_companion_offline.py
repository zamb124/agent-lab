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
from tests.ui.desktop.proxy import TcpProxy, target_of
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

@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_desktop_dispatch_survives_platform_outage(desktop: DesktopBridge, unique_id: str) -> None:
    """Фоновый dispatch при мёртвой платформе: цикл живёт, волны доезжают после recovery.

    Сценарий реальности: человек продолжил диалог в plain-браузере (без client tools),
    волна припарковалась сервером unbound; машина пользователя была offline, сеть
    вернулась — ядро подхватило волну штатным pump'ом, без перезапуска приложения. Драйвер ходит в платформу через контролируемый
    TCP-прокси (credentials запекают host при логине), браузер — напрямую: разрыв
    прокси трогает только машину пользователя. Инварианты production-цикла
    (lifecycle.rs route_browser_waves): pump не умирает, ошибки не флудят окно,
    recovery — просто следующая успешная итерация.
    """
    final_answer = f"outage-final-{unique_id}"
    file_name = f"outage-{unique_id}.txt"
    redis_client = RedisClient(get_settings().database.redis_url)
    try:
        await setup_mock_responses_redis(
            redis_client,
            [
                {"type": "tool_call", "tool": "load_agent_skill", "args": {"agent_skill_id": "desktop-workspace"}},
                {"type": "tool_call", "tool": "local_write", "args": {"path": file_name, "content": "after-outage"}},
                {"type": "text", "content": final_answer},
            ],
            test_scope=ui_e2e_test_scope(),
        )
    finally:
        await redis_client.close()

    # Драйвер — за рубильником прокси, страница — напрямую: разрыв трогает только машину.
    # Логин идёт против настоящего host (cookie-сессия привязана к origin), затем host
    # в credentials перебивается на прокси — весь последующий трафик ядра управляем.
    proxy = TcpProxy()
    try:
        proxy_url = await proxy.start(*target_of(desktop.host))

        # Shell без device-декларации — фиделити plain browser: волна паркуется unbound.
        # Исполнить её в браузере всё равно нельзя (chaos ниже), а после восстановления
        # сети её штатно claim'ит pump — production-путь recovery для browser-волн.
        desktop.shell_device_name = None
        page = desktop.page
        shell = await open_companion(page, desktop)
        await shell.locator("button.cta").click()
        await expect(shell.locator(".bar")).to_be_visible(timeout=60_000)
        desktop.rewrite_credentials_host(proxy_url)
        _ = await desktop.driver.call({"op": "set_workspace", "path": str(desktop.workspace)})
        desktop.permission_mode = "allow_all"
        chat = shell.locator("platform-flow-ui").first
        composer = chat.locator('textarea[data-canon="composer"]').first
        await expect(composer).to_be_visible(timeout=45_000)

        # Кабель машины выдернут: платформа жива, браузерная сессия (чужое устройство)
        # жива — машина offline целиком: и pump (прокси), и shell-driven исполнение.
        proxy.break_network()
        desktop.set_execution_offline(True)
        # Ошибка первого исполнения в браузере — ожидаемый шум сценария: ход обрывается
        # chaos-отказом на глазах у пользователя, волна доезжает позже штатным pump'ом.
        desktop.allow_console_error(r"chaos: машина offline")

        await composer.fill("запиши файл")
        await composer.press("Enter")

        # Волна припаркована сервером, но исполнить некому: файла нет и быть не должно —
        # протухший dispatch не имеет права доехать до ядра через разрыв.
        await page.wait_for_timeout(4_000)
        assert not (desktop.workspace / file_name).exists(), "волна исполнилась сквозь разрыв"

        # Кабель обратно: следующая итерация pump claim'ит unbound-волну и исполняет её —
        # окно не перезапускали, ядро живёт тем же процессом. Ход первого исполнения в
        # браузере оборвался chaos-ошибкой; перезагрузка страницы — честное восстановление
        # представления из durable-истории (production-путь reload-теста).
        proxy.heal_network()
        desktop.set_execution_offline(False)
        # Окно разрыва закончилось: host в credentials восстанавливается на настоящий —
        # перезагруженный shell грузит interface напрямую (CORS платформы host-зависим,
        # fetch через прокси-origin не проходит preflight), pump ходит как обычно.
        desktop.rewrite_credentials_host(desktop.host)
        _ = await page.reload(wait_until="domcontentloaded")
        shell = page.locator("companion-shell").first
        await expect(shell.locator(".bar")).to_be_visible(timeout=60_000)
        chat = shell.locator("platform-flow-ui").first
        await expect(chat).to_be_visible(timeout=45_000)

        # Финальный ответ — точка синхронизации: он возможен только после результата тула.
        await assert_turn_completes(page, chat, final_answer, timeout_seconds=90)
        assert (desktop.workspace / file_name).read_text(encoding="utf-8") == "after-outage"

        # Ошибки разрыва pump — в лог ядра. В браузере чужого устройства ход первого
        # исполнения оборвался chaos-ошибкой — ожидаемый шум сценария, не продуктовый.
        errors = [e for e in desktop.unexpected_console_errors() if "chaos" not in e]
        assert not errors, errors
    finally:
        await proxy.close()



@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_desktop_self_bound_wave_recovers_after_executor_death(
    desktop: DesktopBridge, unique_id: str
) -> None:
    """Волна, привязанная к устройству сессии, не strands при гибели shell-driven исполнителя.

    Сценарий реальности: ход десктоп-клиента паркует волну с device_name этой машины,
    shell claim'ит её server-side, исполнение умирает посреди раунда (окно убито, сеть
    машины оборвалась — server-side эффект один: нет commit'а). Claim освобождается,
    и pump той же машины подхватывает созревшую self-bound волну как crash recovery —
    до фикса она висела до TTL 72h. Файл в workspace — доказательство доезда волны.
    """
    final_answer = f"death-recovery-{unique_id}"
    file_name = f"recovery-{unique_id}.txt"
    redis_client = RedisClient(get_settings().database.redis_url)
    try:
        await setup_mock_responses_redis(
            redis_client,
            [
                {"type": "tool_call", "tool": "load_agent_skill", "args": {"agent_skill_id": "desktop-workspace"}},
                {"type": "tool_call", "tool": "local_write", "args": {"path": file_name, "content": "recovered"}},
                {"type": "text", "content": final_answer},
            ],
            test_scope=ui_e2e_test_scope(),
        )
    finally:
        await redis_client.close()

    page = desktop.page
    claim_statuses: list[int] = []
    page.on(
        "response",
        lambda r: claim_statuses.append(r.status) if "/api/v1/client-tools/claim" in r.url else None,
    )
    shell = await open_companion(page, desktop)
    await shell.locator("button.cta").click()
    await expect(shell.locator(".bar")).to_be_visible(timeout=60_000)
    _ = await desktop.driver.call({"op": "set_workspace", "path": str(desktop.workspace)})
    desktop.permission_mode = "allow_all"
    chat = shell.locator("platform-flow-ui").first
    composer = chat.locator('textarea[data-canon="composer"]').first
    await expect(composer).to_be_visible(timeout=45_000)

    # Исполнитель гибнет посреди раунда: claim уже взят shell'ом, commit'а нет.
    # Chaos-отказ исполнения — тот же server-side эффект, что у убитого окна.
    desktop.set_execution_offline(True)
    desktop.allow_console_error(r"chaos: машина offline")
    desktop.allow_console_error(r"flow-ui")

    await composer.fill("запиши файл")
    await composer.press("Enter")

    # Волна припаркована и claim освобождён упавшим drain'ом — но исполнить её пока
    # некому: pump ждёт grace-окно, shell мёртв. Файла быть не должно в первые секунды.
    await page.wait_for_timeout(2_000)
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
    # Строгий инвариант хореографии: shell-driven исполнитель claim'ил волну server-side
    # до исполнения (200 — granted), а не отступил в backoff — иначе recovery выше проверял
    # бы не death-after-claim, а простой pump-подхват нетронутой волны.
    assert claim_statuses and claim_statuses[0] == 200, (
        "shell не claim'ил волну server-side — хореография взаимного исключения не работает",
        claim_statuses,
    )
