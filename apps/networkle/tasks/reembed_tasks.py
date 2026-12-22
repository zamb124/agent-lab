"""
Перевекторизация устаревших чанков NetWorkle ``vector_documents``.

Тонкая обёртка: вся логика в ``core.rag.reembed_stale_documents.execute_reembed_tick``
(биллинг и контекст — по ``vector_documents.company_id``).
"""

from __future__ import annotations

import uuid

from apps.networkle.di import Di
from apps.networkle.models.task import NetworkleTask
from apps.networkle.services.task_service import ALL_NAMESPACES_TASK_KEY
from apps.networkle.tasks.task_names import NETWORKLE_REEMBED_STALE_DOCUMENTS
from core.rag.models import RAGReembedTickResult
from core.rag.reembed_stale_documents import execute_reembed_tick
from core.tasks import platform_task
from core.utils.time import utcnow


@platform_task(NETWORKLE_REEMBED_STALE_DOCUMENTS)
async def networkle_reembed_stale_documents_tick(
    schedule_task_id: str,
    company_id: str | None = None,
    *,
    di: Di,
) -> RAGReembedTickResult:
    """
    ``company_id`` приходит из ``SchedulerService.create`` в ``task.payload``
    для всех cron-задач; reembed группирует чанки по ``vector_documents.company_id``.
    """
    _ = company_id
    result = await execute_reembed_tick(
        channel="networkle_worker",
        schedule_task_id=schedule_task_id,
        billing_service=di.billing_service,
    )

    now = utcnow()
    for cid, cnt in sorted(result["by_company_written"].items()):
        if cnt <= 0:
            continue
        task_row_id = str(uuid.uuid4())
        _ = await NetworkleTask.create(
            NetworkleTask(
                task_id=task_row_id,
                task_type="reembed_stale_documents_tick",
                status="completed",
                stage="completed",
                progress_pct=100,
                company_id=cid,
                namespace=ALL_NAMESPACES_TASK_KEY,
                user_id="system",
                payload={
                    "schedule_task_id": schedule_task_id,
                    "chunks_reembedded": cnt,
                    "skipped": result["skipped"],
                },
                started_at=now,
                completed_at=now,
            )
        )
    return result
