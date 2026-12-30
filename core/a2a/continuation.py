"""Единая доставка результата SendMessage, push и проверки по дедлайну."""

import asyncio

from core.a2a.pending_call import PendingCallStatus, PlatformA2APendingCall
from core.logging import get_logger
from core.tasks import enqueue_dynamic
from core.types import JsonObject

logger = get_logger(__name__)


async def report_document_progress(
    task_id: str, *, company_id: str, user_id: str, completed_parts: int,
) -> None:
    """Progress is advisory. Cancellation and the durable result are independent of delivery."""
    try:
        async with asyncio.timeout(1):
            await _deliver_progress(task_id, company_id, user_id, completed_parts)
    except Exception as exc:
        logger.warning("a2a.document_progress_undelivered", error_type=type(exc).__name__)


async def _deliver_progress(
    task_id: str, company_id: str, user_id: str, completed_parts: int,
) -> None:
    """Only the registered submitter can opt in. Never forward the resume arguments or document."""
    row = await PlatformA2APendingCall.pending_by_id(task_id)
    if (row is None or row.status != PendingCallStatus.pending or row.company_id != company_id
            or row.user_id != user_id):
        return
    target = row.continuation_kwargs.get("_progress_task")
    resume = row.continuation_kwargs.get("resume_kwargs")
    if not isinstance(target, str) or not isinstance(resume, dict):
        return
    parent_id = resume.get("task_id")
    if isinstance(parent_id, str) and parent_id:
        _ = await enqueue_dynamic(target, {
            "task_id": parent_id, "company_id": company_id, "user_id": user_id,
            "completed_parts": completed_parts,
        })


async def enqueue_outcome(row: PlatformA2APendingCall, state: str, payload: JsonObject) -> None:
    """Отправка по уже захваченной записи. За возврат в pending отвечает владелец захвата."""
    _ = await enqueue_dynamic(
        row.continuation_task,
        {
            **{k: v for k, v in row.continuation_kwargs.items() if k != "_progress_task"},
            "a2a_task_id": row.a2a_task_id,
            "a2a_state": state,
            "a2a_payload": payload,
            "a2a_base_url": row.base_url,
        },
    )


async def consume_outcome(task_id: str, state: str, payload: JsonObject) -> PlatformA2APendingCall | None:
    """SendMessage и webhook могут получить один терминал в любом порядке."""
    row = await PlatformA2APendingCall.consume(task_id)
    if row is None:
        return None
    try:
        await enqueue_outcome(row, state, payload)
    except Exception:
        _ = await PlatformA2APendingCall.restore_pending(task_id)
        raise
    return row
