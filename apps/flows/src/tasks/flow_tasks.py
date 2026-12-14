"""Задачи для асинхронной обработки flows."""

from contextlib import AsyncExitStack

from apps.flows.di import Di
from apps.flows.src.models.flow_dispatch import FlowDispatch
from apps.flows.src.tasks.scheduled_tasks import notify_scheduled_completion, schedule_run
from apps.flows.src.tasks.task_names import TASK_PROCESS_FLOW
from core.context import reset_context, set_context
from core.logging import get_logger
from core.tasks import platform_task
from core.tracing.context import reset_current_trace_context, set_current_trace_context
from core.types import JsonObject, require_json_object

logger = get_logger(__name__)


@platform_task(TASK_PROCESS_FLOW)
async def process_flow_task(
    session_id: str, dispatch_id: str, *, di: Di,
) -> JsonObject:
    """Принимает поручение под session lock. Повтор доставки не запускает движок."""
    run = await FlowDispatch.claim(session_id=session_id, dispatch_id=dispatch_id)
    if run is None:
        return {"accepted": False}
    context = run.context
    context.session_id = session_id
    channel_instance = di.flow_ingress_service.channel(
        run.flow_id, channel_name=run.channel, context=context
    )
    trace_token = set_current_trace_context(run.trace_context)
    token = set_context(context)
    try:
        async with AsyncExitStack() as stack:
            if run.schedule_task_id is not None:
                if context.active_company is None or run.initiator_user_id is None:
                    raise ValueError("Scheduled flow requires company and initiator")
                await stack.enter_async_context(
                    schedule_run(context.active_company.company_id, run.schedule_task_id)
                )
            result = await channel_instance.process_task(run)
            if run.schedule_task_id is not None and run.initiator_user_id is not None:
                if result.task_state == "failed":
                    raise RuntimeError(result.response)
                if result.task_state == "completed":
                    await notify_scheduled_completion(
                        flow_id=run.flow_id,
                        session_id=session_id,
                        task_id=run.task_id,
                        initiator_user_id=run.initiator_user_id,
                        response=result.response,
                    )
    finally:
        reset_context(token)
        reset_current_trace_context(trace_token)
    return require_json_object(
        result.model_dump(mode="json", exclude_none=False),
        "process_flow_task.result",
    )
