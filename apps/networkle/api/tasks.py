"""
API единого журнала задач NetWorkle (networkle_tasks).

REST-зеркало: тот же `op_*`, что и Centrifugo RPC `platform.event`.
"""

from typing import Annotated

from fastapi import APIRouter, Query

from apps.networkle.di import Di
from apps.networkle.models.api import (
    StartDailySummaryRequest,
    StartKnowledgeImportRequest,
    StartNoteAnalyzeRequest,
    StartPeriodSummaryRequest,
    TaskCreatedEntitiesResponse,
)
from apps.networkle.models.task import NetworkleTask
from apps.networkle.realtime.operations import (
    NetworkleTaskIdPayload,
    NetworkleTasksListPayload,
    op_notes_analyze,
    op_tasks_cancel,
    op_tasks_created_entities,
    op_tasks_daily_summary_start,
    op_tasks_item,
    op_tasks_knowledge_import_start,
    op_tasks_list,
    op_tasks_period_summary_start,
    op_tasks_retry,
    op_tasks_review_complete,
    op_tasks_rollback,
)
from core.context import require_context
from core.pagination import OffsetPage

router = APIRouter(prefix="/tasks", tags=["Tasks"])


@router.post("/knowledge-import", status_code=202, response_model=NetworkleTask)
async def start_knowledge_import(
    body: StartKnowledgeImportRequest,
    di: Di,
) -> NetworkleTask:
    return await op_tasks_knowledge_import_start(
        body, user=require_context().user, di=di
    )


@router.post("/note-analyze", status_code=202, response_model=NetworkleTask)
async def start_note_analyze(
    body: StartNoteAnalyzeRequest,
    di: Di,
) -> NetworkleTask:
    return await op_notes_analyze(
        body, user=require_context().user, di=di
    )


@router.get("", response_model=OffsetPage[NetworkleTask])
async def list_tasks(
    di: Di,
    namespace: Annotated[
        str | None,
        Query(description="Фильтр по пространству; пусто = все пространства компании"),
    ] = None,
    task_type: Annotated[str | None, Query(description="Фильтр по типу задачи")] = None,
    note_id: Annotated[
        str | None,
        Query(description="Фильтр по note_id внутри data (только note_analyze)"),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> OffsetPage[NetworkleTask]:
    return await op_tasks_list(
        NetworkleTasksListPayload(
            namespace=namespace,
            task_type=task_type,
            note_id=note_id,
            limit=limit,
            offset=offset,
        ),
        user=require_context().user,
        di=di,
    )


@router.get("/{task_id}", tags=["public"], response_model=NetworkleTask)
async def get_task(task_id: str, di: Di) -> NetworkleTask:
    return await op_tasks_item(
        NetworkleTaskIdPayload(task_id=task_id),
        user=require_context().user,
        di=di,
    )


@router.get("/{task_id}/created-entities", response_model=TaskCreatedEntitiesResponse)
async def get_task_created_entities(
    task_id: str,
    di: Di,
) -> TaskCreatedEntitiesResponse:
    return await op_tasks_created_entities(
        NetworkleTaskIdPayload(task_id=task_id),
        user=require_context().user,
        di=di,
    )


@router.post("/{task_id}/review-complete", response_model=NetworkleTask)
async def complete_task_review(task_id: str, di: Di) -> NetworkleTask:
    return await op_tasks_review_complete(
        NetworkleTaskIdPayload(task_id=task_id),
        user=require_context().user,
        di=di,
    )


@router.post("/{task_id}/cancel", response_model=NetworkleTask)
async def cancel_task(task_id: str, di: Di) -> NetworkleTask:
    return await op_tasks_cancel(
        NetworkleTaskIdPayload(task_id=task_id),
        user=require_context().user,
        di=di,
    )


@router.post("/{task_id}/rollback", response_model=NetworkleTask)
async def rollback_task(task_id: str, di: Di) -> NetworkleTask:
    return await op_tasks_rollback(
        NetworkleTaskIdPayload(task_id=task_id),
        user=require_context().user,
        di=di,
    )


@router.post("/daily-summary", status_code=202, response_model=NetworkleTask)
async def start_daily_summary(
    body: StartDailySummaryRequest,
    di: Di,
) -> NetworkleTask:
    return await op_tasks_daily_summary_start(
        body, user=require_context().user, di=di
    )


@router.post("/period-summary", status_code=202, response_model=NetworkleTask)
async def start_period_summary(
    body: StartPeriodSummaryRequest,
    di: Di,
) -> NetworkleTask:
    return await op_tasks_period_summary_start(
        body, user=require_context().user, di=di
    )


@router.post("/{task_id}/retry", status_code=202, response_model=NetworkleTask)
async def retry_task(task_id: str, di: Di) -> NetworkleTask:
    return await op_tasks_retry(
        NetworkleTaskIdPayload(task_id=task_id),
        user=require_context().user,
        di=di,
    )
