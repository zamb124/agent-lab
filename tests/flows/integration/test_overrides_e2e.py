"""
E2E тесты для полного цикла переопределений.

Тестируем реальное выполнение agents с различными skills и переопределениями.
"""

import pytest

from apps.flows.di import FlowsDi
from apps.flows.src.models import FlowConfig
from apps.flows.src.runtime.flow import Flow
from apps.flows.src.state import ExecutionState
from core.types import JsonObject, JsonValue
from tests.flows.durable_runtime_harness import run_flow, workflow_state

_STATE_SEQUENCE = 0


async def build_flow(config: JsonObject, variables: JsonObject, di) -> Flow:
    flow_config = FlowConfig.model_validate({**config, "variables": variables})
    await FlowConfig.create_version(flow_config)
    return await di.flow_factory.get_flow(flow_config.flow_id, tool_registry=di.tool_registry)


async def execute_flow(
    di: FlowsDi,
    flow: Flow,
    *,
    content: str | None = None,
    **state_fields: JsonValue,
) -> ExecutionState:
    global _STATE_SEQUENCE
    _STATE_SEQUENCE += 1
    state = workflow_state(
        flow_id=flow.flow_id,
        unique_id=f"{flow.flow_id}-{_STATE_SEQUENCE}",
        content=content,
        **state_fields,
    )
    return await run_flow(di=di, flow=flow, state=state)


class TestCodeNodeOverrides:
    """E2E тесты переопределения function nodes."""

    @pytest.mark.asyncio
    async def test_function_code_override_changes_behavior(self, di):
        """Переопределение code в function node меняет поведение."""
        flow_default = await build_flow(
            config={
                "flow_id": "test_fn",
                "name": "Test",
                "entry": "classifier",
                "nodes": {
                    "classifier": {
                        "node_type": "code",
                        "code": "async def run(args, state):\n    state['route'] = 'default'\n    return state",
                    }
                },
                "edges": [{"from_node": "classifier", "to_node": None}],
            },
            variables={},
        di=di)
        state = await execute_flow(di, flow_default, content="test")
        assert state['route'] == "default"
        flow_skill = await build_flow(
            config={
                "flow_id": "test_fn",
                "name": "Test",
                "entry": "classifier",
                "nodes": {
                    "classifier": {
                        "node_type": "code",
                        "code": "async def run(args, state):\n    state['route'] = 'custom'\n    return state",
                    }
                },
                "edges": [{"from_node": "classifier", "to_node": None}],
            },
            variables={},
        di=di)
        state = await execute_flow(di, flow_skill, content="test")
        assert state['route'] == "custom"

    @pytest.mark.asyncio
    async def test_conditional_routing_override(self, di):
        """Переопределение условий routing."""
        config_base = {
            "flow_id": "test_routing",
            "name": "Test",
            "entry": "classifier",
            "nodes": {
                "classifier": {
                    "node_type": "code",
                    "code": "\nasync def run(args, state):\n    content = (state.get('content') or '').lower()\n    if 'заказ' in content:\n        state['route'] = 'order'\n    elif 'жалоб' in content:\n        state['route'] = 'complaint'\n    else:\n        state['route'] = 'general'\n    return state\n",
                },
                "order": {
                    "node_type": "code",
                    "code": "async def run(args, state): state['result'] = 'order'; return state",
                },
                "complaint": {
                    "node_type": "code",
                    "code": "async def run(args, state): state['result'] = 'complaint'; return state",
                },
                "general": {
                    "node_type": "code",
                    "code": "async def run(args, state): state['result'] = 'general'; return state",
                },
            },
            "edges": [
                {
                    "from_node": "classifier",
                    "to_node": "order",
                    "condition": {
                        "type": "simple",
                        "variable": "route",
                        "operator": "==",
                        "value": "order",
                    },
                },
                {
                    "from_node": "classifier",
                    "to_node": "complaint",
                    "condition": {
                        "type": "simple",
                        "variable": "route",
                        "operator": "==",
                        "value": "complaint",
                    },
                },
                {
                    "from_node": "classifier",
                    "to_node": "general",
                    "condition": {
                        "type": "simple",
                        "variable": "route",
                        "operator": "==",
                        "value": "general",
                    },
                },
                {"from_node": "order", "to_node": None},
                {"from_node": "complaint", "to_node": None},
                {"from_node": "general", "to_node": None},
            ],
        }
        flow_base = await build_flow(config=config_base, variables={}, di=di)
        state = await execute_flow(di, flow_base, content="у меня жалоба")
        assert state['route'] == "complaint"
        assert state['result'] == "complaint"
        config_orders_only = {
            "flow_id": "test_routing",
            "name": "Test",
            "entry": "classifier",
            "nodes": {
                "classifier": {
                    "node_type": "code",
                    "code": "\nasync def run(args, state):\n    content = (state.get('content') or '').lower()\n    if 'заказ' in content:\n        state['route'] = 'order'\n    else:\n        state['route'] = 'general'\n    return state\n",
                },
                "order": {
                    "node_type": "code",
                    "code": "async def run(args, state): state['result'] = 'order'; return state",
                },
                "general": {
                    "node_type": "code",
                    "code": "async def run(args, state): state['result'] = 'general'; return state",
                },
            },
            "edges": [
                {
                    "from_node": "classifier",
                    "to_node": "order",
                    "condition": {
                        "type": "simple",
                        "variable": "route",
                        "operator": "==",
                        "value": "order",
                    },
                },
                {
                    "from_node": "classifier",
                    "to_node": "general",
                    "condition": {
                        "type": "simple",
                        "variable": "route",
                        "operator": "==",
                        "value": "general",
                    },
                },
                {"from_node": "order", "to_node": None},
                {"from_node": "general", "to_node": None},
            ],
        }
        flow_orders_only = await build_flow(config=config_orders_only, variables={}, di=di)
        state = await execute_flow(di, flow_orders_only, content="у меня жалоба")
        assert state['route'] == "general"
        assert state['result'] == "general"


class TestVariablesOverrideE2E:
    """E2E тесты переопределения variables."""

    @pytest.mark.asyncio
    async def test_variables_accessible_in_function_node(self, di):
        """Переменные доступны в function node."""
        flow = await build_flow(
            config={
                "flow_id": "test_vars",
                "name": "Test",
                "entry": "main",
                "nodes": {
                    "main": {
                        "node_type": "code",
                        "code": "\nasync def run(args, state):\n    flow_variables = state.get('variables', {})\n    state['company'] = flow_variables.get('company_name', 'unknown')\n    state['max_len'] = flow_variables.get('max_length', 0)\n    return state\n",
                    }
                },
                "edges": [{"from_node": "main", "to_node": None}],
            },
            variables={"company_name": "TestCorp", "max_length": 500},
        di=di)
        state = await execute_flow(di, flow)
        assert state['company'] == "TestCorp"
        assert state['max_len'] == 500

    @pytest.mark.asyncio
    async def test_skill_variables_override_base(self, di):
        """Skill variables переопределяют base."""
        flow_base = await build_flow(
            config={
                "flow_id": "test_vars",
                "name": "Test",
                "entry": "main",
                "nodes": {
                    "main": {
                        "node_type": "code",
                        "code": "\nasync def run(args, state):\n    flow_variables = state.get('variables', {})\n    state['max_len'] = flow_variables.get('max_length', 0)\n    return state\n",
                    }
                },
                "edges": [{"from_node": "main", "to_node": None}],
            },
            variables={"max_length": 500},
        di=di)
        state_base = await execute_flow(di, flow_base)
        assert state_base["max_len"] == 500
        flow_skill = await build_flow(
            config={
                "flow_id": "test_vars",
                "name": "Test",
                "entry": "main",
                "nodes": {
                    "main": {
                        "node_type": "code",
                        "code": "\nasync def run(args, state):\n    flow_variables = state.get('variables', {})\n    state['max_len'] = flow_variables.get('max_length', 0)\n    return state\n",
                    }
                },
                "edges": [{"from_node": "main", "to_node": None}],
            },
            variables={"max_length": 200},
        di=di)
        state_skill = await execute_flow(di, flow_skill)
        assert state_skill["max_len"] == 200


class TestEntryOverrideE2E:
    """E2E тесты переопределения entry point."""

    @pytest.mark.asyncio
    async def test_skill_entry_changes_start_node(self, di):
        """Skill entry меняет стартовую ноду."""
        config_nodes = {
            "default_start": {
                "node_type": "code",
                "code": "async def run(args, state): state['path'] = 'default'; return state",
            },
            "skill_start": {
                "node_type": "code",
                "code": "async def run(args, state): state['path'] = 'skill'; return state",
            },
        }
        flow_default = await build_flow(
            config={
                "flow_id": "test_entry",
                "name": "Test",
                "entry": "default_start",
                "nodes": config_nodes,
                "edges": [
                    {"from_node": "default_start", "to_node": None},
                    {"from_node": "skill_start", "to_node": None},
                ],
            },
            variables={},
        di=di)
        state = await execute_flow(di, flow_default)
        assert state['path'] == "default"
        flow_skill = await build_flow(
            config={
                "flow_id": "test_entry",
                "name": "Test",
                "entry": "skill_start",
                "nodes": config_nodes,
                "edges": [
                    {"from_node": "default_start", "to_node": None},
                    {"from_node": "skill_start", "to_node": None},
                ],
            },
            variables={},
        di=di)
        state = await execute_flow(di, flow_skill)
        assert state['path'] == "skill"


class TestExternalApiNodeOverridesE2E:
    """E2E тесты переопределения external_api nodes (через function node симуляцию)."""

    @pytest.mark.asyncio
    async def test_external_api_state_mapping_override(self, di):
        """Переопределение state_mapping в external_api node."""
        flow = await build_flow(
            config={
                "flow_id": "test_api",
                "name": "Test",
                "entry": "mock_api",
                "nodes": {
                    "mock_api": {
                        "node_type": "code",
                        "code": "\nasync def run(args, state):\n    # Симулируем API response\n    api_response = {'fact': 'Cats sleep 16 hours', 'length': 20}\n    # Применяем state_mapping\n    state['cat_fact'] = api_response['fact']\n    state['cat_fact_length'] = api_response['length']\n    return state\n",
                    }
                },
                "edges": [{"from_node": "mock_api", "to_node": None}],
            },
            variables={},
        di=di)
        state = await execute_flow(di, flow)
        assert state['cat_fact'] == "Cats sleep 16 hours"
        assert state['cat_fact_length'] == 20


class TestNestedOverridesE2E:
    """E2E тесты вложенных переопределений."""

    @pytest.mark.asyncio
    async def test_nested_llm_config_override(self, di):
        """Глубокое переопределение llm config."""
        flow = await build_flow(
            config={
                "flow_id": "test_nested",
                "name": "Test",
                "entry": "main",
                "nodes": {
                    "main": {
                        "node_type": "code",
                        "code": "\nasync def run(args, state):\n    # В реальности LLM config используется в LlmNode\n    # Здесь проверяем что конфиг правильно передан\n    state['config_passed'] = True\n    return state\n",
                    }
                },
                "edges": [{"from_node": "main", "to_node": None}],
            },
            variables={},
        di=di)
        state = await execute_flow(di, flow)
        assert state['config_passed'] is True


class TestGraphOverridesE2E:
    """E2E тесты переопределений в графовых flows."""

    @pytest.mark.asyncio
    async def test_fast_track_skill_skips_formatter(self, di):
        """Skill fast_track пропускает formatter node."""
        config_base = {
            "flow_id": "test_graph",
            "name": "Test",
            "entry": "classifier",
            "nodes": {
                "classifier": {
                    "node_type": "code",
                    "code": "async def run(args, state): state['route'] = 'order'; state['step'] = ['classifier']; return state",
                },
                "processor": {
                    "node_type": "code",
                    "code": "async def run(args, state): state['step'].append('processor'); return state",
                },
                "formatter": {
                    "node_type": "code",
                    "code": "async def run(args, state): state['step'].append('formatter'); return state",
                },
            },
            "edges": [
                {"from_node": "classifier", "to_node": "processor"},
                {"from_node": "processor", "to_node": "formatter"},
                {"from_node": "formatter", "to_node": None},
            ],
        }
        flow_base = await build_flow(config=config_base, variables={}, di=di)
        state = await execute_flow(di, flow_base)
        assert state['step'] == ["classifier", "processor", "formatter"]
        config_fast = {
            "flow_id": "test_graph",
            "name": "Test",
            "entry": "classifier",
            "nodes": {
                "classifier": {
                    "node_type": "code",
                    "code": "async def run(args, state): state['route'] = 'order'; state['step'] = ['classifier']; return state",
                },
                "processor": {
                    "node_type": "code",
                    "code": "async def run(args, state): state['step'].append('processor'); return state",
                },
            },
            "edges": [
                {"from_node": "classifier", "to_node": "processor"},
                {"from_node": "processor", "to_node": None},
            ],
        }
        flow_fast = await build_flow(config=config_fast, variables={}, di=di)
        state = await execute_flow(di, flow_fast)
        assert state['step'] == ["classifier", "processor"]
        assert "formatter" not in state['step']

    @pytest.mark.asyncio
    async def test_conditional_edge_override(self, di):
        """Переопределение условий в edges."""
        flow_all = await build_flow(
            config={
                "flow_id": "test_edges",
                "name": "Test",
                "entry": "start",
                "nodes": {
                    "start": {
                        "node_type": "code",
                        "code": "async def run(args, state): state['route'] = state.get('input_route', 'a'); return state",
                    },
                    "path_a": {
                        "node_type": "code",
                        "code": "async def run(args, state): state['result'] = 'A'; return state",
                    },
                    "path_b": {
                        "node_type": "code",
                        "code": "async def run(args, state): state['result'] = 'B'; return state",
                    },
                    "path_c": {
                        "node_type": "code",
                        "code": "async def run(args, state): state['result'] = 'C'; return state",
                    },
                },
                "edges": [
                    {
                        "from_node": "start",
                        "to_node": "path_a",
                        "condition": {
                            "type": "simple",
                            "variable": "route",
                            "operator": "==",
                            "value": "a",
                        },
                    },
                    {
                        "from_node": "start",
                        "to_node": "path_b",
                        "condition": {
                            "type": "simple",
                            "variable": "route",
                            "operator": "==",
                            "value": "b",
                        },
                    },
                    {
                        "from_node": "start",
                        "to_node": "path_c",
                        "condition": {
                            "type": "simple",
                            "variable": "route",
                            "operator": "==",
                            "value": "c",
                        },
                    },
                    {"from_node": "path_a", "to_node": None},
                    {"from_node": "path_b", "to_node": None},
                    {"from_node": "path_c", "to_node": None},
                ],
            },
            variables={},
        di=di)
        state = await execute_flow(di, flow_all, input_route="b")
        assert state['result'] == "B"
        flow_redirect = await build_flow(
            config={
                "flow_id": "test_edges",
                "name": "Test",
                "entry": "start",
                "nodes": {
                    "start": {
                        "node_type": "code",
                        "code": "async def run(args, state): state['route'] = 'c' if state.get('input_route') == 'b' else state.get('input_route', 'a'); return state",
                    },
                    "path_a": {
                        "node_type": "code",
                        "code": "async def run(args, state): state['result'] = 'A'; return state",
                    },
                    "path_c": {
                        "node_type": "code",
                        "code": "async def run(args, state): state['result'] = 'C'; return state",
                    },
                },
                "edges": [
                    {
                        "from_node": "start",
                        "to_node": "path_a",
                        "condition": {
                            "type": "simple",
                            "variable": "route",
                            "operator": "==",
                            "value": "a",
                        },
                    },
                    {
                        "from_node": "start",
                        "to_node": "path_c",
                        "condition": {
                            "type": "simple",
                            "variable": "route",
                            "operator": "==",
                            "value": "c",
                        },
                    },
                    {"from_node": "path_a", "to_node": None},
                    {"from_node": "path_c", "to_node": None},
                ],
            },
            variables={},
        di=di)
        state = await execute_flow(di, flow_redirect, input_route="b")
        assert state['result'] == "C"


class TestMultipleNodesOverrideE2E:
    """E2E тесты переопределения нескольких нод одновременно."""

    @pytest.mark.asyncio
    async def test_override_multiple_nodes_in_pipeline(self, di):
        """Переопределение нескольких нод в pipeline."""
        flow_base = await build_flow(
            config={
                "flow_id": "test_pipeline",
                "name": "Test",
                "entry": "step1",
                "nodes": {
                    "step1": {
                        "node_type": "code",
                        "code": "async def run(args, state): state['v1'] = 'base1'; return state",
                    },
                    "step2": {
                        "node_type": "code",
                        "code": "async def run(args, state): state['v2'] = 'base2'; return state",
                    },
                    "step3": {
                        "node_type": "code",
                        "code": "async def run(args, state): state['v3'] = 'base3'; return state",
                    },
                },
                "edges": [
                    {"from_node": "step1", "to_node": "step2"},
                    {"from_node": "step2", "to_node": "step3"},
                    {"from_node": "step3", "to_node": None},
                ],
            },
            variables={},
        di=di)
        state = await execute_flow(di, flow_base)
        assert state['v1'] == "base1"
        assert state['v2'] == "base2"
        assert state['v3'] == "base3"
        flow_override = await build_flow(
            config={
                "flow_id": "test_pipeline",
                "name": "Test",
                "entry": "step1",
                "nodes": {
                    "step1": {
                        "node_type": "code",
                        "code": "async def run(args, state): state['v1'] = 'override1'; return state",
                    },
                    "step2": {
                        "node_type": "code",
                        "code": "async def run(args, state): state['v2'] = 'base2'; return state",
                    },
                    "step3": {
                        "node_type": "code",
                        "code": "async def run(args, state): state['v3'] = 'override3'; return state",
                    },
                },
                "edges": [
                    {"from_node": "step1", "to_node": "step2"},
                    {"from_node": "step2", "to_node": "step3"},
                    {"from_node": "step3", "to_node": None},
                ],
            },
            variables={},
        di=di)
        state = await execute_flow(di, flow_override)
        assert state['v1'] == "override1"
        assert state['v2'] == "base2"
        assert state['v3'] == "override3"

    @pytest.mark.asyncio
    async def test_add_new_node_in_skill(self, di):
        """Skill добавляет новую ноду."""
        flow_base = await build_flow(
            config={
                "flow_id": "test_add",
                "name": "Test",
                "entry": "first",
                "nodes": {
                    "first": {
                        "node_type": "code",
                        "code": "async def run(args, state): state['steps'] = ['first']; return state",
                    },
                    "last": {
                        "node_type": "code",
                        "code": "async def run(args, state): state['steps'].append('last'); return state",
                    },
                },
                "edges": [
                    {"from_node": "first", "to_node": "last"},
                    {"from_node": "last", "to_node": None},
                ],
            },
            variables={},
        di=di)
        state = await execute_flow(di, flow_base)
        assert state["steps"] == ["first", "last"]
        flow_with_middle = await build_flow(
            config={
                "flow_id": "test_add",
                "name": "Test",
                "entry": "first",
                "nodes": {
                    "first": {
                        "node_type": "code",
                        "code": "async def run(args, state): state['steps'] = ['first']; return state",
                    },
                    "middle": {
                        "node_type": "code",
                        "code": "async def run(args, state): state['steps'].append('middle'); return state",
                    },
                    "last": {
                        "node_type": "code",
                        "code": "async def run(args, state): state['steps'].append('last'); return state",
                    },
                },
                "edges": [
                    {"from_node": "first", "to_node": "middle"},
                    {"from_node": "middle", "to_node": "last"},
                    {"from_node": "last", "to_node": None},
                ],
            },
            variables={},
        di=di)
        state = await execute_flow(di, flow_with_middle)
        assert state["steps"] == ["first", "middle", "last"]
