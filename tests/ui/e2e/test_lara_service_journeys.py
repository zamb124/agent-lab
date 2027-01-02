"""Browser conversations with persisted cross-turn service data and readback."""

import asyncio
from collections.abc import AsyncIterator
from datetime import timedelta
from uuid import uuid4

import pytest
from httpx2 import AsyncClient
from playwright.async_api import Page, expect

from apps.flows.di import FlowsDi
from apps.frontend.di import FrontendDi
from apps.sync.models.channel import SyncChannel
from apps.sync.models.channel_member import SyncChannelMember
from apps.sync.models.message import SyncMessage
from apps.wiki.models.comment import WikiComment
from apps.wiki.models.page import WikiPage
from core.documents.catalog import DocumentCatalog
from core.integrations.models import IntegrationCredential, IntegrationProvider
from core.mail.models import (
    MailboxBinding,
    MailboxBindingCreatePayload,
    MailboxBindingKind,
    StoredMailMessage,
)
from core.models.identity_models import Company, User
from core.types import JsonObject, parse_json_value, require_json_object
from core.utils.time import utcnow
from core.worktracker.models import QueueAssignment, WorkItem
from tests.core.mail.accounts import connect_greenmail
from tests.core.mail.greenmail import greenmail_create_user, imap_uids, smtp_deliver
from tests.fixtures.clients import ServiceClients
from tests.fixtures.google_api_emulator.handle import OAUTH_USER_TOKEN
from tests.fixtures.office_files import download_flow_file
from tests.fixtures.services import LiveStack
from tests.flows.agent_skills_harness import employee_context, tool_rows
from tests.office.access_helpers import extract_public_token, upload_txt_document
from tests.sync.api._helpers import seed_namespace_via_repo
from tests.sync.api._realtime_helpers import connect_ws, wait_frame
from tests.ui.e2e.flows_e2e_helpers import open_current_lara_chat
from tests.ui.e2e.lara_e2e_helpers import LaraChat
from tests.ui.e2e.lara_e2e_helpers import chat as chat
from tests.ui.e2e.lara_e2e_helpers import colleague as colleague
from tests.ui.e2e.office_e2e_helpers import (
    office_api_create_catalog,
    office_e2e_catalog_row,
    office_e2e_delete_document,
    office_e2e_open,
    office_e2e_open_access_modal_catalog,
    office_e2e_select_catalog,
    office_e2e_select_nav_view,
    office_e2e_set_view_mode,
)
from tests.ui.e2e.platform_menu import open_user_menu
from tests.ui.e2e.sync_e2e_helpers import (
    sync_api_add_channel_member,
    sync_api_create_group_channel,
    sync_api_find_message_id_with_text,
    sync_api_post_plain_message,
    sync_api_react_to_message,
    sync_e2e_activate_namespace_for_next_load,
    sync_e2e_open,
    sync_sidebar_channel_nav,
    sync_sidebar_channel_row,
)
from tests.ui.e2e.wiki_e2e_helpers import (
    wiki_api_create_page,
    wiki_e2e_open_page,
    wiki_e2e_tree_row,
)
from tests.ui.e2e.worktracker_e2e_helpers import (
    WORKTRACKER_API_PREFIX,
    worktracker_api_create_queue,
    worktracker_open,
    worktracker_open_task_page,
)
from tests.ui.e2e_worker import ui_e2e_company_id, ui_e2e_owner_user_id
from tests.ui.harness import AppUI, ui_wait_ws_open
from tests.ui.personas import UiTestUser

pytestmark = [pytest.mark.asyncio, pytest.mark.e2e, pytest.mark.timeout(240),
              pytest.mark.usefixtures("taskiq_worker", "flows_service")]


async def test_lara_revisions(
    chat: LaraChat, unique_id: str, frontend_di: FrontendDi, wiki_ui: AppUI,
) -> None:
    skills = ("wiki-platform", "wiki-pages")
    title = f"Возвраты {unique_id}"
    created = await chat(
        skills, "Создай инструкцию по возврату и импортируй памятку.", "Подготовила инструкцию и памятку.",
        wiki_create_page={"title": title, "markdown": "Сохраните чек."},
        wiki_import_markdown={"markdown": "# Памятка\n\nУсловия возврата"},
    )
    page: JsonObject = {"wiki_page_id": created["wiki_create_page"]["wiki_page_id"]}
    note: JsonObject = {"wiki_page_id": created["wiki_import_markdown"]["wiki_page_id"]}
    company = ui_e2e_company_id()
    note_id = str(note["wiki_page_id"])
    original = await WikiPage.alive_page_in_company(company, note_id)
    assert original and "Условия возврата" in original.text_markdown
    chat.targets["wiki_move_page"] = {"wiki_page_id": "Памятка", "parent_page_id": title}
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
    parent = await WikiPage.alive_page_in_company(company, str(page["wiki_page_id"]))
    child = await WikiPage.alive_page_in_company(company, note_id)
    assert parent and parent.is_full_width and child and child.parent_page_id == parent.wiki_page_id
    comment_id = str(comment["wiki_comment_id"])
    question = await WikiComment.in_namespace(company, parent.namespace, comment_id)
    assert question and question.body_markdown == "Нужен оригинал?" and question.resolved_at is None
    for operation in ("wiki_resolve_comment", "wiki_delete_comment"):
        chat.targets[operation] = {"wiki_comment_id": "Нужен оригинал?"}
    review = await chat(
        skills, "Покажи сохранённый текст и версию. Закрой вопрос.",
        "Проверила версию и закрыла вопрос.",
        wiki_get_markdown=page, wiki_get_revision=version, wiki_resolve_comment={**comment, "resolved": True},
    )
    resolved = await WikiComment.in_namespace(company, parent.namespace, comment_id)
    assert resolved and resolved.resolved_at and resolved.resolved_by_user_id == ui_e2e_owner_user_id()
    deleted = await chat(
        skills, "Убери решённый вопрос и проверь список.", "Вопрос удалён.",
        wiki_delete_comment=comment, wiki_list_comments=page,
    )
    assert text in str(review["wiki_get_markdown"]["markdown"])
    assert review["wiki_get_revision"]["wiki_page_id"] == page["wiki_page_id"]
    assert deleted["wiki_delete_comment"]["deleted"] is True and deleted["wiki_list_comments"]["items"] == []
    target = await seed_namespace_via_repo(frontend_di, ui_e2e_company_id(), f"returns_{unique_id}")
    moved = await chat(
        skills, "Верни сохранённую версию и перенеси памятку в раздел возвратов.",
        "Вернула версию и перенесла памятку.",
        wiki_restore_revision=version, wiki_move_page_namespace={**note, "target_namespace": target},
        wiki_get_markdown=page,
    )
    assert moved["wiki_move_page_namespace"]["wiki_page_id"] == note["wiki_page_id"]
    assert str(moved["wiki_get_markdown"]["markdown"]).strip() == "Сохраните чек."
    relocated = await WikiPage.alive_page_in_company(company, note_id)
    assert relocated and relocated.namespace == target and relocated.namespace != original.namespace
    await sync_e2e_activate_namespace_for_next_load(chat.page, target, company_id=company)
    await wiki_e2e_open_page(chat.page, wiki_ui.origin, note_id)
    await expect(chat.page.locator("wiki-page-view .pm-editor")).to_contain_text("Условия возврата")
    _ = await chat.page.screenshot(path=chat.folder / "graph-wiki-moved.png", animations="disabled")


async def test_lara_permissions(
    chat: LaraChat, wiki_client_http: AsyncClient, wiki_ui: AppUI, ui_page_system_member: Page,
    ui_user_system_member: UiTestUser, auth_headers_system_user2: dict[str, str],
) -> None:
    peer = ui_page_system_member
    colleague = ui_user_system_member.user_id
    assert colleague
    skills = ("wiki-platform", "wiki-pages", "wiki-access", "wiki-discovery")
    creation = await chat(
        skills, "Создай страницу для внутренней памятки.", "Создала страницу для команды.",
        wiki_create_page={"title": "Внутренняя памятка", "markdown": "Регламент"},
    )
    key = creation["wiki_create_page"]["wiki_page_id"]
    assert isinstance(key, str)
    await wiki_e2e_open_page(peer, wiki_ui.origin, key)
    row = wiki_e2e_tree_row(peer, key)
    view = peer.locator("wiki-page-view")
    await expect(row).to_be_visible(timeout=15_000)
    await expect(view.locator(".pm-editor")).to_contain_text("Регламент")

    async def verify(stage: str, *, visible: bool, fresh: bool = False) -> None:
        if fresh:
            _ = await peer.reload(wait_until="domcontentloaded")
            await ui_wait_ws_open(peer)
        response = await wiki_client_http.get(f"/wiki/api/v1/pages/{key}", headers=auth_headers_system_user2)
        assert response.status_code == (200 if visible else 403)
        if visible:
            assert require_json_object(parse_json_value(response.text))["can_edit"] is False
            await expect(view.locator(".pm-editor")).to_contain_text("Регламент", timeout=15_000)
            await expect(view.locator("[data-wiki-title]")).to_have_attribute("readonly", "")
            await expect(row).to_be_visible(timeout=15_000)
            if fresh:
                await expect(row).not_to_have_attribute("data-remote-change", "")
            else:
                await expect(row).to_have_attribute("data-remote-change", "")
                await expect(row).to_be_in_viewport()
        else:
            assert "Регламент" not in response.text
            await expect(view.locator(".state")).to_contain_text("Страница недоступна", timeout=15_000)
            await expect(view.locator(".pm-editor")).to_have_count(0)
            await expect(row).to_have_count(0, timeout=15_000)
            await expect(peer.locator("wiki-sidebar")).not_to_contain_text("Внутренняя памятка")
            if not fresh:
                await expect(peer.locator("wiki-sidebar [data-list-removal]")).to_be_visible()
        _ = await peer.screenshot(path=chat.folder / f"graph-rights-{stage}.png", animations="disabled")

    page: JsonObject = {"wiki_page_id": key}
    member: JsonObject = {**page, "user_id": colleague}
    chat.targets = {
        name: {"wiki_page_id": "Внутренняя памятка"}
        for name in ("wiki_set_member", "wiki_remove_member", "wiki_rotate_public_link",
                     "wiki_set_company_visible", "wiki_delete_page", "wiki_restore_page")
    }
    enabled = await chat(
        skills, "Открой памятку по ссылке для проверки.", "Ссылка для чтения готова.",
        wiki_rotate_public_link={**page, "enabled": True, "permission": "viewer"},
    )
    token = str(enabled["wiki_rotate_public_link"]["url"]).rsplit("/", 1)[-1]
    path = f"/wiki/api/v1/public/pages/{token}"
    opened = await wiki_client_http.get(path)
    assert opened.status_code == 200 and key == require_json_object(parse_json_value(opened.text))["wiki_page_id"]
    restricted = await chat(
        skills, "Закрой общий доступ и отключи публичную ссылку.", "Страница закрыта для компании и по ссылке.",
        wiki_set_company_visible={**page, "company_visible": False},
        wiki_rotate_public_link={**page, "enabled": False}, wiki_get_access=page,
    )
    assert (await wiki_client_http.get(path)).status_code == 404
    assert restricted["wiki_get_access"]["company_visible"] is False
    assert restricted["wiki_rotate_public_link"]["enabled"] is False
    await verify("restricted", visible=False)

    async def set_reader(*, grant: bool, stage: str) -> None:
        if grant:
            result = await chat(
                skills, "Дай коллеге доступ на чтение.", "Страница доступна коллеге для чтения.",
                wiki_set_member={**member, "relation": "viewer"}, wiki_get_access=page,
            )
        else:
            result = await chat(
                skills, "Отзови доступ коллеги.", "Доступ коллеги отозван.",
                wiki_remove_member=member, wiki_get_access=page,
            )
        assert (colleague in str(result["wiki_get_access"]["members"])) is grant
        await verify(stage, visible=grant)
        await verify(stage + "-saved", visible=grant, fresh=True)

    await set_reader(grant=True, stage="granted")
    await set_reader(grant=False, stage="revoked")
    await set_reader(grant=True, stage="returned")
    await set_reader(grant=False, stage="closed")
    public = await chat(
        skills, "Снова открой чтение всей компании, оставь ссылку выключенной.", "Чтение открыто только компании.",
        wiki_set_company_visible={**page, "company_visible": True}, wiki_get_access=page,
        wiki_list_backlinks={"target_kind": "wiki_page", "target_id": key},
    )
    assert public["wiki_get_access"]["company_visible"] is True
    assert public["wiki_list_backlinks"]["items"] == []
    assert (await wiki_client_http.get(path)).status_code == 404
    await verify("company", visible=True)
    await verify("company-saved", visible=True, fresh=True)
    chat.record_cycle("wiki_set_company_visible", "graph-rights-restricted", "graph-rights-company", "graph-rights-company-saved")
    chat.record_cycle("wiki_set_member", "graph-rights-granted", "graph-rights-revoked", "graph-rights-revoked-saved")
    chat.record_cycle("wiki_remove_member", "graph-rights-revoked", "graph-rights-returned", "graph-rights-returned-saved")
    removed = await chat(
        skills, "Перемести памятку в корзину.", "Памятка в корзине.", wiki_delete_page=page, wiki_list_deleted={},
    )
    assert str(key) in str(removed["wiki_list_deleted"]["items"])
    restored = await chat(
        skills, "Восстанови памятку и проверь текст.", "Восстановила памятку с регламентом.",
        wiki_restore_page=page, wiki_get_markdown=page,
    )
    assert "Регламент" in str(restored["wiki_get_markdown"]["markdown"])


async def test_lara_board_catalog(chat: LaraChat, unique_id: str, worktracker_ui: AppUI) -> None:
    await _catalog_journey(chat, unique_id, worktracker_ui, board=True)


async def test_lara_queue_catalog(chat: LaraChat, unique_id: str, worktracker_ui: AppUI) -> None:
    await _catalog_journey(chat, unique_id, worktracker_ui, board=False)


async def _catalog_journey(chat: LaraChat, unique_id: str, ui: AppUI, *, board: bool) -> None:
    kind = "board" if board else "queue"
    subject = "доску" if board else "очередь"
    skills = ("worktracker-platform", "work-boards" if board else "work-queues", "work-tracking")
    path = "/worktracker/board" if board else "/worktracker/queues"
    create, update = f"work_{kind}_create", f"work_{kind}_update"
    key = "board_id" if board else "work_queue_id"
    initial, renamed = f"Отгрузки {unique_id}", f"Логистика {unique_id}"
    row = "worktracker-board-picker .item[data-entry]" if board else ".queue-row"
    viewer = await chat.page.context.new_page()
    saved = await chat.page.context.new_page()

    async def open_list(page: Page) -> None:
        await worktracker_open(page, ui, path)
        if board:
            await page.locator("worktracker-board-picker .trigger").click()
            await expect(page.locator("worktracker-board-picker .menu")).to_be_visible()
        else:
            await expect(page.locator(".queue-list, platform-empty-state[icon=layers]").first).to_be_visible()

    async def verify(step: str, name: str) -> None:
        current = viewer.locator(row).filter(has_text=name)
        await expect(current).to_be_visible(timeout=12_000)
        await expect(current).to_have_attribute("data-remote-change", "")
        await expect(current).to_be_in_viewport()
        await expect(current).not_to_have_css("background-color", "rgba(0, 0, 0, 0)")
        stem = f"graph-catalog-{kind}-{step}"
        _ = await viewer.screenshot(path=chat.folder / f"{stem}.png", animations="disabled")
        await open_list(saved)
        restored = saved.locator(row).filter(has_text=name)
        await expect(restored).to_be_visible()
        await restored.scroll_into_view_if_needed()
        await expect(saved.locator(f"{row}[data-remote-change]")).to_have_count(0)
        _ = await saved.screenshot(path=chat.folder / f"{stem}-saved.png", animations="disabled")

    async def unchanged(action: str) -> None:
        if action == create:
            await expect(viewer.locator(row).filter(has_text=initial)).to_have_count(0)
        else:
            await expect(viewer.locator(row).filter(has_text=previous)).to_be_visible()

    chat.before_accept = unchanged
    previous = initial
    try:
        await open_list(viewer)
        params: JsonObject = {"name": initial, "namespace" if board else "work_queue_slug": f"ship_{unique_id}"}
        result = await chat(skills, f"Создай {subject} «{initial}».", "Готово.", **{create: params})
        await verify("created", initial)
        for step, name in (("renamed", renamed), ("returned", initial)):
            chat.targets[update] = {key: previous}
            payload: JsonObject = {key: result[create][key], "name": name}
            _ = await chat(skills, f"Переименуй {subject} «{previous}» в «{name}».", f"Новое название — {name}.",
                           **{update: payload})
            await verify(step, name)
            await expect(viewer.locator(row).filter(has_text=previous)).to_have_count(0)
            previous = name
    finally:
        chat.before_accept = None
        await saved.close()
        await viewer.close()


async def test_lara_boards(chat: LaraChat, unique_id: str) -> None:
    skills = ("worktracker-platform", "work-boards", "work-items", "work-tracking")
    title = f"Логистика {unique_id}"
    created = await chat(
        skills, "Создай доску отдела доставки.", "Доска создана.",
        work_board_create={"name": title, "namespace": f"shipping-{unique_id}"},
    )
    board = created["work_board_create"]
    ref: JsonObject = {"board_id": board["board_id"]}
    chat.targets["work_board_update"] = {"board_id": title}
    changed = await chat(
        skills, "Назови доску «Доставка». Добавь мне задачу проверить склад.",
        "Изменила название и добавила задачу.",
        work_board_update={**ref, "name": "Доставка"}, work_board_get=ref,
        work_item_create={**ref, "title": "Проверить склад", "namespace": board["namespace"],
                          "assignee_type": "user", "assignee_user_id": ui_e2e_owner_user_id()},
    )
    assert changed["work_board_get"]["name"] == "Доставка"
    assert changed["work_item_create"]["board_id"] == ref["board_id"]
    item: JsonObject = {"work_item_id": changed["work_item_create"]["work_item_id"]}
    chat.targets["work_item_complete"] = {"work_item_id": "Проверить склад"}
    done = await chat(
        skills, "Склад проверен. Закрой задачу и проверь список открытых.", "Задача больше не в открытых.",
        work_item_complete={**item, "resolution_text": "Проверено"},
        work_item_list={**item, "exclude_terminal": True},
    )
    assert done["work_item_complete"]["newly_terminal"] is True and done["work_item_list"]["items"] == []


async def test_lara_board_cards(chat: LaraChat, unique_id: str, worktracker_ui: AppUI) -> None:
    skills = ("worktracker-platform", "work-boards", "work-items", "work-tracking")
    title = "Сверить накладную"
    created = await chat(
        skills, "Создай доску проверки.", "Доска создана.",
        work_board_create={"name": "Проверка", "namespace": f"check-{unique_id}"},
    )
    board = created["work_board_create"]
    path = f"/worktracker/board?board_id={board['board_id']}"
    viewer = await chat.page.context.new_page()
    saved = await chat.page.context.new_page()
    cards = viewer.locator(".card-wrap").filter(has_text=title)
    owner = ui_e2e_owner_user_id()
    assignee = ""

    async def unchanged(action: str) -> None:
        nonlocal assignee
        if action == "work_item_create":
            subject = chat.page.locator('.tool-review mark[data-target="assignee_user_id"]')
            await expect(subject).to_be_visible()
            assignee = (await subject.inner_text()).strip()
            assert assignee and assignee != owner
            await expect(cards).to_have_count(0)
        elif action == "work_item_complete":
            await expect(viewer.locator(".column").filter(has_text="To do").locator(".card-wrap")).to_contain_text(title)

    async def verify(step: str, column: str) -> None:
        await worktracker_open(saved, worktracker_ui, path)
        for page in (viewer, saved):
            card = page.locator(".column").filter(has_text=column).locator(".card-wrap").filter(has_text=title)
            await expect(card).to_be_visible(timeout=12_000)
            await expect(card).to_be_in_viewport()
            await expect(card.locator(f'platform-user-chip[user-id="{owner}"]')).to_contain_text(assignee)
            if page is viewer:
                await expect(card).to_have_attribute("data-remote-change", "")
                await expect(card).not_to_have_css("background-color", "rgba(0, 0, 0, 0)")
            else:
                await expect(page.locator(".card-wrap[data-remote-change]")).to_have_count(0)
            suffix = "-saved" if page is saved else ""
            _ = await page.screenshot(path=chat.folder / f"graph-board-{step}{suffix}.png", animations="disabled")

    try:
        await worktracker_open(viewer, worktracker_ui, path)
        await expect(viewer.locator(".column-head").filter(has_text="To do")).to_be_visible()
        chat.before_accept = unchanged
        added = await chat(
            skills, "Добавь задачу сверить накладную и назначь мне.", "Задача создана.",
            work_item_create={"board_id": board["board_id"], "namespace": board["namespace"],
                              "title": title, "assignee_type": "user", "assignee_user_id": owner},
        )
        key = str(added["work_item_create"]["work_item_id"])
        await verify("created", "To do")
        chat.targets["work_item_complete"] = {"work_item_id": title}
        done = await chat(
            skills, "Заверши проверку накладной.", "Проверка завершена.",
            work_item_complete={"work_item_id": key, "resolution_text": "Проверено"},
        )
        assert done["work_item_complete"]["newly_terminal"] is True
        await verify("completed", "Done")
        await expect(cards).to_have_count(1)
    finally:
        chat.before_accept = None
        await saved.close()
        await viewer.close()


async def test_lara_queue_access(
    chat: LaraChat, unique_id: str, worktracker_ui: AppUI, worktracker_client_http: AsyncClient,
    ui_page_system_member: Page, ui_user_system_member: UiTestUser, auth_token_system: str,
    auth_headers_system_user2: dict[str, str],
) -> None:
    peer = ui_page_system_member
    colleague = ui_user_system_member.user_id
    assert colleague
    name = "Проверка возвратов"
    created = await worktracker_api_create_queue(
        worktracker_ui.origin, auth_token_system, name=name, slug=f"review_{unique_id}",
    )
    key = require_json_object(created)["work_queue_id"]
    assert isinstance(key, str)
    queue: JsonObject = {"work_queue_id": key}
    member: JsonObject = {**queue, "user_id": colleague}
    skills = ("worktracker-platform", "work-queues", "work-tracking")
    path = "/worktracker/queues"
    api = f"{WORKTRACKER_API_PREFIX}/work-queues/{key}/members"
    row = peer.locator(f'.queue-row[data-entry="{key}"]')
    notice = peer.locator("worktracker-queues-page [data-list-removal]")
    detail = await peer.context.new_page()
    panel = detail.locator("worktracker-queue-detail-page")

    async def verify(*, granted: bool) -> None:
        response = await worktracker_client_http.get(api, headers=auth_headers_system_user2)
        assert response.status_code == (200 if granted else 403)
        if granted:
            assert colleague in response.text
            await expect(panel.locator(f'.member-row platform-user-chip[user-id="{colleague}"]')).to_be_visible(timeout=15_000)
            await expect(panel.locator(".add-block, .member-row platform-button")).to_have_count(0)
            await expect(row).to_be_visible(timeout=15_000)
        else:
            assert ui_e2e_owner_user_id() not in response.text
            await expect(panel.locator("[role=status]")).to_contain_text("Очередь недоступна", timeout=15_000)
            await expect(panel.locator(".member-row, .candidate-row")).to_have_count(0)
            await expect(row).to_have_count(0)

    async def reopen(*, granted: bool) -> None:
        await worktracker_open(peer, worktracker_ui, path)
        await expect(peer.locator(".queue-list, platform-empty-state[icon=layers]").first).to_be_visible()
        await worktracker_open(detail, worktracker_ui, f"{path}/{key}")
        await verify(granted=granted)
        await expect(notice).to_have_count(0)
        if granted:
            await expect(row).not_to_have_attribute("data-remote-change", "")

    async def unchanged(action: str) -> None:
        await verify(granted=action == "work_queue_remove_member")

    async def change_access(stage: str, *, grant: bool) -> None:
        if grant:
            result = await chat(
                skills, "Добавь коллегу в очередь возвратов.", "Коллега добавлен в очередь.",
                work_queue_add_member=member, work_queue_list_members=queue,
            )
            await expect(row).to_have_attribute("data-remote-change", "", timeout=15_000)
            await expect(row).to_be_in_viewport()
        else:
            result = await chat(
                skills, "Убери коллегу из очереди возвратов.", "Доступ к очереди отозван.",
                work_queue_remove_member=member, work_queue_list_members=queue,
            )
            await expect(notice).to_be_visible(timeout=15_000)
            await expect(notice).not_to_contain_text(name)
        assert (colleague in str(result["work_queue_list_members"]["items"])) is grant
        await verify(granted=grant)
        stem = f"graph-queue-access-{stage}"
        _ = await peer.screenshot(path=chat.folder / f"{stem}.png", animations="disabled")
        _ = await detail.screenshot(path=chat.folder / f"{stem}-detail.png", animations="disabled")
        await reopen(granted=grant)
        _ = await peer.screenshot(path=chat.folder / f"{stem}-saved.png", animations="disabled")

    try:
        for action in ("work_queue_add_member", "work_queue_remove_member"):
            chat.targets[action] = {"work_queue_id": name}
        chat.before_accept = unchanged
        await reopen(granted=False)
        await change_access("grant", grant=True)
        await change_access("revoke", grant=False)
        await change_access("restore", grant=True)
        await change_access("close", grant=False)
        chat.record_cycle("work_queue_add_member", "graph-queue-access-grant", "graph-queue-access-revoke",
                          "graph-queue-access-revoke-saved")
        chat.record_cycle("work_queue_remove_member", "graph-queue-access-revoke", "graph-queue-access-restore",
                          "graph-queue-access-restore-saved")
    finally:
        chat.before_accept = None
        await detail.close()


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
    chat.targets["work_queue_update"] = {"work_queue_id": "Поддержка"}
    chat.targets["work_queue_add_member"] = {"work_queue_id": "Поддержка"}

    async def expect_renamed_queue(action: str) -> None:
        # The rejection run keeps the old name. Only an accepted update changes the next preview.
        if action == "work_queue_update":
            chat.targets["work_queue_add_member"] = {"work_queue_id": "Помощь"}

    chat.before_accept = expect_renamed_queue
    added = await chat(
        skills, "Переименуй очередь в «Помощь» и добавь коллегу. Проверь состав.",
        "Очередь переименована, коллега в списке.",
        work_queue_update={**queue, "name": "Помощь"}, work_queue_get_by_slug={"work_queue_slug": slug},
        work_queue_add_member=member, work_queue_list_members=queue,
    )
    chat.before_accept = None
    assert added["work_queue_get_by_slug"]["name"] == "Помощь"
    assert colleague in str(added["work_queue_list_members"]["items"])
    for action in ("work_item_claim", "work_item_assign", "work_item_move", "work_item_cancel"):
        chat.targets[action] = {"work_item_id": "Возврат"}
    _ = await chat(skills, "Возьми заявку из очереди.", "Заявка взята.", work_item_claim=item)
    claimed = await WorkItem.require_in_company(ui_e2e_company_id(), str(item["work_item_id"]))
    assert isinstance(claimed.assignment, QueueAssignment)
    assert claimed.assignment.claimed_by_user_id == ui_e2e_owner_user_id()
    owned = await chat(
        skills, "Закрепи заявку за мной и переведи в работу.", "Заявка закреплена и в работе.",
        work_item_assign={**item, "assignee_type": "user", "assignee_user_id": ui_e2e_owner_user_id()},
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


async def test_lara_task_lifecycle(chat: LaraChat, unique_id: str, worktracker_ui: AppUI) -> None:
    skills = ("worktracker-platform", "work-queues", "work-items", "work-tracking")
    slug = f"orders_{unique_id}"
    backlog: JsonObject = {"assignee_type": "queue", "assignee_queue_slug": slug}
    title = "Проверить накладную"
    created = await chat(
        skills, "Создай очередь заявок и добавь проверку накладной.", "Заявка в очереди.",
        work_queue_create={"work_queue_slug": slug, "name": "Заявки"},
        work_item_create={**backlog, "title": title},
    )
    key = str(created["work_item_create"]["work_item_id"])
    viewer = await chat.page.context.new_page()
    saved = await chat.page.context.new_page()
    owner = ui_e2e_owner_user_id()
    current = ("open", "")
    status = "worktracker-inspector-row:has(.status-control)"
    picker = "worktracker-assignee-picker"

    async def verify(page: Page, state: str, user: str) -> None:
        panel = page.locator("worktracker-detail-inspector:visible").first
        await expect(panel.locator(".state-dot")).to_have_attribute("data-state", state, timeout=12_000)
        caption = {"open": "To do", "in_progress": "In progress", "cancelled": "Отменена"}[state]
        await expect(panel.locator(status).get_by_role("combobox")).to_have_value(caption)
        await expect(panel.locator(picker)).to_have_attribute("user-id", user)
        if not user:
            await expect(panel.locator(picker)).to_contain_text("Заявки")
        await expect(page.locator("worktracker-detail-content").first).to_have_attribute("title-draft", title)

    async def unchanged(_action: str) -> None:
        await verify(viewer, *current)
        entry = await WorkItem.require_in_company(ui_e2e_company_id(), key)
        assert entry.state == current[0]

    async def perform(action: str, prompt: str, reply: str, step: str, state: str, user: str, args: JsonObject) -> None:
        nonlocal current
        chat.targets[action] = {"work_item_id": title}
        result = await chat(skills, prompt, reply, **{action: {"work_item_id": key, **args}})
        assert action in result
        await verify(viewer, state, user)
        if current[0] != state and current[1] != user:
            await expect(viewer.locator("worktracker-detail-inspector:visible").first.locator(status)).to_have_attribute(
                "data-remote-change", "",
            )
        field = picker if current[1] != user else status
        changed = viewer.locator("worktracker-detail-inspector:visible").first.locator(field)
        await expect(changed).to_have_attribute("data-remote-change", "")
        await expect(changed).not_to_have_css("background-color", "rgba(0, 0, 0, 0)")
        await expect(changed).to_be_in_viewport()
        _ = await viewer.screenshot(path=chat.folder / f"graph-life-{step}.png", animations="disabled")
        _ = await worktracker_open_task_page(saved, worktracker_ui, key)
        await verify(saved, state, user)
        await expect(saved.locator("worktracker-detail-inspector [data-remote-change]")).to_have_count(0)
        _ = await saved.screenshot(path=chat.folder / f"graph-life-{step}-saved.png", animations="disabled")
        current = (state, user)

    try:
        _ = await worktracker_open_task_page(viewer, worktracker_ui, key)
        await verify(viewer, *current)
        chat.before_accept = unchanged
        await perform("work_item_claim", "Возьми заявку.", "Заявка взята.", "claimed", "in_progress", owner, {})
        await perform("work_item_move", "Верни исходный статус.", "Заявка открыта.", "reset", "open", owner,
                      {"item_state": "open"})
        await perform("work_item_assign", "Верни заявку в очередь.", "Заявка в очереди.", "returned", "open", "", backlog)
        await perform("work_item_assign", "Назначь меня.", "Вы исполнитель.", "assigned", "open", owner,
                      {"assignee_type": "user", "assignee_user_id": owner})
        await perform("work_item_move", "Начни работу.", "Заявка в работе.", "started", "in_progress", owner,
                      {"item_state": "in_progress"})
        await perform("work_item_move", "Верни статус «Открыта».", "Заявка открыта.", "open", "open", owner,
                      {"item_state": "open"})
        await perform("work_item_assign", "Верни в очередь.", "Заявка в очереди.", "queue", "open", "", backlog)
        await perform("work_item_cancel", "Отмени заявку.", "Заявка отменена.", "cancelled", "cancelled", "", {})
    finally:
        await saved.close()
        await viewer.close()


async def test_lara_sync_live(
    chat: LaraChat, sync_ui: AppUI, unique_id: str, auth_token_system: str, auth_token_system_user2: str,
    ui_page_system_member: Page, ui_user_system_member: UiTestUser,
) -> None:
    """The editor and a second member must see the same changes without reloading."""
    owner, peer = chat.page, ui_page_system_member
    team = f"Экспедиция {unique_id[:7]}"
    original, edited = "Сбор у входа в 10", "Сбор у входа в 11"
    renamed = f"Выезд {unique_id[:7]}"
    channel = await sync_api_create_group_channel(sync_ui.origin, auth_token_system, team)
    assert ui_user_system_member.user_id
    await sync_api_add_channel_member(sync_ui.origin, auth_token_system, channel, ui_user_system_member.user_id)
    await sync_api_post_plain_message(sync_ui.origin, auth_token_system, channel, "Возьмите воду")
    await sync_api_post_plain_message(sync_ui.origin, auth_token_system, channel, original)
    key = await sync_api_find_message_id_with_text(sync_ui.origin, auth_token_system, channel, original)
    ref: JsonObject = {"channel_id": channel, "message_id": key}
    skills = ("sync-platform", "sync-channels", "sync-messaging")

    async def verify(page: Page, title: str, text: str, reacted: bool, *, live: bool) -> None:
        row = page.locator(f'sync-message-bubble[data-id="{key}"]')
        caption = page.locator("sync-chat-header .text .title")
        await expect(caption).to_have_text(title, timeout=10_000)
        await expect(sync_sidebar_channel_nav(page, title)).to_be_visible()
        await expect(row.locator(".body-text")).to_have_text(text)
        await expect(row.locator(".reaction").filter(has_text="👍")).to_have_count(int(reacted))
        other = page.locator("sync-message-bubble").filter(has_text="Возьмите воду")
        await expect(other).to_be_visible()
        await expect(other.locator("[data-remote-change]")).to_have_count(0)
        for part in (caption, row.locator(".body-text"), row.locator(".tail-row")):
            if live:
                await expect(part).to_have_attribute("data-remote-change", "")
                await expect(part).not_to_have_css("box-shadow", "none")
            else:
                assert await part.get_attribute("data-remote-change") is None

    for page in (owner, peer):
        await sync_e2e_open(sync_ui, page)
        await sync_sidebar_channel_nav(page, team).click(timeout=15_000)
        await verify(page, team, original, False, live=False)
    await owner.locator("sync-chat-header .overflow-anchor > button").click()
    await owner.locator('sync-chat-header [data-action="assistant"]').click()
    await expect(owner.locator(chat.selector)).to_be_visible()
    for step, title, text, reacted in (
        ("after", renamed, edited, True), ("return", team, original, False), ("review", renamed, edited, True),
    ):
        async def verify_previous(tool: str) -> None:
            if tool == "sync_react_message" and not reacted:
                review = owner.locator(".tool-review")
                await expect(review.locator('[data-choice="accept"]')).to_have_text("Снять реакцию")
            if tool != "sync_update_channel":
                return
            prior = await SyncChannel.by_channel_id(ui_e2e_company_id(), channel)
            assert prior and prior.name is not None and prior.name == (team if reacted else renamed)
            for view in (owner, peer):
                await expect(view.locator("sync-chat-header .text .title")).to_have_text(prior.name)
                row = view.locator(f'sync-message-bubble[data-id="{key}"]')
                await expect(row.locator(".body-text")).to_have_text(original if reacted else edited)
                await expect(row.locator(".reaction")).to_have_count(int(not reacted))

        chat.before_accept = verify_previous
        _ = await chat(
            skills, f"Назови канал «{title}», поправь время сбора на 11 и добавь 👍." if reacted
            else "Верни исходное название, время и убери мою реакцию.",
            "Обновила название, время и реакцию." if reacted else "Вернула исходное название, время и сняла реакцию.",
            sync_update_channel={"channel_id": channel, "name": title},
            sync_edit_message={**ref, "text": text}, sync_react_message={**ref, "emoji": "👍" if reacted else None},
        )
        for view, role in ((peer, "member"), (owner, "owner")):
            await verify(view, title, text, reacted, live=True)
            if view == owner:
                panel = await owner.locator("flow-ui-drawer[open] .panel").bounding_box()
                message = await owner.locator(f'sync-message-bubble[data-id="{key}"] .bubble').bounding_box()
                assert panel and message and message["x"] + message["width"] < panel["x"]
                await owner.locator(f'sync-message-bubble[data-id="{key}"] .body-text').hover(trial=True, timeout=3000)
                await owner.mouse.move(1, 1)
            _ = await view.screenshot(path=chat.folder / f"graph-sync-{role}-{step}.png", animations="disabled")
        assert await sync_api_find_message_id_with_text(sync_ui.origin, auth_token_system, channel, text) == key
        saved = await SyncMessage.by_message_id(key)
        assert saved and any(r["emoji"] == "👍" for r in saved.reactions) == reacted
        latest = await SyncChannel.by_channel_id(ui_e2e_company_id(), channel)
        assert latest and latest.name == title
        _ = await peer.reload()
        await verify(peer, title, text, reacted, live=False)
        _ = await peer.screenshot(path=chat.folder / f"graph-sync-reopened-{step}.png", animations="disabled")
        await expect(peer.locator(".restore-change")).to_have_count(0)

    # Same emoji from two accounts. Returning our own state must leave the other vote in place.
    await sync_api_react_to_message(sync_ui.origin, auth_token_system_user2, channel, key, "👍")
    message_row = f'sync-message-bubble[data-id="{key}"]'
    own = owner.locator(message_row)
    theirs = peer.locator(message_row)
    title_undo = owner.get_by_role("button", name="Вернуть название канала")
    text_undo = own.get_by_role("button", name="Вернуть текст сообщения")
    remove = own.get_by_role("button", name="Снять мою реакцию 👍 · 2")
    await expect(theirs.locator(".reaction.mine")).to_have_text("👍 2")
    await expect(peer.locator(".restore-change")).to_have_count(0)
    for button in (title_undo, text_undo, remove):
        await expect(button).to_be_in_viewport(ratio=0.99)
        await button.hover(trial=True, timeout=3000)
    await owner.mouse.move(1, 1)
    _ = await owner.screenshot(path=chat.folder / "graph-sync-both.png", animations="disabled")
    await remove.press("Enter")
    await expect(own.locator(".reaction")).to_have_attribute("aria-pressed", "false")
    await expect(theirs.locator(".reaction.mine")).to_have_text("👍 1")
    await expect(theirs.locator(".tail-row")).to_have_attribute("data-remote-change", "")
    await text_undo.click()
    await expect(theirs.locator(".body-text")).to_have_text(original)
    await expect(theirs.locator(".body-text")).to_have_attribute("data-remote-change", "")
    await expect(text_undo).to_have_count(0)
    await expect(owner.locator("sync-chat-header .title")).to_have_text(renamed)
    await owner.mouse.move(1, 1)
    _ = await owner.screenshot(path=chat.folder / "graph-sync-only-text.png", animations="disabled")
    await title_undo.click()
    await expect(title_undo).to_have_count(0)
    for view, role in ((owner, "owner"), (peer, "member")):
        caption = view.locator("sync-chat-header .text .title")
        await expect(caption).to_have_text(team)
        await expect(caption).to_have_attribute("data-remote-change", "")
        await expect(sync_sidebar_channel_nav(view, team)).to_be_visible()
        await expect(view.locator(message_row).locator(".body-text")).to_have_text(original)
        await expect(view.locator(message_row).locator(".reaction")).to_have_text("👍 1")
        await expect(view.locator("sync-message-bubble").filter(has_text="Возьмите воду")).to_be_visible()
        _ = await view.screenshot(path=chat.folder / f"graph-sync-{role}-undo.png", animations="disabled")
        _ = await view.reload()
        await expect(caption).to_have_text(team)
        await expect(view.locator(message_row).locator(".body-text")).to_have_text(original)
        await expect(view.locator(message_row).locator(".reaction")).to_have_attribute(
            "aria-pressed", "true" if view == peer else "false",
        )
        await expect(view.locator("sync-channel-page [data-remote-change], .restore-change")).to_have_count(0)
        _ = await view.screenshot(path=chat.folder / f"graph-sync-{role}-saved.png", animations="disabled")
    assert await sync_api_find_message_id_with_text(sync_ui.origin, auth_token_system, channel, original) == key
    remaining = await SyncMessage.by_message_id(key)
    assert remaining and [r["user_id"] for r in remaining.reactions] == [ui_user_system_member.user_id]
    persisted = await SyncChannel.by_channel_id(ui_e2e_company_id(), channel)
    assert persisted and persisted.name == team


async def test_lara_sync_invite(
    chat: LaraChat, sync_ui: AppUI, unique_id: str, sync_client_http: AsyncClient,
    ui_page_system_member: Page, ui_user_system_member: UiTestUser, auth_headers_system_user2: dict[str, str],
) -> None:
    peer = ui_page_system_member
    colleague = ui_user_system_member.user_id
    assert colleague
    skills = ("sync-platform", "sync-channels")
    title = f"Маршрут {unique_id[:7]}"
    await sync_e2e_open(sync_ui, peer)
    row = sync_sidebar_channel_row(peer, title)
    created = await chat(
        skills, "Создай закрытый канал для маршрута.", "Закрытый канал создан.",
        sync_create_channel={"type": "topic", "name": title, "namespace": "default", "is_private": True},
    )
    key = created["sync_create_channel"]["channel_id"]
    assert isinstance(key, str)
    path = f"/sync/api/v1/channels/{key}/members"

    async def unchanged(action: str) -> None:
        assert action == "sync_add_channel_member"
        response = await sync_client_http.get(path, headers=auth_headers_system_user2)
        assert response.status_code == 403
        assert ui_e2e_owner_user_id() not in response.text
        await expect(row).to_have_count(0)
        _ = await peer.screenshot(path=chat.folder / "graph-invite-declined.png", animations="disabled")

    chat.before_accept = unchanged
    chat.targets["sync_add_channel_member"] = {"channel_id": title}
    result = await chat(
        skills, "Пригласи коллегу в канал маршрута.", "Коллега добавлен в канал.",
        sync_add_channel_member={"channel_id": key, "user_id": colleague},
        sync_list_channel_members={"channel_id": key},
    )
    assert colleague in str(result["sync_list_channel_members"])
    await expect(row).to_have_attribute("data-remote-change", "", timeout=15_000)
    await expect(row).not_to_have_css("box-shadow", "none")
    await expect(row).to_be_in_viewport()
    _ = await peer.screenshot(path=chat.folder / "graph-invite-granted.png", animations="disabled")
    response = await sync_client_http.get(path, headers=auth_headers_system_user2)
    assert response.status_code == 200 and colleague in response.text
    await sync_sidebar_channel_nav(peer, title).click()
    await expect(peer.locator("sync-chat-header .title")).to_have_text(title)
    empty = peer.locator('sync-message-list platform-empty-state[icon="chat"]')
    await expect(empty).to_be_visible(timeout=15_000)
    _ = await peer.screenshot(path=chat.folder / "graph-invite-open.png", animations="disabled")
    _ = await peer.reload(wait_until="domcontentloaded")
    await ui_wait_ws_open(peer)
    await expect(peer.locator("sync-chat-header .title")).to_have_text(title, timeout=15_000)
    await expect(row).to_be_visible()
    await expect(row).not_to_have_attribute("data-remote-change", "")
    await expect(empty).to_be_visible(timeout=15_000)
    _ = await peer.screenshot(path=chat.folder / "graph-invite-saved.png", animations="disabled")


async def test_lara_sync_arrivals(chat: LaraChat, sync_ui: AppUI, unique_id: str) -> None:
    skills = ("sync-platform", "sync-channels", "sync-messaging")
    title = f"Экспедиция {unique_id[:7]}"
    text = "Отправляемся в четверг."
    viewer = await chat.page.context.new_page()
    saved = await chat.page.context.new_page()
    row = sync_sidebar_channel_row(viewer, title)
    bubble = viewer.locator("sync-message-bubble").filter(has_text=text)
    notice = viewer.locator("sync-message-list [data-list-removal]")

    async def unchanged(action: str) -> None:
        if action == "sync_create_channel":
            await expect(row).to_have_count(0)
        elif action == "sync_send_message":
            await expect(bubble).to_have_count(0)
        elif action == "sync_delete_message":
            await expect(bubble).to_be_visible()
            await expect(notice).to_have_count(0)

    async def capture(step: str, page: Page = viewer) -> None:
        _ = await page.screenshot(path=chat.folder / f"graph-sync-arrival-{step}.png", animations="disabled")

    async def reopen() -> None:
        await sync_e2e_open(sync_ui, saved)
        fresh = sync_sidebar_channel_row(saved, title)
        await expect(fresh).to_be_visible(timeout=12_000)
        assert await fresh.get_attribute("data-remote-change") is None
        await sync_sidebar_channel_nav(saved, title).click()
        await expect(saved.locator("sync-message-list .scroll")).to_be_visible()

    try:
        await sync_e2e_open(sync_ui, viewer)
        chat.before_accept = unchanged
        result = await chat(
            skills, "Создай закрытый канал экспедиции.", "Канал создан.",
            sync_create_channel={"type": "topic", "name": title, "namespace": "default", "is_private": True},
        )
        key = str(result["sync_create_channel"]["channel_id"])
        await expect(row).to_have_attribute("data-remote-change", "", timeout=12_000)
        await expect(row).not_to_have_css("box-shadow", "none")
        await expect(row).to_be_in_viewport()
        await capture("channel")
        await sync_sidebar_channel_nav(viewer, title).click()
        await expect(viewer.locator("sync-message-list .scroll")).to_be_visible()
        await reopen()
        await capture("channel-saved", saved)
        chat.targets["sync_send_message"] = {"channel_id": title}
        sent = await chat(
            skills, "Сообщи об отправлении в четверг.", "Сообщение отправлено.",
            sync_send_message={"channel_id": key, "text": text},
        )
        message = str(sent["sync_send_message"]["message_id"])
        await expect(bubble).to_have_attribute("data-id", message)
        stack = bubble.locator(".bubble-stack")
        await expect(stack).to_have_attribute("data-remote-change", "")
        await expect(stack).not_to_have_css("box-shadow", "none")
        await expect(stack).to_be_in_viewport()
        await capture("sent")
        await reopen()
        await expect(saved.locator(f'sync-message-bubble[data-id="{message}"]')).to_contain_text(text)
        await expect(saved.locator("sync-message-list [data-remote-change]")).to_have_count(0)
        await capture("sent-saved", saved)
        chat.targets["sync_delete_message"] = {"message_id": text}
        _ = await chat(
            skills, "Удали объявление об отправлении.", "Сообщение удалено.",
            sync_delete_message={"channel_id": key, "message_id": message},
        )
        await expect(bubble).to_have_count(0)
        await expect(notice).to_contain_text("Убрано из списка")
        await expect(notice).to_be_in_viewport()
        await capture("removed")
        await reopen()
        await expect(saved.locator("sync-message-list platform-empty-state")).to_be_visible()
        await expect(saved.locator("sync-message-list [data-remote-change]")).to_have_count(0)
        await capture("removed-saved", saved)
    finally:
        chat.before_accept = None
        await viewer.close()
        await saved.close()


async def test_lara_sync_preferences(
    chat: LaraChat, sync_ui: AppUI, unique_id: str, auth_token_system: str, auth_token_system_user2: str,
    ui_page_system_member: Page, ui_user_system_member: UiTestUser,
) -> None:
    skills = ("sync-platform", "sync-channels", "sync-messaging")
    title = f"Маршрут {unique_id[:7]}"
    text = "Проверьте маршрут"
    key = await sync_api_create_group_channel(sync_ui.origin, auth_token_system, title)
    assert ui_user_system_member.user_id
    await sync_api_add_channel_member(sync_ui.origin, auth_token_system, key, ui_user_system_member.user_id)
    viewer = await chat.page.context.new_page()
    saved = await chat.page.context.new_page()
    peer = ui_page_system_member
    row = sync_sidebar_channel_row(viewer, title)
    setting = "sync-chat-header .notification-state"
    badge = row.locator(".badge")
    receipt = peer.locator("sync-message-bubble").filter(has_text=text).locator('.meta [role="img"]')
    muted = False

    async def open_channel(page: Page) -> None:
        await sync_e2e_open(sync_ui, page)
        await sync_sidebar_channel_nav(page, title).click(timeout=15_000)
        await expect(page.locator("sync-chat-header .title")).to_have_text(title)

    async def capture(step: str, page: Page) -> None:
        _ = await page.screenshot(path=chat.folder / f"graph-sync-pref-{step}.png", animations="disabled")

    async def unchanged(action: str) -> None:
        if action == "sync_channel_notification_settings":
            await expect(viewer.locator(setting)).to_have_count(int(muted))
            current = await SyncChannelMember.find_membership(key, ui_e2e_owner_user_id())
            assert current and current.notifications_muted == muted
        elif action == "sync_mark_channel_read":
            await expect(badge).to_have_text("1")
        elif action == "sync_mark_message_read":
            await expect(receipt.locator('platform-icon[name="check"]')).to_have_count(1)

    try:
        await open_channel(peer)
        await sync_e2e_open(sync_ui, viewer)
        await expect(row).to_be_visible(timeout=12_000)
        await sync_api_post_plain_message(sync_ui.origin, auth_token_system_user2, key, text)
        message = await sync_api_find_message_id_with_text(sync_ui.origin, auth_token_system, key, text)
        await expect(badge).to_have_text("1")
        await capture("unread", viewer)
        chat.before_accept = unchanged
        _ = await chat(
            skills, "Отметь сообщение о маршруте прочитанным.", "Сообщение отмечено.",
            sync_mark_message_read={"channel_id": key, "message_id": message},
        )
        await expect(receipt.locator('platform-icon[name="check-double"]')).to_have_count(1)
        await expect(receipt).to_have_attribute("data-remote-change", "")
        await expect(receipt).not_to_have_css("box-shadow", "none")
        await capture("receipt", peer)
        await sync_e2e_open(sync_ui, viewer)
        await expect(badge).to_have_text("1")
        assert await row.get_attribute("data-remote-change") is None
        _ = await chat(
            skills, "Отметь канал прочитанным.", "В канале нет непрочитанных сообщений.",
            sync_mark_channel_read={"channel_id": key},
        )
        await expect(badge).to_have_count(0)
        await expect(row).to_have_attribute("data-remote-change", "")
        await expect(row).not_to_have_css("box-shadow", "none")
        await capture("read", viewer)
        await sync_e2e_open(sync_ui, saved)
        fresh = sync_sidebar_channel_row(saved, title)
        await expect(fresh).to_be_visible()
        await expect(fresh.locator(".badge")).to_have_count(0)
        assert await fresh.get_attribute("data-remote-change") is None
        current = await SyncChannelMember.find_membership(key, ui_e2e_owner_user_id())
        assert current and current.last_read_message_id == message
        await capture("read-saved", saved)
        await sync_sidebar_channel_nav(viewer, title).click()
        await expect(viewer.locator("sync-chat-header .title")).to_have_text(title)
        for target, step, label in ((True, "muted", "отключены"), (False, "enabled", "включены")):
            _ = await chat(
                skills, "Выключи уведомления." if target else "Верни уведомления.", f"Уведомления {label}.",
                sync_channel_notification_settings={"channel_id": key, "notifications_muted": target},
            )
            state = viewer.locator(setting)
            await expect(state).to_have_attribute("aria-label", f"Уведомления {label}")
            await expect(state).to_have_attribute("data-remote-change", "")
            await expect(state).not_to_have_css("box-shadow", "none")
            await expect(state).to_be_in_viewport()
            await expect(peer.locator(setting)).to_have_count(0)
            await capture(step, viewer)
            await open_channel(saved)
            await expect(saved.locator(setting)).to_have_count(int(target))
            await expect(saved.locator(setting + "[data-remote-change]")).to_have_count(0)
            await capture(step + "-saved", saved)
            muted = target
    finally:
        chat.before_accept = None
        await viewer.close()
        await saved.close()


async def test_lara_thread_link(
    chat: LaraChat, sync_ui: AppUI, unique_id: str, auth_token_system: str,
    ui_page_system_member: Page, ui_user_system_member: UiTestUser,
) -> None:
    team = f"Экспедиция {unique_id[:7]}"
    text = "Когда забираем снаряжение?"
    channel = await sync_api_create_group_channel(sync_ui.origin, auth_token_system, team)
    assert ui_user_system_member.user_id
    await sync_api_add_channel_member(sync_ui.origin, auth_token_system, channel, ui_user_system_member.user_id)
    await sync_api_post_plain_message(sync_ui.origin, auth_token_system, channel, "Возьмите воду")
    await sync_api_post_plain_message(sync_ui.origin, auth_token_system, channel, text)
    key = await sync_api_find_message_id_with_text(sync_ui.origin, auth_token_system, channel, text)
    peer = ui_page_system_member
    await sync_e2e_open(sync_ui, peer)
    await sync_sidebar_channel_nav(peer, team).click(timeout=15_000)
    row = peer.locator(f'sync-message-bubble[data-id="{key}"]')
    await expect(row).to_contain_text(text)
    action = row.locator("button.question-replies")
    drawer = peer.locator("sync-thread-drawer")

    async def unchanged(tool: str) -> None:
        assert tool == "sync_create_thread"
        await expect(action).to_have_count(0)
        await expect(drawer).not_to_have_attribute("open", "")

    skills = ("sync-platform", "sync-messaging", "sync-threads")
    chat.before_accept = unchanged
    chat.targets["sync_create_thread"] = {"root_message_id": text}
    result = await chat(
        skills, "Создай ветку под вопросом о снаряжении.", "Создала ветку «Снаряжение».",
        sync_create_thread={"channel_id": channel, "root_message_id": key, "title": "Снаряжение"},
    )
    thread = result["sync_create_thread"]["thread_id"]
    await expect(action).to_have_attribute("data-remote-change", "", timeout=12_000)
    await expect(action).to_be_in_viewport()
    await expect(action).not_to_have_css("box-shadow", "none")
    await expect(drawer).not_to_have_attribute("open", "")
    await expect(peer.locator("sync-message-bubble").filter(has_text="Возьмите воду").locator("button.question-replies")).to_have_count(0)
    _ = await peer.screenshot(path=chat.folder / "graph-sync-branch-created.png", animations="disabled")
    chat.before_accept = None
    chat.targets["sync_send_message"] = {"thread_id": "Снаряжение"}
    reply = "Забираем у входа в 10."
    _ = await chat(
        skills, "Ответь в новой ветке про время выдачи.", "Ответ отправлен в ветку.",
        sync_send_message={"channel_id": channel, "thread_id": thread, "text": reply},
    )
    for step in ("opened", "saved"):
        if step == "saved":
            _ = await peer.reload()
            await expect(action).to_be_visible(timeout=15_000)
            assert await action.get_attribute("data-remote-change") is None
        await action.click()
        await expect(drawer).to_have_attribute("open", "")
        await expect(drawer.locator("sync-message-bubble")).to_contain_text(reply)
        _ = await peer.screenshot(path=chat.folder / f"graph-sync-branch-{step}.png", animations="disabled")
        await drawer.locator(".close").click()


async def test_lara_messaging(
    chat: LaraChat, unique_id: str, colleague: str, auth_token_system: str, sync_ui: AppUI,
) -> None:
    skills = ("sync-platform", "sync-channels", "sync-messaging", "sync-threads")
    name = f"Экспедиция {unique_id}"
    created = await chat(
        skills, "Создай закрытый канал для экспедиции.", "Закрытый канал создан.",
        sync_create_channel={"type": "topic", "name": name, "namespace": "default", "is_private": True},
    )
    channel_id = str(created["sync_create_channel"]["channel_id"])
    ref: JsonObject = {"channel_id": channel_id}
    channel = await SyncChannel.by_channel_id(ui_e2e_company_id(), channel_id)
    assert channel and channel.name == name and channel.is_private
    sent = await chat(
        skills, "Переименуй канал, добавь коллегу и объяви старт в 10. Уведомления отключи.",
        "Пригласила коллегу, отправила время старта и отключила уведомления.",
        sync_update_channel={**ref, "name": f"Старт {name}"}, sync_add_channel_member={**ref, "user_id": colleague},
        sync_list_channel_members=ref, sync_channel_notification_settings={**ref, "notifications_muted": True},
        sync_send_message={**ref, "text": "Старт в 10"},
    )
    assert colleague in str(sent["sync_list_channel_members"])
    owner = ui_e2e_owner_user_id()
    renamed = await SyncChannel.by_channel_id(ui_e2e_company_id(), channel_id)
    member = await SyncChannelMember.find_membership(channel_id, owner)
    assert renamed and renamed.name == f"Старт {name}" and member and member.notifications_muted
    key = str(sent["sync_send_message"]["message_id"])
    message: JsonObject = {**ref, "message_id": key}
    async with connect_ws(auth_token_system) as ws:
        edited = await chat(
            skills, "Замени время на 11, поставь реакцию, отметь прочитанным и создай ветку.",
            "Время изменено на 11. Создала ветку обсуждения.",
            sync_edit_message={**message, "text": "Старт в 11"}, sync_list_messages=ref,
            sync_react_message={**message, "emoji": "👍"}, sync_mark_message_read=message,
            sync_create_thread={**ref, "root_message_id": key, "title": "Время старта"},
        )
        _ = await wait_frame(
            ws, type_="sync/message/status_changed",
            where=lambda payload: (payload.get("message_id"), payload.get("status")) == (key, "read"),
        )
    marked = await SyncMessage.by_message_id(key)
    assert marked and any(r["emoji"] == "👍" and r["user_id"] == owner for r in marked.reactions)
    assert "Старт в 11" in str(edited["sync_list_messages"]) and edited["sync_mark_message_read"]["read"] is True
    thread: JsonObject = {"thread_id": edited["sync_create_thread"]["thread_id"]}
    chat.targets["sync_send_message"] = {"thread_id": "Время старта"}
    chat.targets["sync_delete_message"] = {"message_id": "Участвую"}
    response = await chat(
        skills, "Проверь ветку, подтверди участие и отметь канал прочитанным.",
        "Подтвердила участие в ветке, канал прочитан.",
        sync_get_thread=thread, sync_list_threads=ref, sync_send_message={**ref, **thread, "text": "Участвую"},
        sync_list_thread_messages={**ref, **thread}, sync_mark_channel_read=ref,
    )
    for tool in ("sync_get_thread", "sync_list_threads"):
        assert "Время старта" in str(response[tool])
    cursor = await SyncChannelMember.find_membership(channel_id, owner)
    assert cursor and cursor.last_read_message_id == key
    assert "Участвую" in str(response["sync_list_thread_messages"])
    assert response["sync_mark_channel_read"]["read"] is True
    removed = await chat(
        skills, "Удали подтверждение участия и проверь ветку.", "Подтверждение удалено.",
        sync_delete_message={**ref, "message_id": response["sync_send_message"]["message_id"]},
        sync_list_thread_messages={**ref, **thread},
    )
    assert "Участвую" not in str(removed["sync_list_thread_messages"])
    await sync_e2e_open(sync_ui, chat.page)
    await sync_sidebar_channel_nav(chat.page, f"Старт {name}").click(timeout=15_000)
    bubble = chat.page.locator("sync-message-bubble").filter(has_text="Старт в 11").first
    await expect(bubble).to_be_visible(timeout=15_000)
    await expect(bubble).to_contain_text("👍")
    _ = await chat.page.screenshot(path=chat.folder / "graph-sync.png", animations="disabled")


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
    chat.targets["cancel_scheduled_task"] = {"schedule_task_id": "Проверить отчёт"}
    cancelled = await chat(
        skills, "Убери это напоминание.", "Напоминание отменено.",
        cancel_scheduled_task={"schedule_task_id": key}, list_scheduled_tasks={},
    )
    assert cancelled["cancel_scheduled_task"]["cancelled"] is True
    saved = tool_rows(cancelled["list_scheduled_tasks"]["items"])
    assert [row["status"] for row in saved if row["schedule_task_id"] == key] == ["cancelled"]


_CATALOG = ("documents-platform", "documents-catalog", "document-workspace")


async def test_lara_explorer_live(
    chat: LaraChat, unique_id: str, office_ui: AppUI, auth_token_system: str,
) -> None:
    """One user, three open views. Always match by file ID, including across trash and restore."""
    owner = chat.page
    key = unique_id[:7]
    left, right = f"Счета-{key}", f"Архив-{key}"
    folders = [await office_api_create_catalog(
        office_ui.origin, auth_token_system, key, namespace="default", company_visible=False, title_prefix=prefix,
    ) for prefix in ("Счета", "Архив")]
    source, target = ({"catalog_id": item} for item in folders)
    title, updated, duplicate = "Счёт на поставку", "Счёт за январь", "Копия счёта"
    archive = await owner.context.new_page()
    trash = await owner.context.new_page()
    saved = await owner.context.new_page()

    async def open_view(page: Page, folder: str) -> None:
        await office_e2e_open(office_ui, page)
        if folder:
            await office_e2e_select_catalog(page, folder)
        else:
            await office_e2e_select_nav_view(page, "Удалённые", "Deleted")
        await office_e2e_set_view_mode(page, "grid" if folder == right else "list")

    def entry(page: Page, file_id: str):
        return page.locator(f'.files-area [item-key="{file_id}"]')

    async def shown(page: Page, file_id: str, name: str, shot: str, *, live: bool = True) -> None:
        phase = shot.removesuffix("-saved")
        counts = {
            "new": (1, 0), "rename": (1, 0), "rename-back": (1, 0), "copy": (1, 1),
            "move": (2, 0), "move-back": (1, 1), "trash": (1, 0), "restore": (1, 1),
            "restore-back": (1, 0), "original": (1, 0), "new-back": (0, 0),
        }
        for folder, count in zip((left, right), counts[phase], strict=True):
            await expect(office_e2e_catalog_row(page, folder).locator(".count")).to_have_text(str(count), timeout=12_000)
        row = entry(page, file_id)
        await expect(row).to_have_count(1, timeout=12_000)
        await expect(row).to_contain_text(name)
        await expect(row).to_be_in_viewport()
        if live:
            await expect(row).to_have_attribute("data-remote-change", "")
            await expect(row.locator(".file-entry")).to_have_css("outline-style", "solid")
        else:
            assert await row.get_attribute("data-remote-change") is None
        _ = await page.screenshot(path=chat.folder / f"graph-doc-{shot}.png", animations="disabled")

    async def reopen(folder: str, file_id: str, name: str, shot: str) -> None:
        await open_view(saved, folder)
        await shown(saved, file_id, name, shot, live=False)

    try:
        for page, folder in ((owner, left), (archive, right), (trash, "")):
            await open_view(page, folder)
        await open_current_lara_chat(owner)

        async def unchanged(tool: str) -> None:
            if tool == "documents_create_empty":
                await expect(owner.locator(".files-area [item-key]")).to_have_count(0)
            elif tool == "documents_copy":
                await expect(archive.locator(".files-area [item-key]")).to_have_count(0)
            elif tool == "documents_rename":
                await expect(entry(owner, original)).to_contain_text(previous)
            elif tool == "documents_move":
                await expect(entry(origin, copied)).to_be_visible()
                await expect(entry(destination, copied)).to_have_count(0)
            elif tool == "documents_delete":
                await expect(entry(archive, copied)).to_be_visible()
                await expect(entry(trash, copied)).to_have_count(0)
            elif tool == "documents_restore":
                await expect(entry(trash, copied)).to_be_visible()
                await expect(entry(archive, copied)).to_have_count(0)

        chat.before_accept = unchanged
        result = await chat(
            _CATALOG, "Создай в этой папке пустой счёт на поставку.", "Документ создан.",
            documents_create_empty={**source, "title": title, "document_type": "word"},
        )
        original = str(result["documents_create_empty"]["file_id"])
        await shown(owner, original, title, "new")
        await reopen(left, original, title, "new-saved")
        for previous, name, step in ((title, updated, "rename"), (updated, title, "rename-back")):
            _ = await chat(
                _CATALOG, f"Дай файлу название «{name}».", f"Теперь файл называется «{name}».",
                documents_rename={"file_id": original, "title": name},
            )
            await shown(owner, original, name, step)
            await reopen(left, original, name, step + "-saved")
        result = await chat(
            _CATALOG, "Скопируй счёт в архив.", "Копия создана в архиве.",
            documents_copy={**target, "file_id": original, "title": duplicate},
        )
        copied = str(result["documents_copy"]["file_id"])
        assert copied and copied != original
        await shown(archive, copied, duplicate, "copy")
        await reopen(right, copied, duplicate, "copy-saved")
        for origin, destination, place, folder, step in (
            (archive, owner, source, left, "move"), (owner, archive, target, right, "move-back"),
        ):
            moved = await chat(
                _CATALOG, f"Перенеси копию в «{folder}».", f"Копия теперь в «{folder}».",
                documents_move={**place, "file_id": copied},
            )
            assert moved["documents_move"]["catalog_id"] == place["catalog_id"]
            await expect(entry(origin, copied)).to_have_count(0, timeout=12_000)
            await shown(destination, copied, duplicate, step)
            await reopen(folder, copied, duplicate, step + "-saved")
        _ = await chat(
            _CATALOG, "В корзину только копию счёта.", "Копия в корзине.", documents_delete={"file_id": copied},
        )
        await expect(entry(archive, copied)).to_have_count(0)
        await shown(trash, copied, duplicate, "trash")
        await reopen("", copied, duplicate, "trash-saved")
        _ = await chat(
            _CATALOG, "Верни эту копию из корзины.", "Копия восстановлена.", documents_restore={"file_id": copied},
        )
        await expect(entry(trash, copied)).to_have_count(0)
        await shown(archive, copied, duplicate, "restore")
        await reopen(right, copied, duplicate, "restore-saved")
        await office_e2e_set_view_mode(archive, "list")
        await office_e2e_delete_document(archive, duplicate)
        await shown(trash, copied, duplicate, "restore-back")
        await reopen("", copied, duplicate, "restore-back-saved")
        chat.record_cycle("documents_move", "graph-doc-move", "graph-doc-move-back", "graph-doc-move-back-saved")
        chat.record_cycle("documents_rename", "graph-doc-rename", "graph-doc-rename-back", "graph-doc-rename-back-saved")
        chat.record_cycle("documents_delete", "graph-doc-trash", "graph-doc-restore", "graph-doc-restore-saved")
        chat.record_cycle("documents_restore", "graph-doc-restore", "graph-doc-restore-back", "graph-doc-restore-back-saved")
        await reopen(left, original, title, "original")
        await office_e2e_delete_document(saved, title)
        await expect(entry(owner, original)).to_have_count(0)
        await shown(trash, original, title, "new-back")
        await reopen("", original, title, "new-back-saved")
        await expect(entry(saved, copied)).to_have_count(1)
    finally:
        for page in (saved, trash, archive):
            await page.close()


async def test_lara_archive(chat: LaraChat, unique_id: str, office_ui: AppUI) -> None:
    result = await chat(
        _CATALOG, "Создай закрытую папку для документов отдела.", "Создала папку отдела.",
        documents_create_catalog={"title": "Отдел", "company_visible": False},
    )
    folder: JsonObject = {"catalog_id": result["documents_create_catalog"]["catalog_id"]}
    title = f"Счёт {unique_id}"
    chat.targets["documents_update_catalog"] = {"catalog_id": "Отдел"}
    prepared = await chat(
        _CATALOG, "Переименуй папку в «Бухгалтерия», добавь пустой счёт и создай архив.",
        "Подготовила папки и новый документ.",
        documents_update_catalog={**folder, "title": "Бухгалтерия"},
        documents_create_empty={**folder, "title": title, "document_type": "word"},
        documents_create_catalog={"title": "Архив", "company_visible": False},
    )
    catalog = await DocumentCatalog.catalog_in_namespace(str(folder["catalog_id"]), ui_e2e_company_id(), "default")
    assert catalog and catalog.title == "Бухгалтерия"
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
    trashed = await chat(
        _CATALOG, "Верни тестовую копию в корзину.", "Копия в корзине.",
        documents_delete=copy, documents_list_deleted={},
    )
    assert str(key) in str(trashed["documents_list_deleted"])
    chat.targets["documents_permanent_delete"] = {"file_id": title}
    trash = await chat.page.context.new_page()
    await office_e2e_open(office_ui, trash)
    await office_e2e_select_nav_view(trash, "Удалённые", "Deleted")
    row = trash.locator(f'.files-area [item-key="{key}"]')
    notice = trash.locator("[data-list-removal]")

    async def unchanged(_action: str) -> None:
        await expect(row).to_contain_text(title)
        await expect(notice).to_have_count(0)
        _ = await trash.screenshot(path=chat.folder / "graph-doc-permanent-before.png", animations="disabled")

    chat.before_accept = unchanged
    confirmed = await chat(
        _CATALOG, "Проверь корзину и удали навсегда только тестовую копию.", "Удалила копию.",
        documents_list_deleted={}, documents_permanent_delete=copy,
    )
    chat.before_accept = None
    assert str(key) in str(confirmed["documents_list_deleted"])
    await expect(row).to_have_count(0, timeout=12_000)
    await expect(notice).to_contain_text("Убрано из списка")
    await expect(notice).not_to_have_css("background-color", "rgba(0, 0, 0, 0)")
    await expect(notice).to_be_in_viewport()
    _ = await trash.screenshot(path=chat.folder / "graph-doc-permanent.png", animations="disabled")
    _ = await trash.reload()
    await office_e2e_select_nav_view(trash, "Удалённые", "Deleted")
    await expect(trash.locator(".files-area")).to_have_attribute("aria-busy", "false")
    await expect(trash.locator('.files-area platform-empty-state[icon="trash"], .files-area [item-key]').first).to_be_visible()
    await expect(row).to_have_count(0)
    await expect(notice).to_have_count(0)
    _ = await trash.screenshot(path=chat.folder / "graph-doc-permanent-saved.png", animations="disabled")
    await trash.close()
    removed = await chat(
        _CATALOG, "Проверь корзину и оригинал.", "Копии в корзине нет. Оригинал на месте.",
        documents_list_deleted={}, documents_list_catalog=folder,
    )
    assert str(key) not in str(removed["documents_list_deleted"]) and str(key) not in str(removed["documents_list_catalog"])
    assert str(ref["file_id"]) in str(removed["documents_list_catalog"])
    assert "Оплата" in str(removed["documents_list_catalog"])
    await office_e2e_open(office_ui, chat.page)
    await office_e2e_select_catalog(chat.page, "Бухгалтерия")
    entries = chat.page.locator("platform-file-row, platform-file-card")
    await expect(entries.filter(has_text="Оплата").first).to_be_visible(timeout=15_000)
    await expect(entries.filter(has_text=title)).to_have_count(0)
    _ = await chat.page.screenshot(path=chat.folder / "graph-office.png", animations="disabled")


@pytest.mark.parametrize("service", ["wiki", "office"])
async def test_lara_public_link(
    chat: LaraChat, unique_id: str, auth_token_system: str, service: str,
    wiki_ui: AppUI, office_ui: AppUI, wiki_client_http: AsyncClient, office_client_http: AsyncClient,
) -> None:
    wiki = service == "wiki"
    viewer = await chat.page.context.new_page()
    title = f"Памятка-{unique_id[:8]}"
    skills = ("wiki-platform", "wiki-pages", "wiki-access", "wiki-discovery") if wiki else _CATALOG
    tool = "wiki_rotate_public_link" if wiki else "documents_rotate_public_link"
    if wiki:
        key = await wiki_api_create_page(
            wiki_ui.origin, auth_token_system, namespace="default", title=title, markdown="Программа встречи",
        )
    else:
        key = await office_api_create_catalog(
            office_ui.origin, auth_token_system, unique_id[:8], namespace="default", title_prefix="Памятка",
            company_visible=False,
        )
    ref: JsonObject = {"resource_kind": "catalog", "resource_id": key}
    page: JsonObject = {"wiki_page_id": key}
    section = viewer.locator("[data-public-link]")
    switch = section.get_by_role("switch")
    address = section.locator(".link-url")

    async def open_panel() -> None:
        if wiki:
            await wiki_e2e_open_page(viewer, wiki_ui.origin, key)
            await viewer.locator("wiki-page-view [data-wiki-page-menu]").click()
            await viewer.locator('platform-menu [data-menu-item="access"]').click()
        else:
            await office_e2e_open(office_ui, viewer)
            _ = await office_e2e_open_access_modal_catalog(viewer, title)
        await expect(switch).to_be_visible(timeout=15_000)
        await expect(section).not_to_have_attribute("data-remote-change", "")

    async def check(token: str, status: int) -> None:
        response = await wiki_client_http.get(f"/wiki/api/v1/public/pages/{token}") if wiki else (
            await office_client_http.get(f"/documents/api/v1/public/resolve/{token}")
        )
        assert response.status_code == status
        if status == 404:
            assert title not in response.text

    async def capture(stage: str, enabled: bool) -> None:
        await expect(switch).to_have_attribute("aria-checked", str(enabled).lower(), timeout=15_000)
        await expect(address).to_have_count(0, timeout=15_000)
        if stage != "saved":
            await expect(section).to_have_attribute("data-remote-change", "", timeout=15_000)
            await expect(section).not_to_have_css("box-shadow", "none")
            await expect(section.get_by_role("status")).to_have_text("Настройки ссылки обновлены")
            await expect(switch).to_be_in_viewport()
        else:
            await expect(section.get_by_role("status")).to_have_count(0)
        _ = await viewer.screenshot(path=chat.folder / f"graph-{service}-link-{stage}.png", animations="disabled")

    try:
        if not wiki:
            _ = await chat(
                skills, "Включи ссылку для чтения папки.", "Ссылка включена.",
                documents_patch_access={**ref, "link_enabled": True, "link_permission": "viewer"},
            )
        await open_panel()
        if wiki:
            await switch.click()
        else:
            await section.locator(".link-actions button").last.click()
        await expect(address).to_be_visible(timeout=15_000)
        token = (await address.inner_text()).strip().rsplit("/", 1)[-1]
        await check(token, 200)

        async def unchanged(_: str) -> None:
            await check(token, 200)
            await expect(address).to_be_visible()
            await expect(section).not_to_have_attribute("data-remote-change", "")

        chat.before_accept = unchanged
        args: JsonObject = {**page, "enabled": True, "permission": "viewer"} if wiki else ref
        result = await chat(skills, "Замени публичную ссылку на памятку.", "Ссылка заменена.", **{tool: args})
        chat.before_accept = None
        rotated_token = str(result[tool]["url" if wiki else "public_url"]).rsplit("/", 1)[-1]
        assert token != rotated_token
        await check(token, 404)
        await check(rotated_token, 200)
        await capture("rotated", True)
        await open_panel()
        await expect(switch).to_have_attribute("aria-checked", "true")
        off: dict[str, JsonObject] = (
            {tool: {**page, "enabled": False}} if wiki else {"documents_patch_access": {**ref, "link_enabled": False}}
        )
        _ = await chat(skills, "Отключи публичную ссылку.", "Ссылка отключена.", **off)
        await check(rotated_token, 404)
        await capture("closed", False)
        await open_panel()
        await capture("saved", False)
        await check(rotated_token, 404)
    finally:
        await viewer.close()


async def test_lara_folder_access(
    chat: LaraChat, unique_id: str, office_ui: AppUI, office_client_http: AsyncClient, auth_token_system: str,
    ui_user_system_member: UiTestUser, ui_page_system_member: Page, auth_headers_system_user2: dict[str, str],
) -> None:
    peer = ui_page_system_member
    colleague = ui_user_system_member.user_id
    assert colleague
    suffix = unique_id[:8]
    title = f"Сметы-{suffix}"
    key = await office_api_create_catalog(
        office_ui.origin, auth_token_system, suffix, namespace="default", title_prefix="Сметы", company_visible=False,
    )
    _ = await office_api_create_catalog(
        office_ui.origin, auth_token_system, suffix, namespace="default", title_prefix="Планы", company_visible=True,
    )
    folder: JsonObject = {"catalog_id": key}
    ref: JsonObject = {"resource_kind": "catalog", "resource_id": key}
    entry = peer.locator(f'.files-area [item-key="catalog:{key}"]')
    tree = office_e2e_catalog_row(peer, title)
    stable = office_e2e_catalog_row(peer, f"Планы-{suffix}")
    notice = peer.locator("office-documents-explorer-page [data-list-removal]")

    async def verify(*, granted: bool) -> None:
        response = await office_client_http.get(
            "/documents/api/v1/documents", params={"catalog_id": key}, headers=auth_headers_system_user2,
        )
        assert response.status_code == (200 if granted else 403)
        await expect(stable).to_be_visible(timeout=15_000)
        await expect(tree).to_have_count(int(granted), timeout=15_000)
        await expect(entry).to_have_count(int(granted), timeout=15_000)

    async def unchanged(action: str) -> None:
        await verify(granted=action == "documents_patch_access")

    async def change_access(stage: str, *, grant: bool) -> None:
        if grant:
            result = await chat(
                _CATALOG, "Предоставь коллеге просмотр папки со сметами.", "Коллега может просматривать папку.",
                documents_add_catalog_member={**folder, "user_id": colleague}, documents_list_catalog_members=folder,
            )
            await expect(entry).to_have_attribute("data-remote-change", "", timeout=15_000)
            await expect(entry.locator(".file-entry")).to_have_css("outline-style", "solid")
            await expect(entry).to_be_in_viewport()
        else:
            result = await chat(
                _CATALOG, "Оставь доступ к папке со сметами только владельцу.", "Доступ коллеги отозван.",
                documents_patch_access={**ref, "members": []}, documents_list_catalog_members=folder,
            )
            await expect(notice).to_be_visible(timeout=15_000)
            await expect(notice).not_to_contain_text(title)
        assert (colleague in str(result["documents_list_catalog_members"]["items"])) is grant
        await verify(granted=grant)
        stem = f"graph-folder-access-{stage}"
        _ = await peer.screenshot(path=chat.folder / f"{stem}.png", animations="disabled")
        await office_e2e_open(office_ui, peer)
        await verify(granted=grant)
        await expect(notice).to_have_count(0)
        if grant:
            await expect(entry).not_to_have_attribute("data-remote-change", "")
        _ = await peer.screenshot(path=chat.folder / f"{stem}-saved.png", animations="disabled")

    await office_e2e_open(office_ui, peer)
    await verify(granted=False)
    chat.before_accept = unchanged
    chat.targets["documents_add_catalog_member"] = {"catalog_id": title}
    chat.targets["documents_patch_access"] = {"resource_id": title}
    await change_access("grant", grant=True)
    await change_access("revoke", grant=False)
    await change_access("restore", grant=True)
    await change_access("close", grant=False)
    chat.record_cycle("documents_add_catalog_member", "graph-folder-access-grant", "graph-folder-access-revoke",
                      "graph-folder-access-revoke-saved")
    chat.record_cycle("documents_patch_access", "graph-folder-access-revoke", "graph-folder-access-restore",
                      "graph-folder-access-restore-saved")


async def test_lara_catalog(
    chat: LaraChat, colleague: str, office_client_http: AsyncClient, auth_headers_system: dict[str, str],
) -> None:
    created = await chat(
        _CATALOG, "Создай закрытую папку справки.", "Создала папку справки.",
        documents_create_catalog={"title": "Справка", "company_visible": False},
    )
    key = created["documents_create_catalog"]["catalog_id"]
    folder: JsonObject = {"catalog_id": key}
    ref: JsonObject = {"resource_kind": "catalog", "resource_id": key}
    chat.targets = {
        "documents_add_catalog_member": {"catalog_id": "Справка"},
        "documents_patch_access": {"resource_id": "Справка"},
        "documents_rotate_public_link": {"resource_id": "Справка"},
    }
    granted = await chat(
        _CATALOG, "Добавь коллегу в папку и включи просмотр по ссылке.", "Добавила коллегу и включила просмотр.",
        documents_add_catalog_member={**folder, "user_id": colleague}, documents_list_catalog_members=folder,
        documents_patch_access={**ref, "link_enabled": True, "link_permission": "viewer"},
    )
    assert colleague in str(granted["documents_list_catalog_members"]["items"])
    original = granted["documents_patch_access"]["public_url"]
    assert isinstance(original, str) and "/documents/p/" in original
    assert isinstance(key, str)
    original_token = extract_public_token(original)
    assert (await office_client_http.get(f"/documents/api/v1/public/catalog/{original_token}/items")).status_code == 200
    rotated = await chat(_CATALOG, "Замени ссылку на папку.", "Ссылка заменена.", documents_rotate_public_link=ref)
    rotated_token = extract_public_token(str(rotated["documents_rotate_public_link"]["public_url"]))
    assert original_token != rotated_token and (await office_client_http.get(f"/documents/api/v1/public/resolve/{original_token}")).status_code == 404
    assert (await office_client_http.get(f"/documents/api/v1/public/catalog/{rotated_token}/items")).status_code == 200
    indexed = await chat(
        _CATALOG, "Отключи ссылку и включи индекс папки.", "Ссылка отключена. Индекс включён.",
        documents_patch_access={**ref, "link_enabled": False},
        documents_get_access=ref, documents_catalog_rag_enable=folder, documents_catalog_rag_status=folder,
    )
    assert (await office_client_http.get(f"/documents/api/v1/public/resolve/{rotated_token}")).status_code == 404
    assert indexed["documents_get_access"]["link_enabled"] is False
    assert indexed["documents_catalog_rag_status"]["enabled"] is True
    _ = await upload_txt_document(
        office_client_http, auth_headers_system, catalog_id=key, title="Проверка", content=b"stock receipt",
    )
    rebuilt = await chat(
        _CATALOG, "Перестрой индекс папки.", "Документ передан на индексацию.", documents_catalog_rag_rebuild=folder,
    )
    assert rebuilt["documents_catalog_rag_rebuild"]["enqueued_documents"] == 1
    async with asyncio.timeout(60):
        while True:
            status = await office_client_http.get(
                f"/documents/api/v1/catalogs/{key}/rag-index/status", headers=auth_headers_system,
            )
            assert status.status_code == 200
            current = require_json_object(parse_json_value(status.text))
            totals = require_json_object(current["totals"])
            assert totals["failed"] == 0
            if totals["ready"] == 1 and totals["pending"] == 0:
                break
            await asyncio.sleep(0.25)
    assert current["rag_index_updated_at"] != indexed["documents_catalog_rag_status"]["rag_index_updated_at"]
    disabled = await chat(
        _CATALOG, "Отключи индексацию.", "Индексация выключена.",
        documents_catalog_rag_disable=folder, documents_catalog_rag_status=folder,
    )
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
        previous = {"replace_file": "Оплата", "edit_file": "Оплата завтра", "delete_file": "Оплата"}
        assert (await download_flow_file(flows_client_http, auth_headers_system, key)).decode() == previous[action]

    chat.before_accept = verify
    edited = await chat(
        skills, "Замени текст на «Оплата завтра», затем исправь срок на сегодня и сверь файл.",
        "В файле указана оплата сегодня.",
        replace_file={**ref, "content": "Оплата завтра"},
        edit_file={**ref, "search_text": "завтра", "replacement_text": "сегодня"}, read_file={"refs": [ref]},
    )
    assert edited["edit_file"]["replacements"] == 1 and "Оплата сегодня" in str(edited["read_file"])
    chat.before_accept = None
    tomorrow = await chat(
        skills, "Верни срок на завтра.", "Снова указана оплата завтра.",
        edit_file={**ref, "search_text": "сегодня", "replacement_text": "завтра"}, read_file={"refs": [ref]},
    )
    assert tomorrow["edit_file"]["replacements"] == 1 and "Оплата завтра" in str(tomorrow["read_file"])
    assert (await download_flow_file(flows_client_http, auth_headers_system, key)).decode() == "Оплата завтра"
    original = await chat(
        skills, "Верни исходный текст памятки без срока.", "Вернула исходный текст «Оплата».",
        replace_file={**ref, "content": "Оплата"}, read_file={"refs": [ref]},
    )
    assert "Оплата" in str(original["read_file"])
    assert (await download_flow_file(flows_client_http, auth_headers_system, key)).decode() == "Оплата"
    chat.before_accept = verify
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


async def _check_reader(clients: ServiceClients, key: str, *, granted: bool) -> None:
    async with clients.open("google_workspace", {"Authorization": f"Bearer {OAUTH_USER_TOKEN}"}) as client:
        response = await client.get(f"/drive/v3/files/{key}/permissions")
    assert response.status_code == 200
    entries = tool_rows(require_json_object(parse_json_value(response.text))["permissions"])
    assert [(row["emailAddress"], row["role"]) for row in entries] == (
        [("reader@example.invalid", "reader")] if granted else []
    )


@pytest.mark.usefixtures("workspace")
async def test_lara_google_docs(chat: LaraChat, service_clients: ServiceClients) -> None:
    skills = ("business-services", "google-docs")
    created = await chat(
        skills, "Создай документ Google для плана доставки.", "Создала документ для плана.",
        gdocs_create_document={"title": "План доставки"},
    )
    doc: JsonObject = {"document_id": created["gdocs_create_document"]["document_id"]}
    for operation in ("append_text", "insert_text", "find_replace", "delete_range", "share_document"):
        chat.targets["gdocs_" + operation] = {"document_id": "План доставки"}
    changed = await chat(
        skills, "Добавь «Выезд утром», поставь в начале плюс, поменяй утро на вечер и прочти результат.",
        "В документе «+Выезд вечером».",
        gdocs_append_text={**doc, "text": "Выезд утром"}, gdocs_insert_text={**doc, "index": 1, "text": "+"},
        gdocs_find_replace={**doc, "find": "утром", "replace": "вечером"}, gdocs_read_document=doc,
    )
    assert "+Выезд вечером" in str(changed["gdocs_read_document"]["text"])

    async def before_share(action: str) -> None:
        if action == "gdocs_share_document":
            await _check_reader(service_clients, str(doc["document_id"]), granted=False)

    chat.before_accept = before_share
    saved = await chat(
        skills, "Убери плюс и дай пробному читателю доступ для просмотра.", "Плюс убран, просмотр открыт читателю.",
        gdocs_delete_range={**doc, "start_index": 1, "end_index": 2}, gdocs_read_document=doc,
        gdocs_share_document={**doc, "email": "reader@example.invalid", "role": "reader"},
    )
    assert str(saved["gdocs_read_document"]["text"]).strip() == "Выезд вечером"
    assert saved["gdocs_share_document"]["document_id"] == doc["document_id"]
    await _check_reader(service_clients, str(doc["document_id"]), granted=True)
    again = await chat(
        skills, "Верни удалённый плюс в начало.", "В начале снова плюс.",
        gdocs_insert_text={**doc, "index": 1, "text": "+"}, gdocs_read_document=doc,
    )
    assert str(again["gdocs_read_document"]["text"]).strip() == "+Выезд вечером"
    morning = await chat(
        skills, "Верни время выезда на утро и убери плюс.", "В документе снова «Выезд утром».",
        gdocs_find_replace={**doc, "find": "вечером", "replace": "утром"},
        gdocs_delete_range={**doc, "start_index": 1, "end_index": 2}, gdocs_read_document=doc,
    )
    assert str(morning["gdocs_read_document"]["text"]).strip() == "Выезд утром"
    empty = await chat(
        skills, "Убери добавленную фразу и проверь документ.", "Добавленный текст убран.",
        gdocs_delete_range={**doc, "start_index": 1, "end_index": 1 + len("Выезд утром")}, gdocs_read_document=doc,
    )
    assert str(empty["gdocs_read_document"]["text"]).strip() == ""
    await _check_reader(service_clients, str(doc["document_id"]), granted=True)


@pytest.mark.usefixtures("workspace")
async def test_lara_google_sheets(chat: LaraChat, service_clients: ServiceClients) -> None:
    skills = ("platform-workspace", "google-sheets")
    created = await chat(
        skills, "Создай таблицу поставок.", "Таблица поставок создана.", sheets_create_spreadsheet={"title": "Поставки"},
    )
    ref: JsonObject = {"spreadsheet_id": created["sheets_create_spreadsheet"]["spreadsheet_id"]}
    for operation in ("add_sheet", "share", "update_values", "batch_update_values", "append_rows",
                      "clear_values", "batch_clear_values", "rename_sheet", "delete_sheet"):
        chat.targets["sheets_" + operation] = {"spreadsheet_id": "Поставки"}
    chat.targets["sheets_rename_sheet"]["sheet_id"] = "Черновик"

    async def before_share(action: str) -> None:
        if action == "sheets_share":
            await _check_reader(service_clients, str(ref["spreadsheet_id"]), granted=False)

    chat.before_accept = before_share
    tab = await chat(
        skills, "Добавь лист «Черновик», проверь его и открой таблицу тестовому читателю.",
        "Лист на месте. Открыла просмотр.",
        sheets_get_metadata=ref, sheets_add_sheet={**ref, "title": "Черновик"}, sheets_list_sheets=ref,
        sheets_share={**ref, "email": "reader@example.invalid", "role": "reader"},
    )
    assert tab["sheets_get_metadata"]["spreadsheet_id"] == ref["spreadsheet_id"]
    await _check_reader(service_clients, str(ref["spreadsheet_id"]), granted=True)
    assert "Черновик" in str(tab["sheets_list_sheets"]) and tab["sheets_share"]["email"] == "reader@example.invalid"
    key: JsonObject = {**ref, "sheet_id": tab["sheets_add_sheet"]["sheet_id"]}
    edited = await chat(
        skills, "Назови черновик «Итоги». На первом листе заполни заголовки и добавь строку.",
        "Внесла заголовки и первую поставку.",
        sheets_rename_sheet={**key, "title": "Итоги"}, sheets_update_values={**ref, "range": "Sheet1!A1", "values": [["Город"]]},
        sheets_batch_update_values={**ref, "data": [{"range": "Sheet1!B1", "values": [["Сумма"]]}]},
        sheets_append_rows={**ref, "range": "Sheet1!A1:B2", "values": [["Омск", 12]]},
        sheets_get_values={**ref, "range": "Sheet1!A1:B2"}, sheets_list_sheets=ref,
    )
    assert edited["sheets_rename_sheet"]["title"] == "Итоги"
    assert "Итоги" in str(edited["sheets_list_sheets"]) and "Черновик" not in str(edited["sheets_list_sheets"])
    values = edited["sheets_get_values"]["values"]
    assert isinstance(values, list) and len(values) == 2 and values[0] == ["Город", "Сумма"]
    shipment = values[1]
    assert isinstance(shipment, list) and len(shipment) == 2 and shipment[0] == "Омск" and float(str(shipment[1])) == 12
    cleared = await chat(
        skills, "Очисти оба заголовка и проверь строку поставки.", "Заголовки очищены, поставка на месте.",
        sheets_clear_values={**ref, "range": "Sheet1!A1"}, sheets_batch_clear_values={**ref, "ranges": ["Sheet1!B1"]},
        sheets_batch_get_values={**ref, "ranges": ["Sheet1!A1", "Sheet1!B1"]},
        sheets_get_values={**ref, "range": "Sheet1!A2:B2"},
    )
    assert "Город" not in str(cleared["sheets_batch_get_values"]) and "Сумма" not in str(cleared["sheets_batch_get_values"])
    assert cleared["sheets_get_values"]["values"] == [shipment]
    chat.targets["sheets_rename_sheet"]["sheet_id"] = "Итоги"
    restored = await chat(
        skills, "Верни оба заголовка и название «Черновик».", "Восстановила заголовки и название листа.",
        sheets_rename_sheet={**key, "title": "Черновик"},
        sheets_update_values={**ref, "range": "Sheet1!A1", "values": [["Город"]]},
        sheets_batch_update_values={**ref, "data": [{"range": "Sheet1!B1", "values": [["Сумма"]]}]},
        sheets_get_values={**ref, "range": "Sheet1!A1:B2"}, sheets_list_sheets=ref,
    )
    assert restored["sheets_get_values"]["values"] == values
    assert "Черновик" in str(restored["sheets_list_sheets"]) and "Итоги" not in str(restored["sheets_list_sheets"])
    chat.targets["sheets_delete_sheet"]["sheet_id"] = "Черновик"
    removed = await chat(
        skills, "Убери только добавленную поставку, сохрани заголовки и удали лист «Черновик».",
        "Остались заголовки. Черновик удалён.",
        sheets_clear_values={**ref, "range": "Sheet1!A2:B2"}, sheets_get_values={**ref, "range": "Sheet1!A1:B2"},
        sheets_delete_sheet=key, sheets_list_sheets=ref,
    )
    assert removed["sheets_get_values"]["values"] == [["Город", "Сумма"], ["", ""]]
    assert "Черновик" not in str(removed["sheets_list_sheets"])
    await _check_reader(service_clients, str(ref["spreadsheet_id"]), granted=True)


async def test_lara_mail(
    chat: LaraChat, di: FlowsDi, unique_id: str, frontend_ui: AppUI,
) -> None:
    viewer = await chat.page.context.new_page()
    try:
        await _mail_journey(chat, di, unique_id, frontend_ui, viewer)
    finally:
        await viewer.close()


async def _mail_journey(
    chat: LaraChat, di: FlowsDi, unique_id: str, frontend_ui: AppUI, viewer: Page,
) -> None:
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
    chat.targets["mail_set_default_binding"] = {"mailbox_binding_id": address}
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
    modal = viewer.locator("platform-mail-modal")
    row = modal.locator(".thread-row-wrap").filter(has_text=subject)
    draft = modal.locator(".thread-row-wrap").filter(has_text=f"reply-{unique_id}")

    async def open_mail() -> None:
        _ = await viewer.goto(f"{frontend_ui.origin}/dashboard", wait_until="domcontentloaded")
        await ui_wait_ws_open(viewer)
        menu = await open_user_menu(viewer)
        await menu.locator("[data-menu-action='mail']").click()
        await expect(modal).to_be_visible(timeout=20_000)
        await expect(modal.locator('.folder-btn.active[data-folder="INBOX"]')).to_be_visible(timeout=20_000)

    async def folder(name: str) -> None:
        await modal.locator(f'.folder-btn[data-folder="{name}"]').click()
        await expect(modal.locator(f'.folder-btn.active[data-folder="{name}"]')).to_be_visible()
        await expect(modal.locator(".mail-list .pane-loading")).to_have_count(0)

    async def snap(stage: str) -> None:
        _ = await viewer.screenshot(path=chat.folder / f"graph-mail-{stage}.png", animations="disabled")

    await open_mail()
    await expect(row.locator(".msg-row.unread")).to_be_visible(timeout=20_000)
    await expect(row).not_to_have_attribute("data-remote-change", "")
    for action in ("mail_set_flags", "mail_move_message"):
        chat.targets[action] = {"mailbox_binding_id": address, "uid": subject}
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
    await expect(row.locator(".msg-row:not(.unread)")).to_be_visible(timeout=15_000)
    await expect(row).to_have_attribute("data-remote-change", "")
    await expect(row).to_be_in_viewport()
    await snap("read")
    await open_mail()
    await expect(row.locator(".msg-row:not(.unread)")).to_be_visible(timeout=15_000)
    await expect(row).not_to_have_attribute("data-remote-change", "")
    await snap("read-saved")
    _ = await chat(
        skills, "Верни отметку непрочитанного письма.", "Письмо снова непрочитано.",
        mail_set_flags={**message, "seen": False},
    )
    await expect(row.locator(".msg-row.unread")).to_be_visible(timeout=15_000)
    await expect(row).to_have_attribute("data-remote-change", "")
    await snap("unread")
    await open_mail()
    await expect(row.locator(".msg-row.unread")).to_be_visible(timeout=15_000)
    await snap("unread-saved")
    chat.record_cycle("mail_set_flags", "graph-mail-read", "graph-mail-unread", "graph-mail-unread-saved")
    await folder("Drafts")
    await expect(draft).to_have_count(0)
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
    await expect(draft).to_have_attribute("data-remote-change", "", timeout=15_000)
    await expect(draft).to_be_in_viewport()
    await snap("draft")
    await open_mail()
    await folder("Drafts")
    await expect(draft).to_be_visible(timeout=15_000)
    await snap("draft-saved")
    await folder("INBOX")
    await expect(row).to_be_visible()
    incoming = f"arrival-{unique_id}"
    await smtp_deliver(to_address=address, from_address="inbound@external.example", subject=incoming, body="Поставка")
    assert await imap_uids(address, account.password, folder="INBOX", subject=incoming, timeout=10)
    moved = await chat(
        skills, "Перемести исходное письмо в корзину и обнови почту.", "Письмо в корзине, обновление запущено.",
        mail_move_message={**message, "destination_folder": "Trash"}, mail_sync_now=ref,
    )
    assert moved["mail_sync_now"]["accepted"] is True
    await expect(row).to_have_count(0, timeout=15_000)
    await expect(modal.locator("[data-list-removal]")).to_be_visible()
    await snap("moved")
    trash_ids = await imap_uids(address, account.password, folder="Trash", subject=subject, timeout=10)
    assert len(trash_ids) == 1
    cached = await StoredMailMessage.by_binding_folder_uid(
        binding.mailbox_binding_id, folder="Trash", uid=int(trash_ids[0]),
    )
    assert cached and cached.subject == subject, moved["mail_move_message"].get("destination_uid")
    await folder("Trash")
    await expect(row).to_be_visible(timeout=15_000)
    await snap("moved-saved")
    async with asyncio.timeout(45):
        while True:
            inbox = await StoredMailMessage.list_for_folder_by_date_at_and_uid_desc(
                binding.mailbox_binding_id, folder="INBOX", limit=20,
            )
            if any(row.subject == incoming for row in inbox):
                break
            await asyncio.sleep(0.25)
    assert sum(row.subject == incoming for row in inbox) == 1
    assert not await imap_uids(address, account.password, folder="INBOX", subject=subject)
    chat.before_accept = None
    await folder("INBOX")
    await expect(row).to_have_count(0)
    _ = await chat(
        skills, "Верни письмо о ведомости из корзины во входящие.", "Письмо снова во входящих.",
        mail_move_message={**ref, "folder": "Trash", "uid": trash_ids[0].decode(), "destination_folder": "INBOX"},
    )
    await expect(row).to_have_attribute("data-remote-change", "", timeout=15_000)
    await snap("returned")
    await open_mail()
    await expect(row).to_be_visible(timeout=15_000)
    await expect(row).not_to_have_attribute("data-remote-change", "")
    await snap("returned-saved")
    chat.record_cycle("mail_move_message", "graph-mail-moved", "graph-mail-returned", "graph-mail-returned-saved")
    assert len(await imap_uids(address, account.password, folder="INBOX", subject=subject)) == 1
    assert not await imap_uids(address, account.password, folder="Trash", subject=subject)


async def test_lara_mail_access(
    chat: LaraChat, di: FlowsDi, unique_id: str, ui_page_system_member: Page,
    ui_user_system_member: UiTestUser, frontend_ui: AppUI,
) -> None:
    peer = ui_page_system_member
    colleague = ui_user_system_member.user_id
    company = await Company.get(ui_e2e_company_id())
    owner = await User.get(ui_e2e_owner_user_id())
    assert colleague and company and owner
    skills = ("business-services", "mail-workspace")
    with employee_context(owner, company):
        account = await connect_greenmail(di, company, owner, local_part=f"manager{unique_id}")
        password = uuid4().hex
        group = await account.service.bind_mailbox(
            MailboxBindingCreatePayload(
                kind=MailboxBindingKind.ROLE, local_part=f"group{unique_id}", password=password, provision=False,
            ),
            company_id=company.company_id,
        )
        await greenmail_create_user(group.email_address, password)
        _ = await account.service.ensure_standard_folders(group.mailbox_binding_id, company_id=company.company_id)
    ref: JsonObject = {"mailbox_binding_id": group.mailbox_binding_id}
    member: JsonObject = {**ref, "user_id": colleague}
    settings = peer.locator("platform-mail-modal")
    entry = settings.locator(f'[data-my-binding="{group.mailbox_binding_id}"]')
    notice = settings.locator(".settings-panel [data-list-removal]")
    failures: list[str] = []
    peer.on("response", lambda res: failures.append(res.url) if "/api/mail/" in res.url and res.status >= 400 else None)

    async def open_settings() -> None:
        _ = await peer.goto(f"{frontend_ui.origin}/dashboard", wait_until="domcontentloaded")
        await ui_wait_ws_open(peer)
        menu = await open_user_menu(peer)
        async with peer.expect_response(lambda res: res.url.endswith("/api/mail/bindings/me") and res.ok):
            await menu.locator("[data-menu-action='mail']").click()
        await settings.locator('platform-mail-calendar-rail button:has(platform-icon[name="settings"])').click()
        await expect(settings.locator(".settings-panel")).to_be_visible()

    async def membership(stage: str, *, grant: bool) -> None:
        if grant:
            result = await chat(
                skills, "Добавь коллегу в общий ящик и проверь участников.", "Коллега в списке.",
                mail_add_member={**member, "role": "member"}, mail_list_members=ref,
            )
            await expect(entry).to_have_attribute("data-remote-change", "", timeout=15_000)
            await expect(entry).to_be_in_viewport()
            await expect(settings.locator('.folder-btn.active[data-folder="INBOX"]')).to_have_count(1, timeout=15_000)
        else:
            result = await chat(
                skills, "Отзови доступ и проверь состав.", "Коллега удалён из списка участников.",
                mail_remove_member=member, mail_list_members=ref,
            )
            await expect(entry).to_have_count(0, timeout=15_000)
            await expect(notice).to_be_visible()
        assert (colleague in str(result["mail_list_members"]["items"])) is grant
        _ = await peer.screenshot(path=chat.folder / f"graph-mail-{stage}.png", animations="disabled")
        await open_settings()
        if grant:
            await expect(entry).to_contain_text(group.email_address)
            await expect(entry).not_to_have_attribute("data-remote-change", "")
        else:
            await expect(entry).to_have_count(0)
            await expect(settings).not_to_contain_text(group.email_address)
        await expect(notice).to_have_count(0)
        assert not failures, failures
        _ = await peer.screenshot(path=chat.folder / f"graph-mail-{stage}-saved.png", animations="disabled")

    await open_settings()
    await expect(entry).to_have_count(0)
    await membership("grant", grant=True)
    await membership("revoke", grant=False)
    await membership("restore", grant=True)
    await membership("close", grant=False)
    chat.record_cycle("mail_add_member", "graph-mail-grant", "graph-mail-revoke", "graph-mail-revoke-saved")
    chat.record_cycle("mail_remove_member", "graph-mail-revoke", "graph-mail-restore", "graph-mail-restore-saved")
