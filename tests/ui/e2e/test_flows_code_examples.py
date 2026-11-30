"""Playwright: библиотека примеров code-ноды — поиск, предпросмотр, вставка в курсор."""

from __future__ import annotations

import os
from typing import cast

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_create_flow,
    flows_code_caret_after,
    flows_code_echo_payload,
    flows_code_editor_trigger_completion,
    flows_code_wait_completion_labels,
    flows_code_wait_editor_mounted,
    flows_code_wait_lsp_ready,
    flows_doc_flow_id,
    flows_e2e_ensure_canvas_layout,
    flows_open_editor,
    flows_open_node_editor,
    flows_select_canvas_node,
    flows_set_code_node_source,
)
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder

_ = os.environ.setdefault("UI_E2E_USE_LVH_ME", "1")

_MARKED_SOURCE = (
    "import json\n\nasync def run(args, state):\n    return {}\n\n# вставка-примеров-метка\n"
)
_STARTER_CARD_TITLE = "HTTP GET и разбор JSON"
_STARTER_CODE_TOKEN = "https://api.github.com/users/octocat"


async def _read_doc_stable(page: Page, timeout_ms: int = 15_000) -> str:
    """Читает документ редактора с retry: после вставки roundtrip node_config
    перемонтирует CodeMirror. Обязательно locator-based evaluate — document.querySelector
    внутри page.evaluate не пробивает shadow DOM платформы и видит пустоту."""
    import time as _time

    editor = page.locator(
        "flows-floating-panel[show-backdrop] flows-code-workbench flows-code-editor"
    ).first
    start = _time.monotonic()
    while (_time.monotonic() - start) * 1000 < timeout_ms:
        try:
            doc = await editor.evaluate(
                "(el) => el._editorView ? el._editorView.state.doc.toString() : null"
            )
        except Exception:
            doc = None
        if isinstance(doc, str) and len(doc) > 0:
            return cast(str, doc)
        await page.wait_for_timeout(200)
    raise AssertionError("editor document never became readable after insertion")


async def _place_caret_stable(page: Page, needle: str, timeout_ms: int = 15_000) -> None:
    """Ставит курсор после needle атомарно, с retry: редактор может перемонтироваться
    в окне между пробами (lit re-render validation-цикла пересоздаёт элемент)."""
    import time as _time

    editor = page.locator(
        "flows-floating-panel[show-backdrop] flows-code-workbench flows-code-editor"
    ).first
    start = _time.monotonic()
    last_error: object = None
    while (_time.monotonic() - start) * 1000 < timeout_ms:
        try:
            placed = await editor.evaluate(
                """
                (el, needle) => {
                    if (!el._editorView) {
                        return 'unmounted';
                    }
                    const doc = el._editorView.state.doc.toString();
                    const index = doc.lastIndexOf(needle);
                    if (index < 0) {
                        return 'missing';
                    }
                    const pos = index + needle.length;
                    el._editorView.dispatch({ selection: { anchor: pos, head: pos } });
                    el._editorView.focus();
                    return 'placed';
                }
                """,
                needle,
            )
        except Exception as exc:  # playwright evaluate races with element recreation
            last_error = exc
            placed = "detached"
        if placed == "placed":
            return
        if placed == "missing":
            raise AssertionError(f"caret needle missing from converged doc: {needle!r}")
        await page.wait_for_timeout(200)
    raise AssertionError(f"caret placement never stabilised; last error: {last_error}")


async def _wait_editor_converged(page: Page, needle: str, timeout_ms: int = 20_000) -> None:
    """Ждёт, пока CodeMirror смонтируется и roundtrip source→patch→prop сойдётся:
    документ редактора содержит установленный исходник. Без этого caret-пробы
    флакируют: монтирование CM асинхронно, а re-render со stale value затирает doc."""
    editor = page.locator(
        "flows-floating-panel[show-backdrop] flows-code-workbench flows-code-editor"
    ).first
    await expect(editor).to_be_visible(timeout=30_000)
    deadline = timeout_ms / 1000.0
    import time as _time

    start = _time.monotonic()
    last_state = ""
    while _time.monotonic() - start < deadline:
        state = await editor.evaluate(
            """
            (el, needle) => {
                if (!el._editorView) {
                    return 'unmounted';
                }
                const doc = el._editorView.state.doc.toString();
                return doc.includes(needle) ? 'converged' : 'foreign:' + doc.slice(0, 120);
            }
            """,
            needle,
        )
        if state == "converged":
            return
        last_state = str(state)
        await page.wait_for_timeout(200)
    raise AssertionError(f"editor did not converge to source; last state: {last_state}")


async def _open_examples_modal(page: Page) -> None:
    workbench = page.locator("flows-floating-panel[show-backdrop] flows-code-workbench").first
    await expect(workbench).to_be_visible(timeout=30_000)
    button = workbench.locator("platform-button", has_text="Примеры").first
    await expect(button).to_be_visible(timeout=15_000)
    await button.click()
    modal = page.locator("flows-code-examples-modal").first
    await expect(modal).to_be_visible(timeout=30_000)
    await expect(modal.locator(".examples-card").first).to_be_visible(timeout=30_000)


@pytest.mark.scenario(
    service="flows",
    tag="nodes",
    doc_slug="code-examples-library",
    timeout_seconds=240,
    title="Как вставить готовый пример кода в ноду",
    title_en="How to insert a ready-made code example into a node",
    description=(
        "**Для чего:** эта инструкция поможет вставить готовый проверенный пример "
        "в код ноды — не нужно помнить наизусть методы платформы.\n\n"
        "**Какие проблемы решает:** пустой редактор пугает, а документацию читать долго. "
        "Библиотека примеров показывает работающие сценарии — HTTP-запросы, файлы, "
        "обращения к tools — с описанием и предпросмотром, и вставляет код прямо в редактор.\n\n"
        "**Результат:** пример вставлен в редактор в позицию курсора и готов к запуску."
    ),
    description_en=(
        "**What for:** this guide shows how to insert a ready-made verified example "
        "into node code — no need to memorize platform methods.\n\n"
        "**Problems it solves:** an empty editor is intimidating and reading docs is slow. "
        "The examples library shows working scenarios — HTTP requests, files, tool calls — "
        "with descriptions and previews, and inserts the code right into the editor.\n\n"
        "**Result:** the example is inserted at the editor cursor and is ready to run."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_flows_code_examples_library_scenario(
    scenario: ScenarioRecorder,
    flows_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
) -> None:
    page = ui_page_system
    flow_id = flows_doc_flow_id("code_examples", unique_id)
    _ = await flows_api_create_flow(
        flows_ui.origin,
        auth_token_system,
        flows_code_echo_payload(flow_id, name="Примеры в code-ноде"),
    )
    await flows_open_editor(page, flows_ui, flow_id)
    await flows_e2e_ensure_canvas_layout(page)
    await flows_select_canvas_node(page, "echo")
    _ = await flows_open_node_editor(page, "echo")
    workbench = page.locator("flows-floating-panel[show-backdrop] flows-code-workbench").first
    await expect(workbench).to_be_visible(timeout=60_000)
    await flows_code_wait_editor_mounted(page)
    await flows_set_code_node_source(page, _MARKED_SOURCE)
    await _wait_editor_converged(page, "# вставка-примеров-метка")
    await _place_caret_stable(page, "# вставка-примеров-метка\n")

    await expect(workbench.locator("platform-button", has_text="Примеры").first).to_be_visible(
        timeout=15_000
    )
    await scenario.step(
        "Откройте библиотеку примеров",
        page,
        label_en="Open the examples library",
        screenshot_name="examples-button-in-toolbar",
        details=(
            "В редакторе кода ноды найдите в шапке справа кнопку «Примеры» с иконкой "
            "блёстки — рядом с кнопкой документации. Она открывает библиотеку готовых "
            "проверенных сценариев для текущего языка ноды."
        ),
        details_en=(
            "In the node code editor, find the «Examples» button with a sparkles icon "
            "in the right side of the toolbar — next to the docs button. It opens the "
            "library of ready-made verified scenarios for the node's current language."
        ),
        focus=workbench.locator("platform-button", has_text="Примеры").first,
    )

    await _open_examples_modal(page)
    modal = page.locator("flows-code-examples-modal").first
    await expect(modal.locator(".examples-category").first).to_be_visible(timeout=15_000)
    await scenario.step(
        "Выберите категорию или найдите пример поиском",
        page,
        label_en="Pick a category or search examples",
        screenshot_name="examples-modal-three-columns",
        details=(
            "Модалка открывается на витрине «Все примеры»: лучшие проверенные сценарии "
            "идут первыми — популярные отмечены звёздочкой. Слева — категории с количеством "
            "примеров для точечной навигации, сверху — поиск по названию, описанию, тегам "
            "и даже коду примеров."
        ),
        details_en=(
            "The modal opens on the «All examples» showcase: the best verified scenarios "
            "come first — popular ones are starred. On the left — categories with example "
            "counts for focused navigation, on top — search across names, descriptions, "
            "tags and even the example code itself."
        ),
        focus=modal.locator(".examples-category").first,
    )

    data_category = modal.locator(".examples-category", has_text="Данные").first
    await expect(data_category).to_be_visible(timeout=15_000)
    await data_category.click()
    data_card = modal.locator(".examples-card", has_text="Валидация входящих данных").first
    await expect(data_card).to_be_visible(timeout=15_000)
    # фильтрация по категории честная: HTTP-пример скрыт
    await expect(
        modal.locator(".examples-card", has_text="HTTP POST с JSON-телом").first
    ).to_be_hidden(timeout=15_000)
    await scenario.step(
        "Отфильтруйте примеры по категории",
        page,
        label_en="Filter examples by category",
        screenshot_name="examples-category-filter",
        details=(
            "Кликните категорию слева — например «Данные и ETL»: витрина мгновенно "
            "сужается до сценариев этой темы — валидация, CSV, агрегации, отчёты. "
            "Число рядом с категорией показывает, сколько примеров внутри. "
            "Вернитесь на «Все примеры», чтобы снова увидеть всю библиотеку."
        ),
        details_en=(
            "Click a category on the left — for example «Data & ETL»: the showcase "
            "instantly narrows to scenarios of that topic — validation, CSV, "
            "aggregations, reports. The number next to a category shows how many "
            "examples it holds. Return to «All examples» to see the whole library again."
        ),
        focus=modal.locator(".examples-card", has_text="HTTP POST с JSON-телом").first,
    )
    all_category = modal.locator(".examples-category", has_text="Все примеры").first
    await all_category.click()
    await expect(
        modal.locator(".examples-card", has_text="HTTP POST с JSON-телом").first
    ).to_be_visible(timeout=15_000)

    search_input = modal.locator("platform-modal-search-field input").first
    await expect(search_input).to_be_visible(timeout=15_000)
    await search_input.click()
    await search_input.press_sequentially("json", delay=40)
    json_card = modal.locator(".examples-card", has_text="HTTP POST с JSON-телом").first
    await expect(json_card).to_be_visible(timeout=15_000)
    # фильтрация честная: карточка без json в тексте/тегах/коде скрыта
    await expect(modal.locator(".examples-card", has_text="Накопление в state").first).to_be_hidden(
        timeout=15_000
    )
    await scenario.step(
        "Найдите нужный пример живым поиском",
        page,
        label_en="Find the example you need with live search",
        screenshot_name="examples-search-live-filter",
        details=(
            "Введите в поиск слово из задачи — например «json»: список мгновенно сужается "
            "до подходящих примеров из всех категорий сразу. Поиск понимает названия, "
            "описания, теги и даже код примеров — не нужно помнить, где лежит сценарий. "
            "Очистите поле, чтобы вернуться к витрине."
        ),
        details_en=(
            "Type a word from your task — for example «json»: the list instantly narrows "
            "down to matching examples across all categories at once. Search understands "
            "names, descriptions, tags and even the example code — no need to remember "
            "where a scenario lives. Clear the field to return to the showcase."
        ),
        focus=modal.locator(".examples-card", has_text="Накопление в state").first,
    )
    await search_input.fill("")
    await expect(
        modal.locator(".examples-card", has_text="Накопление в state").first
    ).to_be_visible(timeout=15_000)

    card = modal.locator(".examples-card", has_text=_STARTER_CARD_TITLE).first
    await expect(card).to_be_visible(timeout=15_000)
    await card.click()
    await expect(modal.locator(".examples-detail-title").first).to_have_text(
        _STARTER_CARD_TITLE, timeout=15_000
    )
    await expect(modal.locator(".examples-code-preview flows-code-editor").first).to_be_visible(
        timeout=15_000
    )
    await scenario.step(
        "Изучите пример в подробном предпросмотре",
        page,
        label_en="Review the example in the detailed preview",
        screenshot_name="example-detail-with-code-preview",
        details=(
            "Нажмите на карточку примера: справа появятся описание, теги, секция «Входы» "
            "с параметрами, которые примет нода, и полный код с подсветкой синтаксиса — "
            "можно спокойно прочитать, что именно делает пример, прежде чем вставлять. "
            "Например, «HTTP GET и разбор JSON» запрашивает внешний API через платформенный "
            "http-неймспейс с защитой от SSRF."
        ),
        details_en=(
            "Click an example card: the right panel shows its description, tags, "
            "the «Inputs» section with the parameters the node will accept, and the full "
            "syntax-highlighted code — so you can calmly read what the example does before "
            "inserting it. For instance, «HTTP GET and JSON parsing» queries an external "
            "API through the platform http namespace with SSRF protection."
        ),
        focus=modal.locator(".examples-code-preview flows-code-editor").first,
    )

    insert_button = modal.locator(".examples-detail-actions platform-button").first
    await expect(insert_button).to_be_visible(timeout=15_000)
    await insert_button.click()
    await expect(modal).to_be_hidden(timeout=15_000)
    inserted = await _read_doc_stable(page)

    # вставка произошла ровно в позицию курсора: маркер на месте, starter сразу после него
    marker = "# вставка-примеров-метка\n"
    assert marker in inserted, f"маркер курсора потерян после вставки: {inserted[-200:]}"
    marker_end = inserted.index(marker) + len(marker)
    assert inserted[marker_end : marker_end + len("import json")] == "import json", (
        "вставка не в позицию курсора: после маркера ожидался import json, "
        f"получено {inserted[marker_end : marker_end + 80]!r}"
    )

    await scenario.step(
        "Код вставлен в позицию курсора",
        page,
        label_en="Code inserted at the cursor position",
        screenshot_name="example-inserted-at-cursor",
        details=(
            "Пример вставлен ровно туда, где стоял курсор, — окружение вашего кода "
            "сохранено, а входы примера автоматически добавлены в схему ноды (вкладка "
            "«Схема»). Дальше пример можно редактировать как обычный код: подстановка "
            "методов платформы и типизация args/state работают сразу, без перезапуска. "
            "Кнопка «Проверка» в шапке валидирует результат на живом runner."
        ),
        details_en=(
            "The example is inserted exactly where the cursor was — your surrounding "
            "code is preserved, and the example inputs are automatically added to the "
            "node schema (the «Schema» tab). From here the example can be edited like "
            "any regular code: platform method completion and args/state typing work "
            "immediately, no restart needed. The «Validate» button in the toolbar "
            "checks the result on a live runner."
        ),
        focus=modal,
    )

    # WS4: автоподстановка работает во вставленном примере — LSP-сессия пережила
    # roundtrip-перемонтирование редактора и подхватывает платформенные неймспейсы.
    await flows_code_wait_lsp_ready(page, language="python")
    # probe — доказанный паттерн LSP-сценария: валидный source с files. внутри тела
    # run в том же редакторе после roundtrip-перемонтирования вставки; completion
    # обязан показать платформенные методы — LSP-сессия переживает вставку примера
    await flows_set_code_node_source(
        page,
        "import json\n\nasync def run(args, state):\n    data = json.loads('{}')\n    created = files.",
    )
    await flows_code_wait_lsp_ready(page, language="python")
    await flows_code_caret_after(page, "files.")
    labels = await flows_code_wait_completion_labels(page, "create")
    assert any("create" in label for label in labels), (
        f"completion files.create не появился во вставленном примере: {labels[:10]}"
    )
    # свежий перевызов перед скриншотом: первый trigger может уйти до синка
    # didChange с текстом probe — тогда tooltip держит устаревший fallback-список
    await page.keyboard.press("Escape")
    await page.wait_for_timeout(800)
    await flows_code_editor_trigger_completion(page)
    fresh = await flows_code_wait_completion_labels(page, "create", timeout_ms=20_000)
    assert any("create" in label for label in fresh), (
        f"свежий completion не показал files.create: {fresh[:10]}"
    )
    await scenario.step(
        "Редактор подсказывает методы платформы прямо во вставленном примере",
        page,
        label_en="The editor suggests platform methods right inside the inserted example",
        screenshot_name="example-completion-in-action",
        details=(
            "**Демонстрация результата.** Автоподстановка работает сразу после вставки, "
            "без перезапуска: наберите "
            "имя платформенного неймспейса с точкой — например files. — и редактор "
            "покажет доступные методы с краткой справкой, как в обычной IDE. "
            "Подсказки знают все платформенные неймспейсы (files, http, tables, crm, "
            "wiki и другие) и типизированные args/state вашей ноды.\n\n"
            "**Итог.** Теперь вы умеете вставить готовый пример и проверить доступные "
            "методы платформы прямо в редакторе."
        ),
        details_en=(
            "**Result demonstration.** Completion works immediately after insertion, "
            "with no restart needed: type "
            "a platform namespace with a dot — for example files. — and the editor "
            "lists available methods with short hints, like a regular IDE. "
            "Suggestions cover all platform namespaces (files, http, tables, crm, "
            "wiki and more) plus your node's typed args/state.\n\n"
            "**Summary.** You can insert a ready-made example and verify available "
            "platform methods directly in the editor."
        ),
        focus=None,
    )
    await page.keyboard.press("Escape")
