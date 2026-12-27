"""Проекция разрешённых полей ExecutionState для Sandbox."""

from __future__ import annotations

from apps.flows.src.state import ExecutionState
from apps.flows.src.state.mutation_policy import FROZEN_STATE_FIELDS
from core.a2a.codec import messages_to_json_list
from core.files.file_ref import FileRef
from core.types import JsonObject, require_json_object


def _file_ref_summary(file_ref: FileRef) -> JsonObject:
    return {
        "file_id": file_ref.file_id,
        "original_name": file_ref.original_name,
        "url": file_ref.url,
        "content_type": file_ref.content_type,
        "file_size": file_ref.file_size,
        "capabilities": file_ref.capabilities.model_dump(mode="json"),
    }


def build_tool_context_view(state: ExecutionState) -> JsonObject:
    """
    Строит урезанное представление ExecutionState для Sandbox.

    Включено: идентификаторы сессии/контекста/задачи/пользователя, branch_id,
    hitl_handoff_correlation_id (resume-сигнал operator handoff),
    flow_config_version, content, variables, user_groups, current_nodes,
    messages, tool_results, действие текущего хода (``ui_action``) и содержимое slot-ов (``ui_slots``),
    краткие summaries файлов,
    result, validation, triggers, а также пользовательские extra-поля
    (`json_extra`), кроме имён из FROZEN_STATE_FIELDS.

    Исключено: node_history, reasoning_history, prompt_history, nested_states,
    child_workflows, execution_exceptions, interrupt_path, breakpoints,
    flow_deadline_monotonic, flow_timeout_effective_seconds
    и прочие runtime-only поля с полной историей исполнения или секретами
    платформы.
    """
    view: JsonObject = {
        "task_id": state.task_id,
        "context_id": state.context_id,
        "user_id": state.user_id,
        "flow_id": state.session_flow_id,
        "session_id": state.session_id,
        "branch_id": state.branch_id,
        "current_nodes": list(state.current_nodes),
        "variables": dict(state.variables),
        "user_groups": list(state.user_groups),
        "files": [_file_ref_summary(file_ref) for file_ref in state.files],
        "messages": messages_to_json_list(state.messages),
        "tool_results": dict(state.tool_results),
        # Resume-сигнал operator handoff: null в обычных генерациях, correlation_id
        # в первой генерации после resume. Ключ присутствует всегда, чтобы exactly-once
        # consumption (очистка в tool-copy) доезжал до живого ExecutionState через merge.
        "hitl_handoff_correlation_id": state.hitl_handoff_correlation_id,
        "ui_slots": {
            slot_id: [block.model_dump(mode="json") for block in blocks]
            for slot_id, blocks in state.ui_slots.items()
        },
    }
    # Subsequent tool calls need the active checklist, just like current UI slots.
    # Applying runner output still uses the frozen-field policy.
    if state.agent_plan is not None:
        view["agent_plan"] = state.agent_plan.model_dump(mode="json")
    if state.ui_action is not None:
        view["ui_action"] = state.ui_action.model_dump(mode="json")
    if state.initiator_user_id is not None:
        view["initiator_user_id"] = state.initiator_user_id
    if state.flow_config_version is not None:
        view["flow_config_version"] = state.flow_config_version
    if state.content is not None:
        view["content"] = state.content
    if state.response is not None:
        view["response"] = state.response
    if state.result is not None:
        view["result"] = state.result
    if state.validation is not None:
        view["validation"] = dict(state.validation)
    if state.triggers:
        view["triggers"] = {
            trigger_id: snapshot.model_dump(mode="json")
            for trigger_id, snapshot in state.triggers.items()
        }
    for extra_key, extra_value in state.json_extra().items():
        if extra_key in FROZEN_STATE_FIELDS:
            raise ValueError(
                f"ExecutionState extra field '{extra_key}' conflicts with frozen system field"
            )
        if extra_key in view:
            raise ValueError(
                f"ExecutionState extra field '{extra_key}' conflicts with allowlisted context key"
            )
        view[extra_key] = extra_value
    return require_json_object(view, "tool_context_view")
