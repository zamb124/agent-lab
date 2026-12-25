"""Пересечение веток и объединение результатов через реальную очередь Flows."""

import pytest

from apps.flows.di import FlowsDi
from tests.fixtures.datasources import CustomerDatasource
from tests.flows._flow_versions import save_flow_version
from tests.flows.fixtures.code_flow import (
    fanout_graph,
    parallel_clock,
    parallel_variables,
    parallel_window,
)
from tests.flows.fixtures.taskiq import QueuedFlows

pytestmark = [pytest.mark.asyncio, pytest.mark.real_taskiq]


class TestParallelNodeExecution:
    @pytest.mark.sandbox_vm(exclusive=True)
    async def test_fanout_nodes_execute_in_parallel(
        self, di: FlowsDi, queued_flows: QueuedFlows, unique_id: str, customer_datasource: CustomerDatasource,
    ) -> None:
        """Все три интервала пересекаются, а финальная нода ждёт каждую ветку."""
        branches = {
            name: parallel_window(index) + f"""
state['{name}_start'] = started_at
state['{name}_end'] = finished_at
state['{name}_done'] = True
"""
            for index, name in enumerate(("node_a", "node_b", "node_c"))
        }
        flow = await save_flow_version(fanout_graph(
            f"parallel_test_{unique_id}", branches=branches, variables=parallel_variables(customer_datasource),
            start=parallel_clock("state['execution_start']"),
            final=parallel_clock("state['execution_end']") + "state['response'] = 'All nodes completed'",
        ))
        session = queued_flows.session(flow.flow_id)
        state = await session.send("Start parallel test")
        assert state["task_state"] == "completed"
        assert state["response"] == "All nodes completed"
        saved = await di.workflow_runtime.get_state(session.state.session_id)
        assert saved is not None
        starts: list[float] = []
        ends: list[float] = []
        first, last = saved["execution_start"], saved["execution_end"]
        assert isinstance(first, (int, float)) and isinstance(last, (int, float))
        for node_id in branches:
            assert saved[f"{node_id}_done"] is True
            start = saved[f"{node_id}_start"]
            end = saved[f"{node_id}_end"]
            assert isinstance(start, (int, float)) and isinstance(end, (int, float))
            assert first <= start < end <= last
            starts.append(start)
            ends.append(end)
        assert max(starts) < min(ends), (starts, ends)


class TestParallelNodesMerge:
    @pytest.mark.sandbox_vm(slots=2)
    async def test_different_fields_preserved_after_merge(
        self, queued_flows: QueuedFlows, unique_id: str,
    ) -> None:
        flow = await save_flow_version(fanout_graph(
            f"merge_test_{unique_id}", start="state['started'] = True",
            branches={f"writer_{key}": f"state['field_{key}'] = 'value_{key}'" for key in ("a", "b")},
            final="""state['response'] = f"a={state.get('field_a')}, b={state.get('field_b')}" """,
        ))
        state = await queued_flows.session(flow.flow_id).send("Test merge")
        assert state["task_state"] == "completed"
        response = state["response"]
        assert isinstance(response, str)
        assert "value_a" in response, "field_a lost during merge"
        assert "value_b" in response, "field_b lost during merge"
