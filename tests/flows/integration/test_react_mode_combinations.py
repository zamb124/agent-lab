"""
СТРОГИЕ тесты комбинаций режимов LlmNode.

Проверяют ВСЕ возможные комбинации reason/exit tools и loop modes:
1. AUTO режим без reason - текст завершает
2. AUTO режим с reason - reason → текст завершает
3. EXPLICIT режим с exit - только exit tool завершает
4. EXPLICIT режим с reason + exit - reason → exit завершает
5. Кастомные reason/exit tools работают корректно

ПРАВИЛО: Мок только LLM. Tools, state, flow - реальные.
"""
import time

from a2a.types import TaskArtifactUpdateEvent

from apps.flows.src.models import FlowConfig, ReactLoopMode
from apps.flows.src.models.enums import ReactToolRole
from apps.flows.src.models.node_config import NodeConfig, NodeLLMConfig, ReactConfig
from apps.flows.src.runtime.flow import Flow
from apps.flows.src.runtime.runners.llm_runner import LlmNodeRunner
from apps.flows.src.state import ExecutionState
from apps.flows.src.tools.code_tool import CodeTool
from core.config import get_settings
from core.types import JsonObject
from tests.flows.durable_runtime_harness import ensure_workflow_started, run_flow, workflow_state

EMPTY_PARAMETERS_SCHEMA: JsonObject = {"type": "object", "properties": {}, "required": []}

INLINE_CALCULATOR = {
    "tool_id": "calculator",
    "description": "Вычисляет математические выражения",
    "parameters_schema": {
        "type": "object",
        "properties": {"expression": {"type": "string"}},
        "required": ["expression"],
    },
    "code": "async def execute(args: dict, state: dict = None):\n    import ast\n    import operator\n    expr = args.get('expression', '0')\n    ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}\n    def _eval(node):\n        if isinstance(node, ast.Expression): return _eval(node.body)\n        if isinstance(node, ast.Constant): return node.value\n        if isinstance(node, ast.BinOp): return ops[type(node.op)](_eval(node.left), _eval(node.right))\n        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub): return -_eval(node.operand)\n        raise ValueError(f\"Unsupported: {type(node)}\")\n    return str(_eval(ast.parse(expr, mode='eval')))\n",
}
INLINE_FINISH = {
    "tool_id": "finish",
    "description": "Завершает агента и возвращает финальный ответ",
    "parameters_schema": {
        "type": "object",
        "properties": {"answer": {"type": "string"}},
        "required": ["answer"],
    },
    "code": "async def execute(args: dict, state: dict = None):\n    return args.get('answer', '')",
    "react_role": "exit",
}
INLINE_REASON = {
    "tool_id": "reason",
    "description": "Инструмент для рассуждения. Используй для анализа ситуации.",
    "parameters_schema": {
        "type": "object",
        "properties": {
            "observation": {"type": "string", "description": "Что ты наблюдаешь"},
            "analysis": {"type": "string", "description": "Анализ ситуации"},
            "plan": {"type": "string", "description": "План действий"},
            "next_action": {"type": "string", "description": "Следующее действие"},
        },
        "required": ["observation", "analysis", "plan", "next_action"],
    },
    "code": 'async def execute(args: dict, state: dict = None):\n    if state is not None:\n        if "reasoning_history" not in state:\n            state["reasoning_history"] = []\n        state["reasoning_history"].append({\n            "observation": args.get("observation", ""),\n            "analysis": args.get("analysis", ""),\n            "plan": args.get("plan", ""),\n            "next_action": args.get("next_action", "")\n        })\n    return f"Reasoning recorded: {args.get(\'next_action\', \'\')}"\n',
    "react_role": "reason",
}
INLINE_CUSTOM_THINK = {
    "tool_id": "think_step",
    "description": "Кастомный инструмент рассуждений",
    "parameters_schema": {
        "type": "object",
        "properties": {"thought": {"type": "string"}},
        "required": ["thought"],
    },
    "code": 'async def execute(args: dict, state: dict = None):\n    if state is not None:\n        if "reasoning_history" not in state:\n            state["reasoning_history"] = []\n        state["reasoning_history"].append({"thought": args.get("thought", "")})\n    return f"Thought: {args.get(\'thought\', \'\')}"\n',
    "react_role": "reason",
}
INLINE_CUSTOM_COMPLETE = {
    "tool_id": "complete",
    "description": "Кастомный завершающий инструмент",
    "parameters_schema": {
        "type": "object",
        "properties": {"result": {"type": "string"}},
        "required": ["result"],
    },
    "code": "async def execute(args: dict, state: dict = None):\n    return args.get('result', 'done')",
    "react_role": "exit",
}


async def run_flow_state(flow: Flow | None, state: ExecutionState) -> ExecutionState:
    assert flow is not None
    return await run_flow(di=flow.di, flow=flow, state=state)


def make_flow_state(flow_id: str, content: str | None = None) -> ExecutionState:
    return workflow_state(
        flow_id=flow_id,
        unique_id=f"{flow_id}-{time.time_ns()}",
        content=content,
    )


class TestAutoModeWithoutReason:
    """
    AUTO режим БЕЗ reason tool.
    Агент завершается когда LLM возвращает текст без tool_calls.
    """

    async def test_text_response_exits_immediately(self, app, unique_id, mock_llm_with_queue, di):
        """Текстовый ответ сразу завершает агента."""
        flow_id = f"auto_no_reason_text_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Auto No Reason Text",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Ты помощник. Отвечай на вопросы.",
                    "tools": [INLINE_CALCULATOR],
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue([{"type": "text", "content": "Привет! Я готов помочь."}])
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="Привет",
        )
        result = await run_flow_state(flow, state)
        assert result["response"] == "Привет! Я готов помочь."
        assert not result.reasoning_history
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_tool_then_text_exits(self, app, unique_id, mock_llm_with_queue, di):
        """Tool call → результат → текст = завершение."""
        flow_id = f"auto_no_reason_tool_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Auto No Reason Tool",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Используй калькулятор для вычислений.",
                    "tools": [INLINE_CALCULATOR],
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [
                {"type": "tool_call", "tool": "calculator", "args": {"expression": "7+3"}},
                {"type": "text", "content": "Результат: 10"},
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="7+3?",
        )
        result = await run_flow_state(flow, state)
        assert "10" in result["response"]
        assert not result.reasoning_history
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_multiple_tools_then_text_exits(self, app, unique_id, mock_llm_with_queue, di):
        """Несколько tool calls → текст = завершение."""
        flow_id = f"auto_no_reason_multi_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Auto No Reason Multi",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Используй калькулятор.",
                    "tools": [INLINE_CALCULATOR],
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [
                {"type": "tool_call", "tool": "calculator", "args": {"expression": "2+2"}},
                {"type": "tool_call", "tool": "calculator", "args": {"expression": "4*3"}},
                {"type": "text", "content": "2+2=4, 4*3=12"},
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="Посчитай 2+2 и 4*3",
        )
        result = await run_flow_state(flow, state)
        assert "12" in result["response"]
        await FlowConfig.delete_by_flow_id(flow_id)


class TestAutoModeWithReason:
    """
    AUTO режим С reason tool.
    Агент может использовать reason для рассуждений, завершается при текстовом ответе.
    """

    async def test_reason_then_text_exits(self, app, unique_id, mock_llm_with_queue, di):
        """Reason → текст = завершение + reasoning сохранен."""
        flow_id = f"auto_reason_text_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Auto Reason Text",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Используй reason для анализа, потом отвечай.",
                    "tools": [INLINE_REASON, INLINE_CALCULATOR],
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [
                {
                    "type": "tool_call",
                    "tool": "reason",
                    "args": {
                        "observation": "Пользователь спрашивает про вычисление",
                        "analysis": "Нужно использовать калькулятор",
                        "plan": "Вычислю и отвечу",
                        "next_action": "Вызову calculator",
                    },
                },
                {"type": "tool_call", "tool": "calculator", "args": {"expression": "5+5"}},
                {"type": "text", "content": "5+5 = 10"},
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="Сколько 5+5?",
        )
        result = await run_flow_state(flow, state)
        assert "10" in result["response"]
        assert result.reasoning_history
        assert len(result.reasoning_history) == 1
        assert (
            result.reasoning_history[0]["observation"] == "Пользователь спрашивает про вычисление"
        )
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_multiple_reasons_then_text_exits(self, app, unique_id, mock_llm_with_queue, di):
        """Несколько reason → текст = завершение + все reasoning сохранены."""
        flow_id = f"auto_multi_reason_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Auto Multi Reason",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Рассуждай поэтапно.",
                    "tools": [INLINE_REASON, INLINE_CALCULATOR],
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [
                {
                    "type": "tool_call",
                    "tool": "reason",
                    "args": {
                        "observation": "Первое наблюдение",
                        "analysis": "Первый анализ",
                        "plan": "Первый план",
                        "next_action": "Посчитать",
                    },
                },
                {"type": "tool_call", "tool": "calculator", "args": {"expression": "10+10"}},
                {
                    "type": "tool_call",
                    "tool": "reason",
                    "args": {
                        "observation": "Получил 20",
                        "analysis": "Результат правильный",
                        "plan": "Вернуть ответ",
                        "next_action": "Ответить пользователю",
                    },
                },
                {"type": "text", "content": "10+10 = 20"},
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="10+10?",
        )
        result = await run_flow_state(flow, state)
        assert "20" in result["response"]
        assert result.reasoning_history
        assert len(result.reasoning_history) == 2
        assert result.reasoning_history[0]["observation"] == "Первое наблюдение"
        assert result.reasoning_history[1]["observation"] == "Получил 20"
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_reason_only_then_text_exits(self, app, unique_id, mock_llm_with_queue, di):
        """Reason без других tools → текст = завершение."""
        flow_id = f"auto_reason_only_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Auto Reason Only",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Рассуждай и отвечай.",
                    "tools": [INLINE_REASON],
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [
                {
                    "type": "tool_call",
                    "tool": "reason",
                    "args": {
                        "observation": "Простой вопрос",
                        "analysis": "Могу ответить сразу",
                        "plan": "Ответить",
                        "next_action": "Дать ответ",
                    },
                },
                {"type": "text", "content": "Ответ на вопрос"},
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="Вопрос",
        )
        result = await run_flow_state(flow, state)
        assert result["response"] == "Ответ на вопрос"
        assert result.reasoning_history
        assert len(result.reasoning_history) == 1
        await FlowConfig.delete_by_flow_id(flow_id)


class TestExplicitModeWithExitOnly:
    """
    EXPLICIT режим ТОЛЬКО с exit tool (без reason).
    Агент завершается ТОЛЬКО при вызове exit tool.
    """

    async def test_exit_tool_exits(self, app, unique_id, mock_llm_with_queue, di):
        """Exit tool сразу завершает агента."""
        flow_id = f"explicit_exit_only_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Explicit Exit Only",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Отвечай через finish.",
                    "tools": [INLINE_FINISH, INLINE_CALCULATOR],
                    "react": {"loop_mode": "explicit", "exit_tool": "finish"},
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [{"type": "tool_call", "tool": "finish", "args": {"answer": "Готово!"}}]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="Сделай",
        )
        result = await run_flow_state(flow, state)
        assert result["response"] == "Готово!"
        assert not result.reasoning_history
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_tool_then_exit_exits(self, app, unique_id, mock_llm_with_queue, di):
        """Tool → exit = завершение с результатом."""
        flow_id = f"explicit_tool_exit_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Explicit Tool Exit",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Вычисли и ответь через finish.",
                    "tools": [INLINE_CALCULATOR, INLINE_FINISH],
                    "react": {"loop_mode": "explicit", "exit_tool": "finish"},
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [
                {"type": "tool_call", "tool": "calculator", "args": {"expression": "8*8"}},
                {"type": "tool_call", "tool": "finish", "args": {"answer": "8*8 = 64"}},
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="8*8?",
        )
        result = await run_flow_state(flow, state)
        assert "64" in result["response"]
        assert not result.reasoning_history
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_text_without_exit_adds_reminder(self, app, unique_id, mock_llm_with_queue, di):
        """Текст без exit → reminder → exit = завершение."""
        flow_id = f"explicit_text_reminder_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Explicit Text Reminder",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Отвечай только через finish.",
                    "tools": [INLINE_FINISH],
                    "react": {"loop_mode": "explicit", "exit_tool": "finish", "strict": True},
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [
                {"type": "text", "content": "Неправильный текст"},
                {"type": "tool_call", "tool": "finish", "args": {"answer": "Теперь правильно!"}},
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="test",
        )
        result = await run_flow_state(flow, state)
        assert result["response"] == "Теперь правильно!"
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_multiple_tools_then_exit(self, app, unique_id, mock_llm_with_queue, di):
        """Несколько tools → exit = завершение."""
        flow_id = f"explicit_multi_tool_exit_{unique_id}"
        step1 = {
            "tool_id": "step1",
            "description": "Шаг 1",
            "parameters_schema": EMPTY_PARAMETERS_SCHEMA,
            "code": "async def run(args, state): return 'step1_done'",
        }
        step2 = {
            "tool_id": "step2",
            "description": "Шаг 2",
            "parameters_schema": EMPTY_PARAMETERS_SCHEMA,
            "code": "async def run(args, state): return 'step2_done'",
        }
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Explicit Multi Tool Exit",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Выполни шаги и заверши.",
                    "tools": [step1, step2, INLINE_FINISH],
                    "react": {"loop_mode": "explicit", "exit_tool": "finish"},
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [
                {"type": "tool_call", "tool": "step1", "args": {}},
                {"type": "tool_call", "tool": "step2", "args": {}},
                {"type": "tool_call", "tool": "finish", "args": {"answer": "Оба шага выполнены"}},
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="Выполни",
        )
        result = await run_flow_state(flow, state)
        assert "выполнены" in result["response"]
        await FlowConfig.delete_by_flow_id(flow_id)


class TestExplicitModeWithReasonAndExit:
    """
    EXPLICIT режим С reason И exit tools.
    Агент рассуждает через reason, завершается ТОЛЬКО через exit.
    """

    async def test_reason_then_exit_exits(self, app, unique_id, mock_llm_with_queue, di):
        """Reason → exit = завершение + reasoning сохранен."""
        flow_id = f"explicit_reason_exit_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Explicit Reason Exit",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Рассуждай через reason, отвечай через finish.",
                    "tools": [INLINE_REASON, INLINE_FINISH],
                    "react": {"loop_mode": "explicit", "exit_tool": "finish"},
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [
                {
                    "type": "tool_call",
                    "tool": "reason",
                    "args": {
                        "observation": "Нужно ответить",
                        "analysis": "Простой запрос",
                        "plan": "Ответить сразу",
                        "next_action": "finish",
                    },
                },
                {"type": "tool_call", "tool": "finish", "args": {"answer": "Готово!"}},
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="Сделай",
        )
        result = await run_flow_state(flow, state)
        assert result["response"] == "Готово!"
        assert result.reasoning_history
        assert len(result.reasoning_history) == 1
        assert result.reasoning_history[0]["observation"] == "Нужно ответить"
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_reason_tool_then_exit_exits(self, app, unique_id, mock_llm_with_queue, di):
        """Reason → tool → reason → exit = завершение + все reasoning."""
        flow_id = f"explicit_reason_tool_exit_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Explicit Reason Tool Exit",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Рассуждай, используй калькулятор, завершай через finish.",
                    "tools": [INLINE_REASON, INLINE_CALCULATOR, INLINE_FINISH],
                    "react": {"loop_mode": "explicit", "exit_tool": "finish"},
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [
                {
                    "type": "tool_call",
                    "tool": "reason",
                    "args": {
                        "observation": "Нужно вычислить",
                        "analysis": "Использую калькулятор",
                        "plan": "Посчитать и вернуть",
                        "next_action": "calculator",
                    },
                },
                {"type": "tool_call", "tool": "calculator", "args": {"expression": "15-5"}},
                {
                    "type": "tool_call",
                    "tool": "reason",
                    "args": {
                        "observation": "Получил 10",
                        "analysis": "Результат верный",
                        "plan": "Завершить",
                        "next_action": "finish",
                    },
                },
                {"type": "tool_call", "tool": "finish", "args": {"answer": "15-5 = 10"}},
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        context_id = f"reason-exit-{unique_id}"
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=context_id,
            user_id=f"test-user-{unique_id}",
            session_id=f"{flow_id}:{context_id}",
            content="15-5?",
        )
        result = await run_flow_state(flow, state)
        assert "10" in result["response"]
        assert result.reasoning_history
        assert len(result.reasoning_history) == 2
        assert result.reasoning_history[0]["observation"] == "Нужно вычислить"
        assert result.reasoning_history[1]["observation"] == "Получил 10"
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_text_with_reason_still_needs_exit(self, app, unique_id, mock_llm_with_queue, di):
        """Reason → текст → reminder → exit = завершение (strict mode)."""
        flow_id = f"explicit_reason_text_exit_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Explicit Reason Text Exit",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Рассуждай и завершай через finish.",
                    "tools": [INLINE_REASON, INLINE_FINISH],
                    "react": {"loop_mode": "explicit", "exit_tool": "finish", "strict": True},
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [
                {
                    "type": "tool_call",
                    "tool": "reason",
                    "args": {
                        "observation": "Анализирую",
                        "analysis": "Понял",
                        "plan": "Ответить",
                        "next_action": "Отвечу текстом",
                    },
                },
                {"type": "text", "content": "Текст без finish"},
                {"type": "tool_call", "tool": "finish", "args": {"answer": "Правильный ответ"}},
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="test",
        )
        result = await run_flow_state(flow, state)
        assert result["response"] == "Правильный ответ"
        assert result.reasoning_history
        assert len(result.reasoning_history) == 1
        await FlowConfig.delete_by_flow_id(flow_id)


class TestCustomReasonAndExitTools:
    """
    Тесты с КАСТОМНЫМИ reason и exit tools (не стандартные reason/finish).
    Проверяет что react_role корректно определяется.
    """

    async def test_custom_reason_tool_works(self, app, unique_id, mock_llm_with_queue, di):
        """Кастомный reason tool (think_step) работает."""
        flow_id = f"custom_reason_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Custom Reason Agent",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Используй think_step для рассуждений.",
                    "tools": [INLINE_CUSTOM_THINK, INLINE_CALCULATOR],
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [
                {"type": "tool_call", "tool": "think_step", "args": {"thought": "Надо посчитать"}},
                {"type": "tool_call", "tool": "calculator", "args": {"expression": "3*3"}},
                {"type": "text", "content": "3*3 = 9"},
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        context_id = f"custom-reason-{unique_id}"
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=context_id,
            user_id=f"test-user-{unique_id}",
            session_id=f"{flow_id}:{context_id}",
            content="3*3?",
        )
        result = await run_flow_state(flow, state)
        assert "9" in result["response"]
        assert result.reasoning_history
        assert len(result.reasoning_history) == 1
        assert result.reasoning_history[0]["thought"] == "Надо посчитать"
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_custom_exit_tool_works(self, app, unique_id, mock_llm_with_queue, di):
        """Кастомный exit tool (complete) работает."""
        flow_id = f"custom_exit_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Custom Exit Agent",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Завершай через complete.",
                    "tools": [INLINE_CUSTOM_COMPLETE, INLINE_CALCULATOR],
                    "react": {"loop_mode": "explicit", "exit_tool": "complete"},
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [
                {"type": "tool_call", "tool": "calculator", "args": {"expression": "6/2"}},
                {"type": "tool_call", "tool": "complete", "args": {"result": "6/2 = 3"}},
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        context_id = f"custom-exit-{unique_id}"
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=context_id,
            user_id=f"test-user-{unique_id}",
            session_id=f"{flow_id}:{context_id}",
            content="6/2?",
        )
        result = await run_flow_state(flow, state)
        assert "3" in result["response"]
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_custom_reason_and_exit_together(self, app, unique_id, mock_llm_with_queue, di):
        """Кастомные reason (think_step) + exit (complete) вместе."""
        flow_id = f"custom_both_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Custom Both Agent",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Думай через think_step, завершай через complete.",
                    "tools": [INLINE_CUSTOM_THINK, INLINE_CUSTOM_COMPLETE, INLINE_CALCULATOR],
                    "react": {"loop_mode": "explicit", "exit_tool": "complete"},
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [
                {
                    "type": "tool_call",
                    "tool": "think_step",
                    "args": {"thought": "Анализирую задачу"},
                },
                {"type": "tool_call", "tool": "calculator", "args": {"expression": "100/4"}},
                {
                    "type": "tool_call",
                    "tool": "think_step",
                    "args": {"thought": "Результат получен"},
                },
                {"type": "tool_call", "tool": "complete", "args": {"result": "100/4 = 25"}},
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        context_id = f"custom-both-{unique_id}"
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=context_id,
            user_id=f"test-user-{unique_id}",
            session_id=f"{flow_id}:{context_id}",
            content="100/4?",
        )
        result = await run_flow_state(flow, state)
        assert "25" in result["response"]
        assert result.reasoning_history
        assert len(result.reasoning_history) == 2
        assert result.reasoning_history[0]["thought"] == "Анализирую задачу"
        assert result.reasoning_history[1]["thought"] == "Результат получен"
        await FlowConfig.delete_by_flow_id(flow_id)


class TestEdgeCases:
    """Граничные случаи и особые сценарии."""

    async def test_empty_tools_auto_mode(self, app, unique_id, mock_llm_with_queue, di):
        """AUTO режим без tools - текст сразу завершает."""
        flow_id = f"edge_empty_tools_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Empty Tools Agent",
            entry="agent",
            nodes={"agent": {"node_type": "llm_node", "prompt": "Просто отвечай.", "tools": []}},
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue([{"type": "text", "content": "Простой ответ"}])
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="Привет",
        )
        result = await run_flow_state(flow, state)
        assert result["response"] == "Простой ответ"
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_exit_tool_auto_injected_in_explicit(self, app, unique_id, mock_llm_with_queue, di):
        """В EXPLICIT режиме exit tool инъектируется автоматически если отсутствует."""
        flow_id = f"edge_auto_inject_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Auto Inject Exit Agent",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Завершайся через finish.",
                    "tools": [],
                    "react": {"loop_mode": "explicit", "exit_tool": "finish"},
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [
                {
                    "type": "tool_call",
                    "tool": "finish",
                    "args": {"answer": "Auto-injected finish работает"},
                }
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="test",
        )
        result = await run_flow_state(flow, state)
        assert "Auto-injected" in result["response"]
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_strict_false_allows_text_exit(self, app, unique_id, mock_llm_with_queue, di):
        """strict=False позволяет текстовый ответ в EXPLICIT режиме."""
        flow_id = f"edge_strict_false_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Strict False Agent",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Можешь отвечать текстом.",
                    "tools": [INLINE_FINISH],
                    "react": {"loop_mode": "explicit", "exit_tool": "finish", "strict": False},
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue([{"type": "text", "content": "Текстовый ответ без finish"}])
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="test",
        )
        result = await run_flow_state(flow, state)
        assert result["response"] == "Текстовый ответ без finish"
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_reason_without_other_actions_then_text(
        self, app, unique_id, mock_llm_with_queue,
    di):
        """Reason tool используется только для рассуждений, без других actions."""
        flow_id = f"edge_reason_alone_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Reason Alone Agent",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Рассуждай и отвечай.",
                    "tools": [INLINE_REASON],
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [
                {
                    "type": "tool_call",
                    "tool": "reason",
                    "args": {
                        "observation": "Получил вопрос",
                        "analysis": "Простой вопрос",
                        "plan": "Ответить напрямую",
                        "next_action": "text response",
                    },
                },
                {"type": "text", "content": "Прямой ответ"},
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id="test-user",
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="Вопрос",
        )
        result = await run_flow_state(flow, state)
        assert result["response"] == "Прямой ответ"
        assert result.reasoning_history
        assert len(result.reasoning_history) == 1
        await FlowConfig.delete_by_flow_id(flow_id)


class TestExplicitModeStreaming:
    """
    Тесты стриминга в EXPLICIT режиме.

    В EXPLICIT режиме текстовые артефакты НЕ должны стримиться до вызова exit_tool.
    Это критически важно чтобы пользователь не видел промежуточные ответы LLM.
    """

    async def test_text_artifacts_not_streamed_before_exit_tool(
        self, app, unique_id, mock_llm_with_queue,
    di):
        """
        Текстовые артефакты НЕ стримятся до вызова exit_tool.

        Сценарий:
        1. LLM отвечает текстом (без exit_tool) - reminder добавляется
        2. LLM вызывает exit_tool

        Ожидание: текстовые артефакты первого ответа НЕ должны быть в событиях.
        """
        flow_id = f"explicit_streaming_{unique_id}"
        finish_tool = CodeTool(
            tool_id="finish",
            code="async def execute(args: dict, state: dict = None):\n    return args.get('answer', '')",
            description="Завершает агента",
            parameters_schema={
                "type": "object",
                "properties": {"answer": {"type": "string", "description": "Ответ"}},
                "required": ["answer"],
            },
            react_role=ReactToolRole.EXIT,
        )
        node_config = NodeConfig(
            node_id=flow_id,
            node_type="llm_node",
            name="Explicit Streaming Test",
            description="Test agent for streaming",
            prompt="Отвечай через finish.",
            llm=NodeLLMConfig(provider="mock", model="mock-gpt-4", temperature=0.2),
            react=ReactConfig(loop_mode=ReactLoopMode.EXPLICIT, exit_tool="finish", strict=True),
        )
        mock_llm_with_queue(
            [
                {"type": "text", "content": "Промежуточный текст который НЕ должен стримиться"},
                {"type": "tool_call", "tool": "finish", "args": {"answer": "Финальный ответ"}},
            ]
        )
        runner = LlmNodeRunner(
            node_config=node_config,
            tools=[finish_tool],
            llm=None,
            prompt="Отвечай через finish.",
            workflow_runtime=di.node_constructor.workflow_runtime, crm_client=di.node_constructor.crm_client, rag_client=di.node_constructor.rag_client, text_transform_service=di.node_constructor.text_transform_service, emitter_factory=di.node_constructor.emitter_factory, redis_client=di.node_constructor.redis_client, tool_registry=di.tool_registry, llm_runtime=di.node_constructor.llm_runtime, llm_models_service=di.node_constructor.llm_models_service,
        image_gen=get_settings().image_gen)
        state = make_flow_state(flow_id)
        state.messages = []
        await ensure_workflow_started(
            di=di,
            state=state,
            flow_id=flow_id,
            branch_id=state.branch_id,
        )
        events = []
        async for event in runner.run({"content": "Привет"}, state):
            events.append(event)
        text_artifact_events = [
            e
            for e in events
            if isinstance(e, TaskArtifactUpdateEvent)
            and (e.artifact.name is None or e.artifact.name == "response")
        ]
        assert len(text_artifact_events) == 0, (
            f"В EXPLICIT режиме текстовые артефакты НЕ должны стримиться! Найдено {len(text_artifact_events)} текстовых артефактов."
        )
        assert state["response"] == "Финальный ответ"

    async def test_auto_mode_streams_text_artifacts(self, app, unique_id, mock_llm_with_queue, di):
        """
        В AUTO режиме текстовые артефакты ДОЛЖНЫ стримиться.

        Контрольный тест: AUTO режим работает как раньше.
        """
        flow_id = f"auto_streaming_{unique_id}"
        node_config = NodeConfig(
            node_id=flow_id,
            node_type="llm_node",
            name="Auto Streaming Test",
            description="Test agent for streaming",
            prompt="Отвечай как хочешь.",
            llm=NodeLLMConfig(provider="mock", model="mock-gpt-4", temperature=0.2),
            react=ReactConfig(loop_mode=ReactLoopMode.AUTO),
        )
        mock_llm_with_queue([{"type": "text", "content": "Текстовый ответ"}])
        runner = LlmNodeRunner(
            node_config=node_config,
            tools=[],
            llm=None,
            prompt="Отвечай как хочешь.",
            workflow_runtime=di.node_constructor.workflow_runtime, crm_client=di.node_constructor.crm_client, rag_client=di.node_constructor.rag_client, text_transform_service=di.node_constructor.text_transform_service, emitter_factory=di.node_constructor.emitter_factory, redis_client=di.node_constructor.redis_client, tool_registry=di.tool_registry, llm_runtime=di.node_constructor.llm_runtime, llm_models_service=di.node_constructor.llm_models_service,
        image_gen=get_settings().image_gen)
        state = make_flow_state(flow_id)
        state.messages = []
        await ensure_workflow_started(
            di=di,
            state=state,
            flow_id=flow_id,
            branch_id=state.branch_id,
        )
        events = []
        async for event in runner.run({"content": "Привет"}, state):
            events.append(event)
        text_artifact_events = [
            e
            for e in events
            if isinstance(e, TaskArtifactUpdateEvent)
            and (e.artifact.name is None or e.artifact.name == "response")
        ]
        assert len(text_artifact_events) > 0, "В AUTO режиме текстовые артефакты ДОЛЖНЫ стримиться!"
        assert state["response"] == "Текстовый ответ"
