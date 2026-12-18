"""Реальная поставка return_support через A2A, Taskiq, sandbox и Worktracker."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from httpx2 import AsyncClient

from core.a2a.methods import GET_TASK, SEND_MESSAGE, SEND_STREAMING_MESSAGE
from core.authz import AuthzService
from core.clients.flow_ui_client import FlowUIClient, FlowUIClientError, task_ui_events
from core.models.identity_models import User
from core.types import parse_json_object, require_json_object
from core.ui_document.document import (
    FlowUIConversation,
    FlowUINumberInput,
    FlowUIWorkItemCard,
    FlowUIWorkItemPicker,
)
from core.ui_document.protocol import FlowUIRender
from core.utils.tokens import TokenType
from core.worktracker.models import UserActor, UsersAssignment, WorkItem, WorkQueue
from core.worktracker.service import WorkItemService
from tests.flows._a2a_v1 import A2A_HEADERS, a2a_rpc
from tests.flows._flow_ui_session import ui_action_message
from tests.worktracker.conftest import API_PREFIX
from tests.worktracker.helpers.applicant import add_applicant, applicant_headers, create_applicant
from tests.worktracker.helpers.return_support import click, open_support, request_review

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.e2e,
    pytest.mark.real_taskiq,
    pytest.mark.usefixtures("sandbox_services", "taskiq_worker"),
    pytest.mark.timeout(300),
]


@pytest_asyncio.fixture
async def support_flow_id(
    flows_client_http: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> AsyncIterator[str]:
    flow_id = f"returns_{unique_id}"
    url = f"/flows/api/v1/flows/{flow_id}"
    installed = await flows_client_http.post(
        url + "/reload-from-bundle", headers=auth_headers_system, json={"bundle_id": "return_support", "name": flow_id},
    )
    assert installed.status_code == 200, installed.text
    try:
        yield flow_id
    finally:
        deleted = await flows_client_http.delete(url, headers=auth_headers_system)
        assert deleted.status_code == 200, deleted.text


@pytest_asyncio.fixture
async def installed_support(
    support_flow_id: str,
    worktracker_service: WorkItemService,
    auth_headers_system: dict[str, str],
    system_user_id: str,
    unique_id: str,
) -> tuple[FlowUIClient, WorkItem]:
    own = await worktracker_service.create_manual_task(
        company_id="system", title="Заказ {user_id} <b>123</b>", created_by=UserActor(user_id=system_user_id),
        assignment=UsersAssignment(user_ids=[f"another-{unique_id}"]),
    )
    return await open_support(support_flow_id, auth_headers_system, unique_id), own


@pytest_asyncio.fixture
async def applicant(
    authz_service: AuthzService, auth_headers_company2: dict[str, str], unique_id: str,
) -> User:
    """Отдельный заявитель с членством в двух компаниях, без прав администратора."""
    _ = auth_headers_company2
    user = await create_applicant(authz_service, unique_id, "system")
    await add_applicant(authz_service, user, "company2")
    return user


async def test_membership_revoked_during_review(
    applicant: User,
    support_flow_id: str,
    flows_client_http: AsyncClient,
    frontend_client_http: AsyncClient,
    worktracker_client_http: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    items_url = f"{API_PREFIX}/work-items"
    headers = applicant_headers(applicant, "system")
    api_key = applicant_headers(applicant, "system", TokenType.API)
    other = applicant_headers(applicant, "company2")
    title = f"Оплата доставки {unique_id}"
    created = await worktracker_client_http.post(items_url, headers=headers, json={"title": title})
    assert created.status_code == 201, created.text
    ref = WorkItem.model_validate_json(created.content).work_item_id
    client = await open_support(support_flow_id, headers, unique_id)
    form = await client.send(action=request_review(ref))
    preview = await client.send(action=click(form.task, "preview", 5001))
    assert title in str(task_ui_events(preview.task))
    confirm = click(preview.task, "dispute")
    assert client.context_id
    message = ui_action_message(
        context_id=client.context_id, source=confirm.source, action=confirm.action, payload=confirm.payload,
    )
    params = {"created_by_me": "true", "work_item_id": ref}
    for credential in (headers, api_key):
        active = await worktracker_client_http.get(items_url, params=params, headers=credential)
        assert active.status_code == 200 and active.json()["total"] == 1 and title in active.text

    removed = await frontend_client_http.delete(
        f"/frontend/api/team/members/{applicant.user_id}", headers=auth_headers_system,
    )
    assert removed.status_code == 200 and removed.json()["success"] is True, removed.text

    for credential in (headers, api_key, {**other, "X-Company-Id": "system"}):
        denied = await worktracker_client_http.get(items_url, params=params, headers=credential)
        assert denied.status_code == 403
        assert ref not in denied.text and title not in denied.text
        detail = await worktracker_client_http.get(f"{items_url}/{ref}", headers=credential)
        assert detail.status_code == 403 and title not in detail.text

    for rpc in (
        a2a_rpc(GET_TASK, {"id": preview.task["id"]}),
        a2a_rpc(SEND_MESSAGE, {"message": message}),
        a2a_rpc(SEND_STREAMING_MESSAGE, {"message": message}),
    ):
        rejected = await flows_client_http.post(
            f"/flows/api/v1/{support_flow_id}", headers={**headers, **A2A_HEADERS}, json=rpc,
        )
        assert rejected.status_code == 403
        assert ref not in rejected.text and title not in rejected.text

    remaining = await User.get(applicant.user_id)
    assert remaining and remaining.active_company_id == "company2" and "system" not in remaining.companies
    isolated = await worktracker_client_http.get(items_url, params=params, headers=other)
    assert isolated.status_code == 200 and isolated.json()["items"] == [] and isolated.json()["total"] == 0
    handoffs = await worktracker_client_http.get(
        items_url, params={"kind": "operator_handoff"}, headers=auth_headers_system,
    )
    assert handoffs.status_code == 200 and ref not in handoffs.text


async def test_only_author_can_select(
    installed_support: tuple[FlowUIClient, WorkItem],
    worktracker_service: WorkItemService,
    system_user_id: str,
    unique_id: str,
) -> None:
    client, own = installed_support
    secret = f"Чужое обращение {unique_id}"
    foreign = await worktracker_service.create_manual_task(
        company_id="system", title=secret, created_by=UserActor(user_id=f"another-{unique_id}"),
        assignment=UsersAssignment(user_ids=[system_user_id]),
    )
    legacy_input = await client.send(f"/worktracker/tasks/{own.work_item_id}\n5001")
    assert legacy_input.status == "completed" and "Выберите задачу" in legacy_input.response
    assert own.title not in str(legacy_input.task)
    for invalid in (foreign.work_item_id, "wi_missing"):
        denied = await client.send(action=request_review(invalid))
        assert denied.status == "completed" and "недоступна" in denied.response
        assert secret not in str(denied.task)
        assert not any(isinstance(event, FlowUIRender) for event in task_ui_events(denied.task))

    selected = await client.send(action=request_review(own.work_item_id))
    assert selected.status == "completed"
    cards = [block for event in task_ui_events(selected.task) if isinstance(event, FlowUIRender)
             for block in event.blocks if isinstance(block, FlowUIWorkItemCard)]
    assert len(cards) == 1 and cards[0].title == own.title and cards[0].state == "open"
    assert secret not in str(selected.task)


async def test_personal_review_cannot_be_shared(
    installed_support: tuple[FlowUIClient, WorkItem],
    flows_client_http: AsyncClient,
    auth_headers_system: dict[str, str],
) -> None:
    client, own = installed_support
    form = await client.send(action=request_review(own.work_item_id))
    preview = await client.send(action=click(form.task, "preview", 5001))
    assert "Старший специалист" in str(task_ui_events(preview.task))
    assert client.context_id
    target = {"flow_id": client.flow_id, "context_id": client.context_id}
    url = "/flows/api/v1/flow-ui/shares"
    for permission in ("viewer", "editor"):
        result = await flows_client_http.post(
            url, headers=auth_headers_system, json={**target, "permission": permission},
        )
        if result.status_code == 200:
            grant_id = require_json_object(parse_json_object(result.content)["grant"])["grant_id"]
            assert isinstance(grant_id, str)
            revoked = await flows_client_http.delete(f"{url}/{grant_id}", headers=auth_headers_system)
            assert revoked.status_code == 200
        assert result.status_code == 403, (permission, result.status_code)
        assert result.json()["error_code"] == "forbidden"
        assert own.title not in result.text and own.work_item_id not in result.text
    listed = await flows_client_http.get(url, headers=auth_headers_system, params=target)
    assert listed.status_code == 200 and listed.json()["items"] == []
    assert client.interface is not None and not client.interface.viewer.can_share
    cancelled = await client.send(action=click(preview.task, "cancel"))
    assert cancelled.status == "completed"


async def test_english_review_keeps_owner_text_and_isolates_locales(
    installed_support: tuple[FlowUIClient, WorkItem], auth_headers_system: dict[str, str], unique_id: str,
) -> None:
    russian, own = installed_support
    english = await open_support(russian.flow_id, auth_headers_system, unique_id + "-en", language="en")
    assert english.interface and russian.interface
    document = english.interface.document
    assert [page.title for page in document.pages] == ["Conversation", "Choose a task", "Refund review"]
    assert not document.translations
    conversation = document.pages[0].blocks[0]
    assert isinstance(conversation, FlowUIConversation)
    assert "tasks you created" in conversation.settings.greeting
    assert conversation.settings.placeholder == "Message"
    picker = document.pages[1].blocks[0]
    assert isinstance(picker, FlowUIWorkItemPicker) and picker.label == "Request a review"
    assert "doesn’t confirm" in picker.hint
    assert english.interface.flow_identity.title == english.flow_id
    denied = await english.send(action=request_review("wi_missing"))
    assert denied.response == "This task is unavailable. Choose another task."
    form = await english.send(action=request_review(own.work_item_id))
    events = task_ui_events(form.task)
    assert [block.title for event in events if isinstance(event, FlowUIRender)
            for block in event.blocks if isinstance(block, FlowUIWorkItemCard)] == [own.title]
    assert "Refund amount, ₽" in str(events)
    invalid = await english.send(action=click(form.task, "preview", 1.5))
    assert "Enter a whole number" in str(task_ui_events(invalid.task))
    first = await english.send(action=click(invalid.task, "preview", 5000))
    assert "₽5,000 · Support team" in str(task_ui_events(first.task))
    edited = await english.send(action=click(first.task, "edit_amount"))
    final = await english.send(action=click(edited.task, "preview", 5001))
    assert "₽5,001 · Senior specialist" in str(task_ui_events(final.task))
    stale = click(final.task, "dispute")
    assert (await english.send(action=click(final.task, "cancel"))).status == "completed"
    assert (await english.send(action=stale)).response == "This action has expired. Choose the task again."
    reopened = await open_support(russian.flow_id, auth_headers_system, unique_id + "-ru")
    assert reopened.interface and reopened.interface.document == russian.interface.document
    assert reopened.interface.document.pages[1].title == "Выбрать задачу"
    assert document.pages[1].title == "Choose a task"


async def test_invalid_amounts(installed_support: tuple[FlowUIClient, WorkItem]) -> None:
    client, own = installed_support
    form = await client.send(action=request_review(own.work_item_id))
    for amount in (None, -1, 0, 1.5, 1_000_000_000):
        form = await client.send(action=click(form.task, "preview", amount))
        assert form.status == "completed"
        events = str(task_ui_events(form.task))
        assert "Введите целую сумму" in events and "dispute" not in events


async def test_review_boundaries_and_replay(installed_support: tuple[FlowUIClient, WorkItem]) -> None:
    client, own = installed_support
    form = await client.send(action=request_review(own.work_item_id))
    first_preview = click(form.task, "preview", 1)
    minimum = await client.send(action=first_preview)
    assert "Первая линия" in str(task_ui_events(minimum.task))
    stale = click(minimum.task, "dispute")
    edit = await client.send(action=click(minimum.task, "edit_amount"))
    maximum = await client.send(action=click(edit.task, "preview", 999_999_999))
    assert "Старший специалист" in str(task_ui_events(maximum.task))
    rejected = await client.send(action=stale)
    assert rejected.status == "completed" and "устарело" in rejected.response
    with pytest.raises(FlowUIClientError, match=r"field 'support_form\.amount' is not an input"):
        _ = await client.send(action=first_preview)
    cancelled = await client.send(action=click(maximum.task, "cancel"))
    assert cancelled.status == "completed"
    repeated = await client.send(action=click(maximum.task, "dispute"))
    assert repeated.status == "completed" and "устарело" in repeated.response
    fresh = await client.send(action=request_review(own.work_item_id))
    inputs = [block for event in task_ui_events(fresh.task) if isinstance(event, FlowUIRender)
              for block in event.blocks if isinstance(block, FlowUINumberInput)]
    assert len(inputs) == 1 and inputs[0].default is None
    assert inputs[0].min == 1 and inputs[0].max == 999_999_999


async def test_changed_status_requires_new_confirmation(
    installed_support: tuple[FlowUIClient, WorkItem],
    worktracker_client_http: AsyncClient,
    auth_headers_system: dict[str, str],
) -> None:
    client, own = installed_support
    fresh = await client.send(action=request_review(own.work_item_id))
    confirm = await client.send(action=click(fresh.task, "preview", 5000))
    complete = await worktracker_client_http.post(
        f"{API_PREFIX}/work-items/{own.work_item_id}/complete", headers=auth_headers_system,
        json={"resolution_text": "Служебная запись"},
    )
    assert complete.status_code == 200, complete.text
    changed = await client.send(action=click(confirm.task, "dispute"))
    assert changed.status == "completed" and "Статус изменился" in changed.response
    assert "Служебная запись" not in str(changed.task)
    assert "done" in str(task_ui_events(changed.task))
    assert "dispute" not in str(task_ui_events(changed.task))


async def test_deleted_before_confirmation(
    installed_support: tuple[FlowUIClient, WorkItem],
) -> None:
    client, own = installed_support
    form = await client.send(action=request_review(own.work_item_id))
    preview = await client.send(action=click(form.task, "preview", 5000))
    assert await WorkItem.delete_in_company(own.company_id, own.work_item_id)
    submit = click(preview.task, "dispute")
    denied = await client.send(action=submit)
    assert denied.status == "completed" and "недоступна" in denied.response
    assert not any(isinstance(event, FlowUIRender) for event in task_ui_events(denied.task))
    repeated = await client.send(action=submit)
    assert repeated.status == "completed" and "устарело" in repeated.response


async def test_queue_unavailable_does_not_redirect_or_replay(
    installed_support: tuple[FlowUIClient, WorkItem],
    worktracker_client: AsyncClient,
) -> None:
    client, own = installed_support
    assert await WorkQueue.by_slug(own.company_id, "returns_senior") is None
    form = await client.send(action=request_review(own.work_item_id))
    preview = await client.send(action=click(form.task, "preview", 5001))
    submit = click(preview.task, "dispute")
    failed = await client.send(action=submit)
    assert failed.status == "completed" and "не удалось передать" in failed.response
    assert "returns_senior" not in failed.response
    repeated = await client.send(action=submit)
    assert repeated.status == "completed" and "устарело" in repeated.response
    handoffs = await worktracker_client.get(f"{API_PREFIX}/work-items", params={"kind": "operator_handoff"})
    assert handoffs.status_code == 200 and own.work_item_id not in handoffs.text
