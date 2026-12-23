"""Real TaskIQ delivery, one session identity per scenario and no implicit retries."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest
from taskiq import AsyncTaskiqTask
from taskiq import Context as TaskiqContext
from taskiq.message import TaskiqMessage

from apps.flows.src.models.flow_dispatch import FlowRun
from apps.flows.src.state import ExecutionState
from apps.flows.src.tasks.dispatch import enqueue_continuation
from apps.flows.src.tasks.task_names import TASK_EXECUTE_TOOL
from core.models.context_models import Context
from core.tasks import enqueue
from core.tasks.registry import queue_broker
from core.types import JsonObject, JsonValue, require_json_object
from tests.fixtures.taskiq_timeouts import TASKIQ_WAIT_RESULT_TIMEOUT_SECONDS
from tests.flows.fixtures.state import workflow_state


def worker_context(
    *,
    task_name: str,
    task_id: str,
    labels: dict[str, object],
) -> TaskiqContext:
    flows_worker_broker = queue_broker("flows_worker")
    if flows_worker_broker is None:
        raise RuntimeError("flows_worker broker is not registered")
    return TaskiqContext(
        message=TaskiqMessage(
            task_id=task_id,
            task_name=task_name,
            labels=labels,
            args=[],
            kwargs={},
        ),
        broker=flows_worker_broker,
    )


async def _result(task: AsyncTaskiqTask[JsonValue], timeout: int) -> JsonObject:
    result = await task.wait_result(timeout=timeout)
    assert not result.is_err, f"TaskIQ {task.task_id} failed: {result.error}"
    return require_json_object(result.return_value, "TaskIQ response")


@dataclass(slots=True)
class QueuedSession:
    state: ExecutionState
    context: Context
    metadata: JsonObject | None
    timeout: int
    _status: str = field(init=False, default="new")

    async def send(self, content: str) -> JsonObject:
        if self._status not in {"new", "input-required"}:
            raise ValueError(f"Cannot continue a {self._status} session")
        run = FlowRun(
            flow_id=self.state.session_flow_id, session_id=self.state.session_id, task_id=self.state.task_id,
            context_id=self.state.context_id, content=content, context=self.context, metadata=self.metadata,
            background_kind="background", is_resume=self._status == "input-required",
        )
        self._status = "running"
        result = await _result(await enqueue_continuation(run), self.timeout)
        status = result["task_state"]
        assert isinstance(status, str), result
        self._status = status
        return result


@dataclass(frozen=True, slots=True)
class QueuedFlows:
    context: Context

    def _context(self, state: ExecutionState) -> Context:
        return self.context.model_copy(update={"session_id": state.session_id, "flow_id": state.session_flow_id})

    def session(
        self, flow_id: str, *, metadata: JsonObject | None = None,
        timeout: int = TASKIQ_WAIT_RESULT_TIMEOUT_SECONDS,
    ) -> QueuedSession:
        state = workflow_state(flow_id=flow_id, user_id=self.context.user.user_id)
        return QueuedSession(state, self._context(state), metadata, timeout)

    async def tool(self, config: JsonObject, args: JsonObject, *, fields: JsonObject | None = None) -> JsonValue:
        state = workflow_state(flow_id="test", user_id=self.context.user.user_id, state_fields=fields)
        task = await enqueue(
            TASK_EXECUTE_TOOL, config, args, state.model_dump(mode="json", exclude_unset=True),
            context_data=self._context(state).to_dict(), background_kind="background",
        )
        result = await _result(task, TASKIQ_WAIT_RESULT_TIMEOUT_SECONDS)
        assert result["tool_id"] == config["tool_id"], result
        return result["result"]


@pytest.fixture
def queued_flows(mock_context: Context, taskiq_worker: None) -> QueuedFlows:
    _ = taskiq_worker
    context = mock_context.model_copy(deep=True)
    context.user.user_id = "test-user"
    return QueuedFlows(context)
