"""Единственная граница отправки запусков FLOWS в TaskIQ."""

import asyncio
from collections.abc import AsyncIterator

from taskiq import AsyncTaskiqTask
from taskiq.exceptions import SendTaskError

from apps.flows.src.a2a.task_projection_service import A2ATaskProjectionService
from apps.flows.src.models.flow_dispatch import FlowDispatch, FlowRun
from apps.flows.src.tasks.task_names import TASK_PROCESS_FLOW
from core.logging import get_logger
from core.tasks import enqueue
from core.types import JsonValue
from core.utils.background import finish_background_task, run_with_log_context
from core.utils.time import utcnow

logger = get_logger(__name__)


async def deliver(dispatch: FlowDispatch) -> AsyncTaskiqTask[JsonValue]:
    return await enqueue(
        TASK_PROCESS_FLOW,
        session_id=dispatch.session_id,
        dispatch_id=dispatch.dispatch_id,
        background_kind=dispatch.background_kind,
    )


async def enqueue_continuation(run: FlowRun) -> AsyncTaskiqTask[JsonValue]:
    return await deliver(await FlowDispatch.stage(run))


async def deliver_turn(dispatch: FlowDispatch) -> None:
    try:
        _ = await deliver(dispatch)
    except SendTaskError:
        # Ход уже принят в БД. Клиенту нельзя предлагать создать вторую задачу.
        logger.exception("flows.dispatch.delivery_failed", dispatch_id=dispatch.dispatch_id)


async def _relay(projection: A2ATaskProjectionService) -> None:
    while True:
        try:
            pending = await FlowDispatch.reserve_due_by_deliver_at_asc(now=utcnow())
            for dispatch in pending:
                await deliver_turn(dispatch)
        except Exception:
            logger.exception("flows.dispatch.relay_failed")
        try:
            _ = await projection.recover_unpublished(limit=32)
        except Exception:
            logger.exception("flows.dispatch.a2a_delivery_failed")
        await asyncio.sleep(5)


async def run_flow_dispatch_relay(
    a2a_task_projection_service: A2ATaskProjectionService,
) -> AsyncIterator[None]:
    task = run_with_log_context(
        _relay(a2a_task_projection_service), name="flows.dispatch.relay", background_kind="startup",
    )
    try:
        yield
    finally:
        await finish_background_task(task)
