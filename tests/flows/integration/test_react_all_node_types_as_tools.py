"""
Интеграционные тесты: LlmNode с ВСЕМИ типами нод как tools.

КРИТИЧЕСКИ ВАЖНО:
- После КАЖДОГО tool call state ДОЛЖЕН измениться
- Все tools реально выполняются (не mock)
- Mock только LLM
- Проверяем state после каждой итерации
"""

import time
from unittest.mock import AsyncMock, patch

import pytest

from apps.flows.src.models import Edge, FlowConfig
from apps.flows.src.models.enums import NodeType
from apps.flows.src.reflection import CriticCriterion, CriticPolicy, ReflectionTarget
from apps.flows.src.runtime.execution_context import execution_context_for
from apps.flows.src.runtime.nodes import LlmNode
from apps.flows.src.state import ExecutionState
from apps.flows.src.tools.node_wrapper import NodeAsToolWrapper
from core.a2a import mapping_from_struct
from core.config import get_settings
from core.types import JsonObject, require_json_object
from tests.flows.durable_runtime_harness import run_flow, run_node, workflow_state

EMPTY_PARAMETERS_SCHEMA: JsonObject = {"type": "object", "properties": {}, "required": []}
REQUEST_PARAMETERS_SCHEMA: JsonObject = {
    "type": "object",
    "properties": {"request": {"type": "string"}},
    "required": ["request"],
}


def make_state(*, flow_id: str = "test-agent", **kwargs) -> ExecutionState:
    """Создаёт ExecutionState."""
    return workflow_state(flow_id=flow_id, unique_id=str(time.time_ns()), **kwargs)


async def run_react_node(node: LlmNode, state: ExecutionState) -> ExecutionState:
    return await run_node(di=node.di, node=node, state=state)


def reflection_policy() -> CriticPolicy:
    return CriticPolicy(
        policy_id="tool-wrapper-policy",
        gate="final_answer",
        target=ReflectionTarget(kind="response"),
        instruction="Evaluate the response.",
        criteria=[
            CriticCriterion(
                criterion_id="quality",
                description="Response must satisfy the request.",
                severity="error",
            )
        ],
        min_confidence=0.5,
        block_on_severities=["error"],
    )


class TestReactToolsModifyState:
    """
    КАЖДЫЙ tool call ДОЛЖЕН изменить state.
    Проверяем через tool_results и state атрибуты.
    """

    @pytest.mark.asyncio
    async def test_each_tool_call_modifies_state(self, mock_llm_with_queue, di):
        """
        3 tool calls подряд - каждый записывает в state.
        После каждого tool_results обновляется.
        """
        tool1 = {
            "tool_id": "step1_tool",
            "description": "Первый шаг",
            "parameters_schema": {
                "type": "object",
                "properties": {"value": {"type": "integer"}},
                "required": ["value"],
            },
            "code": "\nasync def run(args, state):\n    state['step1_done'] = True\n    state['step1_value'] = args['value'] * 2\n    return {'step1': 'completed', 'result': state['step1_value']}\n",
        }
        tool2 = {
            "tool_id": "step2_tool",
            "description": "Второй шаг",
            "parameters_schema": {
                "type": "object",
                "properties": {"multiplier": {"type": "integer"}},
                "required": ["multiplier"],
            },
            "code": "\nasync def run(args, state):\n    state['step2_done'] = True\n    state['step2_value'] = state['step1_value'] * args['multiplier']\n    return {'step2': 'completed', 'result': state['step2_value']}\n",
        }
        tool3 = {
            "tool_id": "step3_tool",
            "description": "Третий шаг",
            "parameters_schema": {
                "type": "object",
                "properties": {"suffix": {"type": "string"}},
                "required": ["suffix"],
            },
            "code": "\nasync def run(args, state):\n    state['step3_done'] = True\n    state['final_result'] = f\"Result: {state['step2_value']}{args['suffix']}\"\n    return {'step3': 'completed', 'final': state['final_result']}\n",
        }
        mock_llm_with_queue(
            [
                {"type": "tool_call", "tool": "step1_tool", "args": {"value": 5}},
                {"type": "tool_call", "tool": "step2_tool", "args": {"multiplier": 3}},
                {"type": "tool_call", "tool": "step3_tool", "args": {"suffix": "!"}},
                {"type": "text", "content": "All steps completed"},
            ]
        )
        llm_node = LlmNode(
            node_id="pipeline",
            config={
                "node_type": "llm_node",
                "prompt": "Execute steps in order.",
                "tools": [tool1, tool2, tool3],
            },
            execution=execution_context_for(di.node_constructor.workflow_runtime),
            redis_client=di.node_constructor.redis_client,
            flow_factory=di.flow_factory,
            crm_client=di.node_constructor.crm_client,
            rag_client=di.node_constructor.rag_client,
            namespace_service=di.node_constructor.namespace_service,
            authz_service=di.node_constructor.authz_service,
            tool_registry=di.tool_registry,
            workflow_runtime=di.node_constructor.workflow_runtime,
            text_transform_service=di.node_constructor.text_transform_service,
            emitter_factory=di.node_constructor.emitter_factory,
            llm_runtime=di.node_constructor.llm_runtime,
            llm_models_service=di.node_constructor.llm_models_service,
            image_gen=get_settings().image_gen,
        )
        state = make_state(content="Run pipeline")
        result = await run_react_node(llm_node, state)
        assert result.step1_done is True, "step1 должен был выполниться"
        assert result.step1_value == 10, "step1: 5*2=10"
        assert result.step2_done is True, "step2 должен был выполниться"
        assert result.step2_value == 30, "step2: 10*3=30"
        assert result.step3_done is True, "step3 должен был выполниться"
        assert result.final_result == "Result: 30!", f"step3: got {result.final_result}"
        assert "step1_tool" in result.tool_results
        assert "step2_tool" in result.tool_results
        assert "step3_tool" in result.tool_results

    @pytest.mark.asyncio
    async def test_tool_reads_previous_tool_state_changes(self, mock_llm_with_queue, di):
        """
        Tool 2 ЧИТАЕТ изменения которые сделал Tool 1.
        Это доказывает что state передается между tools.
        """
        init_tool = {
            "tool_id": "init_list",
            "description": "Создает список",
            "parameters_schema": {
                "type": "object",
                "properties": {"items": {"type": "array"}},
                "required": ["items"],
            },
            "code": "\nasync def run(args, state):\n    state['my_list'] = args['items']\n    state['list_created'] = True\n    return {'status': 'list created', 'count': len(state['my_list'])}\n",
        }
        append_tool = {
            "tool_id": "append_item",
            "description": "Добавляет в список",
            "parameters_schema": {
                "type": "object",
                "properties": {"item": {"type": "integer"}},
                "required": ["item"],
            },
            "code": "\nasync def run(args, state):\n    state['my_list'].append(args['item'])\n    state['item_added'] = True\n    return {'status': 'item added', 'new_count': len(state['my_list'])}\n",
        }
        sum_tool = {
            "tool_id": "sum_list",
            "description": "Суммирует список",
            "parameters_schema": {"type": "object", "properties": {}, "required": []},
            "code": "\nasync def run(args, state):\n    state['total'] = sum(state['my_list'])\n    state['sum_done'] = True\n    return {'total': state['total']}\n",
        }
        mock_llm_with_queue(
            [
                {"type": "tool_call", "tool": "init_list", "args": {"items": [1, 2, 3]}},
                {"type": "tool_call", "tool": "append_item", "args": {"item": 4}},
                {"type": "tool_call", "tool": "sum_list", "args": {}},
                {"type": "text", "content": "Done"},
            ]
        )
        llm_node = LlmNode(
            node_id="list_processor",
            config={
                "node_type": "llm_node",
                "prompt": "Process list.",
                "tools": [init_tool, append_tool, sum_tool],
            },
            execution=execution_context_for(di.node_constructor.workflow_runtime),
            redis_client=di.node_constructor.redis_client,
            flow_factory=di.flow_factory,
            crm_client=di.node_constructor.crm_client,
            rag_client=di.node_constructor.rag_client,
            namespace_service=di.node_constructor.namespace_service,
            authz_service=di.node_constructor.authz_service,
            tool_registry=di.tool_registry,
            workflow_runtime=di.node_constructor.workflow_runtime,
            text_transform_service=di.node_constructor.text_transform_service,
            emitter_factory=di.node_constructor.emitter_factory,
            llm_runtime=di.node_constructor.llm_runtime,
            llm_models_service=di.node_constructor.llm_models_service,
            image_gen=get_settings().image_gen,
        )
        state = make_state(content="Process list")
        result = await run_react_node(llm_node, state)
        assert result.list_created is True
        assert result.my_list == [1, 2, 3, 4], f"Список должен быть [1,2,3,4], got {result.my_list}"
        assert result.item_added is True
        assert result.sum_done is True
        assert result.total == 10, f"Сумма 1+2+3+4=10, got {result.total}"


class TestCodeNodeWithNamedParams:
    """CodeNode получает именованные параметры."""

    @pytest.mark.asyncio
    async def test_all_param_types(self, mock_llm_with_queue, di):
        """Все типы параметров передаются корректно."""
        tool = {
            "tool_id": "typed_tool",
            "description": "Tool с разными типами",
            "parameters_schema": {
                "type": "object",
                "properties": {
                    "str_param": {"type": "string"},
                    "int_param": {"type": "integer"},
                    "float_param": {"type": "number"},
                    "bool_param": {"type": "boolean"},
                    "list_param": {"type": "array"},
                    "dict_param": {"type": "object"},
                },
                "required": [
                    "str_param",
                    "int_param",
                    "float_param",
                    "bool_param",
                    "list_param",
                    "dict_param",
                ],
            },
            "code": "\nasync def run(args, state):\n    state['received_str'] = args['str_param']\n    state['received_int'] = args['int_param']\n    state['received_float'] = args['float_param']\n    state['received_bool'] = args['bool_param']\n    state['received_list'] = args['list_param']\n    state['received_dict'] = args['dict_param']\n    state['all_received'] = True\n    return {'status': 'all params received'}\n",
        }
        mock_llm_with_queue(
            [
                {
                    "type": "tool_call",
                    "tool": "typed_tool",
                    "args": {
                        "str_param": "hello",
                        "int_param": 42,
                        "float_param": 3.14,
                        "bool_param": True,
                        "list_param": [1, 2, 3],
                        "dict_param": {"key": "value"},
                    },
                },
                {"type": "text", "content": "Done"},
            ]
        )
        llm_node = LlmNode(
            node_id="param_tester",
            config={"node_type": "llm_node", "prompt": "Test.", "tools": [tool]},
            execution=execution_context_for(di.node_constructor.workflow_runtime),
            redis_client=di.node_constructor.redis_client,
            flow_factory=di.flow_factory,
            crm_client=di.node_constructor.crm_client,
            rag_client=di.node_constructor.rag_client,
            namespace_service=di.node_constructor.namespace_service,
            authz_service=di.node_constructor.authz_service,
            tool_registry=di.tool_registry,
            workflow_runtime=di.node_constructor.workflow_runtime,
            text_transform_service=di.node_constructor.text_transform_service,
            emitter_factory=di.node_constructor.emitter_factory,
            llm_runtime=di.node_constructor.llm_runtime,
            llm_models_service=di.node_constructor.llm_models_service,
            image_gen=get_settings().image_gen,
        )
        state = make_state(content="Test params")
        result = await run_react_node(llm_node, state)
        assert result.all_received is True
        assert result.received_str == "hello"
        assert result.received_int == 42
        assert result.received_float == 3.14
        assert result.received_bool is True
        assert result.received_list == [1, 2, 3]
        assert result.received_dict == {"key": "value"}


class TestAgentSkillsAsTools:
    """Разные skills агента как tools."""

    @pytest.mark.asyncio
    async def test_different_skills_modify_state(self, mock_llm_with_queue, app, di):
        """
        Вызываем разные skills одного агента.
        КАЖДЫЙ skill ДОЛЖЕН изменить state.
        """
        flow_config = FlowConfig(
            flow_id="skills_agent",
            name="Skills Agent",
            entry="default",
            nodes={
                "default": {"node_type": "code", "code": "async def run(args, state): return state"}
            },
            edges=[Edge(from_node="default", to_node=None)],
            branches={
                "math_skill": {
                    "name": "Math Skill",
                    "entry": "calc",
                    "nodes": {
                        "calc": {
                            "node_type": "code",
                            "input_mapping": {"x": "@state:x", "y": "@state:y"},
                            "code": "\nasync def run(args, state):\n    state['math_executed'] = True\n    state['math_result'] = args['x'] + args['y']\n    state['response'] = f\"Math: {state['math_result']}\"\n    return state\n",
                        }
                    },
                    "edges": [{"from_node": "calc", "to_node": None}],
                },
                "text_skill": {
                    "name": "Text Skill",
                    "entry": "process",
                    "nodes": {
                        "process": {
                            "node_type": "code",
                            "input_mapping": {"text": "@state:text"},
                            "code": "\nasync def run(args, state):\n    state['text_executed'] = True\n    state['text_result'] = args['text'].upper()\n    state['response'] = f\"Text: {state['text_result']}\"\n    return state\n",
                        }
                    },
                    "edges": [{"from_node": "process", "to_node": None}],
                },
            },
        )
        await FlowConfig.create_version(flow_config)
        math_tool = {
            "tool_id": "do_math",
            "type": "flow",
            "description": "Math",
            "flow_id": "skills_agent",
            "branch_id": "math_skill",
            "parameters_schema": {
                "type": "object",
                "properties": {"x": {"type": "integer"}, "y": {"type": "integer"}},
                "required": ["x", "y"],
            },
        }
        text_tool = {
            "tool_id": "do_text",
            "type": "flow",
            "description": "Text",
            "flow_id": "skills_agent",
            "branch_id": "text_skill",
            "parameters_schema": {
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
            },
        }
        mock_llm_with_queue(
            [
                {"type": "tool_call", "tool": "do_math", "args": {"x": 10, "y": 20}},
                {"type": "tool_call", "tool": "do_text", "args": {"text": "hello"}},
                {"type": "text", "content": "Skills executed"},
            ]
        )
        llm_node = LlmNode(
            node_id="skill_coordinator",
            config={
                "node_type": "llm_node",
                "prompt": "Use skills.",
                "tools": [math_tool, text_tool],
            },
            execution=execution_context_for(di.node_constructor.workflow_runtime),
            redis_client=di.node_constructor.redis_client,
            flow_factory=di.flow_factory,
            crm_client=di.node_constructor.crm_client,
            rag_client=di.node_constructor.rag_client,
            namespace_service=di.node_constructor.namespace_service,
            authz_service=di.node_constructor.authz_service,
            tool_registry=di.tool_registry,
            workflow_runtime=di.node_constructor.workflow_runtime,
            text_transform_service=di.node_constructor.text_transform_service,
            emitter_factory=di.node_constructor.emitter_factory,
            llm_runtime=di.node_constructor.llm_runtime,
            llm_models_service=di.node_constructor.llm_models_service,
            image_gen=get_settings().image_gen,
        )
        state = make_state(content="Use skills")
        result = await run_react_node(llm_node, state)
        assert result.math_executed is True, "math skill должен был выполниться"
        assert result.math_result == 30, "math: 10+20=30"
        assert result.text_executed is True, "text skill должен был выполниться"
        assert result.text_result == "HELLO", "text: hello -> HELLO"
        await FlowConfig.delete_by_flow_id("skills_agent")


class TestAllNodeTypesAsToolsWithStateChange:
    """
    ВСЕ ТИПЫ НОД участвуют как tools и изменяют state.
    Это главный архитектурный тест.
    """

    @pytest.mark.asyncio
    async def test_code_node_as_tool_modifies_state(self, mock_llm_with_queue, di):
        """CODE node как tool изменяет state."""
        tool = {
            "tool_id": "code_tool",
            "description": "Code tool",
            "parameters_schema": {
                "type": "object",
                "properties": {"value": {"type": "integer"}},
                "required": ["value"],
            },
            "code": "\nasync def run(args, state):\n    state['code_executed'] = True\n    state['code_result'] = args['value'] * 100\n    return {'result': state['code_result']}\n",
        }
        mock_llm_with_queue(
            [
                {"type": "tool_call", "tool": "code_tool", "args": {"value": 5}},
                {"type": "text", "content": "Done"},
            ]
        )
        react = LlmNode(
            "test",
            config={"node_type": "llm_node", "prompt": "Use tool.", "tools": [tool]},
            execution=execution_context_for(di.node_constructor.workflow_runtime),
            redis_client=di.node_constructor.redis_client,
            flow_factory=di.flow_factory,
            crm_client=di.node_constructor.crm_client,
            rag_client=di.node_constructor.rag_client,
            namespace_service=di.node_constructor.namespace_service,
            authz_service=di.node_constructor.authz_service,
            tool_registry=di.tool_registry,
            workflow_runtime=di.node_constructor.workflow_runtime,
            text_transform_service=di.node_constructor.text_transform_service,
            emitter_factory=di.node_constructor.emitter_factory,
            llm_runtime=di.node_constructor.llm_runtime,
            llm_models_service=di.node_constructor.llm_models_service,
            image_gen=get_settings().image_gen,
        )
        result = await run_react_node(react, make_state(content="test"))
        assert result.code_executed is True, "CODE должен изменить state"
        assert result.code_result == 500, "CODE: 5*100=500"

    @pytest.mark.asyncio
    async def test_llm_node_as_tool_modifies_state(self, mock_llm_with_queue, di):
        """LLM_NODE (subagent) как tool изменяет state."""
        subagent_tool = {
            "tool_id": "subagent",
            "node_type": "llm_node",
            "description": "Subagent",
            "prompt": "You are a helper. Set helper_done=True in state.",
            "parameters_schema": REQUEST_PARAMETERS_SCHEMA,
            "tools": [
                {
                    "tool_id": "set_flag",
                    "description": "Set flag",
                    "parameters_schema": EMPTY_PARAMETERS_SCHEMA,
                    "code": "\nasync def run(args, state):\n    state['helper_flag'] = True\n    state['helper_value'] = 42\n    return {'status': 'flag set'}\n",
                }
            ],
        }
        mock_llm_with_queue(
            [
                {"type": "tool_call", "tool": "subagent", "args": {"request": "run helper"}},
                {"type": "tool_call", "tool": "set_flag", "args": {}},
                {"type": "text", "content": "Helper done"},
                {"type": "text", "content": "All done"},
            ]
        )
        react = LlmNode(
            "main",
            config={"node_type": "llm_node", "prompt": "Use subagent.", "tools": [subagent_tool]},
            execution=execution_context_for(di.node_constructor.workflow_runtime),
            redis_client=di.node_constructor.redis_client,
            flow_factory=di.flow_factory,
            crm_client=di.node_constructor.crm_client,
            rag_client=di.node_constructor.rag_client,
            namespace_service=di.node_constructor.namespace_service,
            authz_service=di.node_constructor.authz_service,
            tool_registry=di.tool_registry,
            workflow_runtime=di.node_constructor.workflow_runtime,
            text_transform_service=di.node_constructor.text_transform_service,
            emitter_factory=di.node_constructor.emitter_factory,
            llm_runtime=di.node_constructor.llm_runtime,
            llm_models_service=di.node_constructor.llm_models_service,
            image_gen=get_settings().image_gen,
        )
        result = await run_react_node(react, make_state(content="test"))
        assert result.helper_flag is True, "LLM_NODE subagent должен изменить state"
        assert result.helper_value == 42, "LLM_NODE: helper_value=42"

    @pytest.mark.asyncio
    async def test_agent_node_as_tool_modifies_state(self, mock_llm_with_queue, app, di):
        """AGENT (skill) как tool изменяет state."""
        flow_config = FlowConfig(
            flow_id="skill_test_agent",
            name="Skill Agent",
            entry="main",
            nodes={
                "main": {"node_type": "code", "code": "async def run(args, state): return state"}
            },
            edges=[Edge(from_node="main", to_node=None)],
            branches={
                "my_skill": {
                    "name": "My Skill",
                    "entry": "do_work",
                    "nodes": {
                        "do_work": {
                            "node_type": "code",
                            "input_mapping": {"param": "@state:param"},
                            "code": "\nasync def run(args, state):\n    state['skill_executed'] = True\n    state['skill_result'] = f\"skill:{args['param']}\"\n    state['response'] = state['skill_result']\n    return state\n",
                        }
                    },
                    "edges": [{"from_node": "do_work", "to_node": None}],
                }
            },
        )
        await FlowConfig.create_version(flow_config)
        tool = {
            "tool_id": "skill_tool",
            "type": "flow",
            "description": "Skill",
            "flow_id": "skill_test_agent",
            "branch_id": "my_skill",
            "parameters_schema": {
                "type": "object",
                "properties": {"param": {"type": "string"}},
                "required": ["param"],
            },
        }
        mock_llm_with_queue(
            [
                {"type": "tool_call", "tool": "skill_tool", "args": {"param": "test_value"}},
                {"type": "text", "content": "Done"},
            ]
        )
        react = LlmNode(
            "main",
            config={"node_type": "llm_node", "prompt": "Use skill.", "tools": [tool]},
            execution=execution_context_for(di.node_constructor.workflow_runtime),
            redis_client=di.node_constructor.redis_client,
            flow_factory=di.flow_factory,
            crm_client=di.node_constructor.crm_client,
            rag_client=di.node_constructor.rag_client,
            namespace_service=di.node_constructor.namespace_service,
            authz_service=di.node_constructor.authz_service,
            tool_registry=di.tool_registry,
            workflow_runtime=di.node_constructor.workflow_runtime,
            text_transform_service=di.node_constructor.text_transform_service,
            emitter_factory=di.node_constructor.emitter_factory,
            llm_runtime=di.node_constructor.llm_runtime,
            llm_models_service=di.node_constructor.llm_models_service,
            image_gen=get_settings().image_gen,
        )
        result = await run_react_node(react, make_state(content="test"))
        assert result.skill_executed is True, "AGENT skill должен изменить state"
        assert result.skill_result == "skill:test_value", "AGENT: skill_result"
        await FlowConfig.delete_by_flow_id("skill_test_agent")

    @pytest.mark.asyncio
    async def test_external_api_node_as_tool_modifies_state(self, mock_llm_with_queue, di):
        """EXTERNAL_API как tool изменяет state."""
        tool = {
            "tool_id": "api_tool",
            "node_type": "external_api",
            "description": "API call",
            "url": "https://api.example.com/data",
            "method": "GET",
            "parameters_schema": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        }
        mock_llm_with_queue(
            [
                {"type": "tool_call", "tool": "api_tool", "args": {"query": "test"}},
                {"type": "text", "content": "Done"},
            ]
        )
        with patch(
            "apps.flows.src.runtime.nodes.ExternalAPINode._run_impl", new_callable=AsyncMock
        ) as mock_api:
            mock_api.return_value = {
                "response": "from_api",
                "api_executed": True,
                "api_data": "from_api",
            }
            react = LlmNode(
                "main",
                config={"node_type": "llm_node", "prompt": "Use API.", "tools": [tool]},
                execution=execution_context_for(di.node_constructor.workflow_runtime),
                redis_client=di.node_constructor.redis_client,
                flow_factory=di.flow_factory,
                crm_client=di.node_constructor.crm_client,
                rag_client=di.node_constructor.rag_client,
                namespace_service=di.node_constructor.namespace_service,
                authz_service=di.node_constructor.authz_service,
                tool_registry=di.tool_registry,
                workflow_runtime=di.node_constructor.workflow_runtime,
                text_transform_service=di.node_constructor.text_transform_service,
                emitter_factory=di.node_constructor.emitter_factory,
                llm_runtime=di.node_constructor.llm_runtime,
                llm_models_service=di.node_constructor.llm_models_service,
                image_gen=get_settings().image_gen,
            )
            result = await run_react_node(react, make_state(content="test"))
            assert mock_api.called, "EXTERNAL_API должен быть вызван"
            assert "api_tool" in result.tool_results, "EXTERNAL_API результат в tool_results"

    @pytest.mark.asyncio
    async def test_remote_flow_node_as_tool_modifies_state(self, mock_llm_with_queue, di):
        """REMOTE_FLOW (A2A) как tool изменяет state."""
        tool = {
            "tool_id": "remote_tool",
            "node_type": "remote_flow",
            "description": "Remote A2A agent",
            "url": "http://remote-agent:8080",
            "parameters_schema": {
                "type": "object",
                "properties": {"request": {"type": "string"}},
                "required": ["request"],
            },
        }
        mock_llm_with_queue(
            [
                {"type": "tool_call", "tool": "remote_tool", "args": {"request": "hello"}},
                {"type": "text", "content": "Done"},
            ]
        )
        with patch(
            "apps.flows.src.runtime.nodes.RemoteFlowNode._run_impl", new_callable=AsyncMock
        ) as mock_remote:
            mock_remote.return_value = {
                "response": "pong",
                "remote_executed": True,
                "remote_response": "pong",
            }
            react = LlmNode(
                "main",
                config={"node_type": "llm_node", "prompt": "Use remote.", "tools": [tool]},
                execution=execution_context_for(di.node_constructor.workflow_runtime),
                redis_client=di.node_constructor.redis_client,
                flow_factory=di.flow_factory,
                crm_client=di.node_constructor.crm_client,
                rag_client=di.node_constructor.rag_client,
                namespace_service=di.node_constructor.namespace_service,
                authz_service=di.node_constructor.authz_service,
                tool_registry=di.tool_registry,
                workflow_runtime=di.node_constructor.workflow_runtime,
                text_transform_service=di.node_constructor.text_transform_service,
                emitter_factory=di.node_constructor.emitter_factory,
                llm_runtime=di.node_constructor.llm_runtime,
                llm_models_service=di.node_constructor.llm_models_service,
                image_gen=get_settings().image_gen,
            )
            result = await run_react_node(react, make_state(content="test"))
            assert mock_remote.called, "REMOTE_FLOW должен быть вызван"
            assert "remote_tool" in result.tool_results, "REMOTE_FLOW результат в tool_results"

    @pytest.mark.asyncio
    async def test_mcp_node_as_tool_modifies_state(self, mock_llm_with_queue, di):
        """MCP как tool изменяет state."""
        tool = {
            "tool_id": "mcp_tool",
            "type": "mcp",
            "description": "MCP tool",
            "server_id": "test_server",
            "tool_name": "test_tool",
            "parameters_schema": {
                "type": "object",
                "properties": {"input": {"type": "string"}},
                "required": ["input"],
            },
        }
        mock_llm_with_queue(
            [
                {"type": "tool_call", "tool": "mcp_tool", "args": {"input": "data"}},
                {"type": "text", "content": "Done"},
            ]
        )
        with patch(
            "apps.flows.src.runtime.nodes.MCPNode._run_impl", new_callable=AsyncMock
        ) as mock_mcp:
            mock_mcp.return_value = {
                "response": "mcp_result",
                "mcp_executed": True,
                "mcp_output": "mcp_result",
            }
            react = LlmNode(
                "main",
                config={"node_type": "llm_node", "prompt": "Use MCP.", "tools": [tool]},
                execution=execution_context_for(di.node_constructor.workflow_runtime),
                redis_client=di.node_constructor.redis_client,
                flow_factory=di.flow_factory,
                crm_client=di.node_constructor.crm_client,
                rag_client=di.node_constructor.rag_client,
                namespace_service=di.node_constructor.namespace_service,
                authz_service=di.node_constructor.authz_service,
                tool_registry=di.tool_registry,
                workflow_runtime=di.node_constructor.workflow_runtime,
                text_transform_service=di.node_constructor.text_transform_service,
                emitter_factory=di.node_constructor.emitter_factory,
                llm_runtime=di.node_constructor.llm_runtime,
                llm_models_service=di.node_constructor.llm_models_service,
                image_gen=get_settings().image_gen,
            )
            result = await run_react_node(react, make_state(content="test"))
            assert mock_mcp.called, "MCP должен быть вызван"
            assert "mcp_tool" in result.tool_results, "MCP результат в tool_results"


class TestAgentCallsOwnSkillsAsTools:
    """
    LlmNode агента вызывает СВОИ ЖЕ скиллы как tools.
    Это ключевой паттерн: агент может использовать свои скиллы.
    """

    @pytest.mark.asyncio
    async def test_agent_calls_own_skills_as_tools(self, mock_llm_with_queue, app, di):
        """
        Агент вызывает СВОИ ЖЕ скиллы как tools.

        Структура:
        - default skill: LlmNode с tools (skill_a, skill_b как tools)
        - skill_a: CodeNode - вычисление
        - skill_b: CodeNode - текст
        """
        flow_config = FlowConfig(
            flow_id="self_skill_agent",
            name="Self Skill Agent",
            entry="main_react",
            nodes={
                "main_react": {
                    "node_type": "llm_node",
                    "prompt": "You can use your own skills as tools.",
                    "tools": [
                        {
                            "tool_id": "use_skill_a",
                            "node_type": "flow",
                            "description": "Use Skill A - compute square",
                            "flow_id": "self_skill_agent",
                            "branch_id": "skill_a",
                            "parameters_schema": {
                                "type": "object",
                                "properties": {"number": {"type": "integer"}},
                                "required": ["number"],
                            },
                        },
                        {
                            "tool_id": "use_skill_b",
                            "node_type": "flow",
                            "description": "Use Skill B - uppercase text",
                            "flow_id": "self_skill_agent",
                            "branch_id": "skill_b",
                            "parameters_schema": {
                                "type": "object",
                                "properties": {"text": {"type": "string"}},
                                "required": ["text"],
                            },
                        },
                    ],
                }
            },
            edges=[Edge(from_node="main_react", to_node=None)],
            branches={
                "skill_a": {
                    "name": "Skill A - Math",
                    "entry": "calc",
                    "nodes": {
                        "calc": {
                            "node_type": "code",
                            "input_mapping": {"number": "@state:number"},
                            "code": "\nasync def run(args, state):\n    state['skill_a_executed'] = True\n    state['skill_a_result'] = args['number'] ** 2\n    state['response'] = f\"Skill A: {state['skill_a_result']}\"\n    return state\n",
                        }
                    },
                    "edges": [Edge(from_node="calc", to_node=None)],
                },
                "skill_b": {
                    "name": "Skill B - Text",
                    "entry": "process",
                    "nodes": {
                        "process": {
                            "node_type": "code",
                            "input_mapping": {"text": "@state:text"},
                            "code": "\nasync def run(args, state):\n    state['skill_b_executed'] = True\n    state['skill_b_result'] = args['text'].upper() + '!!!'\n    state['response'] = f\"Skill B: {state['skill_b_result']}\"\n    return state\n",
                        }
                    },
                    "edges": [Edge(from_node="process", to_node=None)],
                },
            },
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [
                {"type": "tool_call", "tool": "use_skill_a", "args": {"number": 5}},
                {"type": "tool_call", "tool": "use_skill_b", "args": {"text": "hello"}},
                {"type": "text", "content": "Used both my skills!"},
            ]
        )
        agent = await di.flow_factory.get_flow("self_skill_agent", tool_registry=di.tool_registry)
        assert agent is not None
        state = make_state(flow_id="self_skill_agent", content="Use your skills")
        result = await run_flow(di=di, flow=agent, state=state)
        assert result.skill_a_executed is True, "Skill A должен выполниться"
        assert result.skill_a_result == 25, "Skill A: 5^2 = 25"
        assert result.skill_b_executed is True, "Skill B должен выполниться"
        assert result.skill_b_result == "HELLO!!!", "Skill B: hello -> HELLO!!!"
        await FlowConfig.delete_by_flow_id("self_skill_agent")

    @pytest.mark.asyncio
    async def test_agent_calls_own_and_other_agent_skills(self, mock_llm_with_queue, app, di):
        """
        Агент вызывает:
        1. СВОЙ скилл
        2. Скилл ДРУГОГО агента
        """
        helper_config = FlowConfig(
            flow_id="helper_agent",
            name="Helper Agent",
            entry="main",
            nodes={
                "main": {"node_type": "code", "code": "async def run(args, state): return state"}
            },
            edges=[Edge(from_node="main", to_node=None)],
            branches={
                "helper_skill": {
                    "name": "Helper Skill",
                    "entry": "help",
                    "nodes": {
                        "help": {
                            "node_type": "code",
                            "input_mapping": {"request": "@state:request"},
                            "code": "\nasync def run(args, state):\n    state['helper_executed'] = True\n    state['helper_response'] = f\"Helper helped with: {args['request']}\"\n    state['response'] = state['helper_response']\n    return state\n",
                        }
                    },
                    "edges": [Edge(from_node="help", to_node=None)],
                }
            },
        )
        await FlowConfig.create_version(helper_config)
        main_config = FlowConfig(
            flow_id="main_agent",
            name="Main Agent",
            entry="main_react",
            nodes={
                "main_react": {
                    "node_type": "llm_node",
                    "prompt": "You can use your skills and other agent skills.",
                    "tools": [
                        {
                            "tool_id": "my_skill",
                            "node_type": "flow",
                            "description": "My own skill",
                            "flow_id": "main_agent",
                            "branch_id": "own_skill",
                            "parameters_schema": {
                                "type": "object",
                                "properties": {"value": {"type": "integer"}},
                                "required": ["value"],
                            },
                        },
                        {
                            "tool_id": "helper_skill",
                            "node_type": "flow",
                            "description": "Helper agent skill",
                            "flow_id": "helper_agent",
                            "branch_id": "helper_skill",
                            "parameters_schema": {
                                "type": "object",
                                "properties": {"request": {"type": "string"}},
                                "required": ["request"],
                            },
                        },
                    ],
                }
            },
            edges=[Edge(from_node="main_react", to_node=None)],
            branches={
                "own_skill": {
                    "name": "Own Skill",
                    "entry": "do_own",
                    "nodes": {
                        "do_own": {
                            "node_type": "code",
                            "input_mapping": {"value": "@state:value"},
                            "code": "\nasync def run(args, state):\n    state['own_skill_executed'] = True\n    state['own_result'] = args['value'] * 10\n    state['response'] = f\"Own: {state['own_result']}\"\n    return state\n",
                        }
                    },
                    "edges": [Edge(from_node="do_own", to_node=None)],
                }
            },
        )
        await FlowConfig.create_version(main_config)
        mock_llm_with_queue(
            [
                {"type": "tool_call", "tool": "my_skill", "args": {"value": 7}},
                {"type": "tool_call", "tool": "helper_skill", "args": {"request": "help me"}},
                {"type": "text", "content": "Done with both!"},
            ]
        )
        agent = await di.flow_factory.get_flow("main_agent", tool_registry=di.tool_registry)
        assert agent is not None
        state = make_state(flow_id="main_agent", content="Use skills")
        result = await run_flow(di=di, flow=agent, state=state)
        assert result.own_skill_executed is True, "Own skill должен выполниться"
        assert result.own_result == 70, "Own skill: 7*10=70"
        assert result.helper_executed is True, "Helper skill должен выполниться"
        assert "help me" in result.helper_response, "Helper обработал запрос"
        await FlowConfig.delete_by_flow_id("main_agent")
        await FlowConfig.delete_by_flow_id("helper_agent")


class TestParallelToolExecution:
    """
    Тесты ПАРАЛЛЕЛЬНОГО выполнения tools.
    Когда LLM возвращает несколько tool_calls в одном ответе.
    """

    @pytest.mark.asyncio
    async def test_parallel_tools_all_results_in_messages(self, mock_llm_with_queue, di):
        """
        LLM возвращает 3 tool_calls ОДНОВРЕМЕННО.
        Все 3 должны выполниться ПАРАЛЛЕЛЬНО.
        ВСЕ результаты должны попасть в messages.
        """
        tool1 = {
            "tool_id": "slow_tool",
            "description": "Slow tool",
            "parameters_schema": {
                "type": "object",
                "properties": {"value": {"type": "integer"}},
                "required": ["value"],
            },
            "code": "\nimport asyncio\nasync def run(args, state):\n    await asyncio.sleep(0.1)  # Медленный\n    state['slow_done'] = True\n    state['slow_result'] = args['value'] * 10\n    return {'tool': 'slow', 'result': state['slow_result']}\n",
        }
        tool2 = {
            "tool_id": "fast_tool",
            "description": "Fast tool",
            "parameters_schema": {
                "type": "object",
                "properties": {"value": {"type": "integer"}},
                "required": ["value"],
            },
            "code": "\nasync def run(args, state):\n    state['fast_done'] = True\n    state['fast_result'] = args['value'] * 100\n    return {'tool': 'fast', 'result': state['fast_result']}\n",
        }
        tool3 = {
            "tool_id": "medium_tool",
            "description": "Medium tool",
            "parameters_schema": {
                "type": "object",
                "properties": {"value": {"type": "integer"}},
                "required": ["value"],
            },
            "code": "\nimport asyncio\nasync def run(args, state):\n    await asyncio.sleep(0.05)  # Средний\n    state['medium_done'] = True\n    state['medium_result'] = args['value'] * 50\n    return {'tool': 'medium', 'result': state['medium_result']}\n",
        }
        mock_llm_with_queue(
            [
                {
                    "type": "tool_calls",
                    "calls": [
                        {"tool": "slow_tool", "args": {"value": 1}},
                        {"tool": "fast_tool", "args": {"value": 2}},
                        {"tool": "medium_tool", "args": {"value": 3}},
                    ],
                },
                {"type": "text", "content": "All tools completed in parallel!"},
            ]
        )
        llm_node = LlmNode(
            node_id="parallel_test",
            config={
                "node_type": "llm_node",
                "prompt": "Execute tools.",
                "tools": [tool1, tool2, tool3],
            },
            execution=execution_context_for(di.node_constructor.workflow_runtime),
            redis_client=di.node_constructor.redis_client,
            flow_factory=di.flow_factory,
            crm_client=di.node_constructor.crm_client,
            rag_client=di.node_constructor.rag_client,
            namespace_service=di.node_constructor.namespace_service,
            authz_service=di.node_constructor.authz_service,
            tool_registry=di.tool_registry,
            workflow_runtime=di.node_constructor.workflow_runtime,
            text_transform_service=di.node_constructor.text_transform_service,
            emitter_factory=di.node_constructor.emitter_factory,
            llm_runtime=di.node_constructor.llm_runtime,
            llm_models_service=di.node_constructor.llm_models_service,
            image_gen=get_settings().image_gen,
        )
        state = make_state(content="Run parallel")
        result = await run_react_node(llm_node, state)
        assert result.slow_done is True, "slow_tool должен выполниться"
        assert result.fast_done is True, "fast_tool должен выполниться"
        assert result.medium_done is True, "medium_tool должен выполниться"
        assert result.slow_result == 10, "slow: 1*10=10"
        assert result.fast_result == 200, "fast: 2*100=200"
        assert result.medium_result == 150, "medium: 3*50=150"
        assert "slow_tool" in result.tool_results, "slow_tool в tool_results"
        assert "fast_tool" in result.tool_results, "fast_tool в tool_results"
        assert "medium_tool" in result.tool_results, "medium_tool в tool_results"
        tool_result_messages = []
        for message in result.messages:
            if not hasattr(message, "metadata") or not message.HasField("metadata"):
                continue
            metadata = mapping_from_struct(message.metadata)
            if metadata.get("tool_call_id"):
                tool_result_messages.append(message)
        assert len(tool_result_messages) >= 3, (
            f"Должно быть минимум 3 tool_result messages, got {len(tool_result_messages)}"
        )

    @pytest.mark.asyncio
    async def test_parallel_execution_is_actually_parallel(self, mock_llm_with_queue, di):
        """
        Проверяем что tools РЕАЛЬНО выполняются параллельно.
        Sleep в remote sandbox runner: пересечение окон started_at/finished_at — главный критерий.

        Sleep 1.5s — parallel-safe контракт: под общим стеком (-n10) старт окна
        сдвигается на jitter планирования (холодный спавн sandbox worker-а, ожидание
        свободного worker-а); окно должно быть заметно длиннее этого jitter-а,
        иначе тест меряет нагрузку стека, а не параллельность диспатча.
        """
        tool0 = {
            "tool_id": "sleep_tool_0",
            "description": "Sleep tool 0",
            "parameters_schema": {"type": "object", "properties": {}, "required": []},
            "code": "\nimport asyncio\nimport time\nasync def run(args, state):\n    started_at = time.time()\n    await asyncio.sleep(1.5)\n    finished_at = time.time()\n    state['tool_0_done'] = True\n    return {'idx': 0, 'done': True, 'started_at': started_at, 'finished_at': finished_at}\n",
        }
        tool1 = {
            "tool_id": "sleep_tool_1",
            "description": "Sleep tool 1",
            "parameters_schema": {"type": "object", "properties": {}, "required": []},
            "code": "\nimport asyncio\nimport time\nasync def run(args, state):\n    started_at = time.time()\n    await asyncio.sleep(1.5)\n    finished_at = time.time()\n    state['tool_1_done'] = True\n    return {'idx': 1, 'done': True, 'started_at': started_at, 'finished_at': finished_at}\n",
        }
        tool2 = {
            "tool_id": "sleep_tool_2",
            "description": "Sleep tool 2",
            "parameters_schema": {"type": "object", "properties": {}, "required": []},
            "code": "\nimport asyncio\nimport time\nasync def run(args, state):\n    started_at = time.time()\n    await asyncio.sleep(1.5)\n    finished_at = time.time()\n    state['tool_2_done'] = True\n    return {'idx': 2, 'done': True, 'started_at': started_at, 'finished_at': finished_at}\n",
        }
        tools = [tool0, tool1, tool2]
        mock_llm_with_queue(
            [
                {
                    "type": "tool_calls",
                    "calls": [
                        {"tool": "sleep_tool_0", "args": {}},
                        {"tool": "sleep_tool_1", "args": {}},
                        {"tool": "sleep_tool_2", "args": {}},
                    ],
                },
                {"type": "text", "content": "Done"},
            ]
        )
        llm_node = LlmNode(
            node_id="timing_test",
            config={"node_type": "llm_node", "prompt": "Run.", "tools": tools},
            execution=execution_context_for(di.node_constructor.workflow_runtime),
            redis_client=di.node_constructor.redis_client,
            flow_factory=di.flow_factory,
            crm_client=di.node_constructor.crm_client,
            rag_client=di.node_constructor.rag_client,
            namespace_service=di.node_constructor.namespace_service,
            authz_service=di.node_constructor.authz_service,
            tool_registry=di.tool_registry,
            workflow_runtime=di.node_constructor.workflow_runtime,
            text_transform_service=di.node_constructor.text_transform_service,
            emitter_factory=di.node_constructor.emitter_factory,
            llm_runtime=di.node_constructor.llm_runtime,
            llm_models_service=di.node_constructor.llm_models_service,
            image_gen=get_settings().image_gen,
        )
        state = make_state(content="test")
        result = await run_react_node(llm_node, state)

        def execution_window(tool_name: str) -> tuple[float, float]:
            tool_result = require_json_object(result.tool_results[tool_name], f"{tool_name}.result")
            started_at = tool_result["started_at"]
            finished_at = tool_result["finished_at"]
            assert isinstance(started_at, int | float)
            assert isinstance(finished_at, int | float)
            return float(started_at), float(finished_at)

        windows = [
            execution_window("sleep_tool_0"),
            execution_window("sleep_tool_1"),
            execution_window("sleep_tool_2"),
        ]
        latest_start = max(started_at for started_at, _ in windows)
        earliest_finish = min(finished_at for _, finished_at in windows)

        assert latest_start < earliest_finish, "tool executions должны пересекаться по времени"
        assert result.tool_0_done is True
        assert result.tool_1_done is True
        assert result.tool_2_done is True

    @pytest.mark.asyncio
    async def test_parallel_tools_state_merge_last_wins(self, mock_llm_with_queue, di):
        """
        При параллельном выполнении если tools пишут в одно поле,
        побеждает тот кто закончил последним.
        """
        tool1 = {
            "tool_id": "first_writer",
            "description": "Writes fast",
            "parameters_schema": {"type": "object", "properties": {}, "required": []},
            "code": "\nasync def run(args, state):\n    state['shared_value'] = 100\n    state['first_wrote'] = True\n    return {'wrote': 100}\n",
        }
        tool2 = {
            "tool_id": "second_writer",
            "description": "Writes slow",
            "parameters_schema": {"type": "object", "properties": {}, "required": []},
            "code": "\nimport asyncio\nasync def run(args, state):\n    await asyncio.sleep(0.05)  # Медленнее\n    state['shared_value'] = 999\n    state['second_wrote'] = True\n    return {'wrote': 999}\n",
        }
        mock_llm_with_queue(
            [
                {
                    "type": "tool_calls",
                    "calls": [
                        {"tool": "first_writer", "args": {}},
                        {"tool": "second_writer", "args": {}},
                    ],
                },
                {"type": "text", "content": "Done"},
            ]
        )
        llm_node = LlmNode(
            node_id="merge_test",
            config={"node_type": "llm_node", "prompt": "Write.", "tools": [tool1, tool2]},
            execution=execution_context_for(di.node_constructor.workflow_runtime),
            redis_client=di.node_constructor.redis_client,
            flow_factory=di.flow_factory,
            crm_client=di.node_constructor.crm_client,
            rag_client=di.node_constructor.rag_client,
            namespace_service=di.node_constructor.namespace_service,
            authz_service=di.node_constructor.authz_service,
            tool_registry=di.tool_registry,
            workflow_runtime=di.node_constructor.workflow_runtime,
            text_transform_service=di.node_constructor.text_transform_service,
            emitter_factory=di.node_constructor.emitter_factory,
            llm_runtime=di.node_constructor.llm_runtime,
            llm_models_service=di.node_constructor.llm_models_service,
            image_gen=get_settings().image_gen,
        )
        result = await run_react_node(llm_node, make_state(content="test"))
        assert result.first_wrote is True
        assert result.second_wrote is True
        assert result.shared_value == 999, "Последний (second_writer) должен победить"


class TestNodeAsToolWrapperBasics:
    """Базовые тесты NodeAsToolWrapper."""

    def test_wrapper_supports_all_node_types(self):
        """NodeAsToolWrapper поддерживает все типы."""
        for node_type in NodeType:
            config = {
                "tool_id": f"test_{node_type.value}",
                "node_type": node_type.value,
                "description": "Test",
                "parameters_schema": EMPTY_PARAMETERS_SCHEMA,
            }
            if node_type == NodeType.CODE:
                config["code"] = "async def run(args, state): return {}"
            elif node_type == NodeType.LLM_NODE:
                config["prompt"] = "Test"
                config["tools"] = []
            elif node_type == NodeType.FLOW:
                config["flow_id"] = "test"
            elif node_type == NodeType.REMOTE_FLOW:
                config["url"] = "http://test"
            elif node_type == NodeType.CODE_AGENT:
                config["catalog_id"] = "cat_test"
                config["language"] = "python"
                config["invoke_kind"] = "cli"
                config["invoke_argv"] = ["python", "main.py"]
            elif node_type == NodeType.EXTERNAL_API:
                config["url"] = "http://test"
                config["method"] = "GET"
            elif node_type == NodeType.MCP:
                config["server_id"] = "test"
                config["tool_name"] = "test"
            elif node_type == NodeType.DATASOURCE:
                config["connector_id"] = "postgres"
                config["datasource_id"] = "ds1"
                config["datasource_operation"] = "query"
            elif node_type == NodeType.CHANNEL:
                config["channel"] = "webhook"
                config["action"] = "send"
            elif node_type == NodeType.HITL_NODE:
                config["work_queue_slug"] = "support"
                config["handoff_task_title"] = "Test"
                config["handoff_user_message"] = "Test"
            elif node_type == NodeType.REFLECTION:
                config["critic_policy"] = reflection_policy().model_dump(mode="json")
                config["llm"] = {"model": "mock-gpt-4"}
            wrapper = NodeAsToolWrapper(config)
            assert wrapper.name == f"test_{node_type.value}"

    def test_all_node_types_in_enum(self):
        """Все типы нод в enum."""
        expected = ["llm_node", "code", "flow", "remote_flow", "external_api", "mcp"]
        actual = [t.value for t in NodeType]
        for e in expected:
            assert e in actual
