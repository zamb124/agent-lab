"""Необязательное чтение Task из проекции A2A."""

import uuid

import pytest
from a2a.types import Task, TaskState, TaskStatus

from apps.flows.src.models.a2a_projection.contracts import A2ATaskRepositoryError
from apps.flows.src.models.a2a_projection.task_projection import A2ATaskProjection
from apps.flows.src.runtime.a2a_messages import build_tool_result_message


@pytest.mark.asyncio
async def test_task_lookups_return_task_or_none(unique_id: str) -> None:
    company_id = f"co-{unique_id}"
    other_company_id = f"ot-{unique_id}"
    flow_id = f"flow-{unique_id}"
    session_id = f"session-{unique_id}"
    context_id = f"context-{unique_id}"
    owner_user_id = f"owner-{unique_id}"
    task_id = str(uuid.uuid4())
    task = Task(
        id=task_id,
        context_id=context_id,
        status=TaskStatus(state=TaskState.TASK_STATE_SUBMITTED),
    )
    created = await A2ATaskProjection.ensure_task(
        company_id=company_id,
        session_id=session_id,
        flow_id=flow_id,
        owner_user_id=owner_user_id,
        task=task,
    )
    assert created is True

    answer = build_tool_result_message(
        "call-ask",
        "создай",
        "main",
        context_id=context_id,
        task_id=task_id,
    )
    await A2ATaskProjection.append_history_message(
        company_id=company_id,
        task_id=task_id,
        message=answer,
    )
    await A2ATaskProjection.append_history_message(
        company_id=company_id,
        task_id=task_id,
        message=answer,
    )
    with_answer = await A2ATaskProjection.any_task_in_company(company_id=company_id, task_id=task_id)
    assert with_answer is not None
    assert [item.message_id for item in with_answer.history] == [answer.message_id]
    assert with_answer.history[-1].parts[0].text == "создай"
    assert await A2ATaskProjection.rebuild_task(company_id=company_id, task_id=task_id) == with_answer

    found = await A2ATaskProjection.any_task_in_company(company_id=company_id, task_id=task_id)
    assert found is not None
    assert found.id == task_id
    again = await A2ATaskProjection.any_task_in_company(company_id=company_id, task_id=task_id)
    assert again is not None
    assert again.id == found.id
    assert await A2ATaskProjection.any_task_in_company(company_id=other_company_id, task_id=task_id) is None

    owned = await A2ATaskProjection.any_task_for_owner(
        company_id=company_id,
        owner_user_id=owner_user_id,
        task_id=task_id,
    )
    assert owned is not None
    assert owned.id == task_id
    assert (
        await A2ATaskProjection.any_task_for_owner(
            company_id=company_id,
            owner_user_id=f"other-{unique_id}",
            task_id=task_id,
        )
        is None
    )

    in_context = await A2ATaskProjection.any_task_for_context(
        company_id=company_id,
        flow_id=flow_id,
        context_id=context_id,
        task_id=task_id,
    )
    assert in_context is not None
    assert in_context.context_id == context_id
    assert (
        await A2ATaskProjection.any_task_for_context(
            company_id=company_id,
            flow_id=flow_id,
            context_id=f"other-{unique_id}",
            task_id=task_id,
        )
        is None
    )

    assert await A2ATaskProjection.require_session_id(
        company_id=company_id, task_id=task_id,
    ) == session_id

    loaded, sequence = await A2ATaskProjection.require_any_task_with_sequence(
        company_id=company_id,
        task_id=task_id,
    )
    assert loaded.id == task_id
    assert sequence == 0
    again_task, again_sequence = await A2ATaskProjection.require_any_task_with_sequence(
        company_id=company_id,
        task_id=task_id,
    )
    assert again_task.id == loaded.id
    assert again_sequence == sequence
    with pytest.raises(A2ATaskRepositoryError, match="not found"):
        _ = await A2ATaskProjection.require_any_task_with_sequence(
            company_id=company_id,
            task_id=str(uuid.uuid4()),
        )


@pytest.mark.asyncio
async def test_incremental_delta_is_scoped_atomic_and_replayable(unique_id: str) -> None:
    from a2a.types import Artifact, Part, TaskArtifactUpdateEvent, TaskStatusUpdateEvent

    from apps.flows.src.models.a2a_projection import A2AArtifactProjection
    from core.a2a.artifact_accumulator import ArtifactAccumulationError

    repo = A2ATaskProjection
    task_id = str(uuid.uuid4())
    company = f"co-{unique_id}"
    blob = Artifact(artifact_id="large", name="result", parts=[Part(text="x" * 261000)])
    task = Task(id=task_id, context_id="ctx", status=TaskStatus(state=TaskState.TASK_STATE_WORKING), artifacts=[blob])
    assert await repo.ensure_task(company_id=company, task=task, session_id=unique_id, flow_id="search", owner_user_id="me")

    async def untouched():
        return await A2AArtifactProjection.objects.filter(task_id=task_id, artifact_id="large").first()

    before = await untouched()
    assert before is not None
    for i, text in enumerate(["first", "replace", " 🙂"]):
        delta = TaskArtifactUpdateEvent(
            task_id=task_id, context_id="ctx", append=i != 1, last_chunk=i == 2,
            artifact=Artifact(artifact_id="response", name="response", parts=[Part(text=text)]),
        )
        result = await repo.append_event(company_id=company, event=delta, event_identity=str(i), expected_sequence=i)
        assert result.sequence == i + 1 and result.was_created
        replay = await repo.append_event(company_id=company, event=delta, event_identity=str(i), expected_sequence=i)
        assert not replay.was_created and replay.sequence == i + 1
        snapshot, cursor = await repo.require_any_task_with_sequence(company_id=company, task_id=task_id)
        assert cursor == i + 1 and snapshot.artifacts[0] == blob
        assert snapshot == await repo.rebuild_task(company_id=company, task_id=task_id)
    with pytest.raises(ArtifactAccumulationError):
        await repo.append_event(company_id=company, event=delta, event_identity="late")
    status = TaskStatusUpdateEvent(
        task_id=task_id, context_id="ctx", status=TaskStatus(state=TaskState.TASK_STATE_COMPLETED),
    )
    with pytest.raises(A2ATaskRepositoryError, match="outdated"):
        await repo.append_event(company_id=company, event=status, event_identity="final", expected_sequence=2)
    result = await repo.append_event(company_id=company, event=status, event_identity="final", expected_sequence=3)
    assert result.sequence == 4
    row = await repo.objects.filter(task_id=task_id).first()
    assert row and "artifacts" not in row.task_json and row.is_terminal
    assert before == await untouched()
    snapshot, cursor = await row.snapshot()
    assert cursor == 4
    assert "".join(p.text for p in snapshot.artifacts[1].parts) == "replace 🙂"
    assert snapshot == await repo.rebuild_task(company_id=company, task_id=task_id)


@pytest.mark.asyncio
async def test_concurrent_writers_preserve_cursor_and_structured_data(unique_id: str) -> None:
    import asyncio

    from a2a.helpers.proto_helpers import new_data_part
    from a2a.types import Artifact, TaskArtifactUpdateEvent

    task_id = str(uuid.uuid4())
    company = f"co-{unique_id}"
    task = Task(id=task_id, context_id="ctx", status=TaskStatus(state=TaskState.TASK_STATE_WORKING))
    assert await A2ATaskProjection.ensure_task(
        task=task, company_id=company, session_id=unique_id, flow_id="search", owner_user_id="me",
    )

    async def write(i: int):
        part = new_data_part({"i": i, "score": 1 / (61 + i), "items": [0.015873015873015872, 0.1]})
        event = TaskArtifactUpdateEvent(
            task_id=task_id, context_id="ctx", append=True,
            artifact=Artifact(artifact_id="answer", name="response", parts=[part]),
        )
        return await A2ATaskProjection.append_event(company_id=company, event=event, event_identity=f"item-{i}")

    attempts = await asyncio.gather(*(write(i % 8) for i in range(16)))
    committed = sorted((item for item in attempts if item.was_created), key=lambda x: x.sequence)
    assert [item.sequence for item in committed] == list(range(1, 9))
    snapshot, cursor = await A2ATaskProjection.require_any_task_with_sequence(company_id=company, task_id=task_id)
    for item in attempts:
        assert item.event == committed[item.sequence - 1].event
    resumed = await A2ATaskProjection.list_events_after_sequence_asc(
        company_id=company, task_id=task_id, after_sequence=1,
    )
    assert [row.event for row in resumed] == [item.event for item in committed[1:]]
    assert cursor == 8
    assert len(snapshot.artifacts) == 1
    assert list(snapshot.artifacts[0].parts) == [item.event.artifact.parts[0] for item in committed]
    assert snapshot == await A2ATaskProjection.rebuild_task(company_id=company, task_id=task_id)

    from apps.flows.src.models.a2a_projection.artifact_projection import A2AArtifactProjection
    from apps.flows.src.models.a2a_projection.contracts import A2ATaskProjectionMismatchError

    assert await A2AArtifactProjection.objects.filter(task_id=task_id).update(
        returning=False, payload_hash="0" * 64,
    ) == 1
    with pytest.raises(A2ATaskProjectionMismatchError, match="Invalid stored artifact revision"):
        await write(9)
    assert await A2ATaskProjection.require_any_task_with_sequence(company_id=company, task_id=task_id) == (snapshot, 8)
    assert not await A2ATaskProjection.list_events_after_sequence_asc(
        company_id=company, task_id=task_id, after_sequence=8,
    )
