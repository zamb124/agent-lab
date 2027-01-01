"""Lara from the shared launcher. Only the model's choice of calls is scripted."""

import re
from pathlib import Path
from typing import cast

import pytest
from httpx2 import AsyncClient
from playwright.async_api import Page, expect

from apps.frontend.di import FrontendDi
from core.clients.rag_client import RagClient
from core.clients.service_client import ServiceClient
from core.docs.assistant import DOCS_RAG_NAMESPACE_DESCRIPTION, DOCS_RAG_NAMESPACE_ID
from core.types import JsonObject, require_json_object
from tests.fixtures.auth import service_client_asgi_auth_context
from tests.fixtures.llm_runtime import SeedMockLLM
from tests.flows.agent_skills_harness import (
    load_skills,
    text_response,
    tool_call,
    tool_json,
    tool_rows,
)
from tests.sandbox.evidence import observe
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_create_flow,
    flows_api_delete_flow,
    flows_api_get_flow,
    flows_chat_send_message,
    flows_chat_wait_reply,
    flows_dataflow_broken_payload,
    flows_e2e_open_lara_chat,
    flows_graph_payload,
    flows_open_editor,
    flows_publish_editor,
    flows_reveal_activity,
    open_current_lara_chat,
)
from tests.ui.e2e.lara_e2e_helpers import LARA_CHAT as _CHAT
from tests.ui.e2e.lara_e2e_helpers import LaraChat, check_reply, decide_tools
from tests.ui.e2e.lara_e2e_helpers import chat as chat
from tests.ui.e2e.stock_e2e_helpers import stock_rest
from tests.ui.e2e.wiki_e2e_helpers import (
    wiki_api_create_page,
    wiki_e2e_open_page,
    wiki_e2e_open_with_namespace,
)
from tests.ui.e2e.worktracker_e2e_helpers import (
    worktracker_api_create_board,
    worktracker_api_create_work_item,
    worktracker_api_get_work_item,
    worktracker_open_task_page,
)
from tests.ui.harness import AppUI

pytestmark = [pytest.mark.asyncio, pytest.mark.e2e, pytest.mark.usefixtures("taskiq_worker", "flows_service")]

@pytest.mark.parametrize(("skills", "names", "question", "answer"), [
    pytest.param(
        ("wiki-platform", "wiki-pages"), ("wiki_list_namespaces", "wiki_list_tree", "wiki_list_deleted"),
        "Проверь, доступны ли мои страницы и корзина Wiki.", "Проверила доступ к страницам Wiki и корзине.", id="wiki",
    ),
    pytest.param(
        ("documents-platform", "documents-catalog", "document-workspace"),
        ("documents_list_catalog", "documents_list_deleted"),
        "Проверь доступ к папкам документов и корзине.", "Проверила список документов и корзину.", id="documents",
    ),
    pytest.param(
        ("sync-platform", "sync-channels"), ("sync_list_channels",),
        "Можешь прочитать список каналов?", "Список каналов доступен.", id="sync",
    ),
    pytest.param(
        ("business-services", "warehouse-operations"),
        ("stock_products_list", "stock_locations_list", "stock_quants_list"),
        "Проверь, доступны ли товары, места хранения и остатки.", "Проверила три раздела склада.", id="stock",
    ),
    pytest.param(
        ("business-services", "warehouse-operations"),
        ("stock_transfers_list", "stock_valuation_layers_list", "stock_warehouse_pulse"),
        "Проверь перемещения, оценку запасов и сводку склада.", "Проверила данные для складского отчёта.", id="reports",
    ),
    pytest.param(
        ("networkle", "networkle-entities", "networkle-graph"),
        ("networkle_list_entity_types", "networkle_list_relationship_types", "networkle_list_activity_tasks"),
        "Проверь справочники и связанные задачи.", "Проверила типы карточек, связи и задачи.", id="networkle",
    ),
    pytest.param(
        ("networkle", "networkle-ops"), ("networkle_list_suggests", "networkle_knowledge_import_status"),
        "Проверь рекомендации и состояние импорта.", "Проверила рекомендации и импорт.", id="import",
    ),
    pytest.param(
        ("worktracker-platform", "work-boards", "work-queues"), ("work_board_list", "work_queue_list"),
        "Можешь открыть доски и очереди?", "Проверила списки досок и очередей.", id="boards",
    ),
    pytest.param(
        ("worktracker-platform", "work-tracking", "work-items"),
        ("work_item_list", "work_item_list_mine", "work_item_mine_summary", "list_scheduled_tasks"),
        "Проверь мои задачи и расписание.", "Проверила список задач и запланированные запуски.", id="work",
    ),
    pytest.param(
        ("business-services", "company-files", "mail-workspace"), ("list_files", "mail_list_bindings"),
        "Проверь доступ к файлам и список почтовых ящиков.", "Проверила файлы и подключения почты.", id="files",
    ),
    pytest.param(
        ("worktracker-platform", "work-tracking", "team-directory"), ("team_list_members", "team_resolve_user"),
        "Можешь проверить список и поиск сотрудников?", "Список и поиск по команде доступны.", id="team",
    ),
    pytest.param(
        ("docs-knowledge",), ("docs_search", "docs_prepare_context"),
        "Проверь поиск справки по нодам и подготовь контекст.", "Проверила поиск и подготовку контекста.", id="docs",
    ),
    pytest.param(
        ("documents-platform", "knowledge-rag"), ("rag_create_namespace", "rag_add_text", "rag_search"),
        "Создай тестовую базу знаний о доставке и проверь поиск.", "Добавила данные и проверила поиск.", id="rag",
    ),
    pytest.param(
        ("business-services", "company-data"), ("calculator",),
        "Сколько будет шесть умножить на семь?", "Получилось 42.", id="calculation",
    ),
    pytest.param(
        ("wiki-platform", "wiki-pages", "wiki-discovery"), ("wiki_parse_markdown", "wiki_search"),
        "Проверь разметку и найди инструкцию в Wiki.", "Проверила разметку и поиск по Wiki.", id="markdown",
    ),
    pytest.param(
        ("networkle", "networkle-entities", "networkle-notes"),
        ("networkle_search_entities", "networkle_list_notes"),
        "Проверь поиск по карточкам и доступ к заметкам.", "Проверила поиск и список заметок.", id="notes",
    ),
    pytest.param(
        ("business-services", "company-files"), ("glob_files", "grep_files"),
        "Найди отчёты Markdown и упоминания склада.", "Проверила названия и содержимое файлов.", id="findfiles",
    ),
    pytest.param(
        ("platform-workspace", "agent-planning"), ("agent_plan_write", "agent_plan_get"),
        "Запиши в план проверку отчёта и покажи текущий шаг.", "Текущий шаг — проверить отчёт.", id="plan",
    ),
])
@pytest.mark.timeout(120)
async def test_lara_shows_service_actions(
    skills: tuple[str, ...], names: tuple[str, ...], question: str, answer: str, unique_id: str,
    auth_headers_system: dict[str, str], stock_ui: AppUI,
    flows_ui: AppUI, ui_page_system: Page, mock_llm_redis: SeedMockLLM, tmp_path: Path, request: pytest.FixtureRequest,
) -> None:
    page = ui_page_system
    args: dict[str, JsonObject] = {
        "team_resolve_user": {"query": "owner"},
        "networkle_list_notes": {"date_from": "2026-01-01", "date_to": "2026-01-02"},
        "calculator": {"expression": "6*7"},
        "wiki_parse_markdown": {"markdown": "# Инструкция"},
        "wiki_search": {"query": "Инструкция", "mode": "lexical"},
        "networkle_search_entities": {"query": "Склад"},
        "glob_files": {"pattern": "Отчёт*.md"},
        "grep_files": {"pattern": "склад", "company": True, "glob": "Отчёт*.md"},
    }
    if "docs_search" in names:
        with service_client_asgi_auth_context(auth_headers_system):
            _ = await RagClient(ServiceClient()).create_namespace(DOCS_RAG_NAMESPACE_ID, DOCS_RAG_NAMESPACE_DESCRIPTION)
        args["docs_search"] = args["docs_prepare_context"] = {"query": "Нода кода", "language": "ru", "limit": 3}
    if "rag_create_namespace" in names:
        namespace = f"delivery_{unique_id}"
        args["rag_create_namespace"] = {"name": namespace, "description": "Условия доставки"}
        args["rag_add_text"] = {"namespace_id": namespace, "collection_id": "orders",
                                "text": "Доставка заказа занимает два дня.", "document_name": "Доставка.txt"}
        args["rag_search"] = {"namespace_id": namespace, "collection_id": "orders", "query": "Доставка", "limit": 3}
    if "stock_warehouse_pulse" in names:
        await stock_ui.open(page)
        warehouse = require_json_object(cast(object, await stock_rest(
            page, "POST", "/warehouses", {"code": f"WH{unique_id[:8]}", "name": f"Склад {unique_id[:8]}"},
        )))
        args["stock_warehouse_pulse"] = {"warehouse_id": warehouse["warehouse_id"]}
    if "agent_plan_write" in names:
        args["agent_plan_write"] = {"steps": [{"id": "1", "title": "Проверить отчёт", "status": "in_progress"}]}
    await flows_e2e_open_lara_chat(page, flows_ui)
    chat = page.locator(_CHAT)
    agent = LaraChat(page, mock_llm_redis, tmp_path, request)
    commands = {name: args.get(name, {}) for name in names}
    receipts = await agent.send(skills, question, answer, (), commands, capture=f"drawer-{names[0]}")
    if "agent_plan_get" in names:
        written = tool_json(receipts["agent_plan_write"].result)
        plan = tool_json(receipts["agent_plan_get"].result)
        assert plan["agent_plan_id"] == written["agent_plan_id"]
        assert require_json_object(plan["plan"])["steps"] == [
            {"step_id": "1", "title": "Проверить отчёт", "status": "in_progress"},
        ]
        await expect(chat.locator("platform-agent-plan").last).to_contain_text("Проверить отчёт")
    if "rag_search" in names:
        key = tool_json(receipts["rag_add_text"].result)["document_id"]
        space = args["rag_add_text"]["namespace_id"]
        assert isinstance(key, str) and isinstance(space, str)
        with service_client_asgi_auth_context(auth_headers_system):
            documents = await RagClient(ServiceClient()).list_documents(space)
        assert any(doc.document_id == key and doc.namespace == space for doc in documents)
        hits = tool_rows(tool_json(receipts["rag_search"].result)["results"])
        assert any("Доставка заказа занимает два дня" in str(row["content"]) for row in hits)


@pytest.mark.timeout(120)
@pytest.mark.parametrize("decision", ["publish", "undo", "reject"])
async def test_lara_agent_draft(
    flows_ui: AppUI, ui_page_system: Page, mock_llm_redis: SeedMockLLM,
    auth_token_system: str, unique_id: str, tmp_path: Path, request: pytest.FixtureRequest, decision: str,
) -> None:
    page = ui_page_system
    original, draft, proposed = "Продажи", "Отчёт за неделю", "Продажи за неделю"
    flow_id = f"rename_{unique_id}"
    graph = flows_graph_payload(flow_id, name=original, description="Сводка заказов")
    _ = await flows_api_create_flow(flows_ui.origin, auth_token_system, graph)

    async def verify_saved(expected: str) -> None:
        saved = require_json_object(await flows_api_get_flow(flows_ui.origin, auth_token_system, flow_id))
        assert saved["name"] == expected and saved["description"] == "Сводка заказов"
        assert set(require_json_object(saved["nodes"])) == {"start", "end"}

    try:
        await flows_open_editor(page, flows_ui, flow_id)
        header = page.locator("flows-editor-header")
        name = header.locator(".flow-name-field")
        await name.locator("input").fill(draft)
        await name.locator("input").press("Tab")
        await expect(header.locator('.status-badge[data-status="dirty"]')).to_be_visible()
        await header.get_by_role("button", name=re.compile(r"\bLara\b")).click()
        answer = "Имя обновлено в черновике." if decision != "reject" else "Оставила ваше название."
        await mock_llm_redis([
            *load_skills("flows-platform", "flows-editor"),
            tool_call("flows_read_context", flow_id=flow_id, branch_id="base", node_id=None),
            tool_call("flows_patch_flow", flow_id=flow_id, mode="propose", patch_json='{"name":"Продажи за неделю"}',
                      idempotency_key=None, pending_action_id=None),
            text_response(answer),
        ])
        await flows_chat_send_message(page, "Переименуй агента в «Продажи за неделю».", chat_selector=_CHAT)
        review = header.locator("platform-draft-review[active]")
        await expect(review).to_be_visible(timeout=45_000)
        await expect(review.locator("del")).to_have_text(draft)
        await expect(review.locator("ins")).to_have_text(proposed)
        assert not await review.evaluate("el => el.scrollWidth > el.clientWidth + 1")
        await expect(name).to_have_js_property("value", draft)
        await expect(page.locator("platform-confirm-modal[open]")).to_have_count(0)
        await verify_saved(original)
        for action in ("apply", "reject"):
            await expect(review.locator(f'[data-action="{action}"] button')).to_be_in_viewport(ratio=0.99)
        if decision == "publish":
            _ = await page.screenshot(path=tmp_path / "graph-name-review.png", animations="disabled")
        choice = "reject" if decision == "reject" else "apply"
        await review.locator(f'[data-action="{choice}"] button').click()
        await expect(review).to_have_count(0)
        await expect(page.locator("flow-ui-drawer[open]")).to_have_count(0)
        await header.get_by_role("button", name=re.compile(r"\bLara\b")).click()
        _ = await flows_chat_wait_reply(page.locator(_CHAT), answer, timeout=30_000)
        await verify_saved(original)
        feedback = header.locator(".draft-feedback")
        changed = header.locator(".flow-name-field[data-lara-change]")
        if decision != "reject":
            await expect(changed).to_have_js_property("value", proposed)
            await expect(changed).to_have_css("outline-style", "solid")
            await expect(feedback.get_by_role("button")).to_be_in_viewport(ratio=0.99)
            if decision == "undo":
                await feedback.get_by_role("button").click()
            else:
                _ = await check_reply(page, ("flows_read_context", "flows_patch_flow"), answer,
                                      tmp_path / "drawer-live-title.png", request)
                _ = await page.screenshot(path=tmp_path / "graph-name-applied.png", animations="disabled")
        expected = proposed if decision == "publish" else draft
        await expect(name).to_have_js_property("value", expected)
        if decision != "publish":
            await expect(changed).to_have_count(0)
            await expect(feedback).to_have_count(0)
            _ = await page.screenshot(path=tmp_path / f"graph-name-{decision}.png", animations="disabled")
        await expect(header.locator('.status-badge[data-status="dirty"]')).to_be_visible()
        await flows_publish_editor(page)
        await verify_saved(expected)
        await flows_open_editor(page, flows_ui, flow_id)
        await expect(name).to_have_js_property("value", expected)
        await expect(changed).to_have_count(0)
        await expect(feedback).to_have_count(0)
        _ = await header.screenshot(path=tmp_path / f"graph-name-{decision}-saved.png", animations="disabled")
    finally:
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)


@pytest.mark.timeout(120)
async def test_lara_follows_live_selection(
    flows_ui: AppUI, ui_page_system: Page, mock_llm_redis: SeedMockLLM,
    auth_token_system: str, unique_id: str, tmp_path: Path, request: pytest.FixtureRequest,
) -> None:
    """Check that the node Lara picked and its neighbour are visibly marked on the canvas."""
    page = ui_page_system
    flow_id = f"wiring_{unique_id}"
    target = {"flow_id": flow_id, "branch_id": "base"}
    graph = flows_dataflow_broken_payload(flow_id)
    _ = await flows_api_create_flow(flows_ui.origin, auth_token_system, graph)
    try:
        await flows_open_editor(page, flows_ui, flow_id)
        await page.locator("flows-editor-header").get_by_role("button", name=re.compile(r"\bLara\b")).click()
        answer = "Выделила блок кода и связанную с ним ноду."
        calls = [
            tool_call("flows_list_nodes", **target),
            tool_call("flows_read_context", **target),
            tool_call("flows_editor_focus_node", node_id="code_1"),
            tool_call("flows_editor_highlight_dataflow", node_id="code_1"),
            tool_call("flows_editor_get_selection"),
        ]
        await mock_llm_redis([*load_skills("flows-platform", "flows-editor"), *calls, text_response(answer)])
        await flows_chat_send_message(page, "Покажи код на схеме и выдели его связи", chat_selector=_CHAT)
        _ = await flows_chat_wait_reply(page.locator(_CHAT), answer, timeout=60_000)
        names = tuple(str(call["tool"]) for call in calls if isinstance(call, dict))
        assert len(names) == len(calls)
        _ = await check_reply(page, names, answer, tmp_path / "drawer-flows_list_nodes.png", request)
        canvas = page.locator("flows-flow-canvas")
        _ = await page.screenshot(path=tmp_path / "graph-selection.png", animations="disabled")
        for key in ("code_1", "llm_1"):
            node = canvas.locator(f'g.node[data-multi-selected][data-node-id="{key}"]')
            await expect(node).to_be_in_viewport(ratio=0.95)
            await node.locator(".node-card-main").hover(trial=True, timeout=5_000)
        await expect(canvas.locator(".edge-group path.edge[data-selected]")).to_have_count(1)
    finally:
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)


@pytest.mark.timeout(100)
async def test_lara_stops_after_wiki_rename(
    chat: LaraChat, wiki_ui: AppUI, auth_token_system: str, wiki_client_http: AsyncClient,
    auth_headers_system: dict[str, str], tmp_path: Path,
) -> None:
    """The service changes the page while an old delete decision is still on screen."""
    original, renamed = "Устаревший текст", "Актуальная инструкция"
    key = await wiki_api_create_page(
        wiki_ui.origin, auth_token_system, namespace="default", title=original, markdown="Сохранить",
    )
    path = f"/wiki/api/v1/pages/{key}"
    headers = {**auth_headers_system, "X-Platform-Namespace": "default"}
    answer = "Страница изменилась. Удаление отменено."
    await chat.seed([
        *load_skills("wiki-platform", "wiki-pages"), tool_call("wiki_delete_page", wiki_page_id=key),
        text_response(answer),
    ])
    await flows_chat_send_message(chat.page, "Перемести старую инструкцию в корзину.", chat_selector=_CHAT)
    drawer = chat.page.locator(_CHAT)
    preview = drawer.locator('[data-review="wiki_delete_page"]')
    await expect(preview.locator('mark[data-target="wiki_page_id"]')).to_have_text(original, timeout=25_000)
    await expect(preview.locator("details dd")).to_have_text(key)
    _ = await drawer.screenshot(path=tmp_path / "graph-wiki-before-rename.png", animations="disabled")
    update = await wiki_client_http.put(
        path + "/content", headers=headers, json={"title": renamed, "markdown": "Сохранить", "create_revision": True},
    )
    assert update.status_code == 200
    await drawer.locator('[data-choice="accept"]').click()
    _ = await flows_chat_wait_reply(drawer, answer, timeout=60_000)
    task = drawer.locator("article.task").last
    cancelled = task.locator('.fu-chip[data-kind="tool"][data-status="cancelled"]')
    await expect(cancelled).to_have_count(1)
    await flows_reveal_activity(cancelled, timeout=10_000)
    await expect(cancelled).to_be_visible()
    saved = await wiki_client_http.get(path, headers=headers)
    assert saved.status_code == 200
    record = cast(dict[str, dict[str, str]], saved.json())
    assert record["page"]["title"] == renamed
    _ = await drawer.screenshot(path=tmp_path / "graph-wiki-cancelled.png", animations="disabled")


@pytest.mark.timeout(140)
@pytest.mark.usefixtures("flows_ui")
async def test_lara_wiki_saved_text(
    wiki_ui: AppUI, ui_page_system: Page, mock_llm_redis: SeedMockLLM,
    auth_token_system: str, unique_id: str, tmp_path: Path, request: pytest.FixtureRequest, frontend_di: FrontendDi,
) -> None:
    page = ui_page_system
    namespace = await wiki_e2e_open_with_namespace(wiki_ui, page, unique_id, suffix="lara", di=frontend_di)
    page_id = await wiki_api_create_page(
        wiki_ui.origin, auth_token_system, namespace=namespace, title="Проверка заказа", markdown="Сверить количество.",
    )
    await wiki_e2e_open_page(page, wiki_ui.origin, page_id)
    body = page.locator("wiki-page-view .pm-editor")
    await expect(body).to_contain_text("Сверить количество.")
    await open_current_lara_chat(page)
    names = ("wiki_get_page", "wiki_get_markdown", "wiki_update_markdown", "wiki_list_revisions", "wiki_list_comments")
    updated = "Сверить количество и адрес доставки."
    answer = "В инструкцию добавлена проверка адреса."
    calls = [
        tool_call(name, wiki_page_id=page_id, markdown=updated, create_revision=True)
        if name == "wiki_update_markdown" else tool_call(name, wiki_page_id=page_id)
        for name in names
    ]
    await mock_llm_redis([*load_skills("wiki-platform", "wiki-pages"), *calls, text_response(answer)])
    async with page.expect_request(lambda req: req.method == "POST" and req.url.endswith("/flows/api/v1/lara")) as outgoing:
        await flows_chat_send_message(page, "Добавь проверку адреса в инструкцию и проверь версии и комментарии.", chat_selector=_CHAT)
    assert await (await outgoing.value).header_value("X-Platform-Namespace") == namespace
    async def before_write(_: str) -> None:
        await expect(body).to_have_text("Сверить количество.")
        await expect(body.locator("[data-remote-change]")).to_have_count(0)

    await decide_tools(
        page, _CHAT, ["wiki_update_markdown"], tmp_path, request, accept=True, check=before_write,
        targets={"wiki_update_markdown": {"wiki_page_id": "Проверка заказа"}},
    )
    _ = await flows_chat_wait_reply(page.locator(_CHAT), answer, timeout=60_000)
    _ = await check_reply(page, names, answer, tmp_path / "drawer-wiki_get_page.png", request)
    marked = body.locator('[data-remote-change="updated"]')
    await expect(marked).to_have_text(updated, timeout=15_000)
    await expect(marked).to_be_in_viewport()
    await expect(marked).not_to_have_css("background-color", "rgba(0, 0, 0, 0)")
    _ = await page.screenshot(path=tmp_path / "graph-wiki-live.png", animations="disabled")
    await wiki_e2e_open_page(page, wiki_ui.origin, page_id)
    await expect(marked).to_have_count(0)
    await expect(body).to_contain_text(updated, timeout=15_000)
    _ = await page.screenshot(path=tmp_path / "graph-wiki.png", animations="disabled")
    await page.locator("[data-wiki-edited-by]").click()
    panel = page.locator("wiki-page-panel")
    revision = panel.locator("[data-wiki-revision]").first
    await expect(revision).to_be_visible(timeout=10_000)
    await expect(revision.locator("platform-user-chip")).to_have_js_property("interactive", False)
    await revision.click(timeout=5_000)
    await expect(panel.locator(".revision-preview")).to_contain_text("Сверить количество.")
    _ = await page.screenshot(path=tmp_path / "graph-wiki-history.png", animations="disabled")
    await panel.locator("[data-wiki-revision-restore]").click()
    await page.locator("platform-confirm-modal .btn-primary").click()
    await expect(body).to_have_text("Сверить количество.", timeout=15_000)
    await wiki_e2e_open_page(page, wiki_ui.origin, page_id)
    await expect(body).to_have_text("Сверить количество.")
    _ = await page.screenshot(path=tmp_path / "graph-wiki-restored.png", animations="disabled")


@pytest.mark.timeout(120)
async def test_lara_question_continues_same_chat(
    flows_ui: AppUI, ui_page_system: Page, mock_llm_redis: SeedMockLLM, tmp_path: Path, request: pytest.FixtureRequest,
) -> None:
    page = ui_page_system
    await flows_e2e_open_lara_chat(page, flows_ui)
    chat = page.locator(_CHAT)
    prompt, question, reply = "Составь план отчёта", "За какой месяц?", "За май"
    answer = "В плане за май будут продажи, расходы и остатки."
    await mock_llm_redis([tool_call("ask_user", question=question), text_response(answer)])
    await flows_chat_send_message(page, prompt, chat_selector=_CHAT)
    _ = await flows_chat_wait_reply(chat, question, timeout=30_000)
    await flows_chat_send_message(page, reply, chat_selector=_CHAT)
    _ = await flows_chat_wait_reply(chat, answer, timeout=30_000)
    await expect(chat.locator(".typing")).to_have_count(0, timeout=20_000)
    feed = chat.locator(".task-feed")
    await expect(feed).not_to_contain_text("ask_user")
    for line in (prompt, question, reply, answer):
        await expect(feed.get_by_text(line, exact=True)).to_have_count(1)
    _ = await chat.screenshot(path=tmp_path / "drawer-ask_user.png", animations="disabled")
    observe(request, "browser", "ask_user", "drawer-ask_user")


@pytest.mark.timeout(150)
@pytest.mark.usefixtures("flows_ui")
async def test_lara_task_changes_reach_worktracker(
    worktracker_ui: AppUI, ui_page_system: Page, mock_llm_redis: SeedMockLLM,
    auth_token_system: str, unique_id: str, tmp_path: Path, request: pytest.FixtureRequest,
) -> None:
    page = ui_page_system
    origin = worktracker_ui.origin
    board = require_json_object(await worktracker_api_create_board(origin, auth_token_system, name=f"Поставки {unique_id}"))
    task = require_json_object(await worktracker_api_create_work_item(origin, auth_token_system, {
        "title": "Сверить остатки", "kind": "generic", "board_id": board["board_id"], "board_column_id": "todo",
    }))
    key = task["work_item_id"]
    assert isinstance(key, str)
    editor = await worktracker_open_task_page(page, worktracker_ui, key)
    content = editor.locator("worktracker-detail-content")
    original = "Сверить остатки"
    await expect(content).to_have_attribute("title-draft", original)
    await open_current_lara_chat(page)
    title = "Сверить остатки и сроки доставки"
    comment = "Проверить накладные за май."
    answer = "Обновила название задачи и добавила комментарий."
    names = ("work_item_get", "work_item_update", "work_item_add_comment", "work_item_list_comments")
    agent = LaraChat(page, mock_llm_redis, tmp_path, request, targets={
        "work_item_update": {"work_item_id": original},
        "work_item_add_comment": {"work_item_id": original},
    })

    async def verify(action: str) -> None:
        current = require_json_object(await worktracker_api_get_work_item(origin, auth_token_system, key))
        expected = original if action == "work_item_update" else title
        if action == "work_item_update":
            agent.targets["work_item_add_comment"] = {"work_item_id": title}
        assert current["title"] == expected
        await expect(content).to_have_attribute("title-draft", expected)
        await expect(editor.get_by_text(comment, exact=True)).to_have_count(0)

    agent.before_accept = verify
    _ = await agent.send(
        ("worktracker-platform", "work-tracking", "work-items"),
        "Добавь в название задачи сроки доставки и оставь комментарий про накладные за май.",
        answer, (), {
            names[0]: {"work_item_id": key},
            names[1]: {"work_item_id": key, "title": title},
            names[2]: {"work_item_id": key, "text": comment},
            names[3]: {"work_item_id": key},
        }, capture="drawer-work_item_get",
    )
    saved = require_json_object(await worktracker_api_get_work_item(origin, auth_token_system, key))
    assert saved["title"] == title
    await expect(content).to_have_attribute("title-draft", title)
    heading = content.locator("platform-field[heading]")
    added = editor.locator(".wt-comment-text[data-remote-change]").filter(has_text=comment)
    restore = content.locator("[data-restore-title]")
    await expect(restore.get_by_role("button", name="Вернуть название")).to_be_visible()
    for target in (heading, added, restore):
        await expect(target).to_be_in_viewport(timeout=15_000)
    assert await added.text_content() == comment
    await added.click(trial=True, timeout=5_000)
    await restore.click(trial=True, timeout=5_000)
    for target in (heading, added):
        await expect(target).not_to_have_css("background-color", "rgba(0, 0, 0, 0)")
    _ = await page.screenshot(path=tmp_path / "graph-work-live.png", animations="disabled")
    # Keep the originating view and its undo action alive while verifying the committed version.
    other = await page.context.new_page()
    try:
        reopened = await worktracker_open_task_page(other, worktracker_ui, key)
        await expect(reopened.locator("worktracker-detail-content")).to_have_attribute("title-draft", title)
        await expect(reopened.get_by_text(comment, exact=True)).to_have_count(1)
        await expect(reopened.locator("[data-restore-title]")).to_have_count(0)
        _ = await other.screenshot(path=tmp_path / "graph-work.png", animations="disabled")
    finally:
        await other.close()
    await restore.click(timeout=5_000)
    await expect(content).to_have_attribute("title-draft", original, timeout=10_000)
    await expect(restore).to_have_count(0)
    _ = await worktracker_open_task_page(page, worktracker_ui, key)
    await expect(content).to_have_attribute("title-draft", original)
    await expect(editor.get_by_text(comment, exact=True)).to_have_count(1)
    _ = await page.screenshot(path=tmp_path / "graph-work-restored.png", animations="disabled")
