"""Lara from the shared launcher. Only the model's choice of calls is scripted."""

import re
from pathlib import Path
from typing import cast

import pytest
from playwright.async_api import Page, expect

from apps.frontend.di import FrontendDi
from core.clients.rag_client import RagClient
from core.clients.service_client import ServiceClient
from core.docs.assistant import DOCS_RAG_NAMESPACE_DESCRIPTION, DOCS_RAG_NAMESPACE_ID
from core.types import JsonObject, require_json_object
from tests.fixtures.auth import service_client_asgi_auth_context
from tests.fixtures.llm_runtime import SeedMockLLM
from tests.flows.agent_skills_harness import load_skills, text_response, tool_call
from tests.sandbox.evidence import observe
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_create_flow,
    flows_api_delete_flow,
    flows_chat_send_message,
    flows_chat_wait_reply,
    flows_dataflow_broken_payload,
    flows_e2e_open_lara_chat,
    flows_open_editor,
    open_current_lara_chat,
)
from tests.ui.e2e.lara_e2e_helpers import LARA_CHAT as _CHAT
from tests.ui.e2e.lara_e2e_helpers import check_reply, decide_tools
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
    calls = [tool_call(name, **args.get(name, {})) for name in names]
    await mock_llm_redis([*load_skills(*skills), *calls, text_response(answer)])
    await flows_chat_send_message(page, question, chat_selector=_CHAT)
    chat = page.locator(_CHAT)
    _ = await flows_chat_wait_reply(chat, answer, timeout=50_000)
    _ = await check_reply(page, names, answer, tmp_path / f"drawer-{names[0]}.png", request)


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


@pytest.mark.timeout(140)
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
    await decide_tools(page, _CHAT, ["wiki_update_markdown"], tmp_path, request, accept=True)
    _ = await flows_chat_wait_reply(page.locator(_CHAT), answer, timeout=60_000)
    _ = await check_reply(page, names, answer, tmp_path / "drawer-wiki_get_page.png", request)
    await wiki_e2e_open_page(page, wiki_ui.origin, page_id)
    await expect(body).to_contain_text(updated, timeout=15_000)
    _ = await page.screenshot(path=tmp_path / "graph-wiki.png", animations="disabled")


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
async def test_lara_task_changes_reach_worktracker(
    flows_ui: AppUI, worktracker_ui: AppUI, ui_page_system: Page, mock_llm_redis: SeedMockLLM,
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
    await flows_e2e_open_lara_chat(page, flows_ui)
    title = "Сверить остатки и сроки доставки"
    comment = "Проверить накладные за май."
    answer = "Обновила название задачи и добавила комментарий."
    names = ("work_item_get", "work_item_update", "work_item_add_comment", "work_item_list_comments")
    await mock_llm_redis([
        *load_skills("worktracker-platform", "work-tracking", "work-items"),
        tool_call(names[0], work_item_id=key),
        tool_call(names[1], work_item_id=key, title=title),
        tool_call(names[2], work_item_id=key, text=comment),
        tool_call(names[3], work_item_id=key),
        text_response(answer),
    ])
    await flows_chat_send_message(page, "Добавь в название задачи сроки доставки и оставь комментарий про накладные за май.",
                                  chat_selector=_CHAT)
    _ = await flows_chat_wait_reply(page.locator(_CHAT), answer, timeout=60_000)
    _ = await check_reply(page, names, answer, tmp_path / "drawer-work_item_get.png", request)
    saved = require_json_object(await worktracker_api_get_work_item(origin, auth_token_system, key))
    assert saved["title"] == title
    editor = await worktracker_open_task_page(page, worktracker_ui, key)
    await expect(editor.locator("worktracker-detail-content")).to_have_attribute("title-draft", title)
    await expect(editor.get_by_text(comment, exact=True).first).to_be_visible(timeout=15_000)
    _ = await page.screenshot(path=tmp_path / "graph-work.png", animations="disabled")
