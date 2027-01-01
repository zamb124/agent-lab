"""Browser conversations with persisted cross-turn service data and readback."""

from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.frontend.di import FrontendDi
from core.integrations.models import IntegrationCredential, IntegrationProvider
from core.mail.models import (
    MailboxBinding,
    MailboxBindingCreatePayload,
    MailboxBindingKind,
    StoredMailMessage,
)
from core.models.identity_models import Company, User
from core.types import JsonObject
from core.utils.time import utcnow
from tests.core.mail.accounts import connect_greenmail
from tests.core.mail.greenmail import imap_uids, smtp_deliver
from tests.fixtures.google_api_emulator.handle import OAUTH_USER_TOKEN
from tests.fixtures.office_files import download_flow_file
from tests.fixtures.services import LiveStack
from tests.flows.agent_skills_harness import employee_context, tool_rows
from tests.sync.api._helpers import seed_namespace_via_repo
from tests.ui.e2e.lara_e2e_helpers import LaraChat
from tests.ui.e2e.lara_e2e_helpers import chat as chat
from tests.ui.e2e.lara_e2e_helpers import colleague as colleague
from tests.ui.e2e_worker import ui_e2e_company_id, ui_e2e_owner_user_id

pytestmark = [pytest.mark.asyncio, pytest.mark.e2e, pytest.mark.timeout(240),
              pytest.mark.usefixtures("taskiq_worker", "flows_service")]


async def test_lara_revisions(chat: LaraChat, unique_id: str, frontend_di: FrontendDi) -> None:
    skills = ("wiki-platform", "wiki-pages")
    title = f"Возвраты {unique_id}"
    created = await chat(
        skills, "Создай инструкцию по возврату и импортируй памятку.", "Подготовила инструкцию и памятку.",
        wiki_create_page={"title": title, "markdown": "Сохраните чек."},
        wiki_import_markdown={"markdown": "# Памятка\n\nУсловия возврата"},
    )
    page: JsonObject = {"wiki_page_id": created["wiki_create_page"]["wiki_page_id"]}
    note: JsonObject = {"wiki_page_id": created["wiki_import_markdown"]["wiki_page_id"]}
    text = "Сохраните электронный чек."
    saved = await chat(
        skills, "Уточни, какой нужен чек. Вложи памятку в инструкцию и оставь вопрос.",
        "Уточнила вид чека и добавила вопрос к инструкции.",
        wiki_update_properties={**page, "is_full_width": True},
        wiki_move_page={**note, "parent_page_id": page["wiki_page_id"], "position": 0},
        wiki_update_markdown={**page, "markdown": text, "create_revision": True},
        wiki_list_revisions=page, wiki_create_comment={**page, "body_markdown": "Нужен оригинал?"},
    )
    revision = tool_rows(saved["wiki_list_revisions"]["items"])[0]
    version: JsonObject = {"wiki_revision_id": revision["wiki_revision_id"]}
    comment: JsonObject = {"wiki_comment_id": saved["wiki_create_comment"]["wiki_comment_id"]}
    review = await chat(
        skills, "Покажи сохранённый текст и версию. Закрой вопрос и убери его.",
        "Проверила версию и убрала решённый вопрос.",
        wiki_get_markdown=page, wiki_get_revision=version, wiki_resolve_comment={**comment, "resolved": True},
        wiki_delete_comment=comment, wiki_list_comments=page,
    )
    assert text in str(review["wiki_get_markdown"]["markdown"])
    assert review["wiki_get_revision"]["wiki_page_id"] == page["wiki_page_id"]
    assert review["wiki_delete_comment"]["deleted"] is True and review["wiki_list_comments"]["items"] == []
    target = await seed_namespace_via_repo(frontend_di, ui_e2e_company_id(), f"returns_{unique_id}")
    moved = await chat(
        skills, "Верни сохранённую версию и перенеси памятку в раздел возвратов.",
        "Вернула версию и перенесла памятку.",
        wiki_restore_revision=version, wiki_move_page_namespace={**note, "target_namespace": target},
        wiki_get_markdown=page,
    )
    assert moved["wiki_move_page_namespace"]["wiki_page_id"] == note["wiki_page_id"]
    assert str(moved["wiki_get_markdown"]["markdown"]).strip() == "Сохраните чек."


async def test_lara_permissions(chat: LaraChat, colleague: str) -> None:
    skills = ("wiki-platform", "wiki-pages", "wiki-access", "wiki-discovery")
    new = await chat(
        skills, "Создай страницу для внутренней памятки.", "Создала страницу для команды.",
        wiki_create_page={"title": "Внутренняя памятка", "markdown": "Регламент"},
    )
    key = new["wiki_create_page"]["wiki_page_id"]
    page: JsonObject = {"wiki_page_id": key}
    member: JsonObject = {**page, "user_id": colleague}
    shared = await chat(
        skills, "Закрой общий доступ и открой коллеге чтение. Проверь ссылки.",
        "Доступ на чтение выдан. Публичная ссылка закрыта.",
        wiki_set_company_visible={**page, "company_visible": False},
        wiki_set_member={**member, "relation": "viewer"}, wiki_rotate_public_link={**page, "enabled": False},
        wiki_get_access=page, wiki_list_backlinks={"target_kind": "wiki_page", "target_id": key},
    )
    assert shared["wiki_get_access"]["company_visible"] is False
    assert colleague in str(shared["wiki_get_access"]["members"])
    assert shared["wiki_rotate_public_link"]["enabled"] is False and shared["wiki_list_backlinks"]["items"] == []
    removed = await chat(
        skills, "Отзови доступ и перемести памятку в корзину.", "Доступ отозван, памятка в корзине.",
        wiki_remove_member=member, wiki_get_access=page, wiki_delete_page=page, wiki_list_deleted={},
    )
    assert colleague not in str(removed["wiki_get_access"]["members"])
    assert str(key) in str(removed["wiki_list_deleted"]["items"])
    restored = await chat(
        skills, "Восстанови памятку и проверь текст.", "Восстановила памятку с регламентом.",
        wiki_restore_page=page, wiki_get_markdown=page,
    )
    assert "Регламент" in str(restored["wiki_get_markdown"]["markdown"])


async def test_lara_boards(chat: LaraChat, unique_id: str) -> None:
    skills = ("worktracker-platform", "work-boards", "work-items", "work-tracking")
    title = f"Логистика {unique_id}"
    created = await chat(
        skills, "Создай доску отдела доставки.", "Доска создана.",
        work_board_create={"name": title, "namespace": f"shipping-{unique_id}"},
    )
    board = created["work_board_create"]
    ref: JsonObject = {"board_id": board["board_id"]}
    changed = await chat(
        skills, "Назови доску «Доставка». Добавь мне задачу проверить склад.",
        "Изменила название и добавила задачу.",
        work_board_update={**ref, "name": "Доставка"}, work_board_get=ref,
        work_item_create={**ref, "title": "Проверить склад", "namespace": board["namespace"], "assignee_type": "self"},
    )
    assert changed["work_board_get"]["name"] == "Доставка"
    assert changed["work_item_create"]["board_id"] == ref["board_id"]
    item: JsonObject = {"work_item_id": changed["work_item_create"]["work_item_id"]}
    done = await chat(
        skills, "Склад проверен. Закрой задачу и проверь список открытых.", "Задача больше не в открытых.",
        work_item_complete={**item, "resolution_text": "Проверено"},
        work_item_list={**item, "exclude_terminal": True},
    )
    assert done["work_item_complete"]["newly_terminal"] is True and done["work_item_list"]["items"] == []


async def test_lara_assignment(chat: LaraChat, unique_id: str, colleague: str) -> None:
    skills = ("worktracker-platform", "work-queues", "work-items", "work-tracking")
    slug = f"support_{unique_id}"
    created = await chat(
        skills, "Создай очередь поддержки и добавь заявку на возврат.", "Очередь и заявка созданы.",
        work_queue_create={"work_queue_slug": slug, "name": "Поддержка"},
        work_item_create={"title": "Возврат", "assignee_type": "queue", "assignee_queue_slug": slug},
    )
    queue: JsonObject = {"work_queue_id": created["work_queue_create"]["work_queue_id"]}
    item: JsonObject = {"work_item_id": created["work_item_create"]["work_item_id"]}
    member: JsonObject = {**queue, "user_id": colleague}
    added = await chat(
        skills, "Переименуй очередь в «Помощь» и добавь коллегу. Проверь состав.",
        "Очередь переименована, коллега в списке.",
        work_queue_update={**queue, "name": "Помощь"}, work_queue_get_by_slug={"work_queue_slug": slug},
        work_queue_add_member=member, work_queue_list_members=queue,
    )
    assert added["work_queue_get_by_slug"]["name"] == "Помощь"
    assert colleague in str(added["work_queue_list_members"]["items"])
    owned = await chat(
        skills, "Закрепи заявку за мной и переведи в работу.", "Заявка закреплена и в работе.",
        work_item_claim=item, work_item_assign={**item, "assignee_type": "user", "assignee_user_id": ui_e2e_owner_user_id()},
        work_item_move={**item, "item_state": "in_progress"}, work_item_get=item,
    )
    assert owned["work_item_get"]["state"] == "in_progress"
    assert owned["work_item_get"]["assignment"] == owned["work_item_assign"]["assignment"]
    closed = await chat(
        skills, "Отмени эту заявку и убери коллегу из очереди.", "Заявка отменена, состав очереди обновлён.",
        work_item_cancel=item, work_item_get=item, work_queue_remove_member=member, work_queue_list_members=queue,
    )
    assert closed["work_item_get"]["state"] == "cancelled"
    assert colleague not in str(closed["work_queue_list_members"]["items"])


async def test_lara_messaging(chat: LaraChat, unique_id: str, colleague: str) -> None:
    skills = ("sync-platform", "sync-channels", "sync-messaging", "sync-threads")
    name = f"Экспедиция {unique_id}"
    created = await chat(
        skills, "Создай закрытый канал для экспедиции.", "Закрытый канал создан.",
        sync_create_channel={"type": "topic", "name": name, "namespace": "default", "is_private": True},
    )
    ref: JsonObject = {"channel_id": created["sync_create_channel"]["channel_id"]}
    sent = await chat(
        skills, "Переименуй канал, добавь коллегу и объяви старт в 10. Уведомления отключи.",
        "Пригласила коллегу, отправила время старта и отключила уведомления.",
        sync_update_channel={**ref, "name": f"Старт {name}"}, sync_add_channel_member={**ref, "user_id": colleague},
        sync_list_channel_members=ref, sync_channel_notification_settings={**ref, "notifications_muted": True},
        sync_send_message={**ref, "text": "Старт в 10"},
    )
    assert colleague in str(sent["sync_list_channel_members"])
    key = sent["sync_send_message"]["message_id"]
    message: JsonObject = {**ref, "message_id": key}
    edited = await chat(
        skills, "Замени время на 11, поставь реакцию, отметь прочитанным и создай ветку.",
        "Время изменено на 11. Создала ветку обсуждения.",
        sync_edit_message={**message, "text": "Старт в 11"}, sync_list_messages=ref,
        sync_react_message={**message, "emoji": "👍"}, sync_mark_message_read=message,
        sync_create_thread={**ref, "root_message_id": key, "title": "Время старта"},
    )
    assert "Старт в 11" in str(edited["sync_list_messages"]) and edited["sync_mark_message_read"]["read"] is True
    thread: JsonObject = {"thread_id": edited["sync_create_thread"]["thread_id"]}
    response = await chat(
        skills, "Проверь ветку, подтверди участие и отметь канал прочитанным.",
        "Подтвердила участие в ветке, канал прочитан.",
        sync_get_thread=thread, sync_list_threads=ref, sync_send_message={**ref, **thread, "text": "Участвую"},
        sync_list_thread_messages={**ref, **thread}, sync_mark_channel_read=ref,
    )
    for name in ("sync_get_thread", "sync_list_threads"):
        assert "Время старта" in str(response[name])
    assert "Участвую" in str(response["sync_list_thread_messages"])
    assert response["sync_mark_channel_read"]["read"] is True
    removed = await chat(
        skills, "Удали подтверждение участия и проверь ветку.", "Подтверждение удалено.",
        sync_delete_message={**ref, "message_id": response["sync_send_message"]["message_id"]},
        sync_list_thread_messages={**ref, **thread},
    )
    assert "Участвую" not in str(removed["sync_list_thread_messages"])


@pytest.mark.parametrize(("tool", "settings", "when"), [
    pytest.param("schedule_one_time_task", {"run_at": "2099-01-01T10:00:00Z"}, "1 января 2099 в 10 по UTC", id="once"),
    pytest.param("schedule_cron_task", {"cron": "0 9 1 1 *", "timezone": "Europe/Berlin"}, "1 января в 9 по Берлину", id="cron"),
    pytest.param("schedule_interval_task", {"interval_minutes": 1440}, "каждые сутки", id="daily"),
])
async def test_lara_schedule(chat: LaraChat, tool: str, settings: JsonObject, when: str) -> None:
    skills = ("worktracker-platform", "work-tracking")
    reminder: JsonObject = {"content_type": "message", "content": "Проверить отчёт", **settings}
    scheduled = await chat(
        skills, f"Напомни проверить отчёт {when}.", "Добавила напоминание и сверила расписание.",
        **{tool: reminder, "list_scheduled_tasks": {}},
    )
    key = scheduled[tool]["schedule_task_id"]
    assert str(key) in str(scheduled["list_scheduled_tasks"]["items"])
    cancelled = await chat(
        skills, "Убери это напоминание.", "Напоминание отменено.",
        cancel_scheduled_task={"schedule_task_id": key}, list_scheduled_tasks={},
    )
    assert cancelled["cancel_scheduled_task"]["cancelled"] is True
    saved = tool_rows(cancelled["list_scheduled_tasks"]["items"])
    assert [row["status"] for row in saved if row["schedule_task_id"] == key] == ["cancelled"]


_CATALOG = ("documents-platform", "documents-catalog", "document-workspace")


async def test_lara_archive(chat: LaraChat, unique_id: str) -> None:
    result = await chat(
        _CATALOG, "Создай закрытую папку для документов отдела.", "Создала папку отдела.",
        documents_create_catalog={"title": "Отдел", "company_visible": False},
    )
    folder: JsonObject = {"catalog_id": result["documents_create_catalog"]["catalog_id"]}
    title = f"Счёт {unique_id}"
    prepared = await chat(
        _CATALOG, "Переименуй папку в «Бухгалтерия», добавь пустой счёт и создай архив.",
        "Подготовила папки и новый документ.",
        documents_update_catalog={**folder, "title": "Бухгалтерия"},
        documents_create_empty={**folder, "title": title, "document_type": "word"},
        documents_create_catalog={"title": "Архив", "company_visible": False},
    )
    assert prepared["documents_update_catalog"]["title"] == "Бухгалтерия"
    archive: JsonObject = {"catalog_id": prepared["documents_create_catalog"]["catalog_id"]}
    ref: JsonObject = {"file_id": prepared["documents_create_empty"]["file_id"]}
    copied = await chat(
        _CATALOG, "Дай ссылку на счёт, назови его «Оплата» и сделай копию в архиве.",
        "Сохранила копию и проверила ссылку на исходник.",
        documents_rename={**ref, "title": "Оплата"}, documents_get_link=ref,
        documents_copy={**ref, **archive, "title": title}, documents_list_catalog=archive,
    )
    key = copied["documents_copy"]["file_id"]
    assert key != ref["file_id"] and str(key) in str(copied["documents_list_catalog"])
    assert str(ref["file_id"]) in str(copied["documents_get_link"])
    copy: JsonObject = {"file_id": key}
    moved = await chat(
        _CATALOG, "Перенеси копию в бухгалтерию, проверь поиск и отправь копию в корзину.",
        "Поиск нашёл перенесённую копию. Сейчас она в корзине.",
        documents_move={**copy, **folder}, documents_find={**folder, "query": unique_id, "mode": "lexical"},
        documents_delete=copy, documents_list_deleted={},
    )
    assert moved["documents_move"]["catalog_id"] == folder["catalog_id"]
    assert str(key) in str(moved["documents_find"]) and str(key) in str(moved["documents_list_deleted"])
    restored = await chat(
        _CATALOG, "Восстанови копию в исходную папку.", "Документ снова в папке.",
        documents_restore=copy, documents_list_catalog=folder,
    )
    assert str(key) in str(restored["documents_list_catalog"])
    removed = await chat(
        _CATALOG, "Удали навсегда только эту тестовую копию.", "Удалила копию. Оригинал на месте.",
        documents_delete=copy, documents_permanent_delete=copy, documents_list_deleted={}, documents_list_catalog=folder,
    )
    assert str(key) not in str(removed["documents_list_deleted"]) and str(key) not in str(removed["documents_list_catalog"])
    assert str(ref["file_id"]) in str(removed["documents_list_catalog"])


async def test_lara_catalog(chat: LaraChat, colleague: str) -> None:
    created = await chat(
        _CATALOG, "Создай закрытую папку справки.", "Создала папку справки.",
        documents_create_catalog={"title": "Справка", "company_visible": False},
    )
    key = created["documents_create_catalog"]["catalog_id"]
    folder: JsonObject = {"catalog_id": key}
    ref: JsonObject = {"resource_kind": "catalog", "resource_id": key}
    granted = await chat(
        _CATALOG, "Добавь коллегу в папку и включи просмотр по ссылке.", "Добавила коллегу и включила просмотр.",
        documents_add_catalog_member={**folder, "user_id": colleague}, documents_list_catalog_members=folder,
        documents_patch_access={**ref, "link_enabled": True, "link_permission": "viewer"},
    )
    assert colleague in str(granted["documents_list_catalog_members"]["items"])
    original = granted["documents_patch_access"]["public_url"]
    assert isinstance(original, str) and "/documents/p/" in original
    indexed = await chat(
        _CATALOG, "Обнови ссылку, отключи её и проиндексируй папку.", "Ссылка отключена. Индекс создан.",
        documents_rotate_public_link=ref, documents_patch_access={**ref, "link_enabled": False},
        documents_get_access=ref, documents_catalog_rag_enable=folder, documents_catalog_rag_status=folder,
    )
    assert indexed["documents_rotate_public_link"]["public_url"] != original
    assert indexed["documents_get_access"]["link_enabled"] is False
    assert indexed["documents_catalog_rag_status"]["enabled"] is True
    disabled = await chat(
        _CATALOG, "Проверь перестроение индекса и отключи индексацию.", "Папка пуста. Индексация выключена.",
        documents_catalog_rag_rebuild=folder, documents_catalog_rag_disable=folder, documents_catalog_rag_status=folder,
    )
    assert disabled["documents_catalog_rag_rebuild"]["enqueued_documents"] == 0
    assert disabled["documents_catalog_rag_status"]["enabled"] is False


async def test_lara_files(
    chat: LaraChat, unique_id: str, flows_client_http: AsyncClient, auth_headers_system: dict[str, str],
) -> None:
    skills = ("business-services", "company-files", "document-workspace")
    created = await chat(
        skills, "Создай текстовую памятку по оплате.", "Подготовила текстовый файл.",
        create_file={"original_name": f"pay_{unique_id}.txt", "content_mode": "raw", "content": "Оплата"},
    )
    key = created["create_file"]["file_id"]
    assert isinstance(key, str)
    ref: JsonObject = {"file_id": key}

    async def verify(action: str) -> None:
        previous = {"replace_file": "Оплата", "edit_file": "Оплата завтра", "delete_file": "Оплата сегодня"}
        assert (await download_flow_file(flows_client_http, auth_headers_system, key)).decode() == previous[action]

    chat.before_accept = verify
    edited = await chat(
        skills, "Замени текст на «Оплата завтра», затем исправь срок на сегодня и сверь файл.",
        "В файле указана оплата сегодня.",
        replace_file={**ref, "content": "Оплата завтра"},
        edit_file={**ref, "search_text": "завтра", "replacement_text": "сегодня"}, read_file={"refs": [ref]},
    )
    assert edited["edit_file"]["replacements"] == 1 and "Оплата сегодня" in str(edited["read_file"])
    removed = await chat(
        skills, "Удали тестовую памятку.", "Тестовый файл удалён.", delete_file=ref,
    )
    assert removed["delete_file"]["deleted"] is True
    absent = await flows_client_http.get(f"/frontend/api/v1/files/download/{key}", headers=auth_headers_system)
    assert absent.status_code == 404


@pytest.fixture
async def workspace(unique_id: str, live_stack: LiveStack) -> AsyncIterator[None]:
    assert live_stack.http("google_workspace").startswith(("http://127.0.0.1:", "http://localhost:"))
    company_id, user_id = ui_e2e_company_id(), ui_e2e_owner_user_id()
    assert await IntegrationCredential.by_natural_key(
        company_id=company_id, user_id=user_id, provider=IntegrationProvider.GOOGLE,
        service="workspace", mailbox_binding_id=None,
    ) is None
    now = utcnow()
    credential = IntegrationCredential(
        credential_id=f"workspace-{unique_id}", company_id=company_id, user_id=user_id,
        provider=IntegrationProvider.GOOGLE, service="workspace", access_token=OAUTH_USER_TOKEN,
        expires_at=now + timedelta(hours=1), created_at=now, updated_at=now,
    )
    _ = await IntegrationCredential.upsert_by_credential_id(credential)
    try:
        yield
    finally:
        _ = await IntegrationCredential.delete_by_user_provider_service(
            company_id=company_id, user_id=user_id, provider=IntegrationProvider.GOOGLE, service="workspace",
        )


@pytest.mark.usefixtures("workspace")
async def test_lara_google_docs(chat: LaraChat) -> None:
    skills = ("business-services", "google-docs")
    created = await chat(
        skills, "Создай документ Google для плана доставки.", "Создала документ для плана.",
        gdocs_create_document={"title": "План доставки"},
    )
    doc: JsonObject = {"document_id": created["gdocs_create_document"]["document_id"]}
    changed = await chat(
        skills, "Добавь «Выезд утром», поставь в начале плюс, поменяй утро на вечер и прочти результат.",
        "В документе «+Выезд вечером».",
        gdocs_append_text={**doc, "text": "Выезд утром"}, gdocs_insert_text={**doc, "index": 1, "text": "+"},
        gdocs_find_replace={**doc, "find": "утром", "replace": "вечером"}, gdocs_read_document=doc,
    )
    assert "+Выезд вечером" in str(changed["gdocs_read_document"]["text"])
    saved = await chat(
        skills, "Убери плюс и дай пробному читателю доступ для просмотра.", "Плюс убран, просмотр открыт читателю.",
        gdocs_delete_range={**doc, "start_index": 1, "end_index": 2}, gdocs_read_document=doc,
        gdocs_share_document={**doc, "email": "reader@example.invalid", "role": "reader"},
    )
    assert str(saved["gdocs_read_document"]["text"]).strip() == "Выезд вечером"
    assert saved["gdocs_share_document"]["document_id"] == doc["document_id"]


@pytest.mark.usefixtures("workspace")
async def test_lara_google_sheets(chat: LaraChat) -> None:
    skills = ("platform-workspace", "google-sheets")
    created = await chat(
        skills, "Создай таблицу поставок.", "Таблица поставок создана.", sheets_create_spreadsheet={"title": "Поставки"},
    )
    ref: JsonObject = {"spreadsheet_id": created["sheets_create_spreadsheet"]["spreadsheet_id"]}
    tab = await chat(
        skills, "Добавь лист «Черновик», проверь его и открой таблицу тестовому читателю.",
        "Лист на месте. Открыла просмотр.",
        sheets_get_metadata=ref, sheets_add_sheet={**ref, "title": "Черновик"}, sheets_list_sheets=ref,
        sheets_share={**ref, "email": "reader@example.invalid", "role": "reader"},
    )
    assert tab["sheets_get_metadata"]["spreadsheet_id"] == ref["spreadsheet_id"]
    assert "Черновик" in str(tab["sheets_list_sheets"]) and tab["sheets_share"]["email"] == "reader@example.invalid"
    key: JsonObject = {**ref, "sheet_id": tab["sheets_add_sheet"]["sheet_id"]}
    edited = await chat(
        skills, "Назови черновик «Итоги». На первом листе заполни заголовки и добавь строку.",
        "Внесла заголовки и первую поставку.",
        sheets_rename_sheet={**key, "title": "Итоги"}, sheets_update_values={**ref, "range": "Sheet1!A1", "values": [["Город"]]},
        sheets_batch_update_values={**ref, "data": [{"range": "Sheet1!B1", "values": [["Сумма"]]}]},
        sheets_append_rows={**ref, "range": "Sheet1!A1:B2", "values": [["Омск", 12]]},
        sheets_get_values={**ref, "range": "Sheet1!A1:B2"},
    )
    assert edited["sheets_rename_sheet"]["title"] == "Итоги"
    values = edited["sheets_get_values"]["values"]
    assert "Город" in str(values) and "Сумма" in str(values) and "Омск" in str(values)
    cleared = await chat(
        skills, "Очисти заголовки и удали лист итогов. Сверь изменения.",
        "Заголовки и лист итогов удалены.",
        sheets_clear_values={**ref, "range": "Sheet1!A1"}, sheets_batch_clear_values={**ref, "ranges": ["Sheet1!B1"]},
        sheets_batch_get_values={**ref, "ranges": ["Sheet1!A1", "Sheet1!B1"]},
        sheets_delete_sheet=key, sheets_list_sheets=ref,
    )
    assert "Город" not in str(cleared["sheets_batch_get_values"]) and "Сумма" not in str(cleared["sheets_batch_get_values"])
    assert "Итоги" not in str(cleared["sheets_list_sheets"])


async def test_lara_mail(chat: LaraChat, di: FlowsDi, unique_id: str, colleague: str) -> None:
    company = await Company.get(ui_e2e_company_id())
    owner = await User.get(ui_e2e_owner_user_id())
    assert company is not None and owner is not None
    with employee_context(owner, company):
        account = await connect_greenmail(di, company, owner, local_part=f"delivery{unique_id}")
        binding = account.binding
        address = binding.email_address
        subject = f"receipt-{unique_id}"
        await smtp_deliver(
            to_address=address, from_address="inbound@external.example", subject=subject, body="Проверка складской ведомости",
        )
        assert await imap_uids(address, account.password, folder="INBOX", subject=subject, timeout=10)
        _ = await account.service.ensure_standard_folders(binding.mailbox_binding_id, company_id=company.company_id)
        sync = await account.service.sync_binding(binding, max_new_messages=50)
        assert sync.skipped_reason is None
    skills = ("business-services", "mail-workspace")
    ref: JsonObject = {"mailbox_binding_id": binding.mailbox_binding_id}
    listing = await chat(
        skills, "Сделай ящик основным и покажи входящие.",
        "Ящик доступен. Во входящих есть письмо о ведомости.",
        mail_set_default_binding=ref, mail_list_folders=ref,
        mail_list_messages={**ref, "folder": "INBOX"},
    )
    assert "INBOX" in str(listing["mail_list_folders"]) and listing["mail_set_default_binding"]["is_default"] is True
    default = await MailboxBinding.by_mailbox_binding_id(company.company_id, binding.mailbox_binding_id)
    assert default and default.is_default
    msg = next(row for row in tool_rows(listing["mail_list_messages"]["items"]) if row["subject"] == subject)
    message: JsonObject = {**ref, "folder": "INBOX", "uid": str(msg["uid"])}
    result = await chat(
        skills, "Найди ведомость, проверь переписку и пометь письмо прочитанным.",
        "Письмо с ведомостью найдено и отмечено прочитанным.",
        mail_search_messages={**ref, "folder": "INBOX", "q": "ведомости"},
        mail_get_message=message, mail_get_thread=message, mail_set_flags={**message, "seen": True},
    )
    assert "ведомости" in str(result["mail_get_message"])
    assert subject in str(result["mail_get_thread"]) and subject in str(result["mail_search_messages"])
    stored = await StoredMailMessage.by_binding_folder_uid(
        binding.mailbox_binding_id, folder="INBOX", uid=int(str(msg["uid"])),
    )
    assert stored and stored.unread is False
    out = f"reply-{unique_id}"

    async def verify(action: str) -> None:
        if action in ("mail_save_draft", "mail_send"):
            assert not await imap_uids(address, account.password, folder="INBOX", subject=out)
            drafts = await imap_uids(address, account.password, folder="Drafts", subject=out)
            assert len(drafts) == int(action == "mail_send")
        if action == "mail_move_message":
            assert await imap_uids(address, account.password, folder="INBOX", subject=subject)
            assert not await imap_uids(address, account.password, folder="Trash", subject=subject)

    chat.before_accept = verify
    mail: JsonObject = {**ref, "to_addresses": [address], "subject": out, "body_text": "Проверено"}
    _ = await chat(
        skills, "Сохрани черновик и отправь тестовое письмо себе.", "Черновик сохранён, письмо отправлено.",
        mail_save_draft=mail, mail_send=mail,
    )
    assert len(await imap_uids(address, account.password, folder="INBOX", subject=out, timeout=10)) == 1
    moved = await chat(
        skills, "Перемести исходное письмо в корзину и обнови почту.", "Письмо в корзине, обновление запущено.",
        mail_move_message={**message, "destination_folder": "Trash"}, mail_sync_now=ref,
    )
    assert moved["mail_sync_now"]["accepted"] is True
    assert await imap_uids(address, account.password, folder="Trash", subject=subject, timeout=10)
    assert not await imap_uids(address, account.password, folder="INBOX", subject=subject)
    with employee_context(owner, company):
        group = await account.service.bind_mailbox(
            MailboxBindingCreatePayload(kind=MailboxBindingKind.ROLE, local_part=f"group{unique_id}", provision=False),
            company_id=company.company_id,
        )
    ref = {"mailbox_binding_id": group.mailbox_binding_id}
    member: JsonObject = {**ref, "user_id": colleague}
    initial = await chat(
        skills, "Добавь коллегу в общий ящик и проверь участников.", "Коллега в списке.",
        mail_add_member={**member, "role": "member"}, mail_list_members=ref,
    )
    assert colleague in str(initial["mail_list_members"]["items"])
    final = await chat(
        skills, "Отзови доступ и проверь состав.", "Коллега удалён из списка участников.",
        mail_remove_member=member, mail_list_members=ref,
    )
    assert colleague not in str(final["mail_list_members"]["items"])
