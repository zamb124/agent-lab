"""
Интеграционные тесты для Skills.
Тестирует переопределение параметров flow через skills.
"""

import pytest

from apps.flows.src.flow_ui.templates import default_chat_document
from apps.flows.src.models import BranchConfig, Edge, FlowConfig, MergeMode
from apps.flows.src.runtime.flow import Flow
from tests.flows.durable_runtime_harness import run_flow
from tests.flows.fixtures.state import workflow_state


class TestBranchConfig:
    """Тесты BranchConfig модели."""

    def test_skill_config_defaults(self):
        """Значения по умолчанию."""
        skill = BranchConfig(name="Test Skill")
        assert skill.name == "Test Skill"
        assert skill.description == ""
        assert skill.tags == []
        assert skill.entry is None
        assert skill.nodes is None
        assert skill.edges is None
        assert skill.variables == {}
        assert skill.nodes_mode == MergeMode.REPLACE
        assert skill.edges_mode == MergeMode.REPLACE
        assert skill.variables_mode == MergeMode.MERGE

    def test_skill_config_full(self):
        """Полный конфиг skill."""
        skill = BranchConfig(
            name="Refund",
            description="Обработка возвратов",
            tags=["refund", "support"],
            entry="refund_start",
            nodes={"refund_agent": {"node_type": "llm_node", "prompt": "Handle refunds"}},
            nodes_mode=MergeMode.MERGE,
            edges=[Edge(from_node="refund_start", to_node="refund_agent")],
            edges_mode=MergeMode.REPLACE,
            variables={"policy": "strict"},
            variables_mode=MergeMode.MERGE,
        )
        assert skill.name == "Refund"
        assert skill.entry == "refund_start"
        assert skill.nodes_mode == MergeMode.MERGE
        assert "refund_agent" in skill.nodes


class TestFlowConfigWithSkills:
    """Тесты FlowConfig со skills."""

    def test_agent_config_without_skills(self):
        """FlowConfig без skills."""
        config = FlowConfig(
            flow_id="test_flow",
            name="Test Agent",
            entry="main",
            nodes={"main": {"node_type": "code", "code": "async def run(args, state): return state"}},
            edges=[Edge(from_node="main", to_node=None)],
        )
        assert config.branches == {}

    def test_agent_config_with_skills(self):
        """FlowConfig со skills."""
        config = FlowConfig(
            flow_id="multi_skill_flow",
            name="Multi Skill Agent",
            entry="main",
            nodes={"main": {"node_type": "code", "code": "async def run(args, state): return state"}},
            edges=[Edge(from_node="main", to_node=None)],
            branches={
                "default": BranchConfig(name="Default", description="Default skill"),
                "refund": BranchConfig(
                    name="Refund",
                    description="Refund processing",
                    entry="refund_main",
                    variables={"mode": "refund"},
                ),
            },
        )
        assert len(config.branches) == 2
        assert "default" in config.branches
        assert "refund" in config.branches
        assert config.branches["refund"].entry == "refund_main"


class TestApplySkill:
    """Тесты применения skill к конфигу."""

    def test_apply_skill_entry(self, di):
        """Применение entry из skill."""
        config = FlowConfig(
            flow_id="test",
            name="Test",
            entry="default_entry",
            nodes={
                "default_entry": {
                    "node_type": "code",
                    "code": "async def run(args, state): return state",
                },
                "skill_entry": {"node_type": "code", "code": "async def run(args, state): return state"},
            },
            edges=[
                Edge(from_node="default_entry", to_node=None),
                Edge(from_node="skill_entry", to_node=None),
            ],
            branches={"custom": BranchConfig(name="Custom", entry="skill_entry")},
        )
        effective = di.flow_factory.apply_branch(config, "custom")
        assert effective["entry"] == "skill_entry"

    def test_apply_skill_variables_merge(self, di):
        """Мерж variables (по умолчанию)."""
        config = FlowConfig(
            flow_id="test",
            name="Test",
            entry="main",
            nodes={"main": {"node_type": "code", "code": "async def run(args, state): return state"}},
            edges=[Edge(from_node="main", to_node=None)],
            variables={"base_var": "base_value", "shared": "from_flow"},
            branches={
                "custom": BranchConfig(
                    name="Custom", variables={"skill_var": "skill_value", "shared": "from_skill"}
                )
            },
        )
        effective = di.flow_factory.apply_branch(config, "custom")
        assert effective["variables"]["base_var"] == "base_value"
        assert effective["variables"]["skill_var"] == "skill_value"
        assert effective["variables"]["shared"] == "from_skill"

    def test_apply_skill_variables_replace(self, di):
        """Замена variables."""
        config = FlowConfig(
            flow_id="test",
            name="Test",
            entry="main",
            nodes={"main": {"node_type": "code", "code": "async def run(args, state): return state"}},
            edges=[Edge(from_node="main", to_node=None)],
            variables={"base_var": "base_value"},
            branches={
                "custom": BranchConfig(
                    name="Custom",
                    variables={"skill_var": "skill_value"},
                    variables_mode=MergeMode.REPLACE,
                )
            },
        )
        effective = di.flow_factory.apply_branch(config, "custom")
        assert "base_var" not in effective["variables"]
        assert effective["variables"]["skill_var"] == "skill_value"

    def test_apply_skill_nodes_replace(self, di):
        """Замена nodes (по умолчанию)."""
        config = FlowConfig(
            flow_id="test",
            name="Test",
            entry="main",
            nodes={
                "main": {"node_type": "code", "code": "def run(s): return s"},
                "helper": {"node_type": "code", "code": "def run(s): return s"},
            },
            edges=[Edge(from_node="main", to_node=None)],
            branches={
                "custom": BranchConfig(
                    name="Custom",
                    entry="custom_main",
                    nodes={"custom_main": {"node_type": "code", "code": "def run(s): return s"}},
                )
            },
        )
        effective = di.flow_factory.apply_branch(config, "custom")
        assert "main" not in effective["nodes"]
        assert "helper" not in effective["nodes"]
        assert "custom_main" in effective["nodes"]

    def test_apply_skill_nodes_merge(self, di):
        """Мерж nodes."""
        config = FlowConfig(
            flow_id="test",
            name="Test",
            entry="main",
            nodes={"main": {"node_type": "llm_node", "prompt": "Default prompt", "tools": ["tool1"]}},
            edges=[Edge(from_node="main", to_node=None)],
            branches={
                "custom": BranchConfig(
                    name="Custom",
                    nodes={
                        "main": {"prompt": "Custom prompt", "llm": {"temperature": 0.1}},
                        "new_node": {"node_type": "code", "code": "def run(s): return s"},
                    },
                    nodes_mode=MergeMode.MERGE,
                )
            },
        )
        effective = di.flow_factory.apply_branch(config, "custom")
        assert effective["nodes"]["main"]["prompt"] == "Custom prompt"
        assert effective["nodes"]["main"]["tools"] == ["tool1"]
        assert effective["nodes"]["main"]["llm"]["temperature"] == 0.1
        assert "new_node" in effective["nodes"]

    def test_apply_skill_edges_replace(self, di):
        """Замена edges (по умолчанию)."""
        config = FlowConfig(
            flow_id="test",
            name="Test",
            entry="main",
            nodes={"main": {"node_type": "code", "code": "async def run(args, state): return state"}},
            edges=[Edge(from_node="main", to_node="step2"), Edge(from_node="step2", to_node=None)],
            branches={
                "custom": BranchConfig(name="Custom", edges=[Edge(from_node="main", to_node=None)])
            },
        )
        effective = di.flow_factory.apply_branch(config, "custom")
        assert len(effective["edges"]) == 1
        assert effective["edges"][0].from_node == "main"
        assert effective["edges"][0].to_node is None

    def test_apply_skill_edges_merge(self, di):
        """Мерж edges по паре (from_node, to_node)."""
        config = FlowConfig(
            flow_id="test",
            name="Test",
            entry="main",
            nodes={"main": {"node_type": "code", "code": "async def run(args, state): return state"}},
            edges=[Edge(from_node="main", to_node="step2"), Edge(from_node="step2", to_node=None)],
            branches={
                "custom": BranchConfig(
                    name="Custom",
                    edges=[Edge(from_node="main", to_node="step3")],
                    edges_mode=MergeMode.MERGE,
                )
            },
        )
        effective = di.flow_factory.apply_branch(config, "custom")
        assert len(effective["edges"]) == 3
        from_nodes = [e.from_node for e in effective["edges"]]
        assert from_nodes.count("main") == 2
        assert "step2" in from_nodes
        main_edges = [e for e in effective["edges"] if e.from_node == "main"]
        assert len(main_edges) == 2
        main_to_nodes = {e.to_node for e in main_edges}
        assert main_to_nodes == {"step2", "step3"}

    def test_apply_branch_rejects_unknown_branch(self, di):
        config = FlowConfig(
            flow_id="test",
            name="Test",
            entry="main",
            nodes={"main": {"node_type": "code", "code": "async def run(args, state): return state"}},
            edges=[Edge(from_node="main", to_node=None)],
            branches={"known": BranchConfig(name="Known", entry="other")},
        )
        with pytest.raises(ValueError, match="Unknown branch"):
            di.flow_factory.apply_branch(config, "unknown")

    def test_apply_skill_default_without_skills(self, di):
        """default skill при пустых skills."""
        config = FlowConfig(
            flow_id="test",
            name="Test",
            entry="main",
            nodes={"main": {"node_type": "code", "code": "async def run(args, state): return state"}},
            edges=[Edge(from_node="main", to_node=None)],
        )
        effective = di.flow_factory.apply_branch(config, "default")
        assert effective["entry"] == "main"


class TestFlowWithSkills:
    """Интеграционные тесты Agent со skills."""

    @pytest.mark.asyncio
    async def test_flow_execution_with_skill_entry(self, di, unique_id):
        """Выполнение flow с skill entry."""
        config = FlowConfig(
            flow_id="skill_flow",
            name="Skill Agent",
            entry="default_start",
            nodes={
                "default_start": {
                    "node_type": "code",
                    "code": 'async def run(args, state): state["path"] = "default"; return state',
                },
                "skill_start": {
                    "node_type": "code",
                    "code": 'async def run(args, state): state["path"] = "skill"; return state',
                },
            },
            edges=[
                Edge(from_node="default_start", to_node=None),
                Edge(from_node="skill_start", to_node=None),
            ],
            branches={"custom": BranchConfig(name="Custom", entry="skill_start")},
        )
        flow_default = await Flow.from_config(
            config={
                "flow_id": config.flow_id,
                "name": config.name,
                "interface": default_chat_document().model_dump(mode="json"),
                "entry": config.entry,
                "nodes": config.nodes,
                "edges": [
                    {"from_node": e.from_node, "to_node": e.to_node, "condition": e.condition}
                    for e in config.edges
                ],
            },
            variables={},
            node_constructor=di.node_constructor, tool_registry=di.tool_registry, flow_factory=di.flow_factory,
        )
        state = workflow_state(
            flow_id=flow_default.flow_id,
            unique_id=f"{unique_id}-default",
        )
        result = await run_flow(di=di, flow=flow_default, state=state)
        assert result["path"] == "default"
        flow_skill = await Flow.from_config(
            config={
                "flow_id": config.flow_id,
                "name": config.name,
                "interface": default_chat_document().model_dump(mode="json"),
                "entry": "skill_start",
                "nodes": config.nodes,
                "edges": [
                    {"from_node": e.from_node, "to_node": e.to_node, "condition": e.condition}
                    for e in config.edges
                ],
            },
            variables={},
            node_constructor=di.node_constructor, tool_registry=di.tool_registry, flow_factory=di.flow_factory,
        )
        state = workflow_state(
            flow_id=flow_skill.flow_id,
            unique_id=f"{unique_id}-skill",
        )
        result = await run_flow(di=di, flow=flow_skill, state=state)
        assert result["path"] == "skill"

    @pytest.mark.asyncio
    async def test_flow_execution_with_skill_variables(self, di, unique_id):
        """Выполнение flow с skill variables."""
        flow = await Flow.from_config(
            config={
                "flow_id": "var_flow",
                "name": "Var Agent",
                "interface": default_chat_document().model_dump(mode="json"),
                "entry": "main",
                "nodes": {
                    "main": {
                        "node_type": "code",
                        "code": "\nasync def run(args, state):\n    flow_variables = state['variables']\n    state['mode'] = flow_variables.get('mode', 'unknown')\n    return state\n",
                    }
                },
                "edges": [{"from_node": "main", "to_node": None}],
            },
            variables={"mode": "refund", "extra": "skill_var"},
            node_constructor=di.node_constructor, tool_registry=di.tool_registry, flow_factory=di.flow_factory,
        )
        state = workflow_state(flow_id=flow.flow_id, unique_id=unique_id)
        result = await run_flow(di=di, flow=flow, state=state)
        assert result["mode"] == "refund"
        assert result.variables["extra"] == "skill_var"
