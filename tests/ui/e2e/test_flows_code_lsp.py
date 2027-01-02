"""Playwright: живой CodeMirror + language server в code_node. Без моков сети LSP."""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import replace
from time import perf_counter
from typing import cast

import pytest
from playwright.async_api import Locator, Page, Request, expect

from core.types import require_json_array, require_json_object
from tests.sandbox.debug_samples import (
    DEBUG_SOURCES,
    EXCEPTION_SOURCES,
    FIRST_START_SECONDS,
    PAGED_SOURCE,
    REPEAT_START_SECONDS,
    fresh_source,
    record_latency,
)
from tests.timing.measure import timing_directory, timing_enabled
from tests.ui.e2e.flows_e2e_helpers import (
    GREEN_GARDEN_AGENT_NAME,
    flows_api_create_flow,
    flows_api_delete_flow,
    flows_api_get_flow,
    flows_click_platform_button,
    flows_close_floating_panel,
    flows_code_assert_lsp_connected,
    flows_code_caret_after,
    flows_code_echo_payload,
    flows_code_editor_content,
    flows_code_editor_trigger_completion,
    flows_code_hover_token,
    flows_code_point_at_token,
    flows_code_wait_completion_labels,
    flows_code_wait_diagnostic,
    flows_code_wait_editor_mounted,
    flows_code_wait_lsp_ready,
    flows_doc_flow_id,
    flows_llm_add_named_tool_from_library,
    flows_open_editor,
    flows_open_node_editor,
    flows_open_raw_json_modal,
    flows_publish_editor,
    flows_select_canvas_node,
    flows_set_code_node_source,
    flows_switch_code_language,
)
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder

pytestmark = pytest.mark.usefixtures("sandbox_services")

_PYTHON_JSON_PREFIX = "import json\n\nasync def run(args, state):\n    data = json."
_PYTHON_FILES_PREFIX = (
    "import json\n\nasync def run(args, state):\n    data = json.loads('{}')\n    created = files."
)
_PYTHON_FILES_HOVER = (
    "import json\n\nasync def run(args, state):\n"
    "    data = json.loads('{}')\n"
    "    created = await files.create(content='x', original_name='note.txt')\n"
    "    return created\n"
)
_JS_LODASH_PREFIX = (
    "import lodash from 'lodash';\n\nasync function run(args, state) {\n  const value = lodash."
)
_PYTHON_HTTPX = "import httpx2\n\nasync def run(args, state):\n    return args\n"


async def _open_code_canvas(
    page: Page,
    flows_ui: AppUI,
    auth_token_system: str,
    unique_id: str,
    *,
    node_type: str = "code",
) -> str:
    flow_id = flows_doc_flow_id("code_lsp", unique_id)
    payload = flows_code_echo_payload(flow_id, name=GREEN_GARDEN_AGENT_NAME)
    if node_type == "map":
        payload["nodes"]["echo"]["node_type"] = "map"
        payload["nodes"]["echo"]["input_mapping"] = {"items": [0]}
    _ = await flows_api_create_flow(flows_ui.origin, auth_token_system, payload)
    await flows_open_editor(page, flows_ui, flow_id)
    await expect(page.locator("flows-node-types-sidebar .node-item").first).to_be_visible(
        timeout=30_000
    )
    _ = await flows_select_canvas_node(page, "echo")
    return flow_id


@asynccontextmanager
async def _clipboard_editor(page: Page, flows_ui: AppUI, token: str, unique_id: str) -> AsyncGenerator[Locator]:
    # Chromium grants the real Clipboard API only on a trusted origin.
    app = AppUI(replace(flows_ui.spec, secure_context=True))
    flow_id = await _open_code_workbench(page, app, token, unique_id)
    editor = page.locator("flows-code-workbench flows-code-editor").first
    try:
        yield editor
    finally:
        try:
            # A failed assertion must not occupy a sandbox slot until the pause expires.
            stop = editor.locator('[data-debug="stop"]')
            if not page.is_closed() and await stop.is_visible():
                await stop.click(timeout=2500)
        finally:
            await flows_api_delete_flow(app.origin, token, flow_id)


async def _copy_debug_field(page: Page, row: Locator, field: str, confirmation: str) -> str:
    bounds = await row.bounding_box()
    assert bounds is not None
    await row.locator(f".{field}").hover()
    button = row.locator(f'[data-copy="{field}"]')
    await expect(button).to_have_css("opacity", "1")
    assert await row.bounding_box() == bounds
    await button.click()
    await expect(page.locator("glass-toast").filter(has_text=confirmation).last).to_be_visible(timeout=5000)
    text = cast("object", await page.evaluate("navigator.clipboard.readText()"))
    assert isinstance(text, str)
    return text


async def _open_code_workbench(
    page: Page,
    flows_ui: AppUI,
    auth_token_system: str,
    unique_id: str,
    *,
    node_type: str = "code",
) -> str:
    flow_id = await _open_code_canvas(page, flows_ui, auth_token_system, unique_id, node_type=node_type)
    _ = await flows_open_node_editor(page, "echo")
    await expect(
        page.locator("flows-floating-panel[show-backdrop] flows-code-node-editor").first
    ).to_be_visible(timeout=60_000)
    await expect(
        page.locator("flows-floating-panel[show-backdrop] flows-code-workbench").first
    ).to_be_visible(timeout=60_000)
    await flows_code_wait_editor_mounted(page)
    await flows_code_wait_lsp_ready(page, language="python")
    return flow_id


@pytest.mark.scenario(
    service="flows",
    tag="nodes",
    doc_slug="code-editor-completions",
    timeout_seconds=240,
    title="Как редактор кода подсказывает методы как IDE",
    title_en="How the code editor suggests methods like an IDE",
    description=(
        "**Для чего:** Начните вводить имя метода и выберите подходящую подсказку редактора.\n\n"
        "**Какие проблемы решает:** не нужно помнить наизусть `json.loads` или `files.create` — "
        "редактор сам показывает подходящие имена и краткую справку.\n\n"
        "**Результат:** в редакторе кода агента видны автодополнение и подсказка по наведению."
    ),
    description_en=(
        "**What for:** Start typing a method name and choose a completion from the editor.\n\n"
        "**Problems it solves:** you do not need to memorize `json.loads` or `files.create` — the "
        "editor lists matching names and a short hint.\n\n"
        "**Result:** the agent code editor shows completions and a hover tooltip."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_flows_code_editor_completions_scenario(
    scenario: ScenarioRecorder,
    flows_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
) -> None:
    page = ui_page_system
    _ = await _open_code_canvas(page, flows_ui, auth_token_system, unique_id)
    await scenario.step(
        "Откройте ноду кода",
        page,
        screenshot_name="code-node-editor",
        label_en="Open the code node",
        details=(
            "На канве выберите ноду «Код» и откройте её редактор. Здесь пишется функция "
            "обработки данных между шагами агента."
        ),
        details_en=(
            "On the canvas select the Code node and open its editor. This is where you "
            "write the function that transforms data between agent steps."
        ),
        focus=None,
    )
    _ = await flows_open_node_editor(page, "echo")
    await expect(
        page.locator("flows-floating-panel[show-backdrop] flows-code-workbench").first
    ).to_be_visible(timeout=60_000)
    await flows_code_wait_editor_mounted(page)
    await flows_code_wait_lsp_ready(page, language="python")

    await flows_set_code_node_source(page, _PYTHON_JSON_PREFIX)
    await flows_code_wait_lsp_ready(page, language="python")
    await flows_code_caret_after(page, "json.")
    await flows_code_editor_trigger_completion(page)
    labels = await flows_code_wait_completion_labels(page, "loads")
    assert any("dumps" in label or label == "dumps" for label in labels) or any(
        "loads" in label for label in labels
    )
    await flows_code_assert_lsp_connected(page)
    await scenario.step(
        "Начните писать json. и выберите подсказку",
        page,
        screenshot_name="json-completion",
        label_en="Type json. and pick a suggestion",
        details=(
            "В теле функции введите `json.` и вызовите автодополнение (Ctrl+Пробел). "
            "Появятся стандартные методы вроде loads и dumps — их не нужно искать в документации."
        ),
        details_en=(
            "In the function body type `json.` and trigger completion (Ctrl+Space). "
            "Standard methods such as loads and dumps appear, so you do not look them up."
        ),
        focus=page.locator("flows-floating-panel[show-backdrop] flows-code-workbench").first,
    )

    await page.keyboard.press("Escape")
    await flows_set_code_node_source(page, _PYTHON_FILES_PREFIX)
    await flows_code_wait_lsp_ready(page, language="python")
    await flows_code_caret_after(page, "files.")
    await flows_code_editor_trigger_completion(page)
    _ = await flows_code_wait_completion_labels(page, "create")
    await scenario.step(
        "Допишите files. — редактор подскажет методы платформы",
        page,
        screenshot_name="files-completion",
        label_en="Type files. to see platform methods",
        details=(
            "На новой строке введите `files.` и снова Ctrl+Пробел. В списке будет метод "
            "создания файла платформы — так код ноды вызывает capabilities, а не запрещённый open()."
        ),
        details_en=(
            "On a new line type `files.` and press Ctrl+Space again. The list includes the "
            "platform file-create method — node code calls capabilities instead of forbidden open()."
        ),
        focus=None,
    )

    await page.keyboard.press("Escape")
    await flows_set_code_node_source(page, _PYTHON_FILES_HOVER)
    await flows_code_wait_lsp_ready(page, language="python")
    await page.locator("flows-code-workbench platform-button.verify-code").click()
    await expect(page.locator('flows-code-workbench .code-validation-status[data-state="valid"]')).to_be_visible(
        timeout=30_000,
    )
    hover_text = await flows_code_hover_token(page, "files.create")
    assert "create" in hover_text and "create: Unknown" not in hover_text
    signature = page.locator("#flows-cm-tooltip-mount .cm-lsp-hover-tooltip pre").first
    await expect(signature).to_contain_text("content")
    await expect(signature).to_contain_text("original_name")
    await scenario.step(
        "Наведите курсор на имя, чтобы увидеть справку",
        page,
        screenshot_name="hover-docs",
        label_en="Hover a name to see its hint",
        details=(
            "**Демонстрация результата.** После наведения редактор показывает справку "
            "по выбранному методу, а после точки предлагает методы json и files.\n\n"
            "**Итог.** Редактор кода агента работает как IDE: видны методы "
            "json и files, а наведение показывает краткую справку. Так быстрее писать "
            "обработку данных и меньше опечаток в именах."
        ),
        details_en=(
            "**Result demonstration.** The agent code editor behaves like an IDE: a dot "
            "lists json and files methods, and hover shows a short hint.\n\n"
            "**Summary.** You can write data transforms faster and with fewer name typos."
        ),
        focus=None,
    )


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_code_entrypoint_uses_current_source(
    flows_ui: AppUI, ui_page_system: Page, auth_token_system: str, unique_id: str,
) -> None:
    page = ui_page_system
    flow_id = await _open_code_workbench(page, flows_ui, auth_token_system, unique_id)
    try:
        await flows_set_code_node_source(
            page,
            "def helper():\n    def nested(): pass\n    return nested()\n\nasync def fetch_pages(args, state):\n    return {}",
        )
        picker = page.locator("flows-code-workbench .entrypoint").first
        field = picker.get_by_role("combobox")
        await field.click()
        await expect(picker.get_by_role("option")).to_have_count(2)
        await field.fill("fetch")
        await expect(picker.get_by_role("option")).to_have_text("fetch_pages")
        await field.press("Enter")
        await expect(field).to_have_value("fetch_pages")
        await flows_set_code_node_source(page, "def new_entry(args, state): return {}")
        await field.click()
        await expect(picker.locator('[data-enum-value="new_entry"]')).to_be_visible()
        await expect(picker.locator('[data-enum-value="fetch_pages"]')).to_have_count(0)
        await picker.locator('[data-enum-value=""]').click()
        await expect(picker).to_have_js_property("value", "")
    finally:
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_flows_code_editor_javascript_lodash_completion(
    flows_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
) -> None:
    page = ui_page_system
    _ = await _open_code_workbench(page, flows_ui, auth_token_system, unique_id)
    await flows_switch_code_language(page, "javascript")
    await flows_code_wait_lsp_ready(page, language="javascript")
    await flows_set_code_node_source(page, _JS_LODASH_PREFIX)
    await flows_code_wait_lsp_ready(page, language="javascript")
    await flows_code_caret_after(page, "lodash.")
    await flows_code_editor_trigger_completion(page)
    _ = await flows_code_wait_completion_labels(page, "get")
    await flows_code_assert_lsp_connected(page)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_flows_raw_json_modal_does_not_open_lsp_session(
    flows_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
) -> None:
    page = ui_page_system
    flow_id = flows_doc_flow_id("code_json", unique_id)
    _ = await flows_api_create_flow(
        flows_ui.origin,
        auth_token_system,
        flows_code_echo_payload(flow_id, name=GREEN_GARDEN_AGENT_NAME),
    )
    await flows_open_editor(page, flows_ui, flow_id)
    hits: list[str] = []

    def _on_request(request: Request) -> None:
        if "/flows/api/v1/code/lsp/session" in request.url:
            hits.append(request.url)

    page.on("request", _on_request)
    _ = await flows_open_raw_json_modal(page)
    json_editor = page.locator(
        "flows-raw-json-modal flows-code-editor, platform-modal flows-code-editor"
    ).first
    await expect(json_editor).to_be_visible(timeout=30_000)
    await page.wait_for_timeout(2_000)
    page.remove_listener("request", _on_request)
    assert hits == []


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_flows_code_editor_httpx_import_shows_diagnostic(
    flows_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
) -> None:
    page = ui_page_system
    _ = await _open_code_workbench(page, flows_ui, auth_token_system, unique_id)
    await flows_set_code_node_source(page, _PYTHON_HTTPX)
    await flows_code_wait_lsp_ready(page, language="python")
    await flows_code_wait_diagnostic(page)
    await expect(
        page.locator("flows-code-editor .cm-lintRange-error").filter(has_text="httpx2").first
    ).to_be_visible()
    await flows_code_assert_lsp_connected(page)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(150)
@pytest.mark.parametrize(
    ("language", "source", "method"),
    [
        ("python", "async def run(args, state):\n    return await files", "create"),
        ("javascript", "async function run(args, state) {\n    return await files", "create"),
        ("typescript", "async function run(args: any, state: any) {\n    return await files", "create"),
        ("go", "package main\nfunc run(args map[string]any, state map[string]any) (any, error) {\n    fn := files", "Create"),
        ("csharp", """using System.Collections.Generic;
using System.Threading.Tasks;
Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    var result = files""", "Create"),
    ],
)
async def test_code_completion_inserts_sdk_member(
    flows_ui: AppUI, ui_page_system: Page, auth_token_system: str, unique_id: str,
    language: str, source: str, method: str,
) -> None:
    page = ui_page_system
    flow_id = await _open_code_workbench(page, flows_ui, auth_token_system, unique_id)
    try:
        if language != "python":
            await flows_switch_code_language(page, language)
            await flows_code_wait_lsp_ready(page, language=language)
        content = await flows_code_editor_content(page)
        await flows_set_code_node_source(page, source)
        await page.keyboard.type(".")
        await flows_code_editor_trigger_completion(page)
        labels = await flows_code_wait_completion_labels(page, method, timeout_ms=15_000)
        assert "__builtins__" not in labels
        await page.keyboard.type(method[:3], delay=90)
        selected = page.locator(
            "#flows-cm-tooltip-mount .cm-tooltip-autocomplete:not(.cm-tooltip-autocomplete-disabled)"
        ).locator('li[aria-selected="true"] .cm-completionLabel')
        await expect(selected).to_have_text(method)
        await page.keyboard.press("Enter")
        await expect(content).to_contain_text(f"files.{method}")
    finally:
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_node_assistant_keeps_editor_and_chat_accessible(
    flows_ui: AppUI, ui_page_system: Page, auth_token_system: str, unique_id: str,
) -> None:
    page = ui_page_system
    flow_id = await _open_code_workbench(page, flows_ui, auth_token_system, unique_id)
    try:
        panel = page.locator("flows-floating-panel[show-backdrop]")
        await panel.locator(".panel-ai-btn").click()
        assistant = panel.locator("flows-node-ai-helper")
        await expect(assistant.locator('.target > strong[title="echo"]')).to_have_text("Echo")
        launcher = page.locator("flow-ui-drawer button.launcher")
        await expect(launcher).to_be_hidden()
        await flows_set_code_node_source(page, _PYTHON_FILES_HOVER)
        await expect(assistant.locator(".target .unsaved")).to_be_visible()
        for width, height in [(390, 844), (1024, 768), (1440, 900)]:
            await page.set_viewport_size({"width": width, "height": height})
            await expect(panel).to_be_in_viewport(ratio=0.99)
            await expect(assistant).to_be_in_viewport(ratio=0.99)
            await expect(panel.locator(".editor-header-trailing")).to_be_in_viewport(ratio=0.99)
            await expect(await flows_code_editor_content(page)).to_be_in_viewport()
        await flows_close_floating_panel(page)
        await expect(panel).to_be_hidden()
        # The editor exposes Lara in its header, without a second floating button.
        await expect(launcher).to_be_hidden()
        await page.locator('flows-editor-header .desktop-only-actions platform-button').filter(
            has=page.locator('platform-icon[name="ai"]'),
        ).click()
        await expect(page.locator("flow-ui-drawer[open]")).to_be_visible()
    finally:
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_reconnect_restores_suggestions_without_losing_source(
    flows_ui: AppUI, ui_page_system: Page, auth_token_system: str, unique_id: str,
) -> None:
    page = ui_page_system
    flow_id = await _open_code_workbench(page, flows_ui, auth_token_system, unique_id)
    try:
        editor = page.locator("flows-code-workbench flows-code-editor").first
        await flows_set_code_node_source(page, _PYTHON_FILES_PREFIX)
        urls: set[str] = set()
        retry = editor.locator("[data-lsp-reconnect]")
        toast = page.locator("glass-toast").filter(has_text="Подсказки кода недоступны")
        surface = editor.locator(".cm-editor")
        original = await surface.bounding_box()
        assert original
        for attempt in range(4):
            url = cast("object", await editor.evaluate("el => el._lspSocket.url"))
            assert isinstance(url, str) and url
            urls.add(url)
            await editor.evaluate("""el => new Promise(resolve => {
                const socket = el._lspSocket;
                socket.addEventListener('close', () => requestAnimationFrame(() => resolve(true)), {once:true});
                socket.close();
            })""")
            assert await surface.bounding_box() == original
            if attempt == 3:
                await expect(toast.locator(".icon.error")).to_be_visible(timeout=2500)
                await expect(toast).to_have_count(1)
                await expect(retry).to_be_visible()
                assert await editor.evaluate("el => !el._lspRestartTimer && !el._lspSocket")
                assert await surface.bounding_box() == original
                if timing_enabled():
                    _ = await page.screenshot(path=timing_directory() / "editor" / "lsp-error.png")
                break
            await expect(toast).to_have_count(0)
            await expect(retry).to_have_count(0)
            assert await editor.evaluate("el => Boolean(el._lspRestartTimer)")
            await flows_code_wait_lsp_ready(page, language="python")
            await flows_code_assert_lsp_connected(page)
            assert await surface.bounding_box() == original
        assert len(urls) == 4
        await retry.click()
        await flows_code_wait_lsp_ready(page, language="python")
        await flows_code_assert_lsp_connected(page)
        assert await surface.bounding_box() == original
        await expect(await flows_code_editor_content(page)).to_contain_text("created = files.")
        await flows_code_caret_after(page, "files.")
        await flows_code_editor_trigger_completion(page)
        _ = await flows_code_wait_completion_labels(page, "create", timeout_ms=15_000)
    finally:
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.sandbox_vm
@pytest.mark.timeout(180)
async def test_debug_saved_tool_from_llm_node(
    flows_ui: AppUI, ui_page_system: Page, auth_token_system: str, unique_id: str,
) -> None:
    """Open the local copy, debug the untouched SDK call, then debug an unsaved change."""
    page = ui_page_system
    flow_id = flows_doc_flow_id("tool_debug", unique_id)
    payload = flows_code_echo_payload(flow_id, name=GREEN_GARDEN_AGENT_NAME)
    payload["nodes"]["echo"] = {
        "node_type": "llm_node", "name": "Assistant", "prompt": "Calculate.",
        "tools": [{"tool_id": "calculator", "input_mapping": {"expression": "7 * 6"}}],
    }
    _ = await flows_api_create_flow(flows_ui.origin, auth_token_system, payload)
    modal = page.locator("flows-embedded-tool-config-modal")
    editor = modal.locator("flows-code-workbench flows-code-editor").first
    try:
        await flows_open_editor(page, flows_ui, flow_id)
        panel = await flows_open_node_editor(page, "echo")
        await panel.locator('flows-tool-list [data-tool-id="calculator"] .edit').first.click()
        content = editor.locator(".cm-content")
        await expect(content).to_contain_text('tools.call("calculator", **args)', timeout=30_000)
        start = editor.locator('[data-debug="start"]')
        active = editor.locator(".cm-debug-line")
        await editor.locator(".cm-lineNumbers").get_by_text("2", exact=True).click()
        await start.click()
        await expect(active).to_contain_text("tools.call", timeout=FIRST_START_SECONDS * 1000)
        await expect(editor.locator(".debug-state .line").filter(has=page.get_by_text("args", exact=True))).to_be_visible()
        await editor.locator('[data-debug="continue"]').click()
        await expect(start).to_be_visible(timeout=15_000)
        await content.click()
        await page.keyboard.press("ControlOrMeta+a")
        edited = 'async def run(args, state):\n    value = await tools.call("calculator", **args)\n    return value\n'
        await page.keyboard.insert_text(edited)
        await start.click()
        await expect(active).to_contain_text("value =", timeout=FIRST_START_SECONDS * 1000)
        await editor.locator('[data-debug="over"]').click()
        row = editor.locator(".debug-state .line").filter(has=page.get_by_text("value", exact=True))
        await expect(row.locator(".value")).to_contain_text("42", timeout=10_000)
        await editor.locator('[data-debug="continue"]').click()
        await expect(start).to_be_visible(timeout=15_000)
        await expect(active).to_have_count(0)
        await flows_click_platform_button(modal, "Сохранить", "Save")
        await expect(modal).to_have_count(0)
        await flows_llm_add_named_tool_from_library(page, "ask_user")
        await expect(panel.locator('flows-tool-list [data-tool-id="ask_user"]')).to_be_visible()
        await flows_publish_editor(page)
        saved = require_json_object(await flows_api_get_flow(flows_ui.origin, auth_token_system, flow_id))
        node = require_json_object(require_json_object(saved["nodes"])["echo"])
        calculator, ask = [require_json_object(t) for t in require_json_array(node["tools"])]
        assert calculator["tool_id"] == "calculator" and calculator.get("program_id")
        assert calculator["code"] == edited
        assert ask["tool_id"] == "ask_user"
        assert ask["code"] == 'async def run(args, state):\n    return await tools.call("ask_user", **args)\n'
        assert "program_id" not in ask and "builtin" not in ask
        await flows_open_editor(page, flows_ui, flow_id)
        reopened = await flows_open_node_editor(page, "echo")
        await flows_llm_add_named_tool_from_library(page, "ask_user")
        await expect(reopened.locator('flows-tool-list [data-tool-id="ask_user_2"]')).to_be_visible()
        await reopened.locator('flows-tool-list [data-tool-id="ask_user"] .edit').first.click()
        await expect(content).to_contain_text('tools.call("ask_user", **args)')
        local = 'async def run(args, state):\n    return {"question": args["question"].strip()}\n'
        await content.click()
        await page.keyboard.press("ControlOrMeta+a")
        await page.keyboard.insert_text(local)
        await flows_click_platform_button(modal, "Сохранить", "Save")
        await expect(modal).to_have_count(0)
        await flows_publish_editor(page)
        updated = require_json_object(await flows_api_get_flow(flows_ui.origin, auth_token_system, flow_id))
        latest = require_json_object(require_json_object(updated["nodes"])["echo"])
        kept, changed, copy = [require_json_object(t) for t in require_json_array(latest["tools"])]
        assert kept["code"] == edited
        assert changed["tool_id"] == "ask_user" and changed["code"] == local and changed.get("program_id")
        assert copy["tool_id"] == "ask_user_2" and copy["code"] == ask["code"] and "program_id" not in copy
        assert copy["parameters_schema"] == changed["parameters_schema"] == ask["parameters_schema"]
        await flows_open_editor(page, flows_ui, flow_id)
        final_panel = await flows_open_node_editor(page, "echo")
        await final_panel.locator('flows-tool-list [data-tool-id="ask_user"] .edit').first.click()
        await expect(content).to_contain_text('args["question"].strip()')
    finally:
        try:
            stop = editor.locator('[data-debug="stop"]')
            if not page.is_closed() and await stop.is_visible():
                await stop.click(timeout=2500)
        finally:
            await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
@pytest.mark.parametrize(("language", "source"), DEBUG_SOURCES.items())
async def test_debug_breakpoint_and_step(
    flows_ui: AppUI, ui_page_system: Page, auth_token_system: str, unique_id: str,
    language: str, source: str,
) -> None:
    page = ui_page_system
    async with _clipboard_editor(page, flows_ui, auth_token_system, unique_id) as editor:
        if language != "python":
            await flows_switch_code_language(page, language)
        source = fresh_source(language, source, unique_id)
        await flows_set_code_node_source(page, source)
        await flows_code_wait_lsp_ready(page, language=language)
        last = next(i for i, line in enumerate(source.splitlines(), 1) if "return" in line)
        gutter = editor.locator(".cm-lineNumbers")
        await gutter.get_by_text(str(last), exact=True).click()
        await expect(gutter).to_contain_text(f"● {last}")
        start = editor.locator('[data-debug="start"]')
        active = editor.locator(".cm-debug-line")

        async def launch(limit: int) -> float:
            begin = perf_counter()
            await start.click()
            await expect(active).to_contain_text("20", timeout=limit * 1000)
            elapsed = perf_counter() - begin
            assert elapsed < limit, (language, limit, elapsed)
            return elapsed

        start_visible = await launch(FIRST_START_SECONDS)
        await flows_code_point_at_token(page, "total", active=True)
        hover = page.locator("#flows-cm-tooltip-mount .cm-debug-inspector")
        await expect(hover.locator(".note")).to_have_text("Значения ещё нет")
        if language == "python":
            await editor.evaluate("el => el._lspSocket.close()")
            await expect(editor.locator('[data-lsp-reconnect]')).to_have_count(0)
            await expect(page.locator("glass-toast").filter(has_text="Подсказки кода недоступны")).to_have_count(0)
        begin = perf_counter()
        await editor.locator('[data-debug="over"]').click()
        await expect(editor.locator(".cm-debug-hint")).to_contain_text("total = 20", timeout=2000)
        current = editor.locator(".debug-state .line").filter(has=page.get_by_text("total", exact=True))
        await expect(current.locator(".value")).to_have_text("20")
        step_visible = perf_counter() - begin
        begin = perf_counter()
        await flows_code_point_at_token(page, "total", active=True)
        try:
            await expect(hover.locator(".value")).to_have_text("20", timeout=1500)
        except AssertionError:
            if timing_enabled():
                _ = await page.screenshot(path=timing_directory() / "editor" / f"hover-{language}.png")
            raise
        hover_visible = perf_counter() - begin
        assert step_visible < 2 and hover_visible < 1.5, (
            language, start_visible, step_visible, hover_visible,
        )
        assert await _copy_debug_field(page, current, "name", "Имя скопировано") == "total"
        assert await _copy_debug_field(page, current, "value", "Значение скопировано") == "20"
        await editor.locator('[data-debug="continue"]').click()
        await expect(current.locator(".value")).to_have_text("21")
        assert await _copy_debug_field(page, current, "value", "Значение скопировано") == "21"
        await page.keyboard.press("F5")
        await expect(start).to_be_visible()
        await expect(editor.locator(".cm-debug-hint, .debug-state")).to_have_count(0)

        repeat_visible = await launch(REPEAT_START_SECONDS)
        await expect(gutter).to_contain_text(f"● {last}")
        await expect(current.locator(".note")).to_have_text("Значения ещё нет")
        await expect(current.locator(".value, [data-copy=value]")).to_have_count(0)
        await expect(current.locator('[data-copy="name"]')).to_have_count(1)
        await editor.locator('[data-debug="stop"]').click()
        await expect(start).to_be_visible()
        await expect(active).to_have_count(0)
        record_latency(
            language, start_visible=start_visible, repeat_visible=repeat_visible,
            step_visible=step_visible, hover_visible=hover_visible,
        )


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(150)
async def test_debug_toolbar_navigates_calls_and_keeps_keyboard_focus(
    flows_ui: AppUI, ui_page_system: Page, auth_token_system: str, unique_id: str,
) -> None:
    page = ui_page_system
    flow_id = await _open_code_workbench(page, flows_ui, auth_token_system, unique_id)
    try:
        editor = page.locator("flows-code-workbench flows-code-editor").first
        await flows_set_code_node_source(page, """def double(value):
    doubled = value * 2
    return doubled

async def run(args, state):
    total = double(7)
    total += 1
    return double(total)""")
        picker = page.locator("flows-code-workbench .entrypoint").first
        field = picker.get_by_role("combobox")
        await field.click()
        await picker.get_by_role("option", name="run", exact=True).click()
        await expect(field).to_have_attribute("aria-expanded", "false")
        await expect(field).to_have_value("run")
        controls = editor.get_by_role("group", name="Отладка", exact=True)
        active = editor.locator(".cm-debug-line")
        stack = editor.locator(".debug-stack")
        start = controls.get_by_role("button", name="Запустить отладку")
        header = editor.locator(".editor-header")
        expand = header.locator(".editor-header-trailing")
        before = await expand.bounding_box()
        assert before is not None
        await expect(header).to_have_count(1)
        await start.click()
        await expect(active).to_contain_text("double(7)", timeout=FIRST_START_SECONDS * 1000)
        await expect(field).to_be_hidden()
        await expect(editor.locator(".language-picker")).to_be_hidden()
        await expect(controls.get_by_role("button")).to_have_count(5)
        paused = await expand.bounding_box()
        assert paused is not None
        assert abs(paused["x"] - before["x"]) <= 1, (before, paused)
        assert abs(paused["y"] - before["y"]) <= 1, (before, paused)
        into = controls.get_by_role("button", name="Шаг внутрь")
        await into.hover()
        await expect(controls.get_by_role("tooltip").filter(has_text="Шаг внутрь")).to_contain_text("F11")
        await into.click()
        await expect(controls.get_by_role("tooltip").filter(has_text="Шаг внутрь")).to_have_count(0)
        await expect(stack).to_have_text("double ← run")
        await expect(active).to_contain_text("value * 2")
        await page.keyboard.press("Shift+F11")
        await expect(stack).to_have_text("run")
        await expect(active).to_contain_text("total += 1")
        await expect(editor.locator(".cm-debug-hint")).to_have_text("total = 14")
        await page.keyboard.press("F10")
        await expect(active).to_contain_text("return double(total)")
        await expect(editor.locator(".cm-debug-hint")).to_have_text("total = 15")
        await page.keyboard.press("F11")
        await expect(stack).to_have_text("double ← run")
        await expect(active).to_contain_text("value * 2")
        argument = editor.locator(".debug-state .line").filter(has=page.get_by_text("value", exact=True))
        await expect(argument.locator(".value")).to_have_text("15")
        await page.keyboard.press("Shift+F5")
        await expect(start).to_be_visible()
        await expect(active).to_have_count(0)
        await expect(editor.locator(".debug-message")).to_have_text("Остановлено")
        await expect(field).to_be_visible()
        await expect(field).to_have_value("run")
        await expect(editor.locator(".language-picker")).to_be_visible()
    finally:
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)


@pytest.mark.asyncio
@pytest.mark.e2e
async def test_real_hover_after_document_replacement(
    flows_ui: AppUI, ui_page_system: Page, auth_token_system: str, unique_id: str,
) -> None:
    """Replace the buffer as the actual hover response arrives, before CodeMirror receives it."""
    page = ui_page_system
    flow_id = await _open_code_workbench(page, flows_ui, auth_token_system, unique_id)
    try:
        editor = page.locator("flows-code-workbench flows-code-editor").first
        await flows_set_code_node_source(page, _PYTHON_FILES_HOVER)
        await flows_code_wait_lsp_ready(page, language="python")
        await editor.evaluate(
            """el => {
                const socket = el._lspSocket;
                function replace(event) {
                    const reply = JSON.parse(event.data);
                    if (!reply.result?.contents) return;
                    socket.removeEventListener('message', replace, true);
                    const view = el._editorView;
                    view.dispatch({changes: {from: 0, to: view.state.doc.length, insert: '# replaced'}});
                }
                socket.addEventListener('message', replace, {capture: true});
            }"""
        )
        await flows_code_point_at_token(page, "files.create")
        await expect(await flows_code_editor_content(page)).to_have_text("# replaced", timeout=15_000)
        await editor.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
        await expect(page.locator("#flows-cm-tooltip-mount .cm-lsp-hover-tooltip")).to_have_count(0)
        await flows_code_assert_lsp_connected(page)
    finally:
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)


@pytest.mark.asyncio
@pytest.mark.e2e
async def test_debug_hover_loads_nested_pages_without_exposing_secrets(
    flows_ui: AppUI, ui_page_system: Page, auth_token_system: str, unique_id: str,
) -> None:
    """Follow three pages and a nested key through the production WebSocket command."""
    page = ui_page_system
    async with _clipboard_editor(page, flows_ui, auth_token_system, unique_id) as editor:
        await flows_set_code_node_source(page, PAGED_SOURCE)
        await editor.locator(".cm-lineNumbers").get_by_text("4", exact=True).click()
        await editor.locator('[data-debug="start"]').click()
        active = editor.locator(".cm-debug-line")
        await expect(active).to_contain_text("range(210)", timeout=45_000)
        await editor.locator('[data-debug="continue"]').click()
        await expect(active).to_contain_text("return len(rows)")
        await flows_code_point_at_token(page, "155")
        hover = page.locator("#flows-cm-tooltip-mount .cm-debug-inspector")
        await expect(hover).to_be_visible()
        await expect(hover.locator(".children .value")).to_have_text(["False", "•••"])
        await expect(hover).not_to_contain_text("never-transmit")
        await expect(editor.locator(".debug-state .children")).to_have_count(0)
        await page.keyboard.press("Escape")
        await expect(hover).to_have_count(0)
        await expect(active).to_contain_text("return len(rows)")
        rows = editor.locator(".debug-state summary").filter(has_text="rows")
        raw = await _copy_debug_field(page, rows, "value", "Скопирован доступный фрагмент значения")
        assert "never-transmit" not in raw
        assert json.loads(raw) == [
            {"active": False, "secret": "•••"} if i == 155 else "x" * 230 + str(i) for i in range(210)
        ]
        await expect(editor.locator(".debug-state .children")).to_have_count(0)
        await rows.click(timeout=2500)
        await expect(editor.locator(".debug-state .children .line")).to_have_count(12)
        await editor.locator(".debug-state platform-button.more").click()
        await expect(editor.locator(".debug-state .children .line")).to_have_count(24)
        await editor.locator('[data-debug="continue"]').click()
        await expect(editor.locator(".debug-state")).to_have_count(0)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
@pytest.mark.parametrize("node_type", ["code", "map"])
@pytest.mark.parametrize("language", EXCEPTION_SOURCES)
async def test_code_exception_navigation(
    flows_ui: AppUI, ui_page_system: Page, auth_token_system: str, unique_id: str, language: str,
    node_type: str,
) -> None:
    page = ui_page_system
    flow_id = await _open_code_workbench(page, flows_ui, auth_token_system, unique_id, node_type=node_type)
    try:
        if language != "python":
            await flows_switch_code_language(page, language)
        code, lines = EXCEPTION_SOURCES[language]
        await flows_set_code_node_source(page, code)
        panel = page.locator("flows-floating-panel[show-backdrop]")
        bench = panel.locator("flows-code-workbench").first
        editor = bench.locator("flows-code-editor").first
        picker = bench.locator(".entrypoint").first
        field = picker.get_by_role("combobox")
        await field.click()
        await picker.get_by_role("option", name="run", exact=True).click()
        await expect(field).to_have_value("run")
        play = panel.locator("flows-node-run-control platform-button").first
        await play.click()
        stack = editor.locator("flows-exception-inspector")
        failure = editor.locator(".cm-exception-line")
        await expect(stack).to_be_visible(timeout=FIRST_START_SECONDS * 1000)
        if node_type == "map":
            await expect(stack.locator(".actions")).to_contain_text("Элемент 1 · 1/1")
        await expect(failure).to_contain_text(code.splitlines()[lines[0] - 1].strip())
        await expect(editor.locator(".cm-lineNumbers")).to_contain_text(f"⊗ {lines[0]}")
        origin = stack.locator('[data-frame="0"]')
        await expect(origin).to_contain_text("inner")
        await expect(origin).to_have_attribute("aria-current", "true")
        await expect(stack.locator('[data-frame="1"]')).to_contain_text("run")
        assert await stack.locator(".origin-point").evaluate(
            "el => el.clientHeight <= parseFloat(getComputedStyle(el).lineHeight) + 1"
        )
        if language == "python":
            if timing_enabled():
                _ = await bench.screenshot(path=timing_directory() / "editor" / f"exception-{node_type}.png")
            await expect(editor.locator(".cm-exception-line-range")).to_have_text("12 / 0")
        start = perf_counter()
        await stack.locator('[data-frame="1"]').click()
        await expect(editor.locator(".cm-caller-line")).to_contain_text("return inner", timeout=2000)
        navigation = perf_counter() - start
        assert navigation < 2
        record_latency(language, exception_navigation=navigation)
        await expect(failure).to_be_visible()
        await stack.get_by_role("button", name="К месту ошибки").click()
        await expect(editor.locator(".cm-caller-line")).to_have_count(0)
        await stack.locator('[icon="x"]').click()
        await expect(stack).to_have_count(0)
        await editor.locator("[data-show-stack]").click()
        await expect(failure).to_be_visible()
        toggle = bench.locator("[data-break-exception]")
        await expect(toggle).to_be_visible(timeout=5000)
        await toggle.click()
        await expect(toggle).to_have_attribute("aria-pressed", "true")
        await editor.locator('[data-debug="start"]').click()
        await expect(editor.locator(".cm-debug-line")).to_be_visible(timeout=FIRST_START_SECONDS * 1000)
        await expect(stack).to_have_count(0)
        await editor.locator('[data-debug="continue"]').click()
        await expect(editor.locator('[data-debug="finish"]')).to_be_visible(timeout=5000)
        await expect(editor.locator('[data-debug="over"], flows-debug-inspector, .cm-debug-hint')).to_have_count(0)
        await expect(failure).to_be_visible()
        if language == "typescript":
            await page.keyboard.press("F5")
        else:
            await editor.locator('[data-debug="finish"]').click()
        await expect(editor.locator('[data-debug="start"]')).to_be_visible()
        await expect(failure).to_be_visible()
        if language == "python":
            await stack.get_by_role("button", name="Обсудить с Lara").click()
            draft = panel.locator('flows-node-ai-helper textarea[data-canon="composer"]')
            await expect(draft).to_be_visible(timeout=15000)
            prompt = await draft.input_value()
            assert "ZeroDivisionError" in prompt and "inner  6:26" in prompt and "12 / 0" not in prompt
        await flows_set_code_node_source(page, code + ("# edit" if language == "python" else "// edit"))
        await expect(failure).to_have_count(0)
        await expect(stack.locator(".stale")).to_be_visible()
        await expect(origin.locator("button")).to_be_disabled()
        await stack.locator("[data-review-source]").click()
        revision = editor.locator("#review")
        await expect(revision.locator(".cm-content")).to_have_attribute("contenteditable", "false")
        await expect(revision.locator(".cm-content")).not_to_contain_text("edit")
        await expect(failure).to_contain_text(code.splitlines()[lines[0] - 1].strip())
        await stack.locator('[data-frame="1"]').click()
        await expect(revision.locator(".cm-caller-line")).to_contain_text(code.splitlines()[lines[1] - 1].strip())
        back = editor.locator("[data-return-draft]")
        await expect(back).to_be_visible()
        assert await editor.locator(".revision").evaluate("el => el.scrollWidth <= el.clientWidth")
        await back.click()
        await expect(revision).to_have_count(0)
        await expect(editor.locator(".cm-content")).to_contain_text("edit")
        await expect(editor.locator(".cm-content")).to_be_focused()
        await expect(failure).to_have_count(0)
    finally:
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)
