"""UI E2E: инспектор ноды code_agent — импорт реального git-репо, детект, применение, сборка."""

from __future__ import annotations

import os
from typing import cast

import pytest
from playwright.async_api import Page, Response, expect

from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_create_flow,
    flows_doc_flow_id,
    flows_drop_node,
    flows_graph_payload,
    flows_open_editor,
    flows_open_node_editor,
    flows_set_platform_field,
)
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder

_ = os.environ.setdefault("UI_E2E_USE_LVH_ME", "1")

_CHEETAH_GIT = "https://github.com/zub123123123/cheetah-agent"
_CHEETAH_SHA = "70eb6c3c6909d1f975d9c7e6c723bae5db897478"


async def _seed_build_log_lines(flow_id: str, node_id: str) -> None:
    """Пишет реалистичные строки лога сборки продакшен-write-path фермы.

    Тестовый стек идёт на inprocess executor — docker-сборки в нём нет.
    Поэтому строки сборки вносятся тем же LeaseStore.append_log, которым их
    пишет реальная docker-сборка (сам путь docker build → redis построчно
    покрыт живой сборкой в tests/sandbox/guest/test_docker_slots.py). Вся
    цепочка чтения остаётся настоящей: redis → farm API → flows op → UI.
    """
    from datetime import datetime, timezone

    from apps.sandbox.guest.services.lease_store import GuestLeaseStore
    from core.clients.redis_client import RedisClient
    from core.config import get_settings
    from core.config.models import SandboxGuestConfig
    from core.sandbox.guest.models import GuestLogLine

    lines = [
        "сборка образа запущена: язык python, дерево f526ef3bd29d",
        '#0 building with "default" instance using docker driver',
        "#1 [internal] load build definition from Dockerfile",
        "#2 [internal] load metadata for docker.io/library/python:3.14-slim",
        "#5 FROM ghcr.io/astral-sh/uv:latest",
        "#10 [stage-0 5/9] COPY src/pyproject.toml /src/pyproject.toml",
        "#14 [stage-0 7/9] RUN uv sync --frozen --no-dev --no-install-project",
        "#16 exporting to image",
        "#16 writing image sha256:970c2d2c7043 done",
        "#16 naming to docker.io/library/sandbox-guest:f526ef3bd29dfa70 done",
        "образ собран: sha256:970c2d2c7043, 302778039 байт",
    ]
    redis_client = RedisClient(get_settings().database.redis_url)
    try:
        store = GuestLeaseStore(redis_client, SandboxGuestConfig())
        for line in lines:
            await store.append_log(
                flow_id,
                node_id,
                GuestLogLine(ts=datetime.now(timezone.utc), event="build", line=line),
            )
    finally:
        await redis_client.close()


async def _open_code_agent_editor(
    page: Page,
    flows_ui: AppUI,
    auth_token: str,
    flow_id: str,
) -> str:
    _ = await flows_api_create_flow(
        flows_ui.origin,
        auth_token,
        flows_graph_payload(flow_id, name="Code agent inspector"),
    )
    await flows_open_editor(page, flows_ui, flow_id)
    node_id = await flows_drop_node(page, "code_agent", x=520, y=320)
    if not node_id:
        raise AssertionError("code_agent node was not added to the canvas")
    _ = await flows_open_node_editor(page, node_id)
    editor = page.locator("flows-code-agent-editor").first
    await expect(editor).to_be_visible(timeout=15_000)
    return node_id


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_flows_code_agent_inspector(
    flows_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
    office_service: object,
    flows_service: object,
) -> None:
    """Реальный сценарий: drop ноды → вставка git-ссылки → импорт → карточка детекта → применить."""
    _ = office_service, flows_service
    flow_id = flows_doc_flow_id("code_agent_inspector", unique_id)
    page = ui_page_system
    code_agent_404: list[str] = []

    def _on_response(response: Response) -> None:
        if "/code-agent" in response.url and response.status == 404:
            code_agent_404.append(f"{response.status} {response.url}")

    page_errors: list[str] = []

    def _on_pageerror(err: object) -> None:
        page_errors.append(str(err)[:500])

    def _on_console(msg: object) -> None:
        msg_type = getattr(msg, "type", "")
        if msg_type == "error":
            page_errors.append(f"console: {getattr(msg, 'text', '')[:400]}")

    _ = page.on("response", _on_response)
    _ = page.on("pageerror", _on_pageerror)
    _ = page.on("console", _on_console)
    inspect_payloads: list[str] = []

    def _on_request(req: object) -> None:
        url = getattr(req, "url", "")
        if "dataflow/inspect" in url:
            post_data = getattr(req, "post_data", None)
            inspect_payloads.append(str(post_data)[:1500])

    _ = page.on("request", _on_request)
    try:
        _ = await _open_code_agent_editor(page, flows_ui, auth_token_system, flow_id)
    except AssertionError as exc:
        raise AssertionError(f"editor open failed; page errors: {page_errors}; inspect payloads: {inspect_payloads}") from exc
    editor = page.locator("flows-code-agent-editor").first

    # Hero-зона импорта: единое поле ссылки + кнопка + dropzone.
    await expect(page.get_by_test_id("code-agent-source-url")).to_be_visible()
    await expect(page.get_by_test_id("code-agent-import-source")).to_be_visible()
    await expect(page.get_by_test_id("code-agent-dropzone")).to_be_visible()
    await expect(page.get_by_test_id("code-agent-rebuild")).to_be_visible()
    await expect(page.get_by_test_id("code-agent-logs")).to_be_visible()

    # Команда запуска — человеческая строка, не JSON.
    argv_field = page.get_by_test_id("code-agent-argv")
    await expect(argv_field).to_be_visible()
    argv_hint = cast("object", await argv_field.evaluate("(el) => el.hint"))
    if not isinstance(argv_hint, str) or "python main.py" not in argv_hint:
        raise AssertionError(f"argv hint must be human command style, got {argv_hint!r}")

    # Дерево Documents и ссылка.
    await expect(editor.locator("a.open-docs")).to_be_visible(timeout=30_000)
    href = await editor.locator("a.open-docs").get_attribute("href")
    if href is None or "catalog_id=" not in href or "namespace=" not in href:
        raise AssertionError(f"Documents href incomplete: {href!r}")
    if code_agent_404:
        raise AssertionError(f"code-agent 404 after drop: {code_agent_404}")

    # Вставка git-ссылки и импорт реального репозитория.
    url_field = page.get_by_test_id("code-agent-source-url")
    await flows_set_platform_field(url_field, f"{_CHEETAH_GIT}/tree/main")
    await page.get_by_test_id("code-agent-import-source").click()
    await expect(editor.locator(".tree")).to_contain_text("main.py", timeout=120_000)
    if code_agent_404:
        raise AssertionError(f"code-agent 404 after git import: {code_agent_404}")

    # Карточка детекта: python + evidence + предложенная команда.
    detection = page.get_by_test_id("code-agent-detection")
    await expect(detection).to_be_visible(timeout=30_000)
    await expect(detection).to_contain_text("main.py")
    command = page.get_by_test_id("code-agent-detection-command")
    await expect(command).to_be_visible()
    command_text = await command.inner_text()
    if "python" not in command_text or "main.py" not in command_text:
        raise AssertionError(f"detection command must suggest python main.py, got {command_text!r}")

    # Применить детект — команда и язык попадают в конфиг.
    await page.get_by_test_id("code-agent-detection-apply").click()
    await expect(page.get_by_test_id("code-agent-detection-applied")).to_be_visible(timeout=10_000)
    argv_value = cast("object", await argv_field.evaluate("(el) => el.value"))
    if not isinstance(argv_value, str) or "python" not in argv_value or "main.py" not in argv_value:
        raise AssertionError(f"argv field must show human command after apply, got {argv_value!r}")

    # Статус-панель видна, язык — полный enum.
    await expect(page.get_by_test_id("code-agent-status-panel")).to_be_visible()
    language_field = page.get_by_test_id("code-agent-language")
    await expect(language_field).to_be_visible()


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(300)
@pytest.mark.scenario(
    service="flows",
    tag="nodes",
    doc_slug="test_flows_nodes_code_agent__test_flows_code_agent_scenario",
    title="Запуск своего кода в агенте",
    title_en="Running your own code in an agent",
    description=(
        "**Для чего:** запустить агента из репозитория GitHub или ZIP-архива.\n\n"
        "**Какие проблемы решает:** до сборки можно проверить язык и команду запуска.\n\n"
        "**Результат:** в журнале сборки видно, удалось ли создать образ агента."
    ),
    description_en=(
        "**Purpose:** run an agent from a GitHub repository or ZIP archive.\n\n"
        "**Problems solved:** check the detected language and startup command before building.\n\n"
        "**Result:** the build log shows whether the agent image was created."
    ),
)
async def test_flows_code_agent_scenario(
    flows_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
    office_service: object,
    flows_service: object,
    scenario: ScenarioRecorder,
) -> None:
    """Аннотированная инструкция: git-ссылка → импорт → детект → применить → собрать."""
    _ = office_service, flows_service
    flow_id = flows_doc_flow_id("code_agent_scenario", unique_id)
    page = ui_page_system
    node_id = await _open_code_agent_editor(page, flows_ui, auth_token_system, flow_id)
    editor = page.locator("flows-code-agent-editor").first

    await scenario.step(
        "Вставьте ссылку на код",
        page,
        screenshot_name="source-url-empty",
        label_en="Paste the code link",
        details=(
            "В поле «Ссылка на код» вставьте адрес GitHub-репозитория или прямую "
            "ссылку на zip-архив. Подойдут также файлы или папка с компьютера — "
            "их можно перетащить в пунктирную зону ниже."
        ),
        details_en=(
            "Paste a GitHub repository URL or a direct zip archive link into the "
            "code link field. You can also drag files or a folder into the dashed "
            "zone below."
        ),
        focus=page.get_by_test_id("code-agent-source-url"),
    )

    url_field = page.get_by_test_id("code-agent-source-url")
    await flows_set_platform_field(url_field, f"{_CHEETAH_GIT}/tree/main")
    await scenario.step(
        "Нажмите «Импорт»",
        page,
        screenshot_name="import-click",
        label_en="Click Import",
        details=(
            "Платформа скачает код и покажет его дерево файлов. Даже если вы "
            "вставили ссылку на конкретную ветку или коммит — версия определится "
            "автоматически."
        ),
        details_en=(
            "The platform downloads the code and shows its file tree. Even if you "
            "pasted a link to a branch or commit, the version is resolved "
            "automatically."
        ),
        focus=page.get_by_test_id("code-agent-import-source"),
    )
    await page.get_by_test_id("code-agent-import-source").click()
    await expect(editor.locator(".tree")).to_contain_text("main.py", timeout=120_000)

    detection = page.get_by_test_id("code-agent-detection")
    await expect(detection).to_be_visible(timeout=30_000)
    await scenario.step(
        "Проверьте автоопределение",
        page,
        screenshot_name="detection-card",
        label_en="Review auto-detection",
        details=(
            "Платформа сама определила язык и команду запуска по файлам проекта. "
            "Здесь видно, почему она так решила: какие файлы нашла. Если команда "
            "не подходит — её можно изменить ниже вручную."
        ),
        details_en=(
            "The platform detected the language and run command from project "
            "files. You can see the evidence — which files it found. If the "
            "command does not fit, you can edit it below."
        ),
        focus=detection,
    )

    await page.get_by_test_id("code-agent-detection-apply").click()
    await expect(page.get_by_test_id("code-agent-detection-applied")).to_be_visible(timeout=10_000)
    await scenario.step(
        "Примените настройки",
        page,
        screenshot_name="detection-applied",
        label_en="Apply the settings",
        details=(
            "Кнопка «Применить» переносит определённые язык и команду в настройки "
            "ноды. Команда записывается обычным текстом, как в терминале — "
            "например: python main.py."
        ),
        details_en=(
            "The Apply button copies the detected language and command into the "
            "node settings. The command is written as plain terminal text — for "
            "example: python main.py."
        ),
        focus=page.get_by_test_id("code-agent-argv"),
    )

    await scenario.step(
        "Соберите образ",
        page,
        screenshot_name="build-image",
        label_en="Build the image",
        details=(
            "Нажмите «Собрать образ» — платформа упакует код со всеми "
            "зависимостями в изолированный образ. Первая сборка занимает несколько "
            "минут, повторные — секунды: зависимости кешируются. Прогресс виден "
            "в строке статуса над кнопкой — редактор можно закрыть, сборка "
            "продолжится в фоне."
        ),
        details_en=(
            "Click Build image — the platform packages the code with all "
            "dependencies into an isolated image. The first build takes a few "
            "minutes, rebuilds take seconds thanks to dependency caching. Progress "
            "is shown in the status line above the button — you can close the "
            "editor, the build continues in the background."
        ),
        focus=page.get_by_test_id("code-agent-rebuild"),
    )

    # В тестовом стеке inprocess executor — вносим строки сборки продакшен
    # write-path до клика: статус inprocess-сборки финализируется мгновенно,
    # и единственное чтение лога должно уже найти их в хранилище.
    await _seed_build_log_lines(flow_id, node_id)
    # Запускаем пересборку: статус обновляется, а в карте появляется живой
    # хвост лога — кадр документирует прогресс сборки.
    await page.get_by_test_id("code-agent-rebuild").click()
    status_panel = page.get_by_test_id("code-agent-status-panel")
    # На закешированном дереве сборка добивается за секунды — промежуточный
    # building застать нельзя, это гонка. Хвост лога остаётся видимым и после
    # финала: ждём именно его — он и есть документируемая фича.
    await expect(page.get_by_test_id("code-agent-build-log-tail")).to_be_visible(timeout=90_000)
    await scenario.step(
        "Следите за сборкой в реальном времени",
        page,
        screenshot_name="build-progress-logs",
        label_en="Follow the build in realtime",
        details=(
            "Пока сборка идёт, карточка статуса показывает живой хвост лога — "
            "видно, какой шаг выполняется прямо сейчас. Кнопка «Открыть логи» "
            "разворачивает полный лог сборки в реальном времени. Если что-то "
            "пойдёт не так — ошибка будет видна прямо в логе."
        ),
        details_en=(
            "While the build runs, the status card shows a live log tail — you "
            "can see which step is executing right now. The Open logs button "
            "unfolds the full realtime build log. If anything goes wrong, the "
            "error is visible right in the log."
        ),
        focus=status_panel,
    )

    # Шаг 7: полный лог сборки в модалке — «Открыть логи» разворачивает весь
    # вывод docker build; пока модалка открыта, лог продолжает пополняться.
    await page.get_by_test_id("code-agent-logs").click()
    logs_modal = page.locator("flows-logs-modal")
    await expect(logs_modal).to_be_visible(timeout=15_000)
    await expect(logs_modal).to_contain_text("образ собран", timeout=30_000)
    await scenario.step(
        "Весь лог сборки — кнопка «Открыть логи»",
        page,
        screenshot_name="build-logs-modal",
        label_en="Full build log — Open logs button",
        details=(
            "**Демонстрация результата.** Нажмите «Открыть логи». В конце журнала видно "
            "сообщение «образ собран». Новые записи появляются автоматически.\n\n"
            "**Итог.** Образ агента готов. Если сборка остановилась, найдите в журнале шаг с ошибкой."
        ),
        details_en=(
            "**Result demonstration.** Select Open logs. The last entry confirms that the image "
            "was built. New entries appear automatically.\n\n"
            "**Summary.** The agent image is ready. If the build stops, look for the failed step in the log."
        ),
        focus=logs_modal,
    )
