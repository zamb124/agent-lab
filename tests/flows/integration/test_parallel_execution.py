"""Пересечение трёх параллельных веток и объединение результатов через TaskIQ."""

import uuid

import pytest

from apps.flows.src.models import FlowConfig
from apps.flows.src.models.flow_dispatch import FlowRun
from apps.flows.src.tasks.dispatch import enqueue_continuation
from tests.fixtures.taskiq_timeouts import TASKIQ_WAIT_RESULT_TIMEOUT_SECONDS

pytestmark = pytest.mark.real_taskiq


@pytest.fixture(autouse=True)
def require_taskiq_worker(taskiq_worker):
    """Все тесты в этом модуле требуют реальный TaskIQ worker."""
    _ = taskiq_worker


class TestParallelNodeExecution:
    """Тесты параллельного выполнения нод в графе."""

    @pytest.fixture
    async def setup_parallel_flow(self, app, di, unique_id):
        """
        Создает flow с fan-out: start -> [node_a, node_b, node_c] -> final

        Каждая нода делает короткий sleep и записывает timestamp.
        Если выполнение параллельное - общее время ~один sleep.
        Если последовательное - сумма sleep по нодам.
        """
        flow_id = f"parallel_test_{unique_id}"
        node_code_template = "\nimport time\nimport asyncio\n\nasync def run(args, state):\n    start = time.time()\n    await asyncio.sleep(2.0)\n    end = time.time()\n\n    state['{node_name}_start'] = start\n    state['{node_name}_end'] = end\n    state['{node_name}_done'] = True\n    return state\n"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Parallel Execution Test",
            entry="start",
            nodes={
                "start": {
                    "node_type": "code",
                    "code": "\nasync def run(args, state):\n    import time\n    state['execution_start'] = time.time()\n    return state\n",
                },
                "node_a": {"node_type": "code", "code": node_code_template.format(node_name="node_a")},
                "node_b": {"node_type": "code", "code": node_code_template.format(node_name="node_b")},
                "node_c": {"node_type": "code", "code": node_code_template.format(node_name="node_c")},
                "final": {
                    "node_type": "code",
                    "incoming_policy": "all",
                    "code": "\nasync def run(args, state):\n    import time\n    state['execution_end'] = time.time()\n    state['response'] = 'All nodes completed'\n    return state\n",
                },
            },
            edges=[
                {"from_node": "start", "to_node": "node_a"},
                {"from_node": "start", "to_node": "node_b"},
                {"from_node": "start", "to_node": "node_c"},
                {"from_node": "node_a", "to_node": "final"},
                {"from_node": "node_b", "to_node": "final"},
                {"from_node": "node_c", "to_node": "final"},
                {"from_node": "final", "to_node": None},
            ],
        )
        await FlowConfig.create_version(flow_config)
        return flow_id

    @pytest.mark.asyncio
    async def test_fanout_nodes_execute_in_parallel(
        self, app, di, setup_parallel_flow, unique_id, mock_context,
        sandbox_service: None,
    ):
        """Все три интервала пересекаются, а финальная нода ждёт каждую ветку."""
        flow_id = setup_parallel_flow
        session_id = f"{flow_id}:parallel-{unique_id}-{uuid.uuid4().hex[:8]}"
        mock_context.session_id = session_id
        mock_context.flow_id = flow_id
        mock_context.user.user_id = "test-user"
        task = await enqueue_continuation(FlowRun(
            flow_id=flow_id,
            session_id=session_id,
            task_id=f"task-{session_id}",
            context_id=session_id.split(":", 1)[1],
            user_id="test-user",
            content="Start parallel test",
            context_data=mock_context.to_dict(),
            background_kind="background",
        ))
        result = await task.wait_result(timeout=TASKIQ_WAIT_RESULT_TIMEOUT_SECONDS)
        assert not result.is_err, f"Task failed: {result.error}"
        state = result.return_value
        assert state["task_state"] == "completed"
        assert state["response"] == "All nodes completed"
        saved = await di.workflow_runtime.get_state(session_id)
        assert saved is not None
        starts = []
        ends = []
        for node_id in ("node_a", "node_b", "node_c"):
            assert saved[f"{node_id}_done"] is True
            start = saved[f"{node_id}_start"]
            end = saved[f"{node_id}_end"]
            assert saved["execution_start"] <= start < end <= saved["execution_end"]
            starts.append(start)
            ends.append(end)
        assert max(starts) < min(ends), (starts, ends)


class TestParallelNodesMerge:
    """Тесты корректного merge результатов параллельных нод."""

    @pytest.fixture
    async def setup_merge_flow(self, app, di, unique_id):
        """
        Создает flow где каждая нода пишет в разные поля state.
        Проверяем что все поля сохраняются после merge.
        """
        flow_id = f"merge_test_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Merge Test",
            entry="start",
            nodes={
                "start": {
                    "node_type": "code",
                    "code": "async def run(args, state):\n    state['started'] = True\n    return state",
                },
                "writer_a": {
                    "node_type": "code",
                    "code": "async def run(args, state):\n    state['field_a'] = 'value_a'\n    return state",
                },
                "writer_b": {
                    "node_type": "code",
                    "code": "async def run(args, state):\n    state['field_b'] = 'value_b'\n    return state",
                },
                "final": {
                    "node_type": "code",
                    "incoming_policy": "all",
                    "code": "\nasync def run(args, state):\n    state['response'] = f\"a={state.get('field_a')}, b={state.get('field_b')}\"\n    return state\n",
                },
            },
            edges=[
                {"from_node": "start", "to_node": "writer_a"},
                {"from_node": "start", "to_node": "writer_b"},
                {"from_node": "writer_a", "to_node": "final"},
                {"from_node": "writer_b", "to_node": "final"},
                {"from_node": "final", "to_node": None},
            ],
        )
        await FlowConfig.create_version(flow_config)
        return flow_id

    @pytest.mark.asyncio
    async def test_different_fields_preserved_after_merge(
        self, app, di, setup_merge_flow, unique_id, mock_context,
        sandbox_service: None,
    ):
        """
        Тест: разные ноды пишут в разные поля - все сохраняются.
        """
        flow_id = setup_merge_flow
        session_id = f"{flow_id}:merge-{unique_id}-{uuid.uuid4().hex[:8]}"
        mock_context.session_id = session_id
        mock_context.flow_id = flow_id
        mock_context.user.user_id = "test-user"
        task = await enqueue_continuation(FlowRun(
            flow_id=flow_id,
            session_id=session_id,
            task_id=f"task-{session_id}",
            context_id=session_id.split(":", 1)[1],
            user_id="test-user",
            content="Test merge",
            context_data=mock_context.to_dict(),
            background_kind="background",
        ))
        result = await task.wait_result(timeout=TASKIQ_WAIT_RESULT_TIMEOUT_SECONDS)
        assert not result.is_err, f"Task failed: {result.error}"
        state = result.return_value
        assert state["task_state"] == "completed"
        response = state.get("response", "")
        assert "value_a" in response, "field_a lost during merge"
        assert "value_b" in response, "field_b lost during merge"
