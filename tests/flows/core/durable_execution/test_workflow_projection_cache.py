"""Реальные PostgreSQL и Redis. Версию состояния определяет журнал workflow."""

from __future__ import annotations

import json

import pytest

from apps.flows.src.durable_execution import WorkflowEventType
from apps.flows.src.durable_execution.manager import _WORKFLOW_PROJECTION_CACHE_TTL_SECONDS
from core.context import require_context
from tests.flows.fixtures.state import workflow_state


@pytest.mark.parametrize("stale_snapshot", [False, True])
async def test_failed_client_tool_resume_releases_next_message(di, unique_id: str, stale_snapshot: bool) -> None:
    from a2a.helpers.proto_helpers import get_message_text

    from apps.flows.src.channels.base import effective_stream_task_id_for_session
    from apps.flows.src.runtime.a2a_messages import build_assistant_message
    from apps.flows.src.state.interrupt import (
        ClientToolsInterrupt,
        InterruptData,
        InterruptSystemContext,
    )
    from core.a2a.client_tools import ClientToolCallSpec, ClientToolOutcome, ClientToolResultItem
    from core.clients.llm.messages import LLMToolCall

    runtime = di.workflow_runtime
    state = workflow_state(
        flow_id="lara", context_id=unique_id, task_id=f"failed-{unique_id}",
        user_id=require_context().user.user_id, content="list files",
    )
    state.messages.append(build_assistant_message(
        "", "main", [LLMToolCall(id="call", name="local_list_dir")], context_id=unique_id, task_id=state.task_id,
    ))
    state.interrupt = InterruptData(
        body=ClientToolsInterrupt(question="List?", calls=[
            ClientToolCallSpec(tool_call_id="call", name="local_list_dir", node_id="main"),
        ]),
        system=InterruptSystemContext(task_id=state.task_id, context_id=unique_id),
    )
    sid = state.session_id
    event = WorkflowEventType.state_projection_committed
    state.terminal_task_state = "input-required"
    _ = await runtime.record_state_event(sid, state, event_type=event, snapshot=True)
    parked = await runtime.get_turn_state(sid)
    assert effective_stream_task_id_for_session("next", parked) == state.task_id

    state.client_tool_results = [ClientToolResultItem(tool_call_id="call", outcome=ClientToolOutcome.OK, output="file")]
    if stale_snapshot:
        state.terminal_task_state = "failed"
        state.terminal_task_error = "llm.stream.output_limit"
        _ = await runtime.record_state_event(sid, state, event_type=event, snapshot=True)
    else:
        _ = await runtime.save_terminal_state(sid, state, "failed", error="llm.stream.output_limit")

    restored = await runtime.get_turn_state(sid)
    assert restored and restored.interrupt is None and restored.client_tool_results is None
    assert restored.terminal_task_error == "llm.stream.output_limit"
    assert len(restored.messages) == 2 and get_message_text(restored.messages[-1]) == "file"
    assert restored.messages[-1].metadata["tool_call_id"] == "call"
    assert effective_stream_task_id_for_session("next", restored) == "next"
    replay = await runtime.get_turn_state(sid)
    assert replay and replay.messages == restored.messages
    snapshot = await runtime.get_state(sid)
    assert snapshot and (snapshot.interrupt is not None) == stale_snapshot
    restored.task_id = "next"
    restored.terminal_task_state = None
    restored.terminal_task_error = None
    _ = await runtime.record_state_event(sid, restored, event_type=event)
    loaded = await runtime.get_state(sid)
    assert loaded and loaded.task_id == "next" and loaded.interrupt is None
    assert len(loaded.messages) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("damage", ["stale", "content", "branch"])
async def test_projection_cache_follows_durable_head(di, unique_id: str, damage: str) -> None:
    runtime = di.workflow_runtime
    redis = di.redis_client
    session_id = f"projection:{unique_id}"
    company = require_context().active_company
    assert company is not None
    key = f"flows:workflow_projection:{company.company_id}:{session_id}"
    state = workflow_state(
        flow_id="projection",
        unique_id=unique_id,
        context_id=unique_id,
        user_id=require_context().user.user_id,
        content="first",
    )
    _ = await runtime.record_state_event(
        session_id, state, event_type=WorkflowEventType.state_projection_committed, snapshot=True,
    )
    previous = await redis.get(key)
    assert previous is not None
    assert 0 < await redis.ttl(key) <= _WORKFLOW_PROJECTION_CACHE_TTL_SECONDS

    state.content = "second"
    _ = await runtime.record_state_event(
        session_id, state, event_type=WorkflowEventType.state_projection_committed, snapshot=True,
    )
    current = await redis.get(key)
    assert current is not None
    payload = json.loads(previous if damage == "stale" else current)
    if damage == "content":
        payload["state_json"]["content"] = "corrupted"
    if damage == "branch":
        payload["execution_branch_id"] = "wrong-branch"
    await redis.set(key, json.dumps(payload), ttl=60)

    position = await runtime.get_active_execution_position(session_id)
    assert position is not None
    expected = json.loads(current)
    assert position.head_sequence == expected["head_sequence"]
    assert position.execution_branch_id == expected["execution_branch_id"]
    loaded = await runtime.get_state(session_id)
    assert loaded is not None
    assert loaded.content == "second"
    restored = await redis.get(key)
    assert restored is not None
    assert json.loads(restored) == expected

    await runtime.save_terminal_state(session_id, loaded, "completed")
    assert await redis.get(key) is None
    terminal = await runtime.get_state(session_id)
    assert terminal is not None
    assert terminal.terminal_task_state == "completed"
    assert await redis.get(key) is None


@pytest.mark.asyncio
async def test_cancellation_fences_late_worker_and_allows_next_turn(di, unique_id: str) -> None:
    from apps.flows.src.durable_execution.manager import WorkflowStateEventSpec
    from apps.flows.src.state.cancellation import FlowCancelled
    from apps.flows.src.state.interrupt import (
        InterruptData,
        InterruptSystemContext,
        UserMessageInterrupt,
    )

    runtime = di.workflow_runtime
    session_id = f"cancel:{unique_id}"
    state = workflow_state(
        flow_id="cancel",
        task_id=f"old-{unique_id}",
        unique_id=unique_id,
        context_id=unique_id,
        user_id=require_context().user.user_id,
        content="first",
    )
    event_type = WorkflowEventType.state_projection_committed
    state.interrupt = InterruptData(
        body=UserMessageInterrupt(question="Continue?"),
        system=InterruptSystemContext(task_id=state.task_id, context_id=unique_id),
    )
    _ = await runtime.record_state_event(session_id, state, event_type=event_type, snapshot=True)
    late = state.model_copy(deep=True)
    await runtime.save_terminal_state(session_id, state, "canceled")
    canceled = await runtime.get_active_execution_position(session_id)
    with pytest.raises(FlowCancelled):
        _ = await runtime.record_state_event(session_id, late, event_type=event_type)
    with pytest.raises(FlowCancelled):
        await runtime.record_state_events(
            session_id, [WorkflowStateEventSpec(state=late, event_type=event_type)] * 2,
        )
    with pytest.raises(FlowCancelled):
        await runtime.save_terminal_state(session_id, late, "input-required")
    assert await runtime.get_active_execution_position(session_id) == canceled
    restored = await runtime.get_state(session_id)
    assert restored is not None
    assert restored.interrupt is None
    assert restored.terminal_task_state == "canceled"
    restored.task_id = f"new-{unique_id}"
    restored.terminal_task_state = None
    _ = await runtime.record_state_event(session_id, restored, event_type=event_type)
    loaded = await runtime.get_state(session_id)
    assert loaded is not None
    assert loaded.task_id == restored.task_id


@pytest.mark.asyncio
async def test_replay_preserves_search_scores_and_json_types(di, unique_id: str) -> None:
    """Воспроизведение снимка и дельты должно сохранять хеш даже без Redis."""
    runtime = di.workflow_runtime
    session_id = f"precision:{unique_id}"
    company = require_context().active_company
    assert company is not None
    key = f"flows:workflow_projection:{company.company_id}:{session_id}"
    state = workflow_state(
        flow_id="precision",
        unique_id=unique_id,
        context_id=unique_id,
        user_id=require_context().user.user_id,
        content="search",
    )
    event = WorkflowEventType.state_projection_committed
    state.variables["results"] = [{"score": 1 / 65, "selected": 1}]
    _ = await runtime.record_state_event(session_id, state, event_type=event, snapshot=True)
    await di.redis_client.delete(key)
    restored = await runtime.get_state(session_id)
    assert restored is not None
    assert restored.variables["results"] == state.variables["results"]

    restored.variables["results"] = [{"score": 1 / 65, "selected": True}]
    restored.variables["next_score"] = 1 / 70
    _ = await runtime.record_state_event(session_id, restored, event_type=event, snapshot=False)
    await di.redis_client.delete(key)
    replayed = await runtime.get_state(session_id)
    assert replayed is not None
    assert json.dumps(replayed.variables, sort_keys=True) == json.dumps(restored.variables, sort_keys=True)


@pytest.mark.asyncio
async def test_mixed_session_batch_rejected_before_any_append(di, unique_id: str) -> None:
    from apps.flows.src.durable_execution.manager import WorkflowStateEventSpec

    runtime = di.workflow_runtime
    session_id = f"projection:{unique_id}"
    state = workflow_state(
        flow_id="projection",
        unique_id=unique_id,
        context_id=unique_id,
        user_id=require_context().user.user_id,
        content="first",
    )
    foreign = state.model_copy(update={"session_id": f"other:{unique_id}"})
    events = [
        WorkflowStateEventSpec(state=item, event_type=WorkflowEventType.state_projection_committed)
        for item in (state, foreign)
    ]
    with pytest.raises(ValueError, match="session does not match projection"):
        await runtime.record_state_events(session_id, events)
    assert await runtime.get_active_execution_position(session_id) is None
    assert await runtime.get_active_execution_position(foreign.session_id) is None
