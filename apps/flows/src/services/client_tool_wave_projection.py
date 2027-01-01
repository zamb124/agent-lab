"""Проекция волны client tools из terminal-состояния run — в транзакции RunTerminal.

Канон durability (I5): строка ``client_tool_waves`` пишется атомарно с ledger-событием
``RunTerminal``. Парковка ``input-required`` с ``ClientToolsInterrupt`` — upsert pending;
любой другой terminal-исход закрывает волну. Причина закрытия выводится из записанных
tool_result волны; ``closing``-строка sweeper'а сохраняет свою причину (deadline).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

from a2a.helpers.proto_helpers import get_message_text
from a2a.types import Message

from apps.flows.src.files.state_file_refs import upsert_state_file
from apps.flows.src.models.client_tool_wave import (
    ClientToolWave,
    ClientToolWaveCloseReason,
)
from apps.flows.src.runtime.a2a_messages import build_tool_result_message
from apps.flows.src.services.tool_review import REVIEW_TOOL
from apps.flows.src.state import ExecutionState
from apps.flows.src.state.interrupt import ClientToolsInterrupt
from core.a2a import mapping_from_struct
from core.a2a.client_tools import (
    CLIENT_TOOL_CANCELLED_CONTENT,
    CLIENT_TOOL_USER_CANCELLED_CONTENT,
    ClientToolCallSpec,
    ClientToolOutcome,
    ClientToolResultItem,
    client_tool_result_content,
)
from core.context import get_context
from core.logging import get_logger
from core.types import JsonObject, require_json_object

logger = get_logger(__name__)

_CLOSE_PREFIXES_CANCELLED = (CLIENT_TOOL_CANCELLED_CONTENT, CLIENT_TOOL_USER_CANCELLED_CONTENT)


def client_tool_replies(
    state: ExecutionState, body: ClientToolsInterrupt, *, context_id: str, task_id: str | None,
) -> Iterator[tuple[ClientToolCallSpec, Message, ClientToolOutcome]]:
    """Project accepted results in call order. Never run or emit a device action here."""
    results: dict[str, ClientToolResultItem] = {}
    for item in state.client_tool_results or []:
        _ = results.setdefault(item.tool_call_id, item)
    written = {
        message.metadata.fields["tool_call_id"].string_value for message in state.messages
        if message.task_id == (task_id or "") and "tool_call_id" in message.metadata
    }
    for spec in body.calls:
        if spec.tool_call_id in written:
            continue
        item = results.get(spec.tool_call_id)
        if spec.name == REVIEW_TOOL:
            # Failed resume: a browser consent nonce is never a successful server result.
            content = "[error] Server action result unavailable. Verify state before retrying."
            item = None
        elif item is not None:
            content = client_tool_result_content(item)
            for ref in item.files:
                upsert_state_file(state, ref)
        else:
            content = CLIENT_TOOL_USER_CANCELLED_CONTENT
        written.add(spec.tool_call_id)
        # A failed resume can be projected several times before the next durable write.
        identity = f"client-tool-result:{state.session_id}:{task_id}:{spec.tool_call_id}"
        reply = build_tool_result_message(
            spec.tool_call_id, content, spec.node_id, context_id=context_id, task_id=task_id,
            message_id=str(uuid.uuid5(uuid.NAMESPACE_URL, identity)),
        )
        yield spec, reply, item.outcome if item else ClientToolOutcome.CANCELLED


def _close_reason_from_messages(state: ExecutionState, wave_calls: list[str]) -> ClientToolWaveCloseReason:
    """Причина по записанным tool_result волны: cancelled-тексты — takeover, иначе results."""
    call_ids = set(wave_calls)
    saw_cancelled = False
    for raw in state.messages:
        if not hasattr(raw, "metadata") or not raw.HasField("metadata"):
            continue
        metadata = mapping_from_struct(raw.metadata)
        tool_call_id = metadata.get("tool_call_id")
        if not isinstance(tool_call_id, str) or tool_call_id not in call_ids:
            continue
        text = get_message_text(raw)
        if any(text.startswith(prefix[:20]) for prefix in _CLOSE_PREFIXES_CANCELLED):
            saw_cancelled = True
    if saw_cancelled:
        return ClientToolWaveCloseReason.user_takeover
    return ClientToolWaveCloseReason.results


def _context_data_for_wave(state: ExecutionState) -> JsonObject:
    """Снимок Context для резюма sweeper'ом; без request-контекста — минимальный scope."""
    ctx = get_context()
    if ctx is not None:
        return require_json_object(ctx.to_dict(), "context.to_dict")
    return {
        "user": {"user_id": state.user_id},
        "session_id": state.session_id,
    }


async def project_client_tool_wave(
    *,
    company_id: str,
    session_id: str,
    state: ExecutionState,
    terminal_task_state: str,
) -> None:
    """Отразить волну client tools из terminal-состояния. Вызывается внутри atomic RunTerminal.

    ``input-required`` с ``ClientToolsInterrupt`` — парковка (upsert pending).
    Любой другой terminal — закрытие волны этой задачи, если строка есть.
    """
    interrupt = state.interrupt
    body = interrupt.body if interrupt is not None else None
    # Подхват устройством (desktop loop) — только для волн desktop-каталога local_*.
    # Волна с browser-surface вызовами (flows_editor_*) исполняется вкладкой браузера
    # inline в ход и в dispatch устройств не попадает: desktop не умеет её выполнять.
    if (
        terminal_task_state == "input-required"
        and isinstance(body, ClientToolsInterrupt)
        and body.requires_device
    ):
        _ = await ClientToolWave.upsert_parked(
            task_id=state.task_id,
            company_id=company_id,
            user_id=state.user_id,
            session_id=session_id,
            flow_id=state.session_flow_id,
            branch_id=state.branch_id,
            context_id=state.context_id,
            calls=[spec.model_dump(mode="json") for spec in body.calls],
            question=body.question,
            device_name=state.device_name,
            context_data=_context_data_for_wave(state),
        )
        logger.info(
            "flows.client_tools.wave.parked",
            task_id=state.task_id,
            calls=len(body.calls),
        )
        return

    wave = await ClientToolWave.by_task_id(state.task_id)
    if wave is None:
        return
    if terminal_task_state == "completed":
        reason = _close_reason_from_messages(state, [spec.tool_call_id for spec in wave.call_specs()])
    elif terminal_task_state == "canceled":
        reason = ClientToolWaveCloseReason.canceled
    elif terminal_task_state == "failed":
        reason = ClientToolWaveCloseReason.failed
    else:
        # Другая парковка (HITL/handoff/remote) поверх волны либо handback — волна superseded.
        reason = ClientToolWaveCloseReason.superseded
    closed = await ClientToolWave.close(task_id=state.task_id, reason=reason)
    if closed:
        logger.info(
            "flows.client_tools.wave.closed",
            task_id=state.task_id,
            reason=str(reason),
        )


__all__ = ["project_client_tool_wave"]
