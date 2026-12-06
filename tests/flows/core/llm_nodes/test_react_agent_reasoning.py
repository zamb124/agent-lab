"""
Тесты LlmNodeRunner с reason tool.

MockLLM - единственный мок.
Tools - реальные.

Reason tool добавляется при сборке агента (FlowsLoader), а не в runtime.
Тесты проверяют что reason tool корректно работает если он в списке tools.
"""
import pytest

from apps.flows.src.models import NodeConfig
from apps.flows.src.models.enums import NodeType, ReactToolRole
from apps.flows.src.models.node_config import NodeLLMConfig
from apps.flows.src.runtime.runners.llm_runner import LlmNodeRunner
from apps.flows.src.state import ExecutionState
from apps.flows.src.streaming import InMemoryEmitter
from apps.flows.tools.misc.agent_session_tools import reason
from apps.flows.tools.misc.math_tools import calculator
from core.config import get_settings
from core.types import JsonObject
from tests.flows.durable_runtime_harness import ensure_workflow_started


async def run_agent_to_completion(
    runner: LlmNodeRunner,
    input_data: JsonObject,
    state: ExecutionState,
    di,
) -> tuple[list[JsonObject], ExecutionState]:
    """Helper: запускает агента до завершения, собирает события."""
    await ensure_workflow_started(
        di=di,
        state=state,
        flow_id=state.session_flow_id,
        branch_id=state.branch_id,
    )
    events: list[JsonObject] = []
    async for event in runner.run(input_data, state, InMemoryEmitter(state)):
        events.append(event)
    return events, state


class TestReasonToolInTools:
    """Тесты reason tool в списке tools."""

    @pytest.fixture
    def agent_config_with_reason(self) -> NodeConfig:
        """Конфиг агента с reason tool в списке."""
        return NodeConfig(
            node_id="reasoning_agent",
            node_type=NodeType.LLM_NODE,
            name="Reasoning Agent",
            description="Agent with reason tool",
            prompt="You are a helpful assistant.",
            llm=NodeLLMConfig(provider="mock", model="mock-gpt-4", temperature=0.0),
        )

    @pytest.fixture
    def agent_config_without_reason(self) -> NodeConfig:
        """Конфиг агента без reason tool."""
        return NodeConfig(
            node_id="simple_agent",
            node_type=NodeType.LLM_NODE,
            name="Simple Agent",
            description="Agent without reasoning",
            prompt="You are a helpful assistant.",
            llm=NodeLLMConfig(provider="mock", model="mock-gpt-4", temperature=0.0),
        )

    def test_reason_tool_available_when_added(self, agent_config_with_reason, di):
        """Reason tool доступен если добавлен в tools."""
        runner = LlmNodeRunner(
            node_config=agent_config_with_reason,
            tools=[reason, calculator],
            llm=None,
            prompt="You are a helpful assistant.",
            workflow_runtime=di.node_constructor.workflow_runtime, crm_client=di.node_constructor.crm_client, rag_client=di.node_constructor.rag_client, text_transform_service=di.node_constructor.text_transform_service, emitter_factory=di.node_constructor.emitter_factory, redis_client=di.node_constructor.redis_client, tool_registry=di.tool_registry, llm_runtime=di.node_constructor.llm_runtime, llm_models_service=di.node_constructor.llm_models_service,
        image_gen=get_settings().image_gen)

        tool_names = [t.name for t in runner.tools]
        assert "reason" in tool_names

    def test_reason_tool_not_present_when_not_added(self, agent_config_without_reason, di):
        """Reason tool отсутствует если не добавлен в tools."""
        runner = LlmNodeRunner(
            node_config=agent_config_without_reason,
            tools=[calculator],
            llm=None,
            prompt="You are a helpful assistant.",
            workflow_runtime=di.node_constructor.workflow_runtime, crm_client=di.node_constructor.crm_client, rag_client=di.node_constructor.rag_client, text_transform_service=di.node_constructor.text_transform_service, emitter_factory=di.node_constructor.emitter_factory, redis_client=di.node_constructor.redis_client, tool_registry=di.tool_registry, llm_runtime=di.node_constructor.llm_runtime, llm_models_service=di.node_constructor.llm_models_service,
        image_gen=get_settings().image_gen)

        tool_names = [t.name for t in runner.tools]
        assert "reason" not in tool_names

    def test_reason_tool_has_correct_type(self, agent_config_with_reason, di):
        """Reason tool имеет тип REASON."""
        runner = LlmNodeRunner(
            node_config=agent_config_with_reason,
            tools=[reason, calculator],
            llm=None,
            prompt="You are a helpful assistant.",
            workflow_runtime=di.node_constructor.workflow_runtime, crm_client=di.node_constructor.crm_client, rag_client=di.node_constructor.rag_client, text_transform_service=di.node_constructor.text_transform_service, emitter_factory=di.node_constructor.emitter_factory, redis_client=di.node_constructor.redis_client, tool_registry=di.tool_registry, llm_runtime=di.node_constructor.llm_runtime, llm_models_service=di.node_constructor.llm_models_service,
        image_gen=get_settings().image_gen)

        reason_tool = next(t for t in runner.tools if t.name == "reason")
        assert reason_tool.react_role == ReactToolRole.REASON


class TestReasonToolExecution:
    """Тесты выполнения reason tool."""

    @pytest.fixture
    def flow_config(self) -> NodeConfig:
        """Конфиг агента с reason tool."""
        return NodeConfig(
            node_id="reasoning_emitter",
            node_type=NodeType.LLM_NODE,
            name="Reasoning Emitter",
            prompt="You are a helpful assistant.",
            llm=NodeLLMConfig(provider="mock", model="mock-gpt-4", temperature=0.0),
        )

    @pytest.fixture
    def runner(self, flow_config, di) -> LlmNodeRunner:
        """LlmNodeRunner с reason tool."""
        return LlmNodeRunner(
            node_config=flow_config,
            tools=[reason, calculator],
            llm=None,
            prompt="You are a helpful assistant.",
            workflow_runtime=di.node_constructor.workflow_runtime, crm_client=di.node_constructor.crm_client, rag_client=di.node_constructor.rag_client, text_transform_service=di.node_constructor.text_transform_service, emitter_factory=di.node_constructor.emitter_factory, redis_client=di.node_constructor.redis_client, tool_registry=di.tool_registry, llm_runtime=di.node_constructor.llm_runtime, llm_models_service=di.node_constructor.llm_models_service,
        image_gen=get_settings().image_gen)

    @pytest.mark.asyncio
    async def test_reasoning_saved_to_history(self, runner, mock_llm_with_queue, unique_id, di):
        """Reasoning сохраняется в state.reasoning_history."""
        mock_llm_with_queue([
            {
                "type": "tool_call",
                "tool": "reason",
                "args": {
                    "observation": "Пользователь просит посчитать",
                    "analysis": "Нужно вызвать калькулятор",
                    "plan": "Вычислить выражение",
                    "next_action": "Вызову calculator",
                },
            },
            {
                "type": "tool_call",
                "tool": "calculator",
                "args": {"expression": "2 + 2"},
            },
            {"type": "text", "content": "Результат: 4"},
        ])

        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"test-agent:test-context-{unique_id}",
            messages=[]
        )
        input_data = {"content": "Сколько будет 2+2?"}

        events, state = await run_agent_to_completion(runner, input_data, state, di=di)

        assert len(state.reasoning_history) >= 1

        reasoning_entry = state.reasoning_history[0]
        assert reasoning_entry["observation"] == "Пользователь просит посчитать"
        assert reasoning_entry["analysis"] == "Нужно вызвать калькулятор"
        assert reasoning_entry["plan"] == "Вычислить выражение"
        assert reasoning_entry["next_action"] == "Вызову calculator"


class TestAgentWithoutReasonWorks:
    """Тесты что агент без reason tool работает нормально."""

    @pytest.fixture
    def flow_config(self) -> NodeConfig:
        """Обычный конфиг без reason."""
        return NodeConfig(
            node_id="normal_agent",
            node_type=NodeType.LLM_NODE,
            name="Normal Agent",
            prompt="You are a helpful assistant.",
            llm=NodeLLMConfig(provider="mock", model="mock-gpt-4", temperature=0.0),
        )

    @pytest.fixture
    def runner(self, flow_config, di) -> LlmNodeRunner:
        """Обычный runner."""
        return LlmNodeRunner(
            node_config=flow_config,
            tools=[calculator],
            llm=None,
            prompt="You are a helpful assistant.",
            workflow_runtime=di.node_constructor.workflow_runtime, crm_client=di.node_constructor.crm_client, rag_client=di.node_constructor.rag_client, text_transform_service=di.node_constructor.text_transform_service, emitter_factory=di.node_constructor.emitter_factory, redis_client=di.node_constructor.redis_client, tool_registry=di.tool_registry, llm_runtime=di.node_constructor.llm_runtime, llm_models_service=di.node_constructor.llm_models_service,
        image_gen=get_settings().image_gen)

    @pytest.mark.asyncio
    async def test_normal_agent_works(self, runner, mock_llm_with_queue, unique_id, di):
        """Агент без reason tool работает нормально."""
        mock_llm_with_queue([
            {
                "type": "tool_call",
                "tool": "calculator",
                "args": {"expression": "5 + 5"},
            },
            {"type": "text", "content": "Результат: 10"},
        ])

        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"test-agent:test-context-{unique_id}",
            messages=[]
        )
        input_data = {"content": "Сколько 5+5?"}

        events, state = await run_agent_to_completion(runner, input_data, state, di=di)

        assert state.response == "Результат: 10"
        assert len(state.reasoning_history) == 0

        tool_names = [t.name for t in runner.tools]
        assert "reason" not in tool_names
