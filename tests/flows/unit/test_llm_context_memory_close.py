"""Решение о закрытии префикса окна для retain: курсор, идемпотентность, prune."""

from apps.flows.src.runtime.llm_context_memory import (
    RuntimeMemoryWriteResult,
    apply_runtime_memory_write_result,
    build_state_messages_memory_close_decision,
    memory_cursor_key,
    prune_state_messages_to_memory_cursor_for_runtime,
)
from core.llm_context import (
    LLMContextBudget,
    LLMContextCompactionMode,
    LLMContextMode,
    LLMContextProfile,
    LLMContextRetrievalPolicy,
)
from core.types import require_json_object
from tests.flows.agent_skills_harness import make_skill_state


def _policy(mode: LLMContextMode = "smart", compaction: LLMContextCompactionMode = "auto") -> LLMContextProfile:
    return LLMContextProfile(
        mode=mode,
        budget=LLMContextBudget(
            max_input_tokens=100,
            output_reserve_tokens=4,
            reasoning_reserve_tokens=0,
            safety_buffer_tokens=1,
            active_window_tokens=10,
            memory_tokens=6,
            rag_tokens=6,
            tool_result_tokens=4,
        ),
        retrieval=LLMContextRetrievalPolicy(mode="hybrid", top_k=8, rerank=True),
        compaction=compaction,
        cache="provider_hints",
    )


def _messages() -> list:
    return [
        require_json_object({"role": "user", "content": "первый вопрос"}),
        require_json_object({"role": "assistant", "content": "первый ответ"}),
        require_json_object({"role": "user", "content": "второй вопрос"}),
    ]


def test_close_decision_renders_prefix_and_deterministic_key() -> None:
    state = make_skill_state(flow_id="flow_x", unique_id="u1")
    decision = build_state_messages_memory_close_decision(
        state=state,
        node_id="agent",
        policy=_policy(),
        messages=_messages(),
        namespace="mem-bank",
    )
    assert decision is not None
    assert decision.cursor == 0
    assert decision.next_cursor == 3
    assert "user: первый вопрос" in decision.content
    assert "assistant: первый ответ" in decision.content
    assert decision.idempotency_key.startswith("llm-window:")

    repeat = build_state_messages_memory_close_decision(
        state=state,
        node_id="agent",
        policy=_policy(),
        messages=_messages(),
        namespace="mem-bank",
    )
    assert repeat is not None
    assert repeat.idempotency_key == decision.idempotency_key


def test_close_decision_none_when_policy_off_or_nothing_new() -> None:
    state = make_skill_state(flow_id="flow_x", unique_id="u2")
    assert build_state_messages_memory_close_decision(
        state=state, node_id="agent", policy=_policy(mode="off"), messages=_messages(), namespace="mem-bank"
    ) is None
    assert build_state_messages_memory_close_decision(
        state=state, node_id="agent", policy=_policy(compaction="off"), messages=_messages(), namespace="mem-bank"
    ) is None
    assert build_state_messages_memory_close_decision(
        state=state, node_id="agent", policy=None, messages=_messages(), namespace="mem-bank"
    ) is None

    advanced = make_skill_state(flow_id="flow_x", unique_id="u2")
    advanced.llm_context_memory_cursor = {memory_cursor_key("agent"): 3}
    assert build_state_messages_memory_close_decision(
        state=advanced, node_id="agent", policy=_policy(), messages=_messages(), namespace="mem-bank"
    ) is None


def test_close_decision_requires_namespace() -> None:
    state = make_skill_state(flow_id="flow_x", unique_id="u3")
    try:
        _ = build_state_messages_memory_close_decision(
            state=state, node_id="agent", policy=_policy(), messages=_messages(), namespace="  "
        )
    except ValueError:
        return
    raise AssertionError("empty namespace must raise")


def test_cursor_advances_only_forward_and_prune_shifts() -> None:
    state = make_skill_state(flow_id="flow_x", unique_id="u4")
    state.messages = list(_messages())
    apply_runtime_memory_write_result(
        state,
        RuntimeMemoryWriteResult(note_id="n1", cursor_key=memory_cursor_key("agent"), next_cursor=2),
    )
    assert state.llm_context_memory_cursor[memory_cursor_key("agent")] == 2

    apply_runtime_memory_write_result(
        state,
        RuntimeMemoryWriteResult(note_id="n2", cursor_key=memory_cursor_key("agent"), next_cursor=1),
    )
    assert state.llm_context_memory_cursor[memory_cursor_key("agent")] == 2

    pruned = prune_state_messages_to_memory_cursor_for_runtime(state)
    assert pruned == 2
    assert len(state.messages) == 1
    assert state.llm_context_memory_cursor[memory_cursor_key("agent")] == 0

    assert prune_state_messages_to_memory_cursor_for_runtime(state) == 0
    assert len(state.messages) == 1


def test_experience_decision_extracts_tools_entities_and_deterministic_key() -> None:
    from apps.flows.src.runtime.llm_context_memory import build_state_experience_decision

    state = make_skill_state(flow_id="flow_x", unique_id="u2")
    messages = [
        require_json_object({"role": "user", "content": "создай контакт"}),
        require_json_object(
            {
                "role": "assistant",
                "content": "",
                "metadata": {
                    "tool_calls": [
                        {
                            "id": "call1",
                            "name": "crm_create_entity",
                            "arguments": {"entity_type": "contact", "name": "Ivan"},
                        }
                    ]
                },
            }
        ),
        require_json_object(
            {
                "role": "tool",
                "content": '{"entity_id": "ent-1", "status": "ok"}',
            }
        ),
        require_json_object({"role": "assistant", "content": "Создал контакт Ивана."}),
    ]
    decision = build_state_experience_decision(state=state, node_id="agent", messages=messages)
    assert decision is not None
    assert decision.tool_names == ["crm_create_entity"]
    assert decision.touched_entity_ids == ["ent-1"]
    assert "crm_create_entity" in decision.content
    assert "Создал контакт Ивана." in decision.content
    assert decision.experience_key.startswith("llm-experience:")

    repeat = build_state_experience_decision(state=state, node_id="agent", messages=messages)
    assert repeat is not None
    assert repeat.experience_key == decision.experience_key


def test_experience_decision_collects_argument_entity_ids_and_skips_empty_turn() -> None:
    from apps.flows.src.runtime.llm_context_memory import build_state_experience_decision

    state = make_skill_state(flow_id="flow_x", unique_id="u3")
    messages = [
        require_json_object(
            {
                "role": "assistant",
                "content": "",
                "metadata": {
                    "tool_calls": [
                        {
                            "id": "call1",
                            "name": "crm_update_entity",
                            "arguments": {"entity_id": "ent-9", "description": "x"},
                        },
                        {
                            "id": "call2",
                            "name": "crm_link",
                            "arguments": {"entity_ids": ["ent-9", "ent-10"]},
                        },
                    ]
                },
            }
        ),
    ]
    decision = build_state_experience_decision(state=state, node_id="agent", messages=messages)
    assert decision is not None
    assert decision.touched_entity_ids == ["ent-10", "ent-9"]
    assert decision.tool_names == ["crm_update_entity", "crm_link"]

    empty = build_state_experience_decision(
        state=state,
        node_id="agent",
        messages=[require_json_object({"role": "user", "content": "просто вопрос"})],
    )
    assert empty is None


def test_experience_decision_reads_openai_wire_tool_calls() -> None:
    from apps.flows.src.runtime.llm_context_memory import build_state_experience_decision

    state = make_skill_state(flow_id="flow_x", unique_id="u4")
    messages = [
        require_json_object(
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call1",
                        "type": "function",
                        "function": {
                            "name": "crm_update_entity",
                            "arguments": '{"entity_id": "ent-42", "description": "x"}',
                        },
                    }
                ],
            }
        ),
        require_json_object({"role": "tool", "tool_call_id": "call1", "content": '{"entity_id": "ent-42"}'}),
        require_json_object({"role": "assistant", "content": "Обновил."}),
    ]
    decision = build_state_experience_decision(state=state, node_id="agent", messages=messages)
    assert decision is not None
    assert decision.tool_names == ["crm_update_entity"]
    assert decision.touched_entity_ids == ["ent-42"]
