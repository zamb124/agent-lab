"""Lara end-to-end decisions, linked records, warehouse receipts and file tools."""

import json
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import pytest
from httpx2 import AsyncClient
from openpyxl import load_workbook
from PIL import Image
from playwright.async_api import expect

from apps.frontend.di import FrontendDi
from apps.networkle.di import NetworkleDi
from apps.stock.di import StockDi
from apps.stock.models import (
    ReservationPolicy,
    StockDecision,
    StockLayoutPreset,
    StockMove,
    StockOperationCode,
    StockRemovalStrategy,
    StockTransfer,
    StockTransferState,
)
from core.catalog.models import CatalogUom
from core.models.identity_models import Company, User
from core.types import JsonObject, require_json_object
from core.utils.time import utcnow
from tests.core.files.corpus.manifest import POSITIVE
from tests.core.files.corpus.read_helpers import store_corpus_in_files_service
from tests.fixtures.auth import Principal, service_client_asgi_auth_context
from tests.fixtures.datasources import CustomerDatasource
from tests.fixtures.office_files import docx_bytes, docx_text, download_flow_file, xlsx_bytes
from tests.flows.agent_skills_harness import employee_context, text_response, tool_json, tool_rows
from tests.networkle.memory_test_helpers import (
    SUBJECT,
    create_memory_entity,
    ensure_memory_namespace,
    upload_evidence,
)
from tests.office.access_helpers import create_private_catalog
from tests.sandbox.evidence import observe
from tests.search.builders import ingest_runet_document
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_create_flow,
    flows_api_delete_flow,
    flows_api_get_flow,
    flows_dataflow_broken_payload,
    flows_open_editor,
)
from tests.ui.e2e.lara_e2e_helpers import LARA_CHAT, LaraChat
from tests.ui.e2e.lara_e2e_helpers import chat as chat
from tests.ui.e2e_worker import ui_e2e_company_id, ui_e2e_owner_user_id
from tests.ui.harness import AppUI

pytestmark = [pytest.mark.asyncio, pytest.mark.e2e, pytest.mark.timeout(240),
              pytest.mark.usefixtures("taskiq_worker", "flows_service")]


async def decide(chat: LaraChat, kind: str, text: str, decision: str, tmp_path: Path) -> None:
    page = chat.page
    drawer = page.locator(LARA_CHAT)
    turn = drawer.locator("article.task").last
    card = turn.locator('[data-card="action_preview"]')
    await expect(card).to_have_count(1)
    await expect(card).to_contain_text(text)
    await expect(card).not_to_contain_text("pending_action_id")
    button = turn.locator(f'button[data-action="{decision}_pending_action"]')
    await expect(card.locator("dt").first).to_have_text("Название")
    await expect(card.locator("ins").first).to_be_visible()
    if kind.startswith("title"):
        await expect(card.locator("del")).to_have_count(1)
    await button.scroll_into_view_if_needed()
    apply = await turn.locator('button[data-action="apply_pending_action"]').bounding_box()
    reject = await turn.locator('button[data-action="reject_pending_action"]').bounding_box()
    assert apply and reject and abs(apply["y"] - reject["y"]) <= 2
    await expect(button).to_be_in_viewport()
    _ = await drawer.screenshot(path=tmp_path / f"decision-{kind}-{decision}.png", animations="disabled")
    async with page.expect_response(lambda response: response.url.endswith(f"/pending-actions/{decision}")) as receipt:
        await button.click()
    response = await receipt.value
    assert response.ok
    await expect(card.get_by_role("status")).to_contain_text("применены" if decision == "apply" else "Отклонено")
    tool = "networkle_create_note" if kind == "note" else "flows_patch_flow"
    observe(chat.request, "accepted" if decision == "apply" else "declined", tool, f"decision-{kind}-{decision}-result")
    await expect(drawer.locator('button[data-action$="_pending_action"]')).to_have_count(0)
    _ = await drawer.screenshot(path=tmp_path / f"decision-{kind}-{decision}-result.png", animations="disabled")


@pytest.mark.parametrize("decision", ["apply", "reject"])
async def test_lara_review_note(chat: LaraChat, unique_id: str, decision: str, tmp_path: Path) -> None:
    skills = ("networkle", "networkle-notes", "networkle-entities")
    title = f"Созвон {unique_id[:7]}"
    text = "Согласовали доставку в четверг."
    day = utcnow().date().isoformat()
    dates: JsonObject = {"date_from": day, "date_to": day}
    result = await chat(
        skills, "Предложи заметку о доставке в четверг.", "Проверьте текст перед созданием заметки.",
        networkle_create_note={"name": title, "description": text, "note_date": day, "mode": "propose"},
        networkle_list_notes=dates,
    )
    assert title not in str(result["networkle_list_notes"]["items"])
    await decide(chat, "note", text, decision, tmp_path)
    after = await chat(
        skills, "Проверь список заметок за сегодня.", "Проверила текущий список заметок.", networkle_list_notes=dates,
    )
    notes = tool_rows(after["networkle_list_notes"]["items"])
    saved = [row for row in notes if row["name"] == title]
    if decision == "reject":
        assert not saved
        return
    assert len(saved) == 1
    key: JsonObject = {"entity_id": saved[0]["entity_id"]}
    chat.targets["networkle_delete_entity"] = {"entity_id": title}
    removed = await chat(
        skills, "Отмени создание заметки и проверь список.", "Удалила заметку из списка.",
        networkle_delete_entity=key, networkle_list_notes=dates,
    )
    assert title not in str(removed["networkle_list_notes"]["items"])


async def test_lara_relations(chat: LaraChat, unique_id: str) -> None:
    skills = ("networkle", "networkle-entities", "networkle-graph")
    first = await chat(
        skills, "Создай карточку покупателя и найди типы связей.", "Покупатель добавлен, список связей доступен.",
        networkle_create_entity={"entity_type": "organization", "name": f"Покупатель {unique_id}", "attributes": {"partner": "A"}},
        networkle_list_relationship_types={},
    )
    left = require_json_object(first["networkle_create_entity"]["entity"])["entity_id"]
    kind = tool_rows(first["networkle_list_relationship_types"]["items"])[0]["type_id"]
    ref: JsonObject = {"entity_id": left}
    title = f"Заказчик {unique_id}"
    second = await chat(
        skills, "Назови покупателя заказчиком и создай вторую карточку.", "Карточки созданы, новое название проверила.",
        networkle_update_entity={**ref, "name": title}, networkle_get_entity=ref,
        networkle_create_entity={"entity_type": "organization", "name": f"Клиент {unique_id}", "attributes": {"partner": "B"}},
    )
    assert require_json_object(second["networkle_get_entity"]["entity"])["name"] == title
    right = require_json_object(second["networkle_create_entity"]["entity"])["entity_id"]
    chat.targets = {
        "networkle_create_relationship": {"source_entity_id": title, "target_entity_id": f"Клиент {unique_id}"},
        "networkle_delete_relationship": {"relationship_id": f"{title} → Клиент {unique_id}"},
        "networkle_merge_entities": {"source_entity_id": f"Клиент {unique_id}", "survivor_entity_id": title},
    }
    linked = await chat(
        skills, "Свяжи карточки. Покажи связанные записи и проверь путь.", "Связь создана, путь найден.",
        networkle_create_relationship={"source_entity_id": left, "target_entity_id": right, "relationship_type": kind},
        networkle_list_relationships=ref, networkle_entity_related=ref,
        networkle_shortest_path={"from_entity_id": left, "to_entity_id": right},
    )
    key = require_json_object(linked["networkle_create_relationship"]["relationship"])["relationship_id"]
    assert str(key) in str(linked["networkle_list_relationships"]["items"])
    assert str(right) in str(linked["networkle_entity_related"]["related"])
    assert all(str(record) in str(linked["networkle_shortest_path"]["path"]) for record in (left, right))
    merged = await chat(
        skills, "Это дубликаты. Удали связь, объедини карточки, оставь первое название и второго партнёра.",
        "Карточки объединены, проверила результат.",
        networkle_delete_relationship={"relationship_id": key}, networkle_list_relationships=ref,
        networkle_merge_entities={"survivor_entity_id": left, "source_entity_id": right,
                                  "scalar_choices": {"name": "survivor"}, "attribute_choices": {"partner": "source"}},
        networkle_get_entity=ref,
    )
    assert merged["networkle_delete_relationship"]["status"] == "deleted"
    assert key and str(key) not in str(merged["networkle_list_relationships"]["items"])
    record = require_json_object(merged["networkle_get_entity"]["entity"])
    assert record["name"] == title and require_json_object(record["attributes"])["partner"] == "B"


async def test_lara_activity_task(chat: LaraChat, unique_id: str) -> None:
    skills = ("networkle", "networkle-entities", "work-items", "work-tracking")
    title = f"Согласовать заказ {unique_id}"
    created = await chat(
        skills, "Заведи задачу на согласование и проверь активности.", "Задача создана.",
        networkle_create_activity_task={"title": title, "description": "Сверить накладную"}, networkle_list_activity_tasks={},
    )
    task = created["networkle_create_activity_task"]
    ref: JsonObject = {"work_item_id": task["work_item_id"]}
    closed = await chat(
        skills, "Сверь карточку с задачей в трекере и отметь согласование.", "Сверила задачу и закрыла её.",
        work_item_get=ref, networkle_get_entity={"entity_id": task["entity_id"]},
        work_item_complete={**ref, "resolution_text": "Согласовано"},
    )
    assert title in str(closed["work_item_get"])
    assert require_json_object(closed["networkle_get_entity"]["entity"])["entity_id"] == task["entity_id"]
    assert closed["work_item_complete"]["newly_terminal"] is True


async def test_lara_summaries(chat: LaraChat) -> None:
    day = "2024-02-29"
    result = await chat(
        ("networkle", "networkle-entities"), "Сверь сводки за 29 февраля 2024 и период до 1 марта.",
        "Проверила даты в обеих сводках.",
        networkle_daily_summary={"date": day}, networkle_period_summary={"date_from": day, "date_to": "2024-03-01"},
    )
    assert require_json_object(result["networkle_daily_summary"]["response"])["date"] == day
    assert require_json_object(result["networkle_period_summary"]["response"])["date_from"] == day


async def test_lara_receipt(chat: LaraChat, unique_id: str, stock_di: StockDi) -> None:
    company = ui_e2e_company_id()
    _ = await stock_di.company_init_service.init_company_stock(company_id=company)
    warehouse = await stock_di.warehouse_service.create_warehouse(
        company_id=company, code=f"WH{unique_id[:8]}", name=f"Приёмка {unique_id}",
        owner_user_id=ui_e2e_owner_user_id(), layout_preset=StockLayoutPreset.SIMPLE,
        removal_strategy=StockRemovalStrategy.FIFO,
    )
    units = await CatalogUom.objects.filter(company_id=company, name="Units").first()
    assert units is not None
    operations = await stock_di.warehouse_service.list_operation_types(
        company_id=company, warehouse_id=warehouse.warehouse_id,
    )
    incoming = next(op for op in operations if op.code == StockOperationCode.INCOMING)
    # Exercise confirmation and reservation as distinct user decisions.
    _ = await stock_di.warehouse_service.update_operation_type(
        company_id=company, operation_type_id=incoming.operation_type_id,
        name=None, reservation_policy=ReservationPolicy.MANUAL, backorder_policy=None,
        putaway_mode=None, putaway_flow_id=None, auto_validate=False, scan_flow=None,
    )
    skills = ("business-services", "warehouse-operations")
    sku = f"SKU{unique_id}"
    chat.targets["stock_products_create"] = {"uom_id": units.name}
    chat.targets["stock_transfers_create"] = {
        "warehouse_id": warehouse.name, "operation_type_id": incoming.name, "moves": ("Карандаш", "Units"),
    }
    added = await chat(
        skills, "Создай товар и проверь поиск по штрихкоду.", "Штрихкод ведёт на новый товар.",
        stock_products_create={"name": "Карандаш", "sku": sku, "barcodes": [sku],
                               "uom_id": units.uom_id, "valuation_method": "average"},
        stock_barcode_resolve={"barcode": sku},
    )
    product = added["stock_products_create"]["product_id"]
    assert product and product == added["stock_barcode_resolve"]["entity_id"]
    location: JsonObject = {"warehouse_id": warehouse.warehouse_id}
    receipt: JsonObject = {
        **location, "operation_type_id": incoming.operation_type_id,
        "moves": [{"product_id": product, "uom_id": units.uom_id, "product_qty": "3", "unit_price": "7"}],
    }
    one = await chat(
        skills, "Оформи пробную поставку трёх карандашей по 7.", "Подготовила пробную поставку.",
        stock_transfers_create=receipt,
    )
    pending_id = one["stock_transfers_create"]["transfer_id"]
    assert isinstance(pending_id, str)
    pending = await StockTransfer.by_id(company, pending_id)
    assert pending and pending.state == StockTransferState.DRAFT
    chat.targets["stock_transfers_cancel"] = {"transfer_id": pending.name}
    retry = await chat(
        skills, "Отмени пробную поставку и создай новую с тем же количеством.",
        "Отменила пробную поставку. Новая поставка создана.",
        stock_transfers_cancel={"transfer_id": pending_id}, stock_transfers_create=receipt,
    )
    assert retry["stock_transfers_cancel"]["state"] == "cancel"
    transfer = retry["stock_transfers_create"]["transfer_id"]
    assert isinstance(transfer, str) and transfer != pending_id
    cancelled = await StockTransfer.by_id(company, pending_id)
    assert cancelled and cancelled.state == StockTransferState.CANCEL
    (move,) = await StockMove.list_for_transfer_by_created_at_asc(company, transfer)
    current = await StockTransfer.by_id(company, transfer)
    assert current
    chat.targets["stock_move_apply_decision"] = {"move_id": (current.name, "Карандаш"), "location_id": ()}
    for action in ("stock_transfers_confirm", "stock_transfers_assign", "stock_transfers_validate"):
        chat.targets[action] = {"transfer_id": current.name}

    async def verify(action: str) -> None:
        before = await StockTransfer.by_id(company, str(transfer))
        assert before
        if action == "stock_move_apply_decision":
            assert before.state == StockTransferState.DRAFT
        if action == "stock_transfers_confirm":
            applied = await StockDecision.latest_for_transfer_by_created_at_desc(company, str(transfer))
            assert applied and applied.move_id == move.move_id and applied.chosen_location_id == move.location_dest_id
        if action == "stock_transfers_assign":
            assert before.state == StockTransferState.CONFIRMED
        if action == "stock_transfers_validate":
            assert before.state == StockTransferState.ASSIGNED

    chat.before_accept = verify
    ref: JsonObject = {"transfer_id": transfer}
    posted = await chat(
        skills, "Выбери место назначения по умолчанию и проведи приёмку.", "Приёмка проведена.",
        stock_move_apply_decision={"move_id": move.move_id, "location_id": move.location_dest_id},
        stock_transfers_confirm=ref, stock_transfers_assign=ref, stock_transfers_validate=ref,
    )
    assert posted["stock_move_apply_decision"]["chosen_location_id"] == move.location_dest_id
    assert posted["stock_transfers_validate"]["state"] == "done"
    done = await StockTransfer.by_id(company, transfer)
    assert done and done.state == StockTransferState.DONE
    saved = await chat(
        skills, "Сверь остатки и стоимость по складу.", "На складе 3 карандаша общей стоимостью 21.",
        stock_valuation_product_value={**location, "product_id": product}, stock_warehouse_pulse=location,
    )
    value = saved["stock_valuation_product_value"]
    assert Decimal(str(value["quantity"])) == 3 and Decimal(str(value["value"])) == 21
    assert str(product) in str(saved["stock_warehouse_pulse"]["quants"])


async def test_lara_comparison(
    chat: LaraChat, unique_id: str, flows_client_http: AsyncClient, auth_headers_system: dict[str, str],
) -> None:
    skills = ("documents-platform", "document-workspace")
    refs: list[JsonObject] = []
    for version in ("май", "июнь"):
        created = await chat(
            skills, f"Создай отчёт за {version}.", f"Создала отчёт за {version}.",
            create_file={"original_name": f"{version}_{unique_id}.txt", "content_mode": "raw", "content": f"Отчёт\n{version}"},
        )
        refs.append({"file_id": created["create_file"]["file_id"]})
    chat.targets["compare_files"] = {"left": f"май_{unique_id}.txt", "right": f"июнь_{unique_id}.txt"}
    compared = await chat(
        skills, "Сравни версии построчно и сохрани различия.", "Нашла различия и подготовила файл сравнения.",
        compare_files={"left": refs[0], "right": refs[1], "mode": "exact", "original_name": f"diff_{unique_id}.txt"},
    )
    diff = compared["compare_files"]
    assert diff["changed"] is True and diff["complete"] is True
    key = require_json_object(diff["file"])["file_id"]
    assert isinstance(key, str) and key not in [r["file_id"] for r in refs]
    text = (await download_flow_file(flows_client_http, auth_headers_system, key)).decode()
    assert "май" in text and "июнь" in text


async def test_lara_diagram(chat: LaraChat, flows_client_http: AsyncClient, auth_headers_system: dict[str, str]) -> None:
    skills = ("documents-platform", "diagrams-viz")
    created = await chat(
        skills, "Покажи схему от заказа до оплаты.", "Схема готова.",
        create_viz={"kind": "flowchart", "engine": "mermaid", "title": "Заказ", "source": "flowchart LR\n Order --> Payment"},
    )
    first = require_json_object(created["create_viz"]["file"])["file_id"]
    assert isinstance(first, str)
    assert tool_json((await download_flow_file(flows_client_http, auth_headers_system, first)).decode())["title"] == "Заказ"
    changed = await chat(
        skills, "Назови схему «Оплата».", "Переименовала схему.", update_viz={"file_id": first, "title": "Оплата"},
    )
    current = require_json_object(changed["update_viz"]["file"])["file_id"]
    assert changed["update_viz"]["previous_file_id"] == first
    saved = await chat(
        skills, "Открой обновлённую схему и выгрузи JSON.", "Открыла схему и подготовила файл JSON.",
        viz_open_file={"file_id": current}, export_viz={"file_id": current, "format": "json"},
    )
    assert tool_rows(saved["viz_open_file"]["blocks"])[0]["title"] == "Оплата"
    assert saved["export_viz"]["source_file_id"] == current and saved["export_viz"]["format"] == "json"
    exported = require_json_object(saved["export_viz"]["file"])["file_id"]
    assert isinstance(exported, str)
    assert tool_json((await download_flow_file(flows_client_http, auth_headers_system, exported)).decode())["title"] == "Оплата"


@pytest.mark.parametrize("decision", ["apply", "reject"])
async def test_lara_agent_title(
    chat: LaraChat, unique_id: str, decision: str, auth_token_system: str, flows_ui: AppUI, tmp_path: Path,
) -> None:
    origin = flows_ui.origin
    flow_id = f"title_{unique_id}"
    graph = flows_dataflow_broken_payload(flow_id)
    title = "Отчёт по складу"
    _ = await flows_api_create_flow(origin, auth_token_system, graph)

    async def name() -> str:
        value = require_json_object(await flows_api_get_flow(origin, auth_token_system, flow_id))
        return str(value["name"])

    try:
        original = await name()
        skills = ("flows-platform", "flows-editor")
        args: JsonObject = {"flow_id": flow_id, "patch_json": '{"name":"Отчёт по складу"}'}
        result = await chat(
            skills, "Предложи название «Отчёт по складу» для агента.",
            "Проверьте новое название перед сохранением.", flows_patch_flow=args,
        )
        assert result["flows_patch_flow"]["pending_action_id"] and await name() == original
        await decide(chat, "title", title, decision, tmp_path)
        assert await name() == (title if decision == "apply" else original)
        if decision == "apply":
            reverse = await chat(
                skills, "Верни прежнее название агента.", "Проверьте возврат прежнего названия.",
                flows_patch_flow={"flow_id": flow_id, "patch_json": json.dumps({"name": original})},
            )
            assert reverse["flows_patch_flow"]["pending_action_id"] and await name() == title
            await decide(chat, "title-restore", original, "apply", tmp_path)
            assert await name() == original
        await flows_open_editor(chat.page, flows_ui, flow_id)
        header = chat.page.locator("flows-editor-header")
        await expect(header.locator(".flow-name-field")).to_have_js_property("value", original)
        _ = await header.screenshot(path=tmp_path / f"decision-title-{decision}-reopened.png", animations="disabled")
    finally:
        _ = await flows_api_delete_flow(origin, auth_token_system, flow_id)


@pytest.mark.parametrize("extension", ["docx", "xlsx"])
async def test_lara_office(
    chat: LaraChat, extension: str, unique_id: str, tmp_path: Path, flows_client_http: AsyncClient, auth_headers_system: dict[str, str],
) -> None:
    word = extension == "docx"
    path = tmp_path / f"order_{unique_id[:6]}.{extension}"
    _ = path.write_bytes(docx_bytes("Заказ {{ order }}") if word else xlsx_bytes())
    await chat.page.locator(f"{LARA_CHAT} flow-ui-conversation input[type=file]").set_input_files(path)
    skills = ("documents-platform", "document-workspace", "docx-templates")
    ref: JsonObject = {"file_name": path.name}

    async def stored(file_id: object) -> bytes:
        assert isinstance(file_id, str)
        return await download_flow_file(flows_client_http, auth_headers_system, file_id)

    if word:
        result = await chat(
            skills, "Заполни шаблон номером 42. В оригинале замени номер и добавь в конец «Оплачено».",
            "Шаблон заполнен. Добавила отметку об оплате.",
            fill_docx_template={**ref, "variables": {"order": "42"}, "output_original_name": "filled.docx", "strict": True},
            documents_open_file=ref, documents_replace_text={**ref, "find": "{{ order }}", "replace": "42"},
            documents_append_text={**ref, "text": "Оплачено"},
        )
        assert docx_text(await stored(result["fill_docx_template"]["file_id"])) == "Заказ 42"
    else:
        result = await chat(
            skills, "Внеси в таблицу название «Отчёт» в A1 и число 42 в C3.", "Обновила две ячейки.",
            documents_open_file=ref, documents_update_cells={**ref, "sheet": "Sheet1", "cells": {"A1": "Отчёт", "C3": 42}},
        )
    document = require_json_object(result["documents_open_file"]["document"])
    data = await stored(document["file_id"])
    if word:
        assert docx_text(data).splitlines() == ["Заказ 42", "Оплачено"]
    else:
        rows = tuple(load_workbook(BytesIO(data))["Sheet1"].values)
        assert (rows[0][0], rows[1][1], rows[2][2]) == ("Отчёт", "keep", 42)


@pytest.mark.parametrize(("tool", "field", "expected"), [
    pytest.param("format_text_markdown", "markdown", "**Оплачено**", id="markdown"),
    pytest.param("summarize_text", "summary", "Оплачено.", id="summary"),
])
async def test_lara_text(chat: LaraChat, tool: str, field: str, expected: str) -> None:
    args: JsonObject = {"text": "Мы оплатили этот заказ."}
    result = await chat(
        ("documents-platform", "document-workspace"), "Подготовь короткий текст по сообщению об оплате.",
        expected.strip("*"), (text_response(expected),), **{tool: args},
    )
    assert result[tool][field] == expected


async def test_lara_database(chat: LaraChat, unique_id: str, customer_datasource: CustomerDatasource) -> None:
    db = customer_datasource
    chat.targets["db_execute"] = {"datasource_id": f"customer {unique_id}"}
    source: JsonObject = {"datasource_id": db.datasource_id}
    row: JsonObject = {"id": db.seed_id + 1, "name": f"report-{unique_id}"}
    result = await chat(
        ("business-services", "company-data"), "Проверь структуру тестовой таблицы, добавь запись и прочитай её.",
        "Проверила структуру и прочитала добавленную запись.",
        db_schema=source, db_execute={**source, "sql": db.insert_sql, "params": row},
        db_query={**source, "sql": db.query_by_id_sql, "params": {"id": row["id"]}},
    )
    assert db.qualified_table in str(result["db_schema"]["tables"])
    assert result["db_execute"]["rowcount"] == 1 and result["db_query"]["rows"] == [row]


@pytest.mark.usefixtures("search_worker_prerequisites")
async def test_lara_index(
    chat: LaraChat, unique_id: str, rag_client_http: AsyncClient, system_admin_page_token: str,
) -> None:
    query = f"Памятка по логистике {unique_id}"
    url = f"https://runet.test/{unique_id}"
    await ingest_runet_document(
        rag_client_http, Principal(system_admin_page_token).headers, text=query, name=f"{unique_id}.md", url=url,
    )
    args: JsonObject = {"query": query, "limit": 3}
    result = await chat(
        ("platform-workspace", "web-research", "business-services", "regional-sources"),
        "Проверь поиск памятки в Рунете тремя способами.", "Нашла памятку во всех трёх выдачах.",
        runet_search=args, web_search={**args, "providers": ["runet"]},
        index_search={**args, "search_index_ids": ["runet"]},
    )
    for response in result.values():
        assert url in str(response["results"])


@pytest.fixture
async def bank(unique_id: str, networkle_client_http: AsyncClient, auth_headers_system: dict[str, str]) -> str:
    namespace = f"browser-{unique_id}"
    await ensure_memory_namespace(networkle_client_http, auth_headers_system, namespace)
    return namespace


async def test_lara_import_notes(
    chat: LaraChat, bank: str, unique_id: str, office_client_http: AsyncClient, auth_headers_system: dict[str, str],
) -> None:
    catalog = await create_private_catalog(office_client_http, auth_headers_system, unique_id)
    text = f"Payment for order {unique_id} is due in ten days."
    source = await upload_evidence(office_client_http, auth_headers_system, catalog, "terms", text)
    skills = ("networkle", "networkle-ops")
    args: JsonObject = {"namespace": bank, "selections": [source]}
    chat.targets["networkle_memory_import"] = {"selections": ("terms",)}
    first = await chat(
        skills, "Подготовь импорт срока оплаты из документа.", "Подготовила импорт. Данные пока не записаны.",
        networkle_memory_import=args,
    )
    draft = first["networkle_memory_import"]
    assert draft["committed"] is False and draft["preview_digest"]
    confirmed = await chat(
        skills, "Подтверждаю импорт. Найди сохранённый факт.", "Условия оплаты сохранены и найдены.",
        networkle_memory_import={**args, "preview_digest": draft["preview_digest"]},
        networkle_memory_recall={"namespace": bank, "read_scope": "bank", "query": SUBJECT, "include_source": True},
    )
    saved = confirmed["networkle_memory_import"]
    assert saved["committed"] is True
    fact = tool_rows(saved["items"])[0]
    assert fact["excerpt"] == text
    assert tool_rows(confirmed["networkle_memory_recall"]["items"])[0]["file_evidence"] == [fact["evidence"]]


async def test_lara_suggestions(
    chat: LaraChat, bank: str, networkle_di: NetworkleDi, networkle_client_http: AsyncClient,
    auth_headers_system: dict[str, str],
) -> None:
    async def entity(kind: str, name: str) -> str:
        return await create_memory_entity(
            networkle_client_http, auth_headers_system, namespace=bank, entity_type=kind, name=name, description=name,
        )

    note = await entity("note", "Сроки")
    superseded_id = await entity("observation", "10 дней")
    company = await Company.get(ui_e2e_company_id())
    owner = await User.get(ui_e2e_owner_user_id())
    assert company is not None and owner is not None
    ids: list[str] = []
    with employee_context(owner, company, namespace=bank):
        for value in ("12 дней", "14 дней"):
            revision = await entity("observation", value)
            suggest = await networkle_di.suggest_service.create_memory_contradiction_suggest(
                namespace=bank, superseding_observation_id=revision, superseded_observation_id=superseded_id, note_id=note,
            )
            assert suggest is not None and suggest.status == "pending"
            ids.append(suggest.suggest_id)
    chat.targets["networkle_resolve_suggest"] = {"suggest_id": "10 дней → 12 дней"}
    chat.targets["networkle_dismiss_suggest"] = {"suggest_id": "10 дней → 14 дней"}
    result = await chat(
        ("networkle", "networkle-ops"), "Прими первое предложение по сроку и отклони второе.",
        "Первое предложение принято, второе отклонено.",
        networkle_resolve_suggest={"namespace": bank, "suggest_id": ids[0]},
        networkle_dismiss_suggest={"namespace": bank, "suggest_id": ids[1]},
    )
    with employee_context(owner, company, namespace=bank):
        for suggestion, expected in zip(result.values(), ("resolved", "dismissed"), strict=True):
            record = require_json_object(suggestion["suggest"])
            assert record["status"] == expected
            stored = await networkle_di.suggest_service.get_suggest(str(record["suggest_id"]), namespace=bank)
            assert stored is not None and stored.status == expected


async def test_lara_photos(
    chat: LaraChat, frontend_di: FrontendDi, auth_headers_system: dict[str, str], flows_client_http: AsyncClient,
) -> None:
    pdf = next(entry for entry in POSITIVE if entry.relative_path == "pdf/embedded-images.pdf")
    with service_client_asgi_auth_context(auth_headers_system):
        source = await store_corpus_in_files_service(frontend_di, pdf)
    assert source.file_id
    region: JsonObject = {"file_id": source.file_id, "page": 0, "x0": 0.1, "y0": 0.1, "x1": 0.8, "y1": 0.6}
    skills = ("business-services", "image-workspace")
    for operation in ("files_materialize_image_regions", "files_locate_image_regions"):
        chat.targets[operation] = {"sections": ("embedded-images.pdf",)}
    chat.targets["files_materialize_image_regions"]["attachment_file_ids"] = "embedded-images.pdf"
    chat.targets["images_edit"] = {"references": ()}
    cropped = await chat(
        skills, "Подготовь два фрагмента фотографии из меню.", "Подготовила два фрагмента.",
        files_materialize_image_regions={
            "sections": [{"title": "Меню", "items": [
                {"name": "Блюдо", "photo": region}, {"name": "Деталь", "photo": {**region, "x1": 0.4}},
            ]}], "attachment_file_ids": [source.file_id],
        },
    )
    sections = cropped["files_materialize_image_regions"]["sections"]
    items = tool_rows(tool_rows(sections)[0]["items"])
    first, second = [require_json_object(row["photo"])["file_id"] for row in items]
    assert isinstance(first, str) and isinstance(second, str) and first != second
    found = await chat(
        skills, "Проверь расположение фрагментов.", "Оба фрагмента на месте.",
        files_locate_image_regions={"sections": sections, "crop_prompt_template": "Crop {name}"},
    )
    assert found["files_locate_image_regions"]["sections"] == sections
    options: JsonObject = {"model": "openai:mock-gpt-4"}
    located = await chat(
        skills, "Вырежи блюдо с первой страницы меню.", "Фото блюда готово.", (text_response(first),),
        files_locate_image_regions={
            **options, "crop_prompt_template": "Вырежи {name}",
            "sections": [{"items": [{"name": "Блюдо", "photo": {"file_id": source.file_id, "page": 0}}]}],
        },
    )
    photo = tool_rows(tool_rows(located["files_locate_image_regions"]["sections"])[0]["items"])[0]["photo"]
    assert isinstance(photo, dict) and photo["already_cropped"] is True and photo["file_id"] == first
    generated = await chat(
        skills, "Подготовь картинку блюда.", "Картинка подготовлена.", (text_response(first),),
        images_generate={**options, "prompt": "Plate of food"},
    )
    assert tool_rows(generated["images_generate"]["files"])[0]["file_id"] == first
    original = await download_flow_file(flows_client_http, auth_headers_system, first)
    with Image.open(BytesIO(original)) as image:
        _ = image.load()
        width, height = image.size
    edited = await chat(
        skills, "Приблизь блюдо на картинке.", "Подготовила крупный план.", (text_response(second),),
        images_edit={**options, "prompt": "Zoom in", "references": [{"file_id": first}]},
    )
    assert tool_rows(edited["images_edit"]["files"])[0]["file_id"] == second
    crop = await download_flow_file(flows_client_http, auth_headers_system, second)
    with Image.open(BytesIO(crop)) as zoomed:
        _ = zoomed.load()
        assert 0 < zoomed.width < width and zoomed.height == height
    assert await download_flow_file(flows_client_http, auth_headers_system, first) == original
