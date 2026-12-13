"""Задачи для асинхронной обработки flows."""

from contextlib import AsyncExitStack

from a2a.types import Message

from apps.flows.di import Di
from apps.flows.src.channels.types import PreparedTaskParams
from apps.flows.src.flow_ui.action import ui_action_from_message
from apps.flows.src.models.flow_dispatch import FlowDispatch
from apps.flows.src.tasks.scheduled_tasks import notify_scheduled_completion, schedule_run
from apps.flows.src.tasks.task_names import TASK_PROCESS_FLOW
from core.a2a import message_from_json_dict
from core.a2a.client_tools import client_tool_results_from_message
from core.context import reset_context, set_context
from core.files.file_ref import FileRef
from core.logging import get_logger
from core.models.context_models import Context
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
    context = Context.from_dict(run.context_data)
    context.session_id = session_id
    channel_instance = di.flow_ingress_service.channel(
        run.flow_id, channel_name=run.channel, context=context
    )
    file_refs = [FileRef.model_validate(item) for item in run.files]
    parsed_message: Message | None = (
        message_from_json_dict(run.message) if run.message is not None else None
    )
    ui_action = ui_action_from_message(parsed_message) if parsed_message is not None else None
    client_tool_results_msg = (
        client_tool_results_from_message(parsed_message) if parsed_message is not None else None
    )

    params = PreparedTaskParams(
        task_id=run.task_id,
        context_id=run.context_id,
        session_id=session_id,
        content=run.content,
        branch_id=run.branch_id,
        is_resume=run.is_resume,
        files_data=file_refs,
        message=parsed_message,
        metadata=run.metadata,
        user_id=run.user_id,
        initiator_user_id=run.initiator_user_id,
        ui_action=ui_action,
        client_tool_results=(
            client_tool_results_msg.results if client_tool_results_msg is not None else None
        ),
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
            result = await channel_instance.process_task(params)
            if run.schedule_task_id is not None and run.initiator_user_id is not None:
                if result.task_state == "failed":
                    raise RuntimeError(result.response)
                if result.task_state == "completed":
                    await notify_scheduled_completion(
                        flow_id=run.flow_id,
                        session_id=session_id,
                        task_id=params.task_id,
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
