"""Flow employees backed by real versioned flows and company identities."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from apps.flows.src.models import FlowConfig
from core.identity.flow_employee import (
    deactivate_flow_employee,
    ensure_flow_employee,
    flow_employee_user_id,
)
from core.models.identity_models import Company, User
from core.worktracker.models import UserActor, UsersAssignment, WorkItem
from tests.flows.agent_skills_harness import text_response, tool_call

CREATE = "work_item_create"
DONE = "Задача создана."
REFUSED = "Не могу создать задачу."
TITLE = "Проверить каталог перед встречей"


async def provision_employee_flow(
    company_id: str,
    flow_id: str,
    curator_id: str,
    di,
    *,
    tools: list[str] | None = None,
    name: str = "AI Worker",
) -> str:
    from apps.flows.src.models import Edge, FlowEmployeeConfig
    from core.context import reset_context, set_context
    from core.context.job_context import build_job_context

    company = await Company.get(company_id)
    user = await User.get(curator_id)
    assert company and user
    token = set_context(
        build_job_context(
            company=company,
            user=user,
            host="",
            trace_id="",
            session_id="",
            channel="employee_inbox",
        )
    )
    try:
        _ = await FlowConfig.create_version(
            FlowConfig(
                flow_id=flow_id,
                name=f"Sync employee {flow_id}",
                entry="main",
                nodes={
                    "main": {
                        "node_type": "llm_node",
                        "prompt": "Помогайте участникам встречи. Не выдумывайте результат инструмента.",
                        "llm": {"provider": "mock", "model": "mock-gpt-4"},
                        "tools": [{"tool_id": name} for name in tools],
                    }
                    if tools is not None
                    else {
                        "node_type": "code",
                        "code": "async def run(args, state):\n    return state",
                    }
                },
                edges=[Edge(from_node="main", to_node=None)],
                employee=FlowEmployeeConfig(
                    enabled=True, roles=["member"], curator_user_ids=[curator_id]
                ),
            )
        )
        _ = await ensure_flow_employee(
            di.authz_service,
            flow_id=flow_id,
            company_id=company_id,
            name=name,
            roles=["member"],
            curator_user_ids=[curator_id],
        )
    finally:
        reset_context(token)
    return flow_employee_user_id(flow_id)


@asynccontextmanager
async def employee_flow(
    company_id: str,
    flow_id: str,
    curator_id: str,
    di,
    *,
    tools: list[str] | None = None,
    name: str = "AI Worker",
) -> AsyncIterator[str]:
    uid = await provision_employee_flow(company_id, flow_id, curator_id, di, tools=tools, name=name)
    try:
        yield uid
    finally:
        await deactivate_flow_employee(di.authz_service, flow_id=flow_id, company_id=company_id)
        _ = await User.delete_by_id(uid)


def create_task_script(speaker: str, *, confirmation: str = DONE):
    return [
        tool_call(CREATE, title=TITLE, assignee_type="user", assignee_user_id=speaker),
        text_response(confirmation),
    ]


async def assert_created(company_id: str, employee: str, speaker: str) -> str:
    [task] = await WorkItem.list_created_desc(company_id)
    assert task.title == TITLE
    assert isinstance(task.created_by, UserActor) and task.created_by.user_id == employee
    assert isinstance(task.assignment, UsersAssignment) and task.assignment.user_ids == [speaker]
    return task.work_item_id
