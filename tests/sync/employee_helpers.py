"""Flow employees backed by real versioned flows and company identities."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from apps.flows.src.models import FlowConfig
from apps.flows.src.models.flow_config import BranchConfig
from core.identity.flow_employee import (
    deactivate_flow_employee,
    ensure_flow_employee,
    flow_employee_user_id,
)
from core.models.flow_speech_settings import FlowSpeechSettings, FlowSpeechTtsBlock
from core.models.identity_models import Company, User
from core.worktracker.models import UserActor, UsersAssignment, WorkItem
from tests.flows.agent_skills_harness import text_response, tool_call

CREATE = "work_item_create"
DONE = "Задача создана."
REFUSED = "Не могу создать задачу."
TITLE = "Проверить каталог перед встречей"


@asynccontextmanager
async def _curator_context(company_id: str, curator_id: str) -> AsyncIterator[None]:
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
        yield
    finally:
        reset_context(token)


async def set_employee_tts(
    company_id: str,
    flow_id: str,
    curator_id: str,
    tts: FlowSpeechTtsBlock | None,
    *,
    branch_tts: FlowSpeechTtsBlock | None = None,
) -> None:
    """Publish a new speech profile without changing the employee or its call admission."""
    async with _curator_context(company_id, curator_id):
        flow = await FlowConfig.current_for_flow(flow_id)
        assert flow is not None
        previous = flow.version
        flow.speech = FlowSpeechSettings(tts=tts) if tts is not None else None
        branch = flow.branches.setdefault("default", BranchConfig(name="Default"))
        branch.speech = FlowSpeechSettings(tts=branch_tts) if branch_tts else None
        assert await FlowConfig.create_version(flow, base_version=previous)
        assert flow.version != previous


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

    async with _curator_context(company_id, curator_id):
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


async def assert_created(
    company_id: str, employee: str, speaker: str, *, existing: frozenset[str] = frozenset(),
) -> str:
    created = [item for item in await WorkItem.list_created_desc(company_id) if item.work_item_id not in existing]
    assert len(created) == 1, f"Expected exactly one new task, found {len(created)}"
    task = created[0]
    assert task.title == TITLE
    assert isinstance(task.created_by, UserActor) and task.created_by.user_id == employee
    assert isinstance(task.assignment, UsersAssignment) and task.assignment.user_ids == [speaker]
    return task.work_item_id
