"""Agent tools work_item_* — create/list/list_mine/complete and related edge cases."""

from __future__ import annotations

import pytest

from apps.flows.src.state import ExecutionState
from apps.flows.tools.worktracker.work_item_tools import WorkItemAssignArgs, WorkItemCreateArgs
from core.identity.flow_employee import flow_employee_user_id
from core.worktracker.models import (
    ActorKind,
    AssigneeKind,
    SystemActor,
    UnassignedAssignment,
    UserActor,
    UsersAssignment,
    WorkItem,
    WorkItemState,
)
from tests.fixtures.flow_employee_test_helpers import (
    cleanup_flow_employee_for_tests,
    provision_flow_employee_for_tests,
)

pytestmark = pytest.mark.asyncio


async def test_work_item_create_agent_assignee(app, di, unique_id: str, signed_tool_actor: str) -> None:
    flow_id = f"flow_{unique_id}"
    await provision_flow_employee_for_tests(
        di=di,
        flow_id=flow_id,
        curator_user_id=f"cur_{unique_id}",
    )
    try:
        state = ExecutionState(
            task_id=f"t-{unique_id}",
            context_id=f"ctx-{unique_id}",
            user_id=signed_tool_actor,
            session_id=f"flow_{unique_id}:ctx-{unique_id}",
            branch_id="default",
        )
        result = await (await di.tool_registry.materialize({"tool_id": "work_item_create"})).run(
            {
                "title": f"Agent task {unique_id}",
                "assignee_type": "flow_employee",
                "assignee_flow_id": flow_id,
            },
            state,
        )
        assert result["work_item_id"]
        assert result["board_id"]
        item = await WorkItem.require_in_company("system", result["work_item_id"])
        assert item.assignment.assignee_kind == AssigneeKind.USERS
        assert isinstance(item.assignment, UsersAssignment)
        assert item.assignment.user_ids == [flow_employee_user_id(flow_id)]
        assert item.board_id is not None
    finally:
        await cleanup_flow_employee_for_tests(di=di, flow_id=flow_id)


async def test_work_item_lifecycle_through_sandbox(app, di, unique_id: str, signed_tool_actor: str) -> None:
    state = ExecutionState(
        task_id=f"t-{unique_id}",
        context_id=f"ctx-{unique_id}",
        user_id=signed_tool_actor,
        session_id=f"flow_{unique_id}:ctx-{unique_id}",
        branch_id="default",
    )

    async def call(name: str, **args):
        tool = await di.tool_registry.materialize({"tool_id": name})
        return await tool.run(args, state)

    namespace = f"tasks-{unique_id}"
    item = await call(
        "work_item_create", title=namespace, namespace=namespace,
        assignee_type="user", assignee_user_id=signed_tool_actor,
    )
    board = await call("work_board_list", namespace=namespace)
    assert item["board_id"] in {row["board_id"] for row in board["items"]}
    key = item["work_item_id"]
    filters = {"work_item_id": key, "assignee_user_id": signed_tool_actor, "exclude_terminal": True}
    active = await call("work_item_list", **filters)
    assert [row["work_item_id"] for row in active["items"]] == [key]
    for expected in (True, False):
        result = await call("work_item_complete", work_item_id=key)
        assert result["newly_terminal"] is expected
    assert (await call("work_item_list", **filters))["items"] == []


async def test_work_item_list_state_filter(app, di, unique_id: str, signed_tool_actor: str) -> None:
    svc = di.work_item_service

    open_item = await svc.create(
        company_id="system",
        title=f"open-{unique_id}",
        created_by=SystemActor(),
    )
    done_item = await svc.create(
        company_id="system",
        title=f"done-{unique_id}",
        created_by=SystemActor(),
    )
    await svc.complete(company_id="system", work_item_id=done_item.work_item_id)

    state = ExecutionState(
        task_id=f"t2-{unique_id}",
        context_id=f"ctx2-{unique_id}",
        user_id=signed_tool_actor,
        session_id=f"flow2_{unique_id}:ctx2",
        branch_id="default",
    )
    listed = await (await di.tool_registry.materialize({"tool_id": "work_item_list"})).run({"state_filter": "open"}, state)
    ids = {entry["work_item_id"] for entry in listed["items"]}
    assert open_item.work_item_id in ids
    assert done_item.work_item_id not in ids


async def test_work_item_list_mine_scopes_to_current_user(
    app, di, unique_id: str, signed_tool_actor: str
) -> None:
    other_id = f"other_{unique_id}"
    await di.work_item_service.create(
        company_id="system",
        title=f"other-{unique_id}",
        created_by=SystemActor(),
        assignment=UsersAssignment(user_ids=[other_id]),
    )
    mine = await di.work_item_service.create(
        company_id="system",
        title=f"mine-{unique_id}",
        created_by=SystemActor(),
        assignment=UsersAssignment(user_ids=[signed_tool_actor]),
    )
    state = ExecutionState(
        task_id=f"tm-{unique_id}",
        context_id=f"ctxm-{unique_id}",
        user_id=signed_tool_actor,
        session_id=f"flowm_{unique_id}:ctxm",
        branch_id="default",
    )
    listed = await (await di.tool_registry.materialize({"tool_id": "work_item_list_mine"})).run({}, state)
    ids = {entry["work_item_id"] for entry in listed["items"]}
    assert mine.work_item_id in ids
    assert listed["assignee_user_id"] == signed_tool_actor


async def test_work_item_get_returns_detail(app, di, unique_id: str, signed_tool_actor: str) -> None:
    item = await di.work_item_service.create(
        company_id="system",
        title=f"get-{unique_id}",
        created_by=SystemActor(),
        description="full body",
    )
    state = ExecutionState(
        task_id=f"tg-{unique_id}",
        context_id=f"ctxg-{unique_id}",
        user_id=signed_tool_actor,
        session_id=f"flowg_{unique_id}:ctxg",
        branch_id="default",
    )
    detail = await (await di.tool_registry.materialize({"tool_id": "work_item_get"})).run({"work_item_id": item.work_item_id}, state)
    assert detail["work_item_id"] == item.work_item_id
    assert detail["description"] == "full body"
    assert "assignment" in detail


async def test_work_item_create_missing_assignee_flow_id_raises(
    app, di, unique_id: str, signed_tool_actor: str
) -> None:
    state = ExecutionState(
        task_id=f"t3-{unique_id}",
        context_id=f"ctx3-{unique_id}",
        user_id=signed_tool_actor,
        session_id=f"flow3_{unique_id}:ctx3",
        branch_id="default",
    )
    with pytest.raises(ValueError):
        await (await di.tool_registry.materialize({"tool_id": "work_item_create"})).run(
            {"title": "bad", "assignee_type": "flow_employee"},
            state,
        )


async def test_work_item_complete_with_resolution(app, di, unique_id: str, signed_tool_actor: str) -> None:
    item = await di.work_item_service.create(
        company_id="system",
        title=f"complete-tool-{unique_id}",
        created_by=SystemActor(),
    )
    state = ExecutionState(
        task_id=f"t4-{unique_id}",
        context_id=f"ctx4-{unique_id}",
        user_id=signed_tool_actor,
        session_id=f"flow4_{unique_id}:ctx4",
        branch_id="default",
    )
    result = await (await di.tool_registry.materialize({"tool_id": "work_item_complete"})).run(
        {
            "work_item_id": item.work_item_id,
            "resolution_text": "done via tool",
        },
        state,
    )
    assert result["state"] == WorkItemState.DONE.value


async def test_work_item_create_self_assigns_employee_of_session_flow(
    app, di, unique_id: str, signed_tool_actor: str
) -> None:
    flow_id = f"self_flow_{unique_id}"
    await provision_flow_employee_for_tests(
        di=di,
        flow_id=flow_id,
        curator_user_id=f"cur_{unique_id}",
    )
    try:
        state = ExecutionState(
            task_id=f"ts-{unique_id}",
            context_id=f"ctxs-{unique_id}",
            user_id=signed_tool_actor,
            session_id=f"{flow_id}:ctxs-{unique_id}",
            branch_id="default",
        )
        result = await (await di.tool_registry.materialize({"tool_id": "work_item_create"})).run(
            {"title": f"self task {unique_id}", "assignee_type": "self"},
            state,
        )
        item = await WorkItem.require_in_company("system", result["work_item_id"])
        assert isinstance(item.assignment, UsersAssignment)
        assert item.assignment.user_ids == [flow_employee_user_id(flow_id)]
    finally:
        await cleanup_flow_employee_for_tests(di=di, flow_id=flow_id)


async def test_work_item_create_records_actor_created_by(
    app, di, unique_id: str, signed_tool_actor: str
) -> None:
    state = ExecutionState(
        task_id=f"tc-{unique_id}",
        context_id=f"ctxc-{unique_id}",
        user_id=signed_tool_actor,
        session_id=f"flowc_{unique_id}:ctxc",
        branch_id="default",
    )
    result = await (await di.tool_registry.materialize({"tool_id": "work_item_create"})).run({"title": f"actor {unique_id}"}, state)
    item = await WorkItem.require_in_company("system", result["work_item_id"])
    assert item.created_by.actor_kind == ActorKind.USER
    assert isinstance(item.created_by, UserActor)
    assert item.created_by.user_id == signed_tool_actor
    assert item.board_id is not None


async def test_work_item_create_user_and_unassigned(
    app, di, unique_id: str, signed_tool_actor: str
) -> None:
    state = ExecutionState(
        task_id=f"tu-{unique_id}",
        context_id=f"ctxu-{unique_id}",
        user_id=signed_tool_actor,
        session_id=f"flowu_{unique_id}:ctxu",
        branch_id="default",
    )
    human = await (await di.tool_registry.materialize({"tool_id": "work_item_create"})).run(
        {"title": f"human {unique_id}", "assignee_type": "user", "assignee_user_id": "human_x"},
        state,
    )
    human_item = await WorkItem.require_in_company("system", human["work_item_id"])
    assert isinstance(human_item.assignment, UsersAssignment)
    assert human_item.assignment.user_ids == ["human_x"]

    none = await (await di.tool_registry.materialize({"tool_id": "work_item_create"})).run(
        {"title": f"none {unique_id}", "assignee_type": "unassigned"},
        state,
    )
    none_item = await WorkItem.require_in_company("system", none["work_item_id"])
    assert isinstance(none_item.assignment, UnassignedAssignment)
    assert none_item.assignment.assignee_kind == AssigneeKind.UNASSIGNED
    assert none_item.board_id is not None


async def test_work_item_create_user_missing_id_raises(
    app, di, unique_id: str, signed_tool_actor: str
) -> None:
    state = ExecutionState(
        task_id=f"te-{unique_id}",
        context_id=f"ctxe-{unique_id}",
        user_id=signed_tool_actor,
        session_id=f"flowe_{unique_id}:ctxe",
        branch_id="default",
    )
    with pytest.raises(ValueError):
        await (await di.tool_registry.materialize({"tool_id": "work_item_create"})).run({"title": "bad", "assignee_type": "user"}, state)

@pytest.mark.parametrize("schema", [WorkItemCreateArgs, WorkItemAssignArgs])
async def test_assignee_contract(schema) -> None:
    choices = schema.model_json_schema()["properties"]["assignee_type"]["enum"]
    assert set(choices) == {"unassigned", "self", "user", "queue", "flow_employee"}
