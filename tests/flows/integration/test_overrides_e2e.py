"""Публикация и исполнение разных версий графа через Flows и Sandbox."""

import pytest

from apps.flows.di import FlowsDi
from tests.flows.fixtures.code_flow import CodeFlow

pytestmark = pytest.mark.sandbox_vm


@pytest.fixture
def graph(di: FlowsDi, unique_id: str) -> CodeFlow:
    return CodeFlow(di, f"override_{unique_id}")


class TestCodeNodeOverrides:
    async def test_function_code_override_changes_behavior(self, graph: CodeFlow):
        for route in ("default", "custom"):
            state = await graph.pipeline(
                {"classifier": f"state['route'] = {route!r}"}, content="test"
            )
            assert state["route"] == route

    async def test_conditional_routing_override(self, graph: CodeFlow):
        routes = {"order": ("order", "order"), "general": ("general", "general")}
        complaint = "у меня жалоба"
        state = await graph.route(
            "classifier",
            """
            content = (state.get('content') or '').lower()
            if 'заказ' in content:
                state['route'] = 'order'
            elif 'жалоб' in content:
                state['route'] = 'complaint'
            else:
                state['route'] = 'general'
            """,
            {**routes, "complaint": ("complaint", "complaint")},
            content=complaint,
        )
        assert state["route"] == state["result"] == "complaint"

        state = await graph.route(
            "classifier",
            "state['route'] = 'order' if 'заказ' in (state.get('content') or '').lower() else 'general'",
            routes,
            content=complaint,
        )
        assert state["route"] == state["result"] == "general"


class TestVariablesOverrideE2E:
    async def test_variables_accessible_in_function_node(self, graph: CodeFlow):
        state = await graph.pipeline(
            {
                "main": """
                values = state.get('variables', {})
                state['company'] = values.get('company_name', 'unknown')
                state['max_len'] = values.get('max_length', 0)
            """
            },
            variables={"company_name": "TestCorp", "max_length": 500},
        )
        assert state["company"] == "TestCorp"
        assert state["max_len"] == 500

    async def test_skill_variables_override_base(self, graph: CodeFlow):
        for limit in (500, 200):
            state = await graph.pipeline(
                {"main": "state['max_len'] = state.get('variables', {}).get('max_length', 0)"},
                variables={"max_length": limit},
            )
            assert state["max_len"] == limit


class TestEntryOverrideE2E:
    async def test_skill_entry_changes_start_node(self, graph: CodeFlow):
        starts = {
            "default_start": "state['path'] = 'default'",
            "skill_start": "state['path'] = 'skill'",
        }
        for path in ("default", "skill"):
            state = await graph.start_at(f"{path}_start", starts)
            assert state["path"] == path


class TestExternalApiNodeOverridesE2E:
    async def test_external_api_state_mapping_override(self, graph: CodeFlow):
        """Отображение имитированного ответа API в поля состояния внутри узла кода."""
        state = await graph.pipeline(
            {
                "mock_api": """
            response = {'fact': 'Cats sleep 16 hours', 'length': 20}
            state['cat_fact'] = response['fact']
            state['cat_fact_length'] = response['length']
        """
            }
        )
        assert state["cat_fact"] == "Cats sleep 16 hours"
        assert state["cat_fact_length"] == 20


class TestNestedOverridesE2E:
    async def test_nested_llm_config_override(self, graph: CodeFlow):
        for temperature in (0.7, 0.2):
            state = await graph.pipeline(
                {
                    "main": "state['config_passed'] = state['variables']['llm']['config']['temperature']"
                },
                variables={"llm": {"config": {"temperature": temperature}}},
            )
            assert state["config_passed"] == temperature


class TestGraphOverridesE2E:
    async def test_fast_track_skill_skips_formatter(self, graph: CodeFlow):
        fast = {
            "classifier": "state['route'] = 'order'\nstate['step'] = ['classifier']",
            "processor": "state['step'].append('processor')",
        }
        state = await graph.pipeline({**fast, "formatter": "state['step'].append('formatter')"})
        assert state["step"] == ["classifier", "processor", "formatter"]
        state = await graph.pipeline(fast)
        assert state["step"] == ["classifier", "processor"]

    async def test_conditional_edge_override(self, graph: CodeFlow):
        paths = {"a": ("path_a", "A"), "c": ("path_c", "C")}
        state = await graph.route(
            "start",
            "state['route'] = state.get('input_route', 'a')",
            {**paths, "b": ("path_b", "B")},
            input_route="b",
        )
        assert state["result"] == "B"
        state = await graph.route(
            "start",
            "state['route'] = 'c' if state.get('input_route') == 'b' else state.get('input_route', 'a')",
            paths,
            input_route="b",
        )
        assert state["result"] == "C"


class TestMultipleNodesOverrideE2E:
    async def test_override_multiple_nodes_in_pipeline(self, graph: CodeFlow):
        base = {
            "step1": "state['v1'] = 'base1'",
            "step2": "state['v2'] = 'base2'",
            "step3": "state['v3'] = 'base3'",
        }
        state = await graph.pipeline(base)
        assert (state["v1"], state["v2"], state["v3"]) == ("base1", "base2", "base3")
        state = await graph.pipeline(
            {
                **base,
                "step1": "state['v1'] = 'override1'",
                "step3": "state['v3'] = 'override3'",
            }
        )
        assert (state["v1"], state["v2"], state["v3"]) == ("override1", "base2", "override3")

    async def test_add_new_node_in_skill(self, graph: CodeFlow):
        first = "state['steps'] = ['first']"
        last = "state['steps'].append('last')"
        state = await graph.pipeline({"first": first, "last": last})
        assert state["steps"] == ["first", "last"]
        state = await graph.pipeline(
            {"first": first, "middle": "state['steps'].append('middle')", "last": last}
        )
        assert state["steps"] == ["first", "middle", "last"]
