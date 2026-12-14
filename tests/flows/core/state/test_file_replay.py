"""Код возвращает JSON вложений без пустых полей. Хеш не меняется после чтения из БД."""

from uuid import uuid4

import pytest

from apps.flows.di import FlowsDi
from apps.flows.src.durable_execution import WorkflowEventType
from apps.flows.src.durable_execution.hashing import projection_json
from apps.flows.src.state import ExecutionState
from core.files.file_ref import stored_file_ref
from tests.fixtures.s3 import require_s3_configured


@pytest.mark.asyncio
@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
async def test_file_projection_survives_cache_eviction(di: FlowsDi) -> None:
    require_s3_configured()
    flow_id = f"ledger_{uuid4().hex}"
    context_id = uuid4().hex
    session_id = f"{flow_id}:{context_id}"
    file = await di.files_service.get_or_create_flow_asset(
        flow_id=flow_id, original_name="statement.csv", data=b"invoice;amount\n001;7000\n",
        content_type="text/csv", is_public=False,
    )
    try:
        state = ExecutionState(
            task_id=uuid4().hex, context_id=context_id, user_id="test-user", session_id=session_id,
        )
        ref = stored_file_ref(file, route_segment="flows")
        state["files"] = [{
            "file_id": ref.file_id, "original_name": ref.original_name, "url": ref.url,
            "content_type": ref.content_type, "file_size": ref.file_size,
        }]
        runtime = di.workflow_runtime
        _ = await runtime.record_state_event(
            session_id, state, event_type=WorkflowEventType.state_projection_committed, snapshot=True,
        )
        assert await runtime.delete_state(session_id)
        loaded = await runtime.get_state(session_id)
        assert loaded is not None
        assert loaded.files[0].file_id == file.file_id
        assert projection_json(loaded) == projection_json(state)
    finally:
        _ = await di.files_service.delete(file.file_id)
