"""
Тесты для ReactLoopMode: AUTO и EXPLICIT.

Проверяем поведение ReAct цикла:
- AUTO: текстовый ответ без tool_calls завершает агента
- EXPLICIT: выход только через exit_tool (finish по умолчанию)

ПРАВИЛО: Мок только LLM. Tools, state, flow - реальные.
"""

import time

import pytest

from apps.flows.src.models import FlowConfig, ReactConfig
from apps.flows.src.runtime.runners.llm_runner import LlmNodeRunner
from apps.flows.src.state import ExecutionState
from core.context import require_context
from core.errors import FlowExecutionError
from core.types import JsonObject
from tests.flows.durable_runtime_harness import run_flow, workflow_state

EMPTY_PARAMETERS_SCHEMA: JsonObject = {"type": "object", "properties": {}, "required": []}
EXPR_PARAMETERS_SCHEMA: JsonObject = {
    "type": "object",
    "properties": {"expr": {"type": "string"}},
    "required": ["expr"],
}

INLINE_CALCULATOR = {
    "tool_id": "calculator",
    "description": "Вычисляет математические выражения",
    "parameters_schema": {
        "type": "object",
        "properties": {"expression": {"type": "string"}},
        "required": ["expression"],
    },
    "code": "async def execute(args: dict, state: dict = None):\n    import ast\n    import operator\n    expr = args.get('expression', '0')\n    ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}\n    def _eval(node):\n        if isinstance(node, ast.Expression): return _eval(node.body)\n        if isinstance(node, ast.Constant): return node.value\n        if isinstance(node, ast.BinOp): return ops[type(node.op)](_eval(node.left), _eval(node.right))\n        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub): return -_eval(node.operand)\n        raise ValueError(f\"Unsupported: {type(node)}\")\n    return f\"Результат: {_eval(ast.parse(expr, mode='eval'))}\"\n",
}
INLINE_FINISH = {
    "tool_id": "finish",
    "description": "Завершает агента",
    "parameters_schema": {
        "type": "object",
        "properties": {"answer": {"type": "string"}},
        "required": ["answer"],
    },
    "code": "async def execute(args: dict, state: dict = None):\n    return args.get('answer', '')",
    "react_role": "exit",
}
INLINE_ASK_USER = {
    "tool_id": "ask_user",
    "description": "Задает вопрос пользователю",
    "parameters_schema": {
        "type": "object",
        "properties": {"question": {"type": "string"}},
        "required": ["question"],
    },
    "code": 'async def execute(args: dict, state: dict = None):\n    q = args.get("question")\n    if not q or not str(q).strip():\n        raise ValueError("ask_user: question обязателен")\n    raise FlowInterrupt(question=str(q).strip())\n',
}


def make_flow_state(flow_id: str, content: str, *, branch_id: str = "default") -> ExecutionState:
    return workflow_state(
        flow_id=flow_id,
        unique_id=f"{flow_id}-{time.time_ns()}",
        branch_id=branch_id,
        user_id=require_context().user.user_id,
        content=content,
    )


class TestReactLoopModeAuto:
    """
    Тесты режима AUTO (по умолчанию).
    Агент завершается когда LLM возвращает текст без tool_calls.
    """

    async def test_auto_mode_text_response_exits(self, app, unique_id, mock_llm_with_queue, di):
        """
        В режиме AUTO текстовый ответ сразу завершает агента.
        """
        flow_id = f"test_auto_text_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Auto Mode Agent",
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
        mock_llm_with_queue([{"type": "text", "content": "Привет! Чем могу помочь?"}])
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id=require_context().user.user_id,
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="Привет",
        )
        result = await run_flow(di=di, flow=flow, state=state)
        assert "response" in result
        assert result["response"] == "Привет! Чем могу помочь?"
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_auto_mode_tool_then_text_exits(self, app, unique_id, mock_llm_with_queue, di):
        """
        В режиме AUTO: tool_call -> result -> текст = завершение.
        """
        flow_id = f"test_auto_tool_text_{unique_id}"
        calc_code = "\nasync def execute(args: dict, state: dict = None):\n    import ast\n    import operator\n    expr = args.get('expression', '0')\n    ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}\n    def _eval(node):\n        if isinstance(node, ast.Expression): return _eval(node.body)\n        if isinstance(node, ast.Constant): return node.value\n        if isinstance(node, ast.BinOp): return ops[type(node.op)](_eval(node.left), _eval(node.right))\n        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub): return -_eval(node.operand)\n        raise ValueError(f\"Unsupported: {type(node)}\")\n    return str(_eval(ast.parse(expr, mode='eval')))\n"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Auto Mode Tool Agent",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Используй калькулятор для вычислений.",
                    "tools": [
                        {
                            "tool_id": "calc",
                            "description": "Калькулятор",
                            "code": calc_code,
                            "parameters_schema": {
                                "type": "object",
                                "properties": {"expression": {"type": "string"}},
                                "required": ["expression"],
                            },
                        }
                    ],
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [
                {"type": "tool_call", "tool": "calc", "args": {"expression": "5+3"}},
                {"type": "text", "content": "Результат: 8"},
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id=require_context().user.user_id,
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="5+3?",
        )
        result = await run_flow(di=di, flow=flow, state=state)
        assert "response" in result
        assert "8" in result["response"]
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_auto_mode_no_react_config_defaults_to_auto(
        self, app, unique_id, mock_llm_with_queue,
    di):
        """
        Без react конфига используется AUTO режим по умолчанию.
        """
        flow_id = f"test_default_auto_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Default Auto Agent",
            entry="agent",
            nodes={"agent": {"node_type": "llm_node", "prompt": "Просто отвечай.", "tools": []}},
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue([{"type": "text", "content": "Ответ по умолчанию"}])
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id=require_context().user.user_id,
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="test",
        )
        result = await run_flow(di=di, flow=flow, state=state)
        assert result["response"] == "Ответ по умолчанию"
        await FlowConfig.delete_by_flow_id(flow_id)


class TestReactLoopModeExplicit:
    """
    Тесты режима EXPLICIT.
    Агент завершается ТОЛЬКО при вызове exit_tool (finish).
    """

    async def test_explicit_mode_finish_tool_exits(self, app, unique_id, mock_llm_with_queue, di):
        """
        В режиме EXPLICIT вызов finish завершает агента.
        """
        flow_id = f"test_explicit_finish_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Explicit Mode Agent",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Отвечай через finish tool.",
                    "tools": [INLINE_FINISH],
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
            user_id=require_context().user.user_id,
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="Завершись",
        )
        result = await run_flow(di=di, flow=flow, state=state)
        assert "response" in result
        assert result["response"] == "Готово!"
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_explicit_mode_tool_then_finish_exits(self, app, unique_id, mock_llm_with_queue, di):
        """
        В режиме EXPLICIT: tool -> finish = завершение с результатом.
        """
        flow_id = f"test_explicit_tool_finish_{unique_id}"
        calc_code = "\nasync def execute(args: dict, state: dict = None):\n    import ast\n    import operator\n    expr = args.get('expression', '0')\n    ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}\n    def _eval(node):\n        if isinstance(node, ast.Expression): return _eval(node.body)\n        if isinstance(node, ast.Constant): return node.value\n        if isinstance(node, ast.BinOp): return ops[type(node.op)](_eval(node.left), _eval(node.right))\n        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub): return -_eval(node.operand)\n        raise ValueError(f\"Unsupported: {type(node)}\")\n    return str(_eval(ast.parse(expr, mode='eval')))\n"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Explicit Tool Finish Agent",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Вычисли и верни результат через finish.",
                    "tools": [
                        {
                            "tool_id": "calc",
                            "description": "Калькулятор",
                            "code": calc_code,
                            "parameters_schema": {
                                "type": "object",
                                "properties": {"expression": {"type": "string"}},
                                "required": ["expression"],
                            },
                        },
                        INLINE_FINISH,
                    ],
                    "react": {"loop_mode": "explicit", "exit_tool": "finish"},
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [
                {"type": "tool_call", "tool": "calc", "args": {"expression": "10*5"}},
                {"type": "tool_call", "tool": "finish", "args": {"answer": "10*5 = 50"}},
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id=require_context().user.user_id,
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="10*5?",
        )
        result = await run_flow(di=di, flow=flow, state=state)
        assert "response" in result
        assert "50" in result["response"]
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_explicit_mode_text_without_finish_continues(
        self, app, unique_id, mock_llm_with_queue,
    di):
        """
        В режиме EXPLICIT текст без finish НЕ завершает - добавляется reminder.
        """
        flow_id = f"test_explicit_text_continues_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Explicit Text Continue Agent",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Отвечай только через finish.",
                    "tools": [INLINE_FINISH],
                    "react": {"loop_mode": "explicit", "exit_tool": "finish"},
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [
                {"type": "text", "content": "Просто текст"},
                {"type": "tool_call", "tool": "finish", "args": {"answer": "Теперь правильно!"}},
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id=require_context().user.user_id,
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="test",
        )
        result = await run_flow(di=di, flow=flow, state=state)
        assert "response" in result
        assert result["response"] == "Теперь правильно!"
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_explicit_mode_auto_adds_finish_tool(self, app, unique_id, mock_llm_with_queue, di):
        """
        В режиме EXPLICIT finish tool добавляется автоматически если его нет.
        """
        flow_id = f"test_explicit_auto_finish_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Explicit Auto Finish Agent",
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
                    "args": {"answer": "Finish добавлен автоматически!"},
                }
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id=require_context().user.user_id,
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="test",
        )
        result = await run_flow(di=di, flow=flow, state=state)
        assert "response" in result
        assert "автоматически" in result["response"]
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_explicit_mode_with_ask_user_interrupt(self, app, unique_id, mock_llm_with_queue, di):
        """
        В режиме EXPLICIT ask_user работает корректно - interrupt и resume.
        """
        flow_id = f"test_explicit_ask_user_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Explicit Ask User Agent",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Спроси имя у пользователя и поприветствуй через finish.",
                    "tools": [INLINE_ASK_USER, INLINE_FINISH],
                    "react": {"loop_mode": "explicit", "exit_tool": "finish"},
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [{"type": "tool_call", "tool": "ask_user", "args": {"question": "Как тебя зовут?"}}]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id=require_context().user.user_id,
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="Привет",
        )
        result = await run_flow(di=di, flow=flow, state=state)
        assert "interrupt" in result or result.get("interrupt") is not None
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_explicit_mode_multiple_tools_before_finish(
        self, app, unique_id, mock_llm_with_queue,
    di):
        """
        В режиме EXPLICIT агент может вызвать несколько tools перед finish.
        """
        flow_id = f"test_explicit_multi_tools_{unique_id}"
        step1_code = "async def run(args, state): return 'step1_done'"
        step2_code = "async def run(args, state): return 'step2_done'"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Explicit Multi Tools Agent",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Выполни шаги и заверши через finish.",
                    "tools": [
                        {
                            "tool_id": "step1",
                            "description": "Шаг 1",
                            "parameters_schema": EMPTY_PARAMETERS_SCHEMA,
                            "code": step1_code,
                        },
                        {
                            "tool_id": "step2",
                            "description": "Шаг 2",
                            "parameters_schema": EMPTY_PARAMETERS_SCHEMA,
                            "code": step2_code,
                        },
                        INLINE_FINISH,
                    ],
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
                {"type": "tool_call", "tool": "finish", "args": {"answer": "Все шаги выполнены!"}},
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id=require_context().user.user_id,
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="Выполни",
        )
        result = await run_flow(di=di, flow=flow, state=state)
        assert "response" in result
        assert "выполнены" in result["response"]
        await FlowConfig.delete_by_flow_id(flow_id)


class TestReactLoopModeStrictAndReminder:
    """
    Тесты для strict режима и кастомного reminder.
    """

    async def test_explicit_strict_true_sends_reminder(self, app, unique_id, mock_llm_with_queue, di):
        """
        strict=True (по умолчанию): текст без finish вызывает reminder.
        """
        flow_id = f"test_strict_true_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Strict True Agent",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Отвечай через finish.",
                    "tools": [INLINE_FINISH],
                    "react": {"loop_mode": "explicit", "exit_tool": "finish", "strict": True},
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [
                {"type": "text", "content": "Неправильный текстовый ответ"},
                {
                    "type": "tool_call",
                    "tool": "finish",
                    "args": {"answer": "Правильный ответ через finish"},
                },
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id=require_context().user.user_id,
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="test",
        )
        result = await run_flow(di=di, flow=flow, state=state)
        assert "response" in result
        assert result["response"] == "Правильный ответ через finish"
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_explicit_strict_false_text_exits(self, app, unique_id, mock_llm_with_queue, di):
        """
        strict=False: текст без finish сразу завершает агента.
        """
        flow_id = f"test_strict_false_{unique_id}"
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
            user_id=require_context().user.user_id,
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="test",
        )
        result = await run_flow(di=di, flow=flow, state=state)
        assert "response" in result
        assert result["response"] == "Текстовый ответ без finish"
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_explicit_custom_reminder_message(self, app, unique_id, mock_llm_with_queue, di):
        """
        Кастомный reminder_message используется вместо дефолтного.
        """
        flow_id = f"test_custom_reminder_{unique_id}"
        custom_reminder = "ВНИМАНИЕ! Используй finish для ответа!"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Custom Reminder Agent",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Отвечай через finish.",
                    "tools": [INLINE_FINISH],
                    "react": {
                        "loop_mode": "explicit",
                        "exit_tool": "finish",
                        "strict": True,
                        "reminder_message": custom_reminder,
                    },
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [
                {"type": "text", "content": "Текст"},
                {"type": "tool_call", "tool": "finish", "args": {"answer": "OK"}},
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id=require_context().user.user_id,
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="test",
        )
        result = await run_flow(di=di, flow=flow, state=state)
        assert "response" in result
        assert result["response"] == "OK"
        messages = result.get("messages", [])
        reminder_found = any((custom_reminder in str(msg) for msg in messages))
        assert reminder_found, f"Кастомный reminder не найден в messages: {messages}"
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_strict_false_with_tool_still_works(self, app, unique_id, mock_llm_with_queue, di):
        """
        strict=False: агент всё равно может использовать tools и finish.
        """
        flow_id = f"test_strict_false_tools_{unique_id}"
        calc_code = "\nasync def run(args, state):\n    import ast, operator\n    expr = args.get('expr', '0')\n    ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul}\n    def _e(n):\n        if isinstance(n, ast.Expression): return _e(n.body)\n        if isinstance(n, ast.Constant): return n.value\n        if isinstance(n, ast.BinOp): return ops[type(n.op)](_e(n.left), _e(n.right))\n        raise ValueError(str(type(n)))\n    return str(_e(ast.parse(expr, mode='eval')))\n"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Strict False Tools Agent",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Вычисли и ответь.",
                    "tools": [
                        {
                            "tool_id": "calc",
                            "description": "Calc",
                            "parameters_schema": EXPR_PARAMETERS_SCHEMA,
                            "code": calc_code,
                        },
                        INLINE_FINISH,
                    ],
                    "react": {"loop_mode": "explicit", "exit_tool": "finish", "strict": False},
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [
                {"type": "tool_call", "tool": "calc", "args": {"expr": "2*3"}},
                {"type": "tool_call", "tool": "finish", "args": {"answer": "2*3 = 6"}},
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id=require_context().user.user_id,
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="2*3?",
        )
        result = await run_flow(di=di, flow=flow, state=state)
        assert "response" in result
        assert "6" in result["response"]
        await FlowConfig.delete_by_flow_id(flow_id)


class TestReactLoopModeMaxIterations:
    """
    Тесты ограничения итераций в ReAct цикле.
    """

    def test_react_config_default_max_iterations_is_25(self) -> None:
        """Платформенный дефолт ReactConfig.max_iterations = 25."""
        assert ReactConfig().max_iterations == 25
        assert LlmNodeRunner.MAX_ITERATIONS == 25

    async def test_max_iterations_limit(self, app, unique_id, mock_llm_with_queue, di):
        """
        Агент падает явно при достижении max_iterations без exit tool.
        """
        flow_id = f"test_max_iter_{unique_id}"
        loop_code = "async def run(args, state): return 'loop'"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Max Iterations Agent",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Вызывай tool пока не закончатся итерации.",
                    "tools": [
                        {
                            "tool_id": "loop_tool",
                            "description": "Loop",
                            "parameters_schema": EMPTY_PARAMETERS_SCHEMA,
                            "code": loop_code,
                        },
                        INLINE_FINISH,
                    ],
                    "react": {"loop_mode": "explicit", "exit_tool": "finish", "max_iterations": 3},
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [
                {"type": "tool_call", "tool": "loop_tool", "args": {}},
                {"type": "tool_call", "tool": "loop_tool", "args": {}},
                {"type": "tool_call", "tool": "loop_tool", "args": {}},
                {
                    "type": "tool_call",
                    "tool": "finish",
                    "args": {"answer": "Завершено после лимита"},
                },
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id=require_context().user.user_id,
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="Loop",
        )
        with pytest.raises(FlowExecutionError) as exc_info:
            await run_flow(di=di, flow=flow, state=state)
        err = exc_info.value
        assert "reached max_iterations=3" in err.message
        assert "iterations_used=3" in err.message
        assert err.payload["iterations_used"] == 3
        assert err.payload["max_iterations"] == 3
        assert err.payload["loop_mode"] == "explicit"
        assert err.payload["node_id"] == "agent"
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_auto_empty_final_response_is_not_max_iterations(
        self, app, unique_id, mock_llm_with_queue,
    di):
        """
        AUTO: пустой текст без tools — empty final, не budget exhausted.
        """
        flow_id = f"test_empty_final_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Empty Final Agent",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Отвечай текстом.",
                    "tools": [INLINE_CALCULATOR],
                    "react": {"loop_mode": "auto", "max_iterations": 5},
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue([{"type": "text", "content": ""}])
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id=require_context().user.user_id,
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="Привет",
        )
        with pytest.raises(FlowExecutionError) as exc_info:
            await run_flow(di=di, flow=flow, state=state)
        err = exc_info.value
        assert "empty final response" in err.message
        assert "reached max_iterations" not in err.message
        assert err.payload["iterations_used"] == 1
        assert err.payload["max_iterations"] == 5
        assert err.payload["loop_mode"] == "auto"
        assert err.payload["node_id"] == "agent"
        await FlowConfig.delete_by_flow_id(flow_id)


class TestExampleReactExplicitMode:
    """
    Тесты для example_react агента с explicit режимом.
    Проверяем что пример из agents/example_react работает.
    """

    async def test_example_explicit_loop_loads(self, app, di):
        """
        Агент explicit_finish_agent из example_react загружается.
        """
        flow = await di.flow_factory.get_flow("example_react", branch_id="explicit_mode", tool_registry=di.tool_registry)
        assert flow is not None

    async def test_example_explicit_loop_executes_calculator_and_finish(
        self, app, unique_id, mock_llm_with_queue,
    di):
        """
        Агент вычисляет через calculator и завершается через finish.
        """
        mock_llm_with_queue(
            [
                {"type": "tool_call", "tool": "calculator", "args": {"expression": "7+8"}},
                {"type": "tool_call", "tool": "finish", "args": {"answer": "7+8 = 15"}},
            ]
        )
        flow = await di.flow_factory.get_flow("example_react", branch_id="explicit_mode", tool_registry=di.tool_registry)
        state = workflow_state(
            flow_id="example_react",
            user_id=require_context().user.user_id,
            unique_id=f"explicit-calc-{unique_id}",
            branch_id="explicit_mode",
            content="Сколько будет 7+8?",
        )
        result = await run_flow(di=di, flow=flow, state=state)
        assert "response" in result
        assert "15" in result["response"]

    async def test_example_explicit_loop_asks_user_when_unclear(
        self, app, unique_id, mock_llm_with_queue,
    di):
        """
        Агент использует ask_user для уточнения и interrupt происходит.
        """
        mock_llm_with_queue(
            [
                {
                    "type": "tool_call",
                    "tool": "ask_user",
                    "args": {"question": "Что именно посчитать?"},
                }
            ]
        )
        flow = await di.flow_factory.get_flow("example_react", branch_id="explicit_mode", tool_registry=di.tool_registry)
        state = workflow_state(
            flow_id="example_react",
            user_id=require_context().user.user_id,
            unique_id=f"explicit-ask-{unique_id}",
            branch_id="explicit_mode",
            content="Посчитай",
        )
        result = await run_flow(di=di, flow=flow, state=state)
        assert result.interrupt is not None

    async def test_example_explicit_mode_with_mock(self, app, unique_id, mock_llm_with_queue, di):
        """
        Каноническая ветка explicit_mode с предустановленными mock ответами работает.
        """
        mock_llm_with_queue(
            [
                {"type": "tool_call", "tool": "calculator", "args": {"expression": "10+5"}},
                {"type": "tool_call", "tool": "finish", "args": {"answer": "Результат: 10+5 = 15"}},
            ]
        )
        flow = await di.flow_factory.get_flow("example_react", branch_id="explicit_mode", tool_registry=di.tool_registry)
        state = workflow_state(
            flow_id="example_react",
            user_id=require_context().user.user_id,
            unique_id=f"explicit-mock-{unique_id}",
            branch_id="explicit_mode",
            content="10+5",
        )
        result = await run_flow(di=di, flow=flow, state=state)
        assert "response" in result
        assert "15" in result["response"]

    async def test_example_relaxed_mode_loads(self, app, di):
        """
        Агент explicit_relaxed_agent из example_react загружается.
        """
        flow = await di.flow_factory.get_flow(
            "example_react", branch_id="explicit_relaxed_mode", tool_registry=di.tool_registry
        )
        assert flow is not None

    async def test_example_relaxed_mode_text_exits(self, app, mock_llm_with_queue, unique_id, di):
        """
        В relaxed режиме текстовый ответ принимается.
        """
        mock_llm_with_queue([{"type": "text", "content": "Простой текстовый ответ"}])
        flow = await di.flow_factory.get_flow(
            "example_react", branch_id="explicit_relaxed_mode", tool_registry=di.tool_registry
        )
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id=require_context().user.user_id,
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="Привет",
        )
        result = await run_flow(di=di, flow=flow, state=state)
        assert "response" in result
        assert result["response"] == "Простой текстовый ответ"


class TestReactLoopModeEdgeCases:
    """
    Edge cases и граничные условия.
    """

    async def test_explicit_mode_with_empty_content(self, app, unique_id, mock_llm_with_queue, di):
        """
        Explicit режим корректно обрабатывает пустой content.
        """
        flow_id = f"test_empty_content_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Empty Content Agent",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Отвечай через finish.",
                    "tools": [INLINE_FINISH],
                    "react": {"loop_mode": "explicit", "exit_tool": "finish"},
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [{"type": "tool_call", "tool": "finish", "args": {"answer": "Нет данных"}}]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id=require_context().user.user_id,
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="",
        )
        result = await run_flow(di=di, flow=flow, state=state)
        assert "response" in result
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_finish_tool_auto_added_in_explicit_mode(
        self, app, unique_id, mock_llm_with_queue,
    di):
        """
        Finish tool автоматически добавляется если его нет в списке tools.
        """
        flow_id = f"test_auto_finish_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Auto Finish Agent",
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
                    "args": {"answer": "Finish был добавлен автоматически"},
                }
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = make_flow_state(flow_id, "test")
        result = await run_flow(di=di, flow=flow, state=state)
        assert result.response is not None
        assert "автоматически" in result.response
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_multiple_text_responses_with_strict_mode(
        self, app, unique_id, mock_llm_with_queue,
    di):
        """
        В strict режиме агент получает reminder после каждого текстового ответа.
        """
        flow_id = f"test_multi_text_strict_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Multi Text Strict Agent",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Отвечай через finish.",
                    "tools": [INLINE_FINISH],
                    "react": {"loop_mode": "explicit", "exit_tool": "finish", "strict": True},
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [
                {"type": "text", "content": "Первый текст"},
                {"type": "text", "content": "Второй текст"},
                {"type": "tool_call", "tool": "finish", "args": {"answer": "Наконец finish!"}},
            ]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id=require_context().user.user_id,
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="test",
        )
        result = await run_flow(di=di, flow=flow, state=state)
        assert "response" in result
        assert result["response"] == "Наконец finish!"
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_explicit_mode_custom_exit_tool(self, app, unique_id, mock_llm_with_queue, di):
        """
        Можно указать кастомный exit_tool вместо finish.
        """
        flow_id = f"test_custom_exit_{unique_id}"
        complete_code = "\nasync def execute(args: dict, state: dict = None):\n    return args.get('result', 'completed')\n"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Custom Exit Tool Agent",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Завершайся через complete tool.",
                    "tools": [
                        {
                            "tool_id": "complete",
                            "description": "Завершает работу",
                            "code": complete_code,
                            "parameters_schema": {
                                "type": "object",
                                "properties": {"result": {"type": "string"}},
                                "required": ["result"],
                            },
                        }
                    ],
                    "react": {"loop_mode": "explicit", "exit_tool": "complete"},
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue(
            [{"type": "tool_call", "tool": "complete", "args": {"result": "Задача выполнена"}}]
        )
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id=require_context().user.user_id,
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="test",
        )
        result = await run_flow(di=di, flow=flow, state=state)
        assert "response" in result
        assert "Задача выполнена" in result["response"]
        await FlowConfig.delete_by_flow_id(flow_id)

    async def test_auto_mode_still_works_with_react_config(
        self, app, unique_id, mock_llm_with_queue,
    di):
        """
        Если react.loop_mode = auto, поведение как без react конфига.
        """
        flow_id = f"test_auto_with_config_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Auto Mode With Config Agent",
            entry="agent",
            nodes={
                "agent": {
                    "node_type": "llm_node",
                    "prompt": "Просто отвечай.",
                    "tools": [INLINE_FINISH],
                    "react": {"loop_mode": "auto", "max_iterations": 5},
                }
            },
            edges=[],
        )
        await FlowConfig.create_version(flow_config)
        mock_llm_with_queue([{"type": "text", "content": "Текстовый ответ в auto режиме"}])
        flow = await di.flow_factory.get_flow(flow_id, tool_registry=di.tool_registry)
        state = ExecutionState(
            task_id=f"test-task-{unique_id}",
            context_id=f"test-context-{unique_id}",
            user_id=require_context().user.user_id,
            session_id=f"{flow.flow_id}:test-context-{unique_id}",
            content="test",
        )
        result = await run_flow(di=di, flow=flow, state=state)
        assert "response" in result
        assert result["response"] == "Текстовый ответ в auto режиме"
        await FlowConfig.delete_by_flow_id(flow_id)
