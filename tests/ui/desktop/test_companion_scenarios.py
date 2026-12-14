"""Сценарии-инструкции окна Linnex Desktop: вход, рабочая папка, агенты, локальные действия.

Каждый @pytest.mark.scenario — учебный маршрут 1-2 минуты со скриншотами, которые
одновременно являются пользовательской инструкцией (documentator).

Окно работает против тестового стека через мост к настоящему linnex-core
(`tests/ui/desktop/harness.py`): вход — PKCE-handoff через страницу `/desktop-auth`
и loopback ядра, локальные инструменты исполняет ядро в реальной temp-папке, подтверждения
приходят из ядра. Единственный мок — MockLLM в живых диалогах.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import cast

import httpx2 as httpx
import pytest
import pytest_asyncio
from playwright.async_api import Locator, expect

from apps.flows.src.models.client_tool_dispatch import ClientToolPendingItem
from core.ai.models.model_record import AIModelRecord
from core.ai.providers import AICapability
from core.clients.a2a_client import A2AClient
from core.clients.llm.mock import (
    setup_mock_responses_redis,
    start_mock_llm_capture,
)
from core.clients.redis_client import RedisClient
from core.config import get_settings
from core.pagination import ListResponse
from core.types import parse_json_value
from tests.ui.desktop import local_wave
from tests.ui.desktop.harness import (
    DesktopBridge,
    close_pending_test_waves,
    open_agent_picker,
    open_companion,
    open_workspace_chat_window,
)
from tests.ui.e2e_worker import ui_e2e_company_id, ui_e2e_owner_user_id, ui_e2e_test_scope
from tests.ui.scenario_doc import ScenarioRecorder

_WORKSPACE_AGENT = "Workspace"


async def _sign_in(shell: Locator) -> None:
    await shell.locator("button.cta").click()
    await expect(shell.locator(".bar")).to_be_visible(timeout=60_000)


@pytest_asyncio.fixture
async def desktop_chat_models(unique_id: str) -> AsyncIterator[str]:
    """Два доступных варианта помимо «Авто». Параллельные тесты удаляют только свои записи."""
    seeded: list[AIModelRecord] = []
    target = f"e2e-model-beta-{unique_id}"
    try:
        for model_id in (f"e2e-model-alpha-{unique_id}", target):
            record = AIModelRecord(
                provider="openrouter",
                model_id=model_id,
                capabilities=(AICapability.LLM_CHAT,),
            )
            _ = await AIModelRecord.set(record)
            seeded.append(record)
        yield target
    finally:
        for record in seeded:
            _ = await AIModelRecord.objects.filter(ai_model_id=record.ai_model_id).delete()


@pytest.mark.usefixtures("desktop_chat_models")
@pytest.mark.scenario(
    service="desktop",
    tag="getting-started",
    doc_slug="desktop-companion-first-run",
    title="Первый запуск Linnex Desktop: вход, рабочая папка и выбор агента",
    title_en="Linnex Desktop first run: sign in, workspace and agent picker",
    description=(
        "**Для чего:** подключить Linnex Desktop к вашей компании, выбрать папку, с которой агенту "
        "разрешено работать, и открыть чат с агентом.\n\n"
        "**Какие проблемы решает:** вход идёт через браузер, пароль в приложении не хранится; "
        "агент не видит ничего за пределами выбранной папки, а без папки не трогает файлы вовсе.\n\n"
        "**Результат:** приложение подключено, рабочая папка выбрана, чат с агентом готов."
    ),
    description_en=(
        "**Purpose:** connect Linnex Desktop to your company, choose the folder the agent may work with, "
        "and open the agent chat.\n\n"
        "**Problems solved:** sign-in goes through the browser and no password is stored in the app; "
        "the agent sees nothing outside the chosen folder and touches no files without one.\n\n"
        "**Result:** the app is connected, the workspace folder is selected and the agent chat is ready."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_desktop_companion_first_run(
    scenario: ScenarioRecorder, desktop: DesktopBridge
) -> None:
    page = desktop.page
    shell = await open_companion(page, desktop)
    await expect(shell.locator("button.cta")).to_be_visible(timeout=20_000)
    assert desktop.tray_labels == ("Открыть Linnex Desktop", "Закрыть приложение")
    await scenario.step(
        "Экран входа",
        page,
        screenshot_name="01-login-screen",
        label_en="Sign-in screen",
        details=(
            "После установки окно Linnex Desktop открывается само. Нажмите «Войти через браузер»: "
            "откроется страница платформы, где вход подтверждается одним кликом, после чего "
            "приложение подключится само. Закрытие окна прячет приложение в трей — оно продолжает "
            "работать и снова открывается кликом по значку."
        ),
        details_en=(
            "After installation the Linnex Desktop window opens by itself. Click “Sign in with browser”: "
            "the platform page opens, you confirm with one click, and the app connects on its own. "
            "Closing the window hides the app to the tray — it keeps working and reopens from the icon."
        ),
        focus=shell.locator("button.cta"),
    )

    await _sign_in(shell)
    session = await desktop.driver.call({"op": "session"})
    assert isinstance(session, dict) and session["host"] == desktop.host, (
        f"вход сохраняет адрес платформы клиента: {session}"
    )
    chat = shell.locator("platform-flow-ui").first
    await expect(chat).to_be_visible(timeout=30_000)
    # Инцидент-регрессия: выбор модели — flow-ui-model-picker с инлайн-поиском,
    # нативного <select> в композере нет.
    await expect(chat.locator("flow-ui-model-picker")).to_be_attached(timeout=15_000)
    assert await chat.locator("flow-ui-conversation select").count() == 0, (
        "нативный select в композере запрещён — выбор модели только flow-ui-model-picker"
    )
    await expect(shell.get_by_role("button", name="Выбрать папку")).to_be_visible()
    await scenario.step(
        "Чат открыт, папка не выбрана",
        page,
        screenshot_name="02-chat-without-workspace",
        label_en="Chat is open, no folder selected",
        details=(
            "После входа сразу открывается чат с ассистентом. Пока рабочая папка не выбрана, агент "
            "не трогает файлы на компьютере — папку можно выбрать под полем ввода. Модель ответа "
            "по умолчанию выбирает агент. Если доступен выбор, он действует только в этом диалоге."
        ),
        details_en=(
            "Right after sign-in the assistant chat opens. Until a workspace folder is chosen the agent "
            "does not touch files on your computer — choose a folder below the composer. The response model is "
            "chosen automatically by the agent. When available, your selection applies only to this conversation."
        ),
        focus=shell.locator("flow-ui-workspace .folder"),
    )

    await shell.get_by_role("button", name="Выбрать папку").click()
    await expect(shell.locator("flow-ui-workspace .folder")).to_have_text(desktop.workspace.name, timeout=10_000)
    stored = await desktop.driver.call({"op": "workspace"})
    assert isinstance(stored, dict) and stored["workspace_folder"] == str(desktop.workspace)
    await scenario.step(
        "Рабочая папка выбрана",
        page,
        screenshot_name="03-workspace-selected",
        label_en="Workspace folder selected",
        details=(
            "Под полем ввода видно имя папки. Наведите указатель, чтобы увидеть полный путь. "
            "Перед началом работы проверьте, что выбрали папку с нужными документами."
        ),
        details_en=(
            "The folder name appears below the composer. Hover to see its full path. "
            "Before starting, check that the folder contains the documents you want to work with."
        ),
        focus=shell.locator("flow-ui-workspace .folder"),
    )
    await open_agent_picker(shell)
    await scenario.step(
        "Выбор агента",
        page,
        screenshot_name="04-agent-picker",
        label_en="Agent picker",
        details=(
            "Кнопка «Агенты» открывает агентов вашей компании. Выберите нужного — чат откроется с ним, "
            "а последний выбор приложение запомнит.\n\n"
            "**Демонстрация результата.** Открылся каталог агентов вашей компании.\n\n"
            "**Итог.** Приложение подключено, папка выбрана, агент готов к работе."
        ),
        details_en=(
            "The Agents button lists your company’s agents. Pick one and the chat opens with it; "
            "the app remembers the last choice.\n\n"
            "**Result demonstration.** The screen shows your company’s agent catalog.\n\n"
            "**Summary.** The app is connected, the folder is selected and the agent is ready."
        ),
        focus=shell.locator(".cards"),
    )


@pytest.mark.scenario(
    service="desktop",
    tag="getting-started",
    doc_slug="desktop-companion-approval",
    title="Подтверждение действий агента в Linnex Desktop",
    title_en="Approving agent actions in Linnex Desktop",
    description=(
        "**Для чего:** контролировать изменения, которые агент вносит на вашем компьютере.\n\n"
        "**Какие проблемы решает:** перед правкой вы видите, какие строки отчёта изменятся.\n\n"
        "**Результат:** вы разрешите правку в выбранной папке и вернёте запросы подтверждения."
    ),
    description_en=(
        "**Purpose:** control the changes the agent makes on your computer.\n\n"
        "**Problems solved:** inspect the exact lines that will change in a report before approving an edit.\n\n"
        "**Result:** approve an edit in the selected folder and restore approval prompts."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_desktop_companion_approval_flow(
    scenario: ScenarioRecorder, desktop: DesktopBridge
) -> None:
    page = desktop.page
    shell = await open_workspace_chat_window(desktop)
    edit = local_wave.call(
        "scenario-approval-1",
        "local_edit",
        {"path": "documents/отчёт.txt", "search_text": "на 12%", "replacement_text": "на 18%"},
    )
    wave = asyncio.create_task(local_wave.invoke(page, "execute_local_tools", local_wave.wave([edit])))
    card = shell.locator(".approval .card")
    await expect(card).to_be_visible(timeout=20_000)
    await expect(card.locator("pre")).to_contain_text("+Продажи за квартал выросли на 18%.")
    always = card.get_by_role("button", name="Разрешать в этой папке до перезапуска", exact=True)
    await expect(always).to_be_visible()
    await scenario.step(
        "Карточка подтверждения",
        page,
        screenshot_name="01-approval-card",
        label_en="Approval card",
        details=(
            "Когда агент хочет изменить файл или выполнить команду, поверх окна появляется карточка: "
            "инструмент и точный diff изменения. Исполнение стоит на паузе, пока вы не решите. "
            "«Разрешить» — одно действие, «Отклонить» — агент получит отказ и скорректирует план."
        ),
        details_en=(
            "When the agent wants to change a file or run a command, a card appears over the window: "
            "the tool and the exact change diff. Execution pauses until you decide. Allow permits one "
            "action; Reject sends the refusal back and the agent adjusts its plan."
        ),
        focus=card,
    )
    await scenario.step(
        "Включение авто-режима",
        page,
        screenshot_name="02-allow-everything",
        label_en="Turn on auto mode",
        details=(
            "Для одной правки нажмите «Разрешить». Чтобы агент мог продолжить работу в выбранной "
            "папке без повторных запросов, нажмите «Разрешать в этой папке до перезапуска»."
        ),
        details_en=(
            "Choose Allow for one edit. To let the agent continue working in the selected folder "
            "without repeated prompts, select Allow in this folder until restart."
        ),
        focus=always,
    )
    await always.click()
    results = await wave
    outcome, _output = local_wave.single(results)
    assert outcome == "ok", results
    assert "на 18%" in (desktop.workspace / "documents" / "отчёт.txt").read_text(encoding="utf-8")
    badge = shell.locator(".banner.mode")
    await expect(badge).to_be_visible(timeout=10_000)
    await expect(badge).to_have_text("Авто-режим")
    assert desktop.permission_mode == "allow_all"
    await scenario.step(
        "Авто-режим виден в шапке",
        page,
        screenshot_name="03-always-mode-badge",
        label_en="Auto mode indicator",
        details=(
            "Полоса «Авто-режим» вверху окна показывает, что разрешение действует. Удаление, "
            "загрузка в Files и изменение чувствительных файлов по-прежнему требуют подтверждения. "
            "Нажмите на полосу, чтобы вернуть запросы. При перезапуске режим отключится сам."
        ),
        details_en=(
            "The Auto mode bar at the top of the window shows that the permission is active. "
            "Deletions, uploads to Files and changes to sensitive files still require approval. "
            "Click the bar to restore prompts. Restarting the app also turns off auto mode."
        ),
        focus=badge,
    )
    await badge.click()
    await expect(badge).to_be_hidden(timeout=5_000)
    assert desktop.permission_mode == "ask"
    await scenario.step(
        "Подтверждения снова включены",
        page,
        screenshot_name="04-approvals-restored",
        label_en="Approvals restored",
        details=(
            "Полоса авто-режима исчезла: следующее изменение файла снова спросит разрешение.\n\n"
            "**Демонстрация результата.** Файл на диске изменён, а шапка окна больше не показывает авто-режим.\n\n"
            "**Итог.** Файл изменён только после вашего согласия, режим подтверждений под контролем."
        ),
        details_en=(
            "The auto-mode bar is gone: the next file change asks for permission again.\n\n"
            "**Result demonstration.** The file on disk has changed and the window header no longer shows auto mode.\n\n"
            "**Summary.** The file changed only with your consent and approvals stay under control."
        ),
        focus=shell.locator(".bar"),
    )


@pytest.mark.scenario(
    service="desktop",
    tag="getting-started",
    doc_slug="desktop-companion-local-execution",
    title="Агент работает с файлами вашего компьютера",
    title_en="The agent works with files on your computer",
    description=(
        "**Для чего:** агент читает и изменяет файлы прямо на вашем компьютере — внутри рабочей папки.\n\n"
        "**Какие проблемы решает:** файлы не нужно загружать в чат, а выход за пределы папки "
        "заблокирован в ядре приложения.\n\n"
        "**Результат:** изменения происходят в реальных файлах на диске после вашего подтверждения."
    ),
    description_en=(
        "**Purpose:** the agent reads and edits files right on your computer — inside the workspace folder.\n\n"
        "**Problems solved:** no uploads to the chat, and leaving the folder is blocked in the app core.\n\n"
        "**Result:** changes land in real files on disk after your approval."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_desktop_companion_local_execution(
    scenario: ScenarioRecorder, desktop: DesktopBridge
) -> None:
    page = desktop.page
    shell = await open_workspace_chat_window(desktop)
    read = await local_wave.invoke(
        page,
        "execute_local_tools",
        local_wave.wave([local_wave.call("exec-read-1", "local_read", {"path": "documents/отчёт.txt"})]),
    )
    outcome, output = local_wave.single(read)
    assert outcome == "ok", read
    assert "     1 Продажи за квартал выросли на 12%" in output
    await scenario.step(
        "Агент читает ваши файлы",
        page,
        screenshot_name="01-agent-reads-files",
        label_en="The agent reads your files",
        details=(
            "Чтение файлов внутри рабочей папки не требует подтверждения: агент открывает отчёт, "
            "таблицу или код на месте, без загрузки в чат. Папка под полем ввода — граница: ничего за "
            "её пределами агенту недоступно."
        ),
        details_en=(
            "Reading files inside the workspace folder needs no approval: the agent opens a report, "
            "spreadsheet or code in place, without uploading it. The folder below the composer is the "
            "boundary: nothing outside it is reachable."
        ),
        focus=shell.locator("flow-ui-workspace .folder"),
    )
    edit = local_wave.call(
        "exec-edit-1",
        "local_edit",
        {"path": "documents/отчёт.txt", "search_text": "на 12%", "replacement_text": "на 18%"},
    )
    wave = asyncio.create_task(local_wave.invoke(page, "execute_local_tools", local_wave.wave([edit])))
    card = shell.locator(".approval .card")
    await expect(card).to_be_visible(timeout=20_000)
    await scenario.step(
        "Подтверждение перед изменением",
        page,
        screenshot_name="02-approval-before-edit",
        label_en="Approval before editing",
        details=(
            "Прежде чем изменить файл, окно показывает точный diff: что было и что станет. "
            "Нажмите «Разрешить» — изменение применится к файлу на диске."
        ),
        details_en=(
            "Before changing a file the window shows the exact diff: what was and what will be. "
            "Click Allow and the change lands in the file on disk."
        ),
        focus=card,
    )
    await scenario.step(
        "Разрешение одного изменения",
        page,
        screenshot_name="03-allow-one-change",
        label_en="Allow one change",
        details=(
            "Кнопка «Разрешить» применяет только этот diff. Следующее изменение файла снова "
            "остановится и покажет свою карточку."
        ),
        details_en=(
            "Allow applies only this diff. The next file change stops again and shows its own card."
        ),
        focus=card.locator("button.allow"),
    )
    await card.locator("button.allow").click()
    edited = await wave
    outcome, _output = local_wave.single(edited)
    assert outcome == "ok", edited
    content = (desktop.workspace / "documents" / "отчёт.txt").read_text(encoding="utf-8")
    assert "на 18%" in content and "на 12%" not in content, content
    escape = await local_wave.invoke(
        page,
        "execute_local_tools",
        local_wave.wave([local_wave.call("exec-escape-1", "local_read", {"path": "../../etc/passwd"})]),
    )
    outcome, output = local_wave.single(escape)
    assert outcome == "error", escape
    assert "escapes workspace root" in output
    await scenario.step(
        "Изменение — в реальном файле",
        page,
        screenshot_name="04-file-changed-on-disk",
        label_en="The change lands in the real file",
        details=(
            "Правка применена к настоящему файлу, а агент получил точное описание изменения. "
            "Попытка выйти за пределы рабочей папки отклоняется ядром приложения и возвращается "
            "агенту ошибкой.\n\n"
            "**Демонстрация результата.** Правка уже в файле на диске, под полем ввода видна рабочая папка.\n\n"
            "**Итог.** Агент работает с файлами на месте и только внутри выбранной папки."
        ),
        details_en=(
            "The edit landed in the real file and the agent got an exact description of the change. "
            "An attempt to leave the workspace folder is rejected by the app core and returned to the "
            "agent as an error.\n\n"
            "**Result demonstration.** The edit is already in the file on disk, and the workspace appears below the composer.\n\n"
            "**Summary.** The agent works with files in place and only inside the chosen folder."
        ),
        focus=shell.locator("flow-ui-workspace .folder"),
    )


@pytest.mark.scenario(
    service="desktop",
    tag="getting-started",
    doc_slug="desktop-companion-live-local-tool",
    title="Живой диалог: агент читает файл с вашего компьютера",
    title_en="Live dialogue: the agent reads a file from your computer",
    description=(
        "**Для чего:** показать путь «сообщение в чате → локальный инструмент → реальный файл → "
        "ответ агента» без ручной загрузки файла.\n\n"
        "**Какие проблемы решает:** вы пишете в привычном чате, а исполнение идёт на вашем "
        "компьютере внутри выбранной папки.\n\n"
        "**Результат:** в ленте виден локальный инструмент с именем файла, агент отвечает по "
        "реальному содержимому."
    ),
    description_en=(
        "**Purpose:** show the path “chat message → local tool → real file → agent answer” without "
        "uploading the file.\n\n"
        "**Problems solved:** you write in the familiar chat while execution happens on your computer "
        "inside the chosen folder.\n\n"
        "**Result:** the feed shows the local tool with the file name and the agent answers from the "
        "real contents."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_desktop_companion_live_local_tool_roundtrip(
    scenario: ScenarioRecorder, desktop: DesktopBridge
) -> None:
    page = desktop.page
    marker = "Живой ответ: отчёт прочитан с компьютера."
    await close_pending_test_waves(
        company_id=ui_e2e_company_id(), user_id=ui_e2e_owner_user_id()
    )
    redis_client = RedisClient(get_settings().database.redis_url)
    try:
        await setup_mock_responses_redis(
            redis_client,
            [
                {
                    "type": "tool_call",
                    "tool": "local_read",
                    "args": {"path": "documents/отчёт.txt"},
                },
                {"type": "text", "content": marker},
            ],
            test_scope=ui_e2e_test_scope(),
        )
    finally:
        await redis_client.close()
    shell = await open_workspace_chat_window(desktop)
    await open_agent_picker(shell)
    await shell.locator("platform-field.search").get_by_role("searchbox").fill("workspace")
    agent = shell.locator(".agent", has_text=_WORKSPACE_AGENT).first
    await expect(agent).to_be_visible(timeout=20_000)
    await scenario.step(
        "Агент для работы с папкой",
        page,
        screenshot_name="01-workspace-agent",
        label_en="Workspace agent",
        details=(
            "В каталоге найдите агента, которому разрешена рабочая папка. Поиск по имени оставляет "
            "в списке только подходящие карточки."
        ),
        details_en=(
            "In the catalog find the agent allowed to use the workspace folder. Search by name leaves "
            "only the matching cards."
        ),
        focus=agent,
    )
    await agent.click()
    composer = shell.locator('platform-flow-ui textarea[data-canon="composer"]').first
    await expect(composer).to_be_visible(timeout=45_000)
    await composer.fill("Прочитай documents/отчёт.txt и скажи, что в нём")
    await scenario.step(
        "Вопрос про файл на компьютере",
        page,
        screenshot_name="02-file-question",
        label_en="Question about a local file",
        details=(
            "Напишите обычную просьбу в чат и укажите путь внутри рабочей папки. Файл загружать не нужно: "
            "агент сам попросит приложение прочитать его на компьютере."
        ),
        details_en=(
            "Write an ordinary request in the chat and name a path inside the workspace folder. "
            "There is nothing to upload: the agent asks the app to read the file on your computer."
        ),
        focus=composer,
    )
    await composer.press("Enter")
    await expect(shell.locator("platform-flow-ui").get_by_text(marker, exact=False)).to_be_visible(
        timeout=90_000
    )
    local_chip = shell.locator(
        '.fu-chip[data-kind="local_tool"]', has_text="read · documents/отчёт.txt"
    )
    await expect(local_chip.first).to_be_visible(timeout=20_000)
    await scenario.step(
        "Локальный инструмент в живой ленте",
        page,
        screenshot_name="03-live-local-tool-chip",
        label_en="Live local tool chip",
        details=(
            "Агент вызвал `local_read`, приложение исполнило его на компьютере и вернуло содержимое "
            "реального файла. Такие действия выделены в ленте отдельно: значок устройства, глагол "
            "инструмента и путь внутри рабочей папки."
        ),
        details_en=(
            "The agent called `local_read`; the app executed it on the computer and returned the real "
            "file contents. Such actions stand out in the feed: device icon, tool verb and the path "
            "inside the workspace folder."
        ),
        focus=local_chip.first,
    )
    await scenario.step(
        "Ответ по реальному файлу",
        page,
        screenshot_name="04-live-final-answer",
        label_en="Answer from the real file",
        details=(
            "Результат сам вернулся в тот же сеанс платформы, и агент продолжил ответ с учётом "
            "прочитанного файла — копировать или загружать ничего не нужно.\n\n"
            "**Демонстрация результата.** В ленте видны локальное чтение файла и ответ агента по его содержимому.\n\n"
            "**Итог.** Вы пишете в чате, а работа с файлами идёт на вашем компьютере."
        ),
        details_en=(
            "The result returned to the same platform session by itself and the agent continued its "
            "answer with the file contents — nothing to copy or upload.\n\n"
            "**Result demonstration.** The feed shows the local file read and the agent answer based on its contents.\n\n"
            "**Summary.** You write in the chat while file work happens on your computer."
        ),
        focus=None,
    )


@pytest.mark.scenario(
    service="desktop",
    tag="getting-started",
    doc_slug="desktop-companion-device-routing",
    title="Агент из веб-платформы работает на вашем компьютере",
    title_en="An agent from the web platform works on your computer",
    description=(
        "**Для чего:** писать агенту в браузере платформы, а действия с файлами исполнять на своём "
        "компьютере.\n\n"
        "**Какие проблемы решает:** чат не обязан жить в окне приложения — запущенный и подключённый "
        "Linnex Desktop подхватывает локальные задачи ваших агентов, откуда бы вы ни писали.\n\n"
        "**Результат:** карточка подтверждения появляется в окне приложения, файл меняется на диске, "
        "диалог в браузере продолжается сам."
    ),
    description_en=(
        "**Purpose:** write to an agent in the platform browser UI while file actions run on your computer.\n\n"
        "**Problems solved:** the chat need not live in the app window — a running, connected Linnex Desktop "
        "picks up local tasks of your agents wherever you write from.\n\n"
        "**Result:** the approval card shows up in the app window, the file changes on disk and the browser "
        "dialogue continues by itself."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(300)
async def test_desktop_companion_device_routing(
    scenario: ScenarioRecorder, desktop: DesktopBridge, unique_id: str
) -> None:
    """Сессия браузера паркует волну без `device_name`; фоновый проход ядра её подхватывает.

    Доказательная цепочка: park → pending → claim ядром → подтверждение в окне →
    реальное изменение файла → client_tool_results → resume модели → запись снята.
    """
    page = desktop.page
    scope = ui_e2e_test_scope()
    answer = "Готово: файл обновлён на вашем компьютере."
    await close_pending_test_waves(
        company_id=ui_e2e_company_id(), user_id=ui_e2e_owner_user_id()
    )
    redis_client = RedisClient(get_settings().database.redis_url)
    try:
        await setup_mock_responses_redis(
            redis_client,
            [
                {
                    "type": "tool_call",
                    "tool": "local_edit",
                    "args": {
                        "path": "documents/notes.md",
                        "search_text": "- позвонить поставщику",
                        "replacement_text": "- позвонить поставщику\n- отправить отчёт в Worktracker",
                    },
                },
                {"type": "text", "content": answer},
            ],
            test_scope=scope,
        )
    finally:
        await redis_client.close()
    shell = await open_workspace_chat_window(desktop)
    await scenario.step(
        "Приложение подключено к компании",
        page,
        screenshot_name="01-app-connected",
        label_en="App connected to the company",
        details=(
            "Linnex Desktop уже вошёл в компанию и держит рабочую папку. Пока окно открыто, локальные "
            "задачи агентов из браузера приходят сюда сами."
        ),
        details_en=(
            "Linnex Desktop is signed in to the company and keeps the workspace folder. While the window "
            "is open, local tasks from browser agents arrive here on their own."
        ),
        focus=shell.locator("flow-ui-workspace .folder"),
    )
    session = await desktop.driver.call({"op": "session"})
    assert isinstance(session, dict) and isinstance(session["account"], dict)
    api_key = str(session["account"]["api_key"])
    agents = await desktop.driver.call({"op": "list_agents"})
    assert isinstance(agents, list)
    flow_id = next(
        str(agent["flow_id"])
        for agent in agents
        if isinstance(agent, dict) and "workspace" in str(agent["flow_id"])
    )
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "X-Test-Scope": scope,
    }
    context_id = f"browser-{unique_id}"
    send_body = {
        "jsonrpc": "2.0",
        "id": "device-routing-test-1",
        "method": "SendStreamingMessage",
        "params": {
            "message": {
                "messageId": unique_id,
                "contextId": context_id,
                "role": "ROLE_USER",
                "parts": [{"text": "Обнови notes.md: добавь задачу про отчёт"}],
            }
        },
    }

    async def browser_session() -> None:
        async with httpx.AsyncClient(timeout=90, trust_env=False) as client:
            async with client.stream(
                "POST", f"{desktop.host}/flows/api/v1/{flow_id}", json=send_body, headers=headers
            ) as response:
                assert response.status_code == 200, await response.aread()
                async for _ in response.aiter_bytes():
                    pass

    session_task = asyncio.create_task(browser_session())
    async with httpx.AsyncClient(timeout=30, trust_env=False) as client:
        own_task_id = ""
        for _ in range(90):
            probe = await client.get(
                f"{desktop.host}/flows/api/v1/client-tools/pending", headers=headers
            )
            assert probe.status_code == 200, probe.text
            waves = ListResponse[ClientToolPendingItem].model_validate_json(probe.content)
            for item in waves.items:
                if item.record.context_id == context_id:
                    own_task_id = item.record.task_id
                    break
            if own_task_id:
                break
            await page.wait_for_timeout(500)
        assert own_task_id, "pending-запись волны браузера не появилась"

    card = shell.locator(".approval .card")
    await expect(card).to_be_visible(timeout=30_000)
    await scenario.step(
        "Окно приложения просит подтверждение",
        page,
        screenshot_name="02-device-routing-approval",
        label_en="The app window asks for approval",
        details=(
            "Вы пишете агенту в браузере, а действие с файлом исполняет Linnex Desktop на вашем "
            "компьютере: окно приложения открывается само и показывает карточку с точным diff. "
            "Настраивать ничего не нужно — достаточно запущенного приложения, входа и рабочей папки."
        ),
        details_en=(
            "You write to the agent in the browser while Linnex Desktop executes the file action on your "
            "computer: the app window opens by itself and shows a card with the exact diff. Nothing to "
            "configure — a running app, a sign-in and a workspace folder are enough."
        ),
        focus=card,
    )
    await scenario.step(
        "Разрешение изменения из браузера",
        page,
        screenshot_name="03-allow-browser-change",
        label_en="Allow the browser change",
        details=(
            "Кнопка «Разрешить» применяет diff на вашем компьютере. Диалог в браузере при этом не нужно "
            "переключать: приложение само вернёт результат агенту."
        ),
        details_en=(
            "Allow applies the diff on your computer. You do not switch the browser dialogue: "
            "the app returns the result to the agent by itself."
        ),
        focus=card.locator("button.allow"),
    )
    await card.locator("button.allow").click()
    await session_task
    api = A2AClient()
    for _ in range(90):
        result = await api.get_task(f"{desktop.host}/flows/api/v1/{flow_id}", own_task_id, headers, external=True)
        if result.status == "completed":
            break
        assert result.status in {"submitted", "working", "input-required"}, result.status
        await page.wait_for_timeout(500)
    else:
        pytest.fail("A2A task did not complete after the local edit")
    assert result.task["contextId"] == context_id
    assert answer in result.response
    notes = (desktop.workspace / "documents" / "notes.md").read_text(encoding="utf-8")
    assert notes.count("отправить отчёт в Worktracker") == 1, notes
    async with httpx.AsyncClient(timeout=30, trust_env=False) as client:
        pending = await client.get(
            f"{desktop.host}/flows/api/v1/client-tools/pending", headers=headers
        )
        assert pending.status_code == 200, pending.text
        remaining = ListResponse[ClientToolPendingItem].model_validate_json(pending.content)
        assert own_task_id not in {item.record.task_id for item in remaining.items}
    await scenario.step(
        "Файл изменён, диалог продолжился",
        page,
        screenshot_name="04-device-routing-done",
        label_en="File changed, dialogue continued",
        details=(
            "Файл в рабочей папке уже изменён, а разговор в браузере продолжился сам — ровно с того "
            "места, где агент остановился. В истории чата действия на вашем компьютере помечены "
            "значком устройства.\n\n"
            "**Демонстрация результата.** Карточка подтверждения закрыта, а файл в рабочей папке уже содержит новую задачу.\n\n"
            "**Итог.** Агент из веб-платформы работает с файлами вашего компьютера через приложение."
        ),
        details_en=(
            "The file in the workspace folder has changed and the browser conversation continued by "
            "itself — right where the agent paused. Actions on your computer are marked with a device "
            "icon in the chat history.\n\n"
            "**Result demonstration.** The approval card is closed and the workspace file already contains the new task.\n\n"
            "**Summary.** An agent from the web platform works with your computer files through the app."
        ),
        focus=None,
    )


@pytest.mark.asyncio
async def test_desktop_model_picker_selection_reaches_turn_llm(
    desktop: DesktopBridge, unique_id: str, desktop_chat_models: str,
) -> None:
    """Выбор модели в пикере сохраняется в диалоге и уходит в metadata.llm_selection хода.

    Corner матрицы model_picker. Каталог тестового стека пуст по умолчанию — сидируем
    две chat-модели openrouter, как sync делает в проде; выбор не-default beta доказывает
    сквозную проводку. Точки наблюдения — контракт corner'а: localStorage per-context и
    тело SendStreamingMessage на проводе. Применение модели сервером в testing-режиме
    принципиально ненаблюдаемо через capture: фабрика переписывает любое имя на mock-gpt-4
    (llm.testing_model_replaced) — покрыто API-тестом test_a2a_turn_metadata и unit-резолвером.
    """
    scope = ui_e2e_test_scope()
    redis_client = RedisClient(get_settings().database.redis_url)
    try:
        _ = await start_mock_llm_capture(redis_client, scope)
        await setup_mock_responses_redis(
            redis_client,
            [{"type": "text", "content": "Модель выбрана и применена."}],
            test_scope=scope,
        )
        shell = await open_workspace_chat_window(desktop)
        page = desktop.page
        chat = shell.locator("platform-flow-ui").first
        # Перехват исходящих кадров: metadata хода читаем на проводе, как её шлёт клиент.
        await page.evaluate(
            """() => {
                window.__linnex_fetch_tap = [];
                const orig = window.fetch;
                window.fetch = async function(...args) {
                    try {
                        const body = args[1] && args[1].body;
                        if (typeof body === 'string' && body.includes('SendStreamingMessage')) {
                            window.__linnex_fetch_tap.push(body);
                        }
                    } catch (e) {}
                    return orig.apply(this, args);
                };
            }"""
        )
        # Пикер настоящий: trigger в shadow DOM, playwright пирсит его нативно.
        trigger = chat.locator("flow-ui-model-picker button.trigger").first
        await expect(trigger).to_be_visible(timeout=30_000)
        await expect(trigger).to_have_text("Авто")
        await trigger.click()
        beta = chat.locator("flow-ui-model-picker .option", has_text=desktop_chat_models).first
        await expect(beta).to_be_visible(timeout=10_000)
        await beta.click()
        await expect(trigger).to_contain_text(desktop_chat_models)
        composer = chat.locator('textarea[data-canon="composer"]').first
        question = f"Привет {unique_id}"
        await composer.fill(question)
        await composer.press("Enter")
        # Ход завершается: mock-ответ виден в ленте — выбор не ломает ход.
        feed_text = chat.locator("flow-ui-conversation").first
        await expect(feed_text).to_contain_text("Модель выбрана и применена.", timeout=45_000)
        # сохраняется в диалоге: выбор хранится отдельно для каждого диалога.
        stored = cast(
            "str | None",
            await page.evaluate(
                "() => window.localStorage.getItem('platform:core:flow_ui.llm_selection')"
            ),
        )
        assert stored is not None, "selection не персистирован в localStorage"
        stored_map = parse_json_value(stored, "llm_selection storage")
        assert isinstance(stored_map, dict), f"storage должен быть map per-context: {stored!r}"
        dialog_key = next(iter(stored_map), "")
        scope_key = parse_json_value(dialog_key, "llm_selection scope")
        assert isinstance(scope_key, list) and len(scope_key) == 6
        assert scope_key[-1] == await chat.evaluate("el => el.contextId")
        assert desktop_chat_models in str(stored_map[dialog_key]), (
            f"selection не персистирован per-context: {stored!r}"
        )
        # уходит в metadata.llm_selection: кадр SendStreamingMessage на проводе несёт выбор.
        tap = cast("list[object]", await page.evaluate("() => window.__linnex_fetch_tap ?? []"))
        assert len(tap) > 0, "SendStreamingMessage кадр не перехвачен"
        body = str(tap[-1])
        assert f'"llm_selection":{{"provider":"openrouter","model":"{desktop_chat_models}"}}' in body, (
            f"metadata.llm_selection не ушла на провод: {body[:400]!r}"
        )
        panel = shell.locator("flow-ui-workspace")
        first = panel.get_by_title(question, exact=True)
        await expect(first).to_have_attribute("aria-current", "page", timeout=15_000)
        await panel.locator('platform-button[data-action="reset-context"]').click()
        await expect(trigger).to_have_text("Авто")
        await first.click()
        await expect(trigger).to_contain_text(desktop_chat_models, timeout=15_000)
        await trigger.click()
        await chat.locator("flow-ui-model-picker .option", has_text="Авто").first.click()
        await expect(trigger).to_have_text("Авто")
        _ = await page.reload(wait_until="domcontentloaded")
        await expect(trigger).to_have_text("Авто", timeout=30_000)
    finally:
        await redis_client.close()
