"""
Строгие интеграционные тесты пары NETWORKLE-узел задачи ↔ WorkItem(networkle_activity).

Без моков и monkeypatch: реальный Postgres (platform_networkle + platform_worktracker),
реальный Redis (publish events / notify), реальный NetworkleDi и ядро worktracker.

Инвариант cutover: NETWORKLE `entity_type=task` остаётся графовым узлом (имя/описание/
атрибуты/связи), а вся work-семантика (state/priority/assignee/срок/доска) живёт
в парном `WorkItem(kind=networkle_activity)` со связью 1:1 через `NetworkleEntityLink`.

Покрываются happy- и unhappy-сценарии:
- маппинг `NetworkleWorkItemService` (priority/board_status/assignees/due) — все ветки;
- создание/обновление/удаление/слияние NETWORKLE-задачи синхронизирует WorkItem 1:1;
- NETWORKLE API задачи не содержит work-полей;
- не-task сущности не получают WorkItem;
- межсервисная гибкость: WorkItem NETWORKLE-задачи переназначается на агента/очередь.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from httpx2 import AsyncClient, Response

from apps.networkle.services.networkle_work_item_service import NetworkleTaskWorkSeed
from core.identity.flow_employee import flow_employee_user_id
from core.worktracker.models import (
    Board,
    NetworkleEntityLink,
    QueueAssignment,
    UnassignedAssignment,
    UsersAssignment,
    WorkItem,
    WorkItemKind,
    WorkItemPriority,
    WorkItemState,
)
from tests.fixtures.flow_employee_test_helpers import (
    cleanup_flow_employee_for_tests,
    provision_flow_employee_for_tests,
)
from tests.networkle.e2e._json_helpers import http_json

pytestmark = [pytest.mark.integration, pytest.mark.asyncio, pytest.mark.timeout(60, func_only=True)]


def _entity_id(response: Response) -> str:
    value = http_json(response).get("entity_id")
    if not isinstance(value, str) or not value:
        raise AssertionError("в ответе нет entity_id")
    return value


# ======================= Часть A: маппинг NetworkleWorkItemService =======================
# Не требует NETWORKLE-узла: сервис пишет только в platform_worktracker.


async def test_sync_creates_paired_work_item_with_link(app, networkle_di, unique_id):
    svc = networkle_di.networkle_work_item_service
    entity_id = f"ent_{unique_id}"
    item = await svc.sync_for_task(
        company_id="system",
        entity_id=entity_id,
        namespace=f"ns-{unique_id}",
        title=f"NETWORKLE task {unique_id}",
        description="desc",
        seed=NetworkleTaskWorkSeed(),
    )
    assert item.kind is WorkItemKind.NETWORKLE_ACTIVITY
    assert item.state is WorkItemState.OPEN
    assert item.priority is WorkItemPriority.NORMAL
    assert isinstance(item.assignment, UnassignedAssignment)
    assert item.blocking is False
    networkle_links = [link for link in item.links if isinstance(link, NetworkleEntityLink)]
    assert len(networkle_links) == 1
    assert networkle_links[0].entity_id == entity_id


@pytest.mark.parametrize(
    ("priority_in", "expected"),
    [
        ("low", WorkItemPriority.LOW),
        ("normal", WorkItemPriority.NORMAL),
        ("medium", WorkItemPriority.NORMAL),
        ("high", WorkItemPriority.HIGH),
        ("urgent", WorkItemPriority.URGENT),
        ("weird-value", WorkItemPriority.NORMAL),
        (None, WorkItemPriority.NORMAL),
    ],
)
async def test_sync_priority_mapping(app, networkle_di, unique_id, priority_in, expected):
    svc = networkle_di.networkle_work_item_service
    item = await svc.sync_for_task(
        company_id="system",
        entity_id=f"ent_prio_{priority_in}_{unique_id}",
        namespace=f"ns-{unique_id}",
        title="t",
        seed=NetworkleTaskWorkSeed(priority=priority_in),
    )
    assert item.priority is expected


@pytest.mark.parametrize(
    ("status_in", "expected"),
    [
        ("todo", WorkItemState.OPEN),
        ("open", WorkItemState.OPEN),
        ("backlog", WorkItemState.OPEN),
        ("in_progress", WorkItemState.IN_PROGRESS),
        ("doing", WorkItemState.IN_PROGRESS),
        ("review", WorkItemState.IN_PROGRESS),
        ("blocked", WorkItemState.BLOCKED),
        ("done", WorkItemState.DONE),
        ("completed", WorkItemState.DONE),
        ("cancelled", WorkItemState.CANCELLED),
        ("custom-stage", WorkItemState.OPEN),
        (None, WorkItemState.OPEN),
    ],
)
async def test_sync_board_status_to_state_mapping(app, networkle_di, unique_id, status_in, expected):
    svc = networkle_di.networkle_work_item_service
    item = await svc.sync_for_task(
        company_id="system",
        entity_id=f"ent_st_{status_in}_{unique_id}",
        namespace=f"ns-{unique_id}",
        title="t",
        seed=NetworkleTaskWorkSeed(board_status=status_in),
    )
    assert item.state is expected


async def test_sync_assignees_and_due(app, networkle_di, unique_id):
    svc = networkle_di.networkle_work_item_service
    due = date.today() + timedelta(days=3)
    item = await svc.sync_for_task(
        company_id="system",
        entity_id=f"ent_assign_{unique_id}",
        namespace=f"ns-{unique_id}",
        title="t",
        seed=NetworkleTaskWorkSeed(assignees=["u1", "u2"], due_date=due),
    )
    assert isinstance(item.assignment, UsersAssignment)
    assert item.assignment.user_ids == ["u1", "u2"]
    assert item.due_date is not None
    assert item.due_date.date() == due


async def test_sync_is_idempotent_one_to_one(app, networkle_di, unique_id):
    svc = networkle_di.networkle_work_item_service
    entity_id = f"ent_idem_{unique_id}"
    first = await svc.sync_for_task(
        company_id="system",
        entity_id=entity_id,
        namespace=f"ns-{unique_id}",
        title="t1",
        seed=NetworkleTaskWorkSeed(priority="low", board_status="todo"),
    )
    second = await svc.sync_for_task(
        company_id="system",
        entity_id=entity_id,
        namespace=f"ns-{unique_id}",
        title="t2",
        seed=NetworkleTaskWorkSeed(priority="urgent", assignees=["u9"], board_status="in_progress"),
    )
    assert first.work_item_id == second.work_item_id
    assert second.title == "t2"
    assert second.priority is WorkItemPriority.URGENT
    assert isinstance(second.assignment, UsersAssignment)
    assert second.state is WorkItemState.IN_PROGRESS
    fetched = await svc.get_for_task(company_id="system", entity_id=entity_id)
    assert fetched is not None
    assert fetched.work_item_id == first.work_item_id


async def test_delete_for_task_removes_work_item(app, networkle_di, unique_id):
    svc = networkle_di.networkle_work_item_service
    entity_id = f"ent_del_{unique_id}"
    _ = await svc.sync_for_task(
        company_id="system",
        entity_id=entity_id,
        namespace=f"ns-{unique_id}",
        title="t",
        seed=NetworkleTaskWorkSeed(),
    )
    assert await svc.get_for_task(company_id="system", entity_id=entity_id) is not None
    await svc.delete_for_task(company_id="system", entity_id=entity_id)
    assert await svc.get_for_task(company_id="system", entity_id=entity_id) is None


async def test_delete_for_task_missing_is_noop(app, networkle_di, unique_id):
    svc = networkle_di.networkle_work_item_service
    # Удаление несуществующей пары не падает.
    await svc.delete_for_task(company_id="system", entity_id=f"absent_{unique_id}")


async def test_reassign_networkle_work_item_to_agent_and_queue(app, networkle_di, unique_id, di):
    """NETWORKLE-задачу можно перевести на агента или очередь (межсервисная гибкость)."""
    agent_flow_id = f"flow_{unique_id}"
    await provision_flow_employee_for_tests(
        di=di,
        flow_id=agent_flow_id,
        curator_user_id=f"cur_{unique_id}",
    )
    try:
        networkle_svc = networkle_di.networkle_work_item_service
        wi_svc = networkle_di.networkle_work_item_service._wi
        entity_id = f"ent_reassign_{unique_id}"
        item = await networkle_svc.sync_for_task(
            company_id="system",
            entity_id=entity_id,
            namespace=f"ns-{unique_id}",
            title="t",
            seed=NetworkleTaskWorkSeed(assignees=["u1"]),
        )
        to_agent = await wi_svc.reassign(
            company_id="system",
            work_item_id=item.work_item_id,
            assignment=UsersAssignment(user_ids=[flow_employee_user_id(agent_flow_id)]),
        )
        assert isinstance(to_agent.assignment, UsersAssignment)
        assert to_agent.kind is WorkItemKind.NETWORKLE_ACTIVITY

        queue = await wi_svc.create_queue(company_id="system", name="Q", slug=f"networkle-q-{unique_id}")
        to_queue = await wi_svc.reassign(
            company_id="system",
            work_item_id=item.work_item_id,
            assignment=QueueAssignment(work_queue_id=queue.work_queue_id),
        )
        assert isinstance(to_queue.assignment, QueueAssignment)
    finally:
        await cleanup_flow_employee_for_tests(di=di,flow_id=agent_flow_id)


# ======================= Часть B: пара через NETWORKLE API (HTTP) =======================


async def test_activity_tasks_api_create_and_list(
    networkle_client: AsyncClient,
    networkle_di,
    unique_id,
    auth_headers_system,
):
    namespace = f"g_{unique_id}"
    create = await networkle_client.post(
        "/networkle/api/v1/activity-tasks",
        json={
            "title": f"Activity {unique_id}",
            "namespace": namespace,
            "priority": "high",
            "description": "from facade",
        },
        headers=auth_headers_system,
    )
    assert create.status_code == 200
    body = http_json(create)
    entity = body.get("entity")
    work_item = body.get("work_item")
    assert isinstance(entity, dict)
    assert isinstance(work_item, dict)
    assert entity.get("entity_type") == "task"
    assert entity.get("name") == f"Activity {unique_id}"
    assert work_item.get("kind") == "networkle_activity"
    assert work_item.get("priority") == "high"
    assert work_item.get("namespace") == namespace
    assert isinstance(work_item.get("work_item_id"), str)

    listed = await networkle_client.get(
        "/networkle/api/v1/activity-tasks",
        params={"namespace": namespace, "limit": 50, "offset": 0},
        headers=auth_headers_system,
    )
    assert listed.status_code == 200
    listed_body = http_json(listed)
    items = listed_body.get("items")
    assert isinstance(items, list)
    assert any(
        isinstance(row, dict) and row.get("work_item_id") == work_item.get("work_item_id")
        for row in items
    )

    entity_id = entity.get("entity_id")
    assert isinstance(entity_id, str)
    persisted = await networkle_di.networkle_work_item_service.get_for_task(
        company_id="system",
        entity_id=entity_id,
    )
    assert persisted is not None
    assert persisted.work_item_id == work_item.get("work_item_id")


async def test_create_task_via_api_pairs_work_item(
    networkle_client: AsyncClient,
    networkle_di,
    unique_id,
    auth_headers_system,
):
    namespace = f"g_{unique_id}"
    resp = await networkle_client.post(
        "/networkle/api/v1/entities",
        json={"entity_type": "task", "name": f"API task {unique_id}", "namespace": namespace},
        headers=auth_headers_system,
    )
    assert resp.status_code == 200
    entity_id = _entity_id(resp)

    item = await WorkItem.any_networkle_activity_by_entity_id("system", entity_id)
    assert item is not None
    assert item.kind is WorkItemKind.NETWORKLE_ACTIVITY
    assert item.namespace == namespace
    assert item.state is WorkItemState.OPEN
    networkle_links = [link for link in item.links if isinstance(link, NetworkleEntityLink)]
    assert len(networkle_links) == 1 and networkle_links[0].entity_id == entity_id


async def test_task_api_response_has_no_work_fields(networkle_client: AsyncClient, unique_id, auth_headers_system):
    resp = await networkle_client.post(
        "/networkle/api/v1/entities",
        json={"entity_type": "task", "name": f"clean task {unique_id}", "namespace": f"g_{unique_id}"},
        headers=auth_headers_system,
    )
    assert resp.status_code == 200
    body = http_json(resp)
    assert "priority" not in body
    assert "due_date" not in body
    assert "assignees" not in body


async def test_note_entity_has_no_paired_work_item(
    networkle_client: AsyncClient,
    networkle_di,
    unique_id,
    auth_headers_system,
):
    resp = await networkle_client.post(
        "/networkle/api/v1/entities",
        json={"entity_type": "note", "name": f"note {unique_id}", "namespace": f"g_{unique_id}"},
        headers=auth_headers_system,
    )
    assert resp.status_code == 200
    entity_id = _entity_id(resp)
    item = await WorkItem.any_networkle_activity_by_entity_id("system", entity_id)
    assert item is None


async def test_update_task_name_syncs_work_item_title(
    networkle_client: AsyncClient,
    networkle_di,
    unique_id,
    auth_headers_system,
):
    create = await networkle_client.post(
        "/networkle/api/v1/entities",
        json={"entity_type": "task", "name": f"orig {unique_id}", "namespace": f"g_{unique_id}"},
        headers=auth_headers_system,
    )
    entity_id = _entity_id(create)
    upd = await networkle_client.put(
        f"/networkle/api/v1/entities/{entity_id}",
        json={"name": f"renamed {unique_id}"},
        headers=auth_headers_system,
    )
    assert upd.status_code == 200
    item = await WorkItem.any_networkle_activity_by_entity_id("system", entity_id)
    assert item is not None
    assert item.title == f"renamed {unique_id}"


async def test_update_task_board_status_moves_work_item(
    networkle_client: AsyncClient,
    networkle_di,
    unique_id,
    auth_headers_system,
):
    create = await networkle_client.post(
        "/networkle/api/v1/entities",
        json={"entity_type": "task", "name": f"st {unique_id}", "namespace": f"g_{unique_id}"},
        headers=auth_headers_system,
    )
    entity_id = _entity_id(create)
    upd = await networkle_client.put(
        f"/networkle/api/v1/entities/{entity_id}",
        json={"attributes": {"status": "done"}},
        headers=auth_headers_system,
    )
    assert upd.status_code == 200
    body = http_json(upd)
    attrs = body.get("attributes")
    assert isinstance(attrs, dict)
    assert "status" not in attrs
    item = await WorkItem.any_networkle_activity_by_entity_id("system", entity_id)
    assert item is not None
    assert item.state is WorkItemState.DONE


async def test_delete_task_removes_paired_work_item(
    networkle_client: AsyncClient,
    unique_id,
    auth_headers_system,
):
    create = await networkle_client.post(
        "/networkle/api/v1/entities",
        json={"entity_type": "task", "name": f"del {unique_id}", "namespace": f"g_{unique_id}"},
        headers=auth_headers_system,
    )
    entity_id = _entity_id(create)
    assert await WorkItem.any_networkle_activity_by_entity_id("system", entity_id) is not None
    delete = await networkle_client.delete(f"/networkle/api/v1/entities/{entity_id}", headers=auth_headers_system)
    assert delete.status_code == 204
    assert await WorkItem.any_networkle_activity_by_entity_id("system", entity_id) is None


async def test_merge_tasks_keeps_survivor_work_item(
    networkle_client: AsyncClient,
    unique_id,
    auth_headers_system,
):
    namespace = f"g_{unique_id}"
    survivor = _entity_id(await networkle_client.post(
        "/networkle/api/v1/entities",
        json={"entity_type": "task", "name": f"dup {unique_id}", "namespace": namespace},
        headers=auth_headers_system,
    ))
    source = _entity_id(await networkle_client.post(
        "/networkle/api/v1/entities",
        json={"entity_type": "task", "name": f"dup {unique_id}", "namespace": namespace},
        headers=auth_headers_system,
    ))
    assert await WorkItem.any_networkle_activity_by_entity_id("system", survivor) is not None
    assert await WorkItem.any_networkle_activity_by_entity_id("system", source) is not None

    merge = await networkle_client.post(
        "/networkle/api/v1/entities/merge",
        json={"survivor_entity_id": survivor, "source_entity_id": source},
        headers=auth_headers_system,
    )
    assert merge.status_code == 200
    assert await WorkItem.any_networkle_activity_by_entity_id("system", survivor) is not None
    assert await WorkItem.any_networkle_activity_by_entity_id("system", source) is None


async def test_sync_partial_update_preserves_unset_work_fields(app, networkle_di, unique_id):
    """Rename/title-only sync не сбрасывает priority/assignees/state."""
    svc = networkle_di.networkle_work_item_service
    entity_id = f"ent_partial_{unique_id}"
    first = await svc.sync_for_task(
        company_id="system",
        entity_id=entity_id,
        namespace=f"ns-{unique_id}",
        title="t1",
        seed=NetworkleTaskWorkSeed(priority="high", assignees=["u1"], board_status="in_progress"),
    )
    assert first.priority is WorkItemPriority.HIGH
    assert isinstance(first.assignment, UsersAssignment)
    assert first.state is WorkItemState.IN_PROGRESS

    second = await svc.sync_for_task(
        company_id="system",
        entity_id=entity_id,
        namespace=f"ns-{unique_id}",
        title="renamed-only",
        seed=NetworkleTaskWorkSeed(),
    )
    assert second.work_item_id == first.work_item_id
    assert second.title == "renamed-only"
    assert second.priority is WorkItemPriority.HIGH
    assert isinstance(second.assignment, UsersAssignment)
    assert second.assignment.user_ids == ["u1"]
    assert second.state is WorkItemState.IN_PROGRESS


async def test_sync_create_places_on_task_board(app, networkle_di, unique_id):
    svc = networkle_di.networkle_work_item_service
    namespace = f"ns-{unique_id}"
    item = await svc.sync_for_task(
        company_id="system",
        entity_id=f"ent_board_{unique_id}",
        namespace=namespace,
        title="boarded",
        seed=NetworkleTaskWorkSeed(),
    )
    assert item.board_id is not None
    board = await Board.require_in_company(company_id="system", board_id=item.board_id)
    assert board.board_key == "task"
    assert board.namespace == namespace
