"""Объединение завершённых веток одной волны в порядке запуска."""

from apps.flows.src.files.state_file_refs import upsert_state_file
from apps.flows.src.runtime.agent_skill_runtime import union_loaded_agent_skill_ids
from apps.flows.src.state import ExecutionState
from apps.flows.src.state.comparison import StateValue, map_delta, same_state_value
from apps.flows.src.state.mutation_policy import (
    FROZEN_STATE_FIELDS,
    USER_TOOL_PARALLEL_STATE_MERGE_FIELDS,
    should_skip_field_on_runtime_node_state_merge,
)


def _merge_map[T: StateValue](base: dict[str, T], branch: dict[str, T], target: dict[str, T]) -> None:
    """Неизменённые ключи ветки не перезаписывают результат соседей."""
    changed, deleted = map_delta(base, branch)
    for key in deleted:
        _ = target.pop(key, None)
    target.update(changed)


def merge_parallel_branch(
    base: ExecutionState, branch: ExecutionState, target: ExecutionState, *, from_tool: bool,
) -> None:
    """Добавляем новые записи истории, для конфликтующих изменений побеждает последняя ветка."""
    target.queue_ui_events(branch.drain_ui_events())
    target.messages.extend(branch.messages[len(base.messages):])
    _merge_map(base.variables, branch.variables, target.variables)
    _merge_map(base.tool_results, branch.tool_results, target.tool_results)
    if from_tool:
        appended = branch.reasoning_history[len(base.reasoning_history):]
        if appended:
            target.reasoning_history.extend(appended)
            target.pending_reasoning = appended[-1]
        fields = USER_TOOL_PARALLEL_STATE_MERGE_FIELDS
    else:
        target.execution_exceptions.extend(branch.execution_exceptions[len(base.execution_exceptions):])
        _merge_map(base.nested_states, branch.nested_states, target.nested_states)
        _merge_map(base.child_workflows, branch.child_workflows, target.child_workflows)
        _merge_map(base.ui_slots, branch.ui_slots, target.ui_slots)
        _merge_map(
            base.memory_publication_revisions, branch.memory_publication_revisions, target.memory_publication_revisions,
        )
        _merge_map(
            base.llm_context_memory_cursor, branch.llm_context_memory_cursor, target.llm_context_memory_cursor,
        )
        fields = ExecutionState.model_fields.keys()
    for field in fields:
        if field in {
            "variables", "tool_results", "messages", "nested_states", "child_workflows",
            "ui_slots", "join_arrived_preds", "execution_exceptions",
            "memory_publication_revisions", "llm_context_memory_cursor",
        }:
            continue
        if not from_tool and should_skip_field_on_runtime_node_state_merge(field):
            continue
        value = branch[field]
        if same_state_value(value, base[field]):
            continue
        if field == "loaded_agent_skill_ids":
            target.loaded_agent_skill_ids = union_loaded_agent_skill_ids(
                target.loaded_agent_skill_ids, branch.loaded_agent_skill_ids,
            )
        elif field == "files":
            for file in base.files:
                if file not in branch.files and file in target.files:
                    target.files.remove(file)
            for file in branch.files:
                if file not in base.files and file not in target.files:
                    upsert_state_file(target, file)
        else:
            target[field] = value

    changed, deleted = map_delta(base.json_extra(), branch.json_extra())
    for key in deleted:
        if key not in FROZEN_STATE_FIELDS and key in target:
            delattr(target, key)
    for key, value in changed.items():
        if key not in FROZEN_STATE_FIELDS:
            target[key] = value
