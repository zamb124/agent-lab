"""Operations requiring an explicitly configured agent. Never give these grants to default Lara."""

import json
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import uuid4

import pytest
from httpx2 import AsyncClient
from playwright.async_api import Page, expect

from apps.flows.di import FlowsDi
from apps.flows.src.models.a2a_projection import A2ATaskProjection
from core.mail.models import MailboxBinding
from core.models.identity_models import Company, User
from core.types import JsonObject, require_json_object
from tests.capabilities.requests_factory import assert_meeting_schedule, meeting_window
from tests.core.mail.accounts import connect_greenmail
from tests.core.mail.greenmail import (
    GREENMAIL_IMAP_HOST,
    GREENMAIL_IMAP_PORT,
    GREENMAIL_MAIL_DOMAIN,
    GREENMAIL_SMTP_HOST,
    GREENMAIL_SMTP_PORT,
    greenmail_create_user,
)
from tests.fixtures.auth import Principal
from tests.fixtures.llm_runtime import SeedMockLLM
from tests.flows.agent_skills_harness import employee_context, text_response, tool_rows
from tests.networkle.memory_test_helpers import (
    SUBJECT,
    ensure_memory_namespace,
    memory_json,
    upload_evidence,
)
from tests.office.access_helpers import create_private_catalog
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_create_flow,
    flows_api_delete_flow,
    flows_chat_session_url,
    flows_chat_wait_ready,
    flows_e2e_open_lara_chat,
    flows_llm_payload,
    flows_open_chat_page,
)
from tests.ui.e2e.lara_e2e_helpers import LARA_CHAT, LaraChat
from tests.ui.e2e.lara_e2e_helpers import colleague as colleague
from tests.ui.e2e_worker import ui_e2e_company_id, ui_e2e_owner_user_id
from tests.ui.harness import AppUI, ui_wait_ws_open

pytestmark = [pytest.mark.asyncio, pytest.mark.e2e, pytest.mark.timeout(200),
              pytest.mark.usefixtures("taskiq_worker", "flows_service")]

_CHAT = "flows-chat-page platform-flow-ui"


@pytest.fixture
async def agent(
    request: pytest.FixtureRequest, unique_id: str, flows_ui: AppUI, ui_page_system: Page,
    mock_llm_redis: SeedMockLLM, auth_token_system: str, tmp_path: Path,
) -> AsyncIterator[LaraChat]:
    grants = request.param
    assert isinstance(grants, str)
    flow_id = f"builtin_{unique_id}"
    graph = flows_llm_payload(flow_id, name="Помощник отдела", prompt="Следуй запросам пользователя.",
                              tools=[{"tool_id": name} for name in grants.split()])
    if "state_set" in grants.split():
        graph["interface"] = {
            "start_page_id": "main",
            "pages": [{"page_id": "main", "blocks": [
                {"type": "text", "block_id": "amount", "markdown": "Сумма заказа · {?order.total}"},
                {"type": "conversation", "block_id": "conversation"},
            ]}],
        }
    if "ui_navigate" in grants.split():
        graph["interface"] = {
            "start_page_id": "main",
            "pages": [
                {"page_id": "main", "blocks": [{"type": "conversation", "block_id": "conversation"}]},
                {"page_id": "details", "blocks": [
                    {"type": "text", "block_id": "label", "markdown": "Сведения о поставке"},
                    {"type": "conversation", "block_id": "dialogue"},
                ]},
            ],
        }
    _ = await flows_api_create_flow(flows_ui.origin, auth_token_system, graph)
    try:
        await flows_open_chat_page(ui_page_system, flows_ui, flow_id)
        await flows_chat_wait_ready(ui_page_system)
        yield LaraChat(ui_page_system, mock_llm_redis, tmp_path, request, selector=_CHAT)
    finally:
        _ = await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)


@pytest.mark.parametrize("agent", [pytest.param(
    "tables_create tables_list tables_schema tables_insert tables_query tables_update tables_delete_rows delete_file", id="rows",
)], indirect=True)
async def test_builtin_table(agent: LaraChat, unique_id: str) -> None:
    viewer = await agent.page.context.new_page()
    try:
        await _table_journey(agent, unique_id, viewer)
    finally:
        await viewer.close()


async def _table_journey(agent: LaraChat, unique_id: str, viewer: Page) -> None:
    created = await agent(
        (), "Создай таблицу с колонкой товара.", "Подготовила таблицу товаров.",
        tables_create={"name": f"sales_{unique_id}", "scope": "flow_session", "table_name": "data",
                       "columns": [{"name": "product", "column_type": "text"}]},
    )
    ref: JsonObject = {"file_id": created["tables_create"]["file_id"]}
    table: JsonObject = {**ref, "table_name": "data"}
    query: JsonObject = {**ref, "sql": "SELECT product FROM data"}
    file_id = ref["file_id"]
    assert isinstance(file_id, str)
    link = f'a.fu-file[data-file-id="{file_id}"]'
    card = agent.page.locator(link).first
    await expect(card).to_contain_text(f"sales_{unique_id}")
    await expect(agent.page.locator("article.task").last.locator(".cards")).to_have_attribute("data-remote-change", "")
    await expect(card).to_be_in_viewport()
    await agent.check_session_file(file_id, "table")
    url = await flows_chat_session_url(agent.page)
    grid = viewer.locator("platform-data-table-host")
    rows = grid.locator("tbody tr")

    async def open_table() -> None:
        _ = await viewer.goto(url, wait_until="domcontentloaded")
        await flows_chat_wait_ready(viewer)
        await viewer.locator(link).first.click(timeout=15_000)
        await expect(grid.locator(".col-title").first).to_have_text("product", timeout=15_000)
        await expect(grid.locator(".status")).to_have_count(0)

    async def snapshot(step: str) -> None:
        _ = await viewer.screenshot(path=agent.folder / f"graph-table-{step}.png", animations="disabled")

    async def check_row(step: str, value: str) -> None:
        cell = rows.locator("td").nth(1)
        await expect(cell).to_have_text(value, timeout=15_000)
        await expect(rows).to_have_attribute("data-remote-change", "")
        if step != "insert":
            await expect(cell).to_have_attribute("data-remote-change", "")
        await expect(cell).to_be_in_viewport()
        await snapshot(step)
        await open_table()
        await expect(cell).to_have_text(value)
        await expect(rows).not_to_have_attribute("data-remote-change", "")
        await snapshot(step + "-saved")

    await open_table()
    await expect(rows).to_have_count(0)
    await snapshot("created")
    added = await agent(
        (), "Проверь схему и добавь в таблицу яблоко.", "Добавила строку и проверила её.",
        tables_list=ref, tables_schema=ref, tables_insert={**table, "rows": [{"product": "яблоко"}]}, tables_query=query,
    )
    assert added["tables_schema"] == created["tables_create"]["schema"]
    assert "data" in str(added["tables_list"]) and added["tables_query"]["rows"] == [["яблоко"]]
    assert "supplier" not in str(added["tables_schema"])
    await check_row("insert", "яблоко")
    extra = await agent(
        (), "Добавь колонку поставщика.", "Колонка добавлена.",
        tables_schema={**table, "columns": [{"name": "supplier", "column_type": "text"}]},
    )
    assert "supplier" in str(extra["tables_schema"])
    column = grid.locator('th[data-column="supplier"]')
    await expect(column).to_have_attribute("data-remote-change", "", timeout=15_000)
    await expect(column).to_be_in_viewport()
    await snapshot("column")
    await open_table()
    await expect(column).to_be_visible()
    await expect(column).not_to_have_attribute("data-remote-change", "")
    await snapshot("column-saved")
    schema = await agent((), "Сверь структуру таблицы.", "Поле поставщика есть.", tables_schema=ref)
    assert "supplier" in str(schema["tables_schema"])
    ids = added["tables_insert"]["row_ids"]
    assert isinstance(ids, list) and len(ids) == 1
    edited = await agent(
        (), "Замени яблоко на грушу.", "В таблице теперь груша.",
        tables_update={**table, "values": {"product": "груша"}, "row_id": ids[0]}, tables_query=query,
    )
    assert edited["tables_query"]["rows"] == [["груша"]]
    await check_row("updated", "груша")
    restored = await agent(
        (), "Верни исходный товар.", "В строке снова яблоко.",
        tables_update={**table, "values": {"product": "яблоко"}, "row_id": ids[0]}, tables_query=query,
    )
    assert restored["tables_query"]["rows"] == [["яблоко"]]
    await check_row("restored", "яблоко")
    removed = await agent(
        (), "Удали созданную строку.", "Проверила, что таблица пуста.",
        tables_delete_rows={**table, "row_ids": ids}, tables_query=query,
    )
    assert removed["tables_query"]["rows"] == []
    await expect(grid.locator("[data-list-removal]")).to_be_in_viewport(timeout=15_000)
    await expect(rows).to_have_count(0)
    await snapshot("removed")
    await open_table()
    await expect(rows).to_have_count(0)
    await expect(grid.locator("[data-list-removal]")).to_have_count(0)
    await snapshot("removed-saved")
    await viewer.get_by_role("button", name="Закрыть файл").click()
    await expect(grid).to_have_count(0)
    cleanup = await agent((), "Удали тестовый файл.", "Файл удалён.", delete_file=ref)
    assert cleanup["delete_file"]["deleted"] is True


@pytest.mark.parametrize("agent", [pytest.param("flows_create_assistant flows_revise_assistant flows_inspect flows_list flows_run_assistant", id="create")], indirect=True)
async def test_builtin_assistant(agent: LaraChat, flows_ui: AppUI, auth_token_system: str, unique_id: str) -> None:
    viewer = await agent.page.context.new_page()
    try:
        await _assistant_catalog(agent, flows_ui, auth_token_system, unique_id, viewer)
    finally:
        await viewer.close()


async def _assistant_catalog(
    agent: LaraChat, flows_ui: AppUI, auth_token_system: str, unique_id: str, viewer: Page,
) -> None:
    name = f"Доставка {unique_id}"
    original = "Проверь статус доставки."
    revision = "Уточни номер накладной."
    catalog = viewer.locator("flows-home-page .flow-grid")
    card = catalog.locator(".flow-card").filter(has_text=name)

    async def open_catalog() -> None:
        _ = await viewer.goto(f"{flows_ui.origin}/flows/", wait_until="domcontentloaded")
        await ui_wait_ws_open(viewer)
        await expect(catalog).to_be_visible(timeout=20_000)

    async def snapshot(stage: str) -> None:
        _ = await viewer.screenshot(path=agent.folder / f"graph-agent-{stage}.png", animations="disabled")

    async def check_card(stage: str, description: str) -> None:
        await expect(card.locator(".card-desc")).to_have_text(description, timeout=15_000)
        await expect(card).to_have_attribute("data-remote-change", "")
        await expect(card).to_be_in_viewport()
        await expect(card).not_to_have_css("box-shadow", "none")
        await snapshot(stage)
        await open_catalog()
        await expect(card.locator(".card-desc")).to_have_text(description)
        await expect(card).not_to_have_attribute("data-remote-change", "")
        await card.scroll_into_view_if_needed()
        await snapshot(stage + "-saved")

    await open_catalog()
    await expect(card).to_have_count(0)
    await expect(catalog.locator("[data-remote-change]")).to_have_count(0)
    created = await agent(
        (), "Создай помощника по срокам доставки и проверь список агентов.", "Добавила помощника по доставке.",
        flows_create_assistant={"name": name, "instructions": original}, flows_list={},
    )
    flow = created["flows_create_assistant"]
    key = flow["flow_id"]
    assert isinstance(key, str)
    try:
        await check_card("created", original)
        ref: JsonObject = {"flow_id": key, "version": flow["version"]}
        for action in ("flows_run_assistant", "flows_revise_assistant"):
            agent.targets[action] = {"flow_id": f"Доставка {unique_id}"}
        revised = await agent(
            (), "Проверь структуру и добавь вопрос про накладную.", "Инструкция обновлена.",
            flows_inspect=ref, flows_revise_assistant={**ref, "instructions": revision},
        )
        version = revised["flows_revise_assistant"]["version"]
        assert revised["flows_inspect"]["flow_id"] == key and version != ref["version"]
        await check_card("revised", revision)
        started = await agent(
            (), "Выполни обновлённого агента для проверки доставки.", "Проверочный запуск создан.",
            (text_response("Проверочный запуск создан."),),
            flows_run_assistant={"flow_id": key, "version": version, "message": "Отправлено?"},
        )
        task_id = started["flows_run_assistant"]["task_id"]
        assert isinstance(task_id, str) and started["flows_run_assistant"]["version"] == version
        assert await A2ATaskProjection.any_task_in_company(company_id=ui_e2e_company_id(), task_id=task_id)
        restored = await agent(
            (), "Верни исходную инструкцию помощника.", "Вернула исходную инструкцию.",
            flows_revise_assistant={"flow_id": key, "version": version, "instructions": original},
        )
        assert restored["flows_revise_assistant"]["version"] != version
        await check_card("restored", original)
    finally:
        _ = await flows_api_delete_flow(flows_ui.origin, auth_token_system, key)
    await expect(card).to_have_count(0, timeout=15_000)
    await open_catalog()
    await expect(card).to_have_count(0)
    await snapshot("removed-saved")


@pytest.mark.parametrize("agent", [pytest.param("calendar_list sandbox_codegen state_set", id="session")], indirect=True)
async def test_builtin_session(agent: LaraChat) -> None:
    result = await agent(
        (), "Проверь встречи, вычисли 6 × 7 на Python.",
        "Проверила встречи. Сумма заказа — 42.",
        calendar_list=meeting_window(),
        sandbox_codegen={"code": "async def run(args, state):\n    return {'amount': 6 * 7}", "language": "python"},
    )
    assert_meeting_schedule(result["calendar_list"])
    calculated = require_json_object(result["sandbox_codegen"]["result"])["amount"]
    assert calculated == 6 * 7
    changed = await agent(
        (), "Запиши сумму заказа в состояние.", "В состоянии заказа записано 42.",
        state_set={"path": "order.total", "value": calculated},
    )
    assert changed["state_set"] == {"path": "order.total", "value": 42}
    value = agent.page.locator(_CHAT).get_by_text("Сумма заказа · 42", exact=True).first
    await expect(value).to_be_visible(timeout=10_000)
    _ = await agent.page.screenshot(path=agent.folder / "graph-state.png", animations="disabled")


@pytest.mark.parametrize("agent", [pytest.param("reason final_answer finish", id="answer")], indirect=True)
async def test_builtin_conclusion(agent: LaraChat) -> None:
    answer = "В заказе семь позиций."
    result = await agent(
        (), "Зафиксируй итог проверки заказа.", answer,
        reason={"observation": "7", "analysis": "Итог сверки", "plan": "Записать итог", "next_action": "Ответить"},
        final_answer={"answer": answer, "justification": "Сверено", "confidence": 0.9}, finish={"answer": answer},
    )
    assert result["final_answer"]["answer"] == answer == result["finish"]["text"]


@pytest.mark.parametrize("agent", ["ui_navigate"], indirect=True)
async def test_builtin_navigation(agent: LaraChat) -> None:
    result = await agent((), "Открой сведения о поставке.", "Открыла страницу.", ui_navigate={"page_id": "details"})
    assert result["ui_navigate"]["page_id"] == "details"
    await expect(agent.page.locator(_CHAT).get_by_text("Сведения о поставке", exact=True)).to_be_visible()


@pytest.mark.parametrize("agent", [pytest.param(
    "mail_create_mailbox mail_add_member mail_list_members mail_remove_member mail_patch_binding", id="team",
)], indirect=True)
async def test_builtin_mailbox(agent: LaraChat, di: FlowsDi, unique_id: str, colleague: str) -> None:
    owner = await User.get(ui_e2e_owner_user_id())
    company = await Company.get(ui_e2e_company_id())
    assert owner is not None and company is not None
    with employee_context(owner, company):
        _ = await connect_greenmail(di, company, owner, local_part=f"owner{unique_id}")
    created = await agent(
        (), "Создай общий тестовый ящик отдела.", "Ящик создан.",
        mail_create_mailbox={"kind": "role", "local_part": f"team{unique_id}", "provision": False},
    )
    ref: JsonObject = {"mailbox_binding_id": created["mail_create_mailbox"]["mailbox_binding_id"]}
    member: JsonObject = {**ref, "user_id": colleague}
    initial = await agent(
        (), "Отключи синхронизацию, добавь коллегу в ящик и проверь участников.", "На чтение добавлен коллега.",
        mail_patch_binding={**ref, "sync_enabled": False}, mail_add_member={**member, "role": "member"}, mail_list_members=ref,
    )
    assert initial["mail_patch_binding"]["sync_enabled"] is False
    stored = await MailboxBinding.by_mailbox_binding_id(company.company_id, str(ref["mailbox_binding_id"]))
    assert stored and stored.email_address.startswith(f"team{unique_id}@") and not stored.sync_enabled
    assert colleague in str(initial["mail_list_members"]["items"])
    final = await agent(
        (), "Отзови доступ и проверь состав.", "Коллега удалён из списка участников.",
        mail_remove_member=member, mail_list_members=ref,
    )
    assert colleague not in str(final["mail_list_members"]["items"])


@pytest.mark.parametrize("agent", ["mail_connect_personal"], indirect=True)
async def test_builtin_personal_mail(agent: LaraChat, unique_id: str, flows_ui: AppUI) -> None:
    email = f"p{unique_id}@{GREENMAIL_MAIL_DOMAIN}"
    password = uuid4().hex
    await greenmail_create_user(email, password)
    connected = await agent(
        (), "Проверь подключение личного тестового ящика.", "Подключение установлено.",
        mail_connect_personal={"email_address": email, "password": password, "imap_host": GREENMAIL_IMAP_HOST,
                               "smtp_host": GREENMAIL_SMTP_HOST, "imap_port": GREENMAIL_IMAP_PORT,
                               "smtp_port": GREENMAIL_SMTP_PORT, "use_ssl": False},
    )
    assert connected["mail_connect_personal"]["mailbox_binding_id"]
    await expect(agent.page.locator(_CHAT)).not_to_contain_text(password)
    await flows_e2e_open_lara_chat(agent.page, flows_ui)
    agent.selector = LARA_CHAT
    checked = await agent(
        ("business-services", "mail-workspace"), "Проверь связь с личным ящиком.", "Получение и отправка доступны.",
        mail_healthcheck_binding={"mailbox_binding_id": connected["mail_connect_personal"]["mailbox_binding_id"]},
    )
    health = checked["mail_healthcheck_binding"]
    assert health["imap_ok"] and health["smtp_ok"]
    await expect(agent.page.locator(LARA_CHAT)).not_to_contain_text(password)


@pytest.mark.parametrize("agent", [pytest.param(
    "networkle_memory_catalog networkle_memory_read networkle_memory_retain networkle_memory_import networkle_memory_reflect",
    id="facts",
)], indirect=True)
async def test_builtin_publication(
    agent: LaraChat, unique_id: str, networkle_client_http: AsyncClient, office_client_http: AsyncClient,
    auth_headers_system: dict[str, str], system_admin_page_token: str,
) -> None:
    publisher = Principal(system_admin_page_token).headers
    bank = f"facts-{unique_id}"
    await ensure_memory_namespace(networkle_client_http, auth_headers_system, bank)
    root = "/networkle/api/v1/memory"
    ref: JsonObject = {"publication_id": f"terms-{unique_id}", "revision": 1}
    title = f"Договор {unique_id}"
    text = f"Payment for order {unique_id} is due in ten days."
    draft = {**ref, "title": title, "description": "Сроки",
             "manifest": {"articles": [{"title": "Orders", "text": text, "source_url": "https://example.org/orders"}]}}
    published = await networkle_client_http.post(f"{root}/publish", json=draft, headers=publisher)
    assert published.status_code == 200
    try:
        articles = await agent(
            (), "Найди условия в публикации и запомни название.", "Прочитала условия и сохранила название.",
            networkle_memory_catalog={}, networkle_memory_read={**ref, "query": "Payment"},
            networkle_memory_retain={"namespace": bank, "content": title, "idempotency_key": unique_id},
        )
        assert title in str(articles["networkle_memory_catalog"]["publications"])
        assert tool_rows(articles["networkle_memory_read"]["items"])[0]["content"] == text
        assert articles["networkle_memory_retain"]["created"] is True
        note_id = articles["networkle_memory_retain"]["note_id"]
        stored = await networkle_client_http.get(
            f"/networkle/api/v1/entities/{note_id}", headers={**auth_headers_system, "X-Platform-Namespace": bank},
        )
        assert stored.status_code == 200 and memory_json(stored)["description"] == title
    finally:
        deleted = await networkle_client_http.post(f"{root}/withdraw", json=ref, headers=publisher)
        assert deleted.status_code == 200
    catalog = await create_private_catalog(office_client_http, auth_headers_system, unique_id)
    source = await upload_evidence(office_client_http, auth_headers_system, catalog, "terms", text)
    args: JsonObject = {"namespace": bank, "selections": [source]}
    first = await agent((), "Подготовь импорт.", "Предпросмотр готов.", networkle_memory_import=args)
    digest = first["networkle_memory_import"]["preview_digest"]
    confirmed = await agent(
        (), "Подтверждаю выбор.", "Данные загружены.", networkle_memory_import={**args, "preview_digest": digest},
    )
    item = tool_rows(confirmed["networkle_memory_import"]["items"])[0]
    reflection = {"answer": "Десять дней.", "confidence": 0.9, "insufficient_evidence": False,
                  "citations": [{"entity_id": item["fact_id"], "quote": text}]}
    result = await agent(
        (), "Каков срок оплаты?", "Срок оплаты составляет десять дней.", (text_response(json.dumps(reflection)),),
        networkle_memory_reflect={"namespace": bank, "read_scope": "bank", "query": SUBJECT},
    )
    citation = tool_rows(result["networkle_memory_reflect"]["citations"])[0]
    assert citation["file_evidence"] == [item["evidence"]]
