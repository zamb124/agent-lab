"""Загрузка истории по проектам и поиск по сохранённым A2A-ходам."""

from uuid import uuid4

import pytest

from apps.flows.src.durable_execution.models import WorkflowInstance
from apps.flows.src.models.a2a_projection import A2ATaskProjection
from apps.flows.src.models.chat_project import ChatProject
from apps.flows.src.models.chat_project_session import ChatProjectSession
from apps.flows.src.models.chat_workspace import (
    ArchiveProject,
    ChatWorkspacePayload,
    MoveChat,
    RenameProject,
)
from core.context.scope import current_active_company_id
from core.request_scope import CompanyScope
from core.utils.time import utcnow


async def _conversation(scope: CompanyScope, flow_id: str, text: str) -> str:
    now = utcnow()
    context_id = str(uuid4())
    session_id = f"{flow_id}:{context_id}"
    task_id = str(uuid4())
    instance = WorkflowInstance(
        workflow_instance_id=str(uuid4()),
        company_id=scope.company_id,
        session_id=session_id,
        active_execution_branch_id=str(uuid4()),
        created_at=now,
        updated_at=now,
        user_id=scope.user_id,
        flow_id=flow_id,
        flow_branch_id="default",
        context_id=context_id,
    )
    _ = await WorkflowInstance.objects.create(instance=instance)
    task = A2ATaskProjection(
        task_id=task_id,
        company_id=scope.company_id,
        session_id=session_id,
        flow_id=flow_id,
        context_id=context_id,
        owner_user_id=scope.user_id,
        task_state="TASK_STATE_COMPLETED",
        created_at=now,
        updated_at=now,
        task_json={
            "id": task_id,
            "history": [
                {"role": "ROLE_USER", "parts": [{"text": "План запуска"}]},
                {
                    "role": "ROLE_AGENT",
                    "metadata": {"tool_call_id": "tool"},
                    "parts": [{"text": "скрытый результат"}],
                },
            ],
            "artifacts": [
                {"name": "response", "parts": [{"text": text}]},
                {"name": "reasoning", "parts": [{"text": "скрытый текст"}]},
            ],
        },
    )
    _ = await A2ATaskProjection.objects.create(instance=task)
    return session_id


@pytest.mark.asyncio
async def test_project_history_and_global_search(unique_id: str) -> None:
    company_id = current_active_company_id()
    assert company_id
    scope = CompanyScope(company_id=company_id, user_id=unique_id)
    flow = f"agent_{unique_id}"
    other = f"other_{unique_id}"
    project = await ChatProject.create(company_id, unique_id, "Запуск")
    assert await ChatProject.owned(unique_id, project.project_id)
    assert not await ChatProject.owned("foreign", project.project_id)
    other_agent_session = await _conversation(scope, other, "Согласовано 95%_плана")
    linked = await _conversation(scope, flow, "Проверено 95%_плана")
    _ = await ChatProjectSession.create(company_id, unique_id, project.project_id, linked)
    assert (
        await ChatProjectSession.project_for_session(company_id, unique_id, linked)
        == project.project_id
    )
    assert await ChatProjectSession.project_for_session(company_id, "foreign", linked) is None
    assert await ChatProjectSession.project_for_session("elsewhere", unique_id, linked) is None
    root = await _conversation(scope, flow, "Проверено 9500плана")
    _ = await _conversation(
        CompanyScope(company_id=company_id, user_id="foreign"), flow, "95%_плана"
    )
    _ = await _conversation(scope, "denied", "95%_плана")

    async def page(query: str, offset: int = 0, project_id: str | None = None):
        payload = ChatWorkspacePayload(
            flow_id=flow, context_id="new", q=query, limit=1, offset=offset
        )
        return await ChatProjectSession.history_by_last_activity_desc(
            scope,
            payload,
            project_id,
            [flow, other] if query else [flow],
        )

    assert (await page("")).items[0].session_id == root
    assert (await page("", project_id=project.project_id)).items[0].session_id == linked
    matches = await page("95%_ПЛАНА")
    assert matches.total == 2
    assert matches.items[0].first_message == "План запуска"
    assert matches.items[0].session_id == linked
    assert matches.items[0].match_task_id
    assert "Проверено" in (matches.items[0].snippet or "")
    assert (await page("95%_плана", 1)).items[0].session_id == other_agent_session
    assert (await page("скрытый")).total == 0
    assert (await page("ПЛАН ЗАПУСКА")).total == 3


@pytest.mark.asyncio
async def test_project_revision_ownership_archive_and_move(unique_id: str) -> None:
    company_id = current_active_company_id()
    assert company_id
    scope = CompanyScope(company_id=company_id, user_id=unique_id)
    other = CompanyScope(company_id=company_id, user_id="other")
    a = await ChatProject.create(company_id, unique_id, "A")
    b = await ChatProject.create(company_id, unique_id, "B")
    rename = RenameProject(action="rename", name="  Альфа ", project_id=a.project_id, revision=1)
    assert await ChatProject.change(other, rename) is None
    renamed = await ChatProject.change(scope, rename)
    assert renamed and renamed.name == "Альфа" and renamed.revision == 2
    assert await ChatProject.change(scope, rename) is None
    flow = f"agent_{unique_id}"
    session = await _conversation(scope, flow, "Итог")
    move = MoveChat(
        action="move", project_id=a.project_id, revision=2,
        flow_id=flow, context_id=session.split(":", 1)[1], previous_project_id=None,
    )
    assert await ChatProject.change(scope, move)
    archived = await ChatProject.change(
        scope, ArchiveProject(action="archive", project_id=a.project_id, revision=3)
    )
    assert archived and archived.archived
    assert not await ChatProject.owned(unique_id, a.project_id)
    assert await ChatProjectSession.project_for_session(company_id, unique_id, session) == a.project_id
    restored = await ChatProject.change(
        scope, ArchiveProject(action="restore", project_id=a.project_id, revision=4)
    )
    assert restored and not restored.archived
    stale = move.model_copy(update={"project_id": b.project_id, "revision": 1})
    assert await ChatProject.change(scope, stale) is None
    switch = stale.model_copy(update={"previous_project_id": a.project_id})
    assert await ChatProject.change(scope, switch)
    assert await ChatProjectSession.project_for_session(company_id, unique_id, session) == b.project_id
