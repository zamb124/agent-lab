"""
Тесты для tasks.

Используется реальный Redis (через docker-compose-test.yaml).
"""

from datetime import datetime, timezone

import pytest

import apps.idle.tasks.calendar_sync_tasks as calendar_sync_tasks
from apps.flows.src.models import FlowConfig
from apps.flows.src.models.flow_dispatch import FlowDispatch, FlowRun
from apps.flows.src.tasks.flow_tasks import process_flow_task
from apps.flows.src.tasks.tool_tasks import execute_tool
from core.context import set_context
from core.integrations.models import IntegrationCredential, IntegrationProvider
from core.tasks.registry import queue_broker
from core.types import JsonObject

broker = queue_broker("flows_worker")
if broker is None:
    raise RuntimeError("flows_worker broker is not registered")

EXPRESSION_PARAMETERS_SCHEMA: JsonObject = {
    "type": "object",
    "properties": {
        "expression": {"type": "string"},
    },
    "required": ["expression"],
}

QUESTION_PARAMETERS_SCHEMA: JsonObject = {
    "type": "object",
    "properties": {
        "question": {"type": "string"},
    },
    "required": ["question"],
}


class TestBroker:
    """Тесты broker."""

    def test_broker_is_redis(self):
        """Broker использует Redis."""
        from taskiq_redis import RedisStreamBroker

        assert isinstance(broker, RedisStreamBroker)


@pytest.mark.asyncio
async def test_calendar_sync_tick_returns_zero_when_disabled(monkeypatch):
    class _FakeCalendarSync:
        enabled = False

    class _FakeDatabase:
        shared_url = "postgresql://test"

    class _FakeSettings:
        calendar_sync = _FakeCalendarSync()
        database = _FakeDatabase()

    monkeypatch.setattr(calendar_sync_tasks, "get_settings", lambda: _FakeSettings())

    result = await calendar_sync_tasks.calendar_sync_tick(di=object())
    assert result["integrations_total"] == 0
    assert result["notifications_sent"] == 0


@pytest.mark.asyncio
async def test_calendar_sync_tick_detects_new_events_and_sends_notification(monkeypatch):
    class _FakeCalendarSync:
        enabled = True
        lookback_days = 7
        lookahead_months = 3
        batch_size = 100
        max_integrations_per_tick = 1000
        max_parallel_integrations = 2
        notification_dedup_ttl_seconds = 86400

    class _FakeDatabase:
        shared_url = "postgresql://test"

    class _FakeSettings:
        calendar_sync = _FakeCalendarSync()
        database = _FakeDatabase()

    now = datetime.now(timezone.utc)
    credential = IntegrationCredential(
        credential_id="integration-1",
        company_id="company-1",
        user_id="user-1",
        provider=IntegrationProvider.GOOGLE,
        service="calendar",
        access_token="token",
        refresh_token="refresh",
        metadata={
            "calendar_settings": {
                "default_calendar_id": "primary",
                "sync_enabled": True,
                "sync_inbound_enabled": True,
                "sync_outbound_enabled": False,
                "notifications_enabled": True,
            },
        },
        created_at=now,
        updated_at=now,
    )

    class _FakeEvent:
        def __init__(self, event_id: str):
            self.event_id = event_id

    class _FakeCalendarService:
        def __init__(self) -> None:
            self._list_calls = 0

        async def run_sync(self, **kwargs):
            _ = kwargs
            return {"imported": 1, "exported": 0}

        async def list_events_by_start_at_asc(self, **kwargs):
            _ = kwargs
            self._list_calls += 1
            if self._list_calls == 1:
                return [_FakeEvent("existing-event")]
            return [_FakeEvent("existing-event"), _FakeEvent("new-event")]

    class _FakeRedis:
        def __init__(self) -> None:
            self._data: set[str] = set()

        async def set_nx(self, key: str, value: str, ttl_seconds: int) -> bool:
            _ = value, ttl_seconds
            if key in self._data:
                return False
            self._data.add(key)
            return True

        async def delete(self, key: str) -> int:
            if key in self._data:
                self._data.remove(key)
                return 1
            return 0

    sent_notifications = {"count": 0}

    async def _notify_user(user_id, notification):
        _ = (user_id, notification)
        sent_notifications["count"] += 1

    async def _list_credentials(cls, provider, service, *, limit):
        _ = (cls, service, limit)
        if provider == IntegrationProvider.GOOGLE:
            return [credential]
        return []

    task_di = type(
        "TaskDi",
        (),
        {
            "calendar_service": _FakeCalendarService(),
            "redis_client": _FakeRedis(),
        },
    )()

    monkeypatch.setattr(calendar_sync_tasks, "get_settings", lambda: _FakeSettings())
    monkeypatch.setattr(
        IntegrationCredential,
        "list_by_provider_service_updated_at_asc",
        classmethod(_list_credentials),
    )
    monkeypatch.setattr(calendar_sync_tasks, "notify_user", _notify_user)

    first = await calendar_sync_tasks.calendar_sync_tick(di=task_di)
    second = await calendar_sync_tasks.calendar_sync_tick(di=task_di)

    assert first["integrations_total"] == 1
    assert first["events_new"] == 1
    assert first["notifications_sent"] == 1
    assert second["notifications_sent"] == 0
    assert sent_notifications["count"] == 1


class TestProcessAgentTask:
    """Тесты process_flow_task."""

    @pytest.fixture
    async def setup_flow(self, app, di):
        """Создает flow для тестов."""

        flow_config = FlowConfig(
            flow_id="task_test_flow",
            name="Task Test Agent",
            entry="main",
            nodes={
                "main": {
                    "node_type": "code",
                    "code": "async def run(args, state):\n    state['response'] = 'Initialized'\n    return state",
                }
            },
            edges=[{"from_node": "main", "to_node": None}],
        )
        await FlowConfig.create_version(flow_config)

    @pytest.mark.asyncio
    async def test_process_flow_task_executes_flow(self, app, di, setup_flow, unique_id, mock_context):
        """process_flow_task выполняет flow."""
        session_id = f"task_test_flow:test-session-{unique_id}"
        mock_context.session_id = session_id
        mock_context.flow_id = "task_test_flow"
        mock_context.user.user_id = "test-user-1"
        dispatch = await FlowDispatch.stage(FlowRun(
            flow_id="task_test_flow",
            session_id=session_id,
            task_id=f"task-{session_id}",
            context_id=session_id.split(":", 1)[1],
            user_id="test-user-1",
            content="Test message",
            context_data=mock_context.to_dict(),
            background_kind="flow_task",
        ))
        result = await process_flow_task(
            session_id=dispatch.session_id, dispatch_id=dispatch.dispatch_id, di=di,
        )

        assert result is not None
        assert "response" in result
        assert "task_state" in result

    @pytest.mark.asyncio
    async def test_process_flow_task_returns_completed_task_state(
        self, app, di, setup_flow, unique_id, mock_context
    ):
        """process_flow_task возвращает task_state=completed."""
        session_id = f"task_test_flow:test-session-{unique_id}"
        mock_context.session_id = session_id
        mock_context.flow_id = "task_test_flow"
        mock_context.user.user_id = "test-user-1"
        dispatch = await FlowDispatch.stage(FlowRun(
            flow_id="task_test_flow",
            session_id=session_id,
            task_id=f"task-{session_id}",
            context_id=session_id.split(":", 1)[1],
            user_id="test-user-1",
            content="Hello",
            context_data=mock_context.to_dict(),
            background_kind="flow_task",
        ))
        result = await process_flow_task(
            session_id=dispatch.session_id, dispatch_id=dispatch.dispatch_id, di=di,
        )

        assert result["task_state"] == "completed"
        set_context(mock_context)
        persisted = await di.workflow_runtime.get_state(session_id)
        assert persisted is not None
        assert persisted.terminal_task_state == "completed"

    @pytest.mark.asyncio
    async def test_process_flow_task_raises_on_unknown_flow(self, app, di, unique_id, mock_context):
        """process_flow_task выбрасывает ошибку для несуществующего flow."""
        session_id = f"nonexistent_flow:test-session-{unique_id}"
        mock_context.session_id = session_id
        mock_context.flow_id = "nonexistent_flow"
        with pytest.raises(ValueError, match="Flow.*не найден|Agent.*не найден|not found"):
            dispatch = await FlowDispatch.stage(FlowRun(
                flow_id="nonexistent_flow",
                session_id=session_id,
                task_id=f"task-{session_id}",
                context_id=session_id.split(":", 1)[1],
                user_id="test-user",
                content="Test",
                context_data=mock_context.to_dict(),
                background_kind="flow_task",
            ))
            await process_flow_task(
                session_id=dispatch.session_id, dispatch_id=dispatch.dispatch_id, di=di,
            )

        set_context(mock_context)
        persisted = await di.workflow_runtime.get_state(session_id)
        assert persisted is not None
        assert persisted.terminal_task_state == "failed"

    @pytest.mark.asyncio
    async def test_process_flow_task_persists_failed_terminal_state(
        self, app, di, unique_id, mock_context
    ):
        """При падении runtime фиксируется terminal failed event."""

        flow_id = f"failed_terminal_flow_{unique_id}"
        session_id = f"{flow_id}:ctx-{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Failed Terminal Flow",
            entry="main",
            nodes={
                "main": {
                    "node_type": "flow",
                    "config": {},
                }
            },
            edges=[{"from_node": "main", "to_node": None}],
        )
        await FlowConfig.create_version(flow_config)
        mock_context.session_id = session_id
        mock_context.flow_id = flow_id
        mock_context.user.user_id = "test-user-1"

        try:
            with pytest.raises(ValueError, match="flow_id required"):
                dispatch = await FlowDispatch.stage(FlowRun(
                    flow_id=flow_id,
                    session_id=session_id,
                    task_id=f"task-{session_id}",
                    context_id=session_id.split(":", 1)[1],
                    user_id="test-user-1",
                    content="Test",
                    context_data=mock_context.to_dict(),
                    background_kind="flow_task",
                ))
                await process_flow_task(
                    session_id=dispatch.session_id, dispatch_id=dispatch.dispatch_id, di=di,
                )

            set_context(mock_context)
            persisted = await di.workflow_runtime.get_state(session_id)
            assert persisted is not None
            assert persisted.terminal_task_state == "failed"
            assert "flow_id required" in (persisted.terminal_task_error or "")
        finally:
            set_context(mock_context)
            await di.workflow_runtime.delete_state(session_id)
            await FlowConfig.delete_by_flow_id(flow_id)


class TestProcessAgentTaskResume:
    """Тесты resume через process_flow_task."""

    @pytest.fixture
    async def setup_flow_with_state(self, app, di, unique_id):
        """Создает flow и state для тестов resume."""
        from apps.flows.src.state.interrupt import (
            InterruptData,
            InterruptSystemContext,
            UserMessageInterrupt,
        )

        flow_config = FlowConfig(
            flow_id="interrupt_test_flow",
            name="Interrupt Test Agent",
            entry="main",
            nodes={
                "main": {
                    "node_type": "code",
                    "code": "async def run(args, state):\n    state['response'] = 'Resumed'\n    return state",
                }
            },
            edges=[{"from_node": "main", "to_node": None}],
        )
        await FlowConfig.create_version(flow_config)

        session_id = f"interrupt_test_flow:interrupt-session-{unique_id}"
        workflow_runtime = di.workflow_runtime
        await workflow_runtime.save_state(
            session_id,
            {
                "task_id": f"task-{session_id}",
                "context_id": f"interrupt-session-{unique_id}",
                "user_id": "test-user",
                "session_id": session_id,
                "current_node": "main",
                "interrupt": InterruptData(
                    body=UserMessageInterrupt(question="What is your name?"),
                    system=InterruptSystemContext(
                        task_id=f"task-{session_id}",
                        context_id=f"interrupt-session-{unique_id}",
                    ),
                ).model_dump(mode="json"),
                "branch_id": "default",
                "content": "Hello",
            },
        )
        return session_id

    @pytest.mark.asyncio
    async def test_process_flow_task_resumes_flow(
        self, app, di, setup_flow_with_state, mock_context
    ):
        """process_flow_task с is_resume=True продолжает flow."""
        session_id = setup_flow_with_state
        mock_context.session_id = session_id
        mock_context.flow_id = "interrupt_test_flow"
        dispatch = await FlowDispatch.stage(FlowRun(
            flow_id="interrupt_test_flow",
            session_id=session_id,
            task_id=f"task-{session_id}",
            context_id=session_id.split(":", 1)[1],
            user_id="test-user",
            content="My name is Test",
            is_resume=True,
            context_data=mock_context.to_dict(),
            background_kind="flow_task",
        ))
        result = await process_flow_task(
            session_id=dispatch.session_id, dispatch_id=dispatch.dispatch_id, di=di,
        )

        assert result is not None
        assert "task_state" in result

    @pytest.mark.asyncio
    async def test_process_flow_task_resume_raises_on_unknown_flow(
        self, app, di, unique_id, mock_context
    ):
        """process_flow_task с is_resume выбрасывает ошибку для несуществующего flow."""
        session_id = f"nonexistent_flow:test-session-{unique_id}"
        mock_context.session_id = session_id
        mock_context.flow_id = "nonexistent_flow"
        with pytest.raises(ValueError, match="Flow.*не найден|Agent.*не найден|not found"):
            dispatch = await FlowDispatch.stage(FlowRun(
                flow_id="nonexistent_flow",
                session_id=session_id,
                task_id=f"task-{session_id}",
                context_id=session_id.split(":", 1)[1],
                user_id="test-user",
                content="Test answer",
                is_resume=True,
                context_data=mock_context.to_dict(),
                background_kind="flow_task",
            ))
            await process_flow_task(
                session_id=dispatch.session_id, dispatch_id=dispatch.dispatch_id, di=di,
            )


class TestProcessFlowTaskSequentialLlmNodes:
    """process_flow_task обходит граф: несколько llm_node подряд по рёбрам."""

    @pytest.fixture
    async def two_llm_flow_id(self, app, di, unique_id):

        flow_id = f"two_llm_seq_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Two LLM sequential",
            entry="first",
            nodes={
                "first": {
                    "node_type": "llm_node",
                    "prompt": "Reply exactly: FIRST_OK",
                    "tools": [],
                },
                "second": {
                    "node_type": "llm_node",
                    "prompt": "Reply exactly: SECOND_OK",
                    "tools": [],
                },
            },
            edges=[{"from_node": "first", "to_node": "second"}],
        )
        await FlowConfig.create_version(flow_config)
        return flow_id

    @pytest.mark.asyncio
    async def test_both_llm_nodes_run_via_process_task(
        self,
        app,
        di,
        two_llm_flow_id,
        unique_id,
        mock_context,
        mock_llm_with_queue,
    ):
        mock_llm_with_queue(["FIRST_OK", "SECOND_OK"])
        flow_id = two_llm_flow_id
        ctx = f"ctx-{unique_id}"
        session_id = f"{flow_id}:{ctx}"
        mock_context.session_id = session_id
        mock_context.flow_id = flow_id
        mock_context.user.user_id = "test-user-1"

        dispatch = await FlowDispatch.stage(FlowRun(
            flow_id=flow_id,
            session_id=session_id,
            task_id=f"task-{session_id}",
            context_id=session_id.split(":", 1)[1],
            user_id="test-user-1",
            content="hello",
            context_data=mock_context.to_dict(),
            background_kind="flow_task",
        ))
        result = await process_flow_task(
            session_id=dispatch.session_id, dispatch_id=dispatch.dispatch_id, di=di,
        )

        assert result["task_state"] == "completed"
        assert result["response"] == "SECOND_OK"

        set_context(mock_context)
        saved = await di.workflow_runtime.get_state(session_id)
        assert saved is not None
        assert "first" in saved.node_history
        assert "second" in saved.node_history


class TestExecuteTool:
    """Тесты execute_tool."""

    @pytest.fixture
    def calculator_config(self):
        """Inline конфиг calculator tool."""
        return {
            "tool_id": "test_calculator",
            "description": "Calculator for tests",
            "parameters_schema": EXPRESSION_PARAMETERS_SCHEMA,
            "code": """
async def run(args, state):
    import re

    expr = args.get("expression", "0")

    # Простой калькулятор без eval/ast
    # Поддерживает +, -, *, / с учётом приоритета
    def parse_expr(s):
        s = s.replace(" ", "")
        return parse_add_sub(s, 0)[0]

    def parse_add_sub(s, i):
        left, i = parse_mul_div(s, i)
        while i < len(s) and s[i] in "+-":
            op = s[i]
            right, i = parse_mul_div(s, i + 1)
            left = left + right if op == "+" else left - right
        return left, i

    def parse_mul_div(s, i):
        left, i = parse_atom(s, i)
        while i < len(s) and s[i] in "*/":
            op = s[i]
            right, i = parse_atom(s, i + 1)
            left = left * right if op == "*" else left / right
        return left, i

    def parse_atom(s, i):
        if s[i] == "(":
            val, i = parse_add_sub(s, i + 1)
            return val, i + 1  # skip )
        # parse number
        j = i
        while j < len(s) and (s[j].isdigit() or s[j] == "."):
            j += 1
        return float(s[i:j]), j

    result = parse_expr(expr)
    return str(int(result) if result == int(result) else result)
""",
        }

    @pytest.mark.asyncio
    async def test_execute_tool_calculator(self, app, calculator_config, di):
        """execute_tool выполняет calculator tool."""
        from apps.flows.src.state import ExecutionState

        state = ExecutionState(
            task_id="test",
            context_id="test",
            user_id="test",
            session_id="test:test"
        )

        result = await execute_tool(
            calculator_config,
            {"expression": "2 + 2"},
            state.model_dump(exclude_none=False), di=di
        )

        assert result["tool_id"] == "test_calculator"
        assert "4" in result["result"]

    @pytest.mark.asyncio
    async def test_execute_tool_returns_result_structure(self, app, calculator_config, di):
        """execute_tool возвращает структуру с tool_id и result."""
        from apps.flows.src.state import ExecutionState

        state = ExecutionState(
            task_id="test",
            context_id="test",
            user_id="test",
            session_id="test:test"
        )

        result = await execute_tool(
            calculator_config,
            {"expression": "10 * 5"},
            state.model_dump(exclude_none=False), di=di
        )

        assert "tool_id" in result
        assert "result" in result
        assert result["tool_id"] == "test_calculator"
        assert "50" in result["result"]

    @pytest.mark.asyncio
    async def test_execute_tool_with_state(self, app, calculator_config, di):
        """execute_tool получает state."""
        from apps.flows.src.state import ExecutionState

        state = ExecutionState(
            task_id="test",
            context_id="test",
            user_id="test",
            session_id="test:test",
            some_context="value"
        )

        result = await execute_tool(
            calculator_config,
            {"expression": "7 - 3"},
            state.model_dump(exclude_none=False), di=di
        )

        assert "4" in result["result"]

    @pytest.mark.asyncio
    async def test_execute_tool_raises_on_unknown_tool(self, app, di):
        """execute_tool выбрасывает ошибку для tool без code."""
        from apps.flows.src.state import ExecutionState

        state = ExecutionState(
            task_id="test",
            context_id="test",
            user_id="test",
            session_id="test:test"
        )

        with pytest.raises(ValueError, match="code"):
            await execute_tool(
                {"tool_id": "no_code_tool"},
                {},
                state.model_dump(exclude_none=False), di=di
            )

    @pytest.mark.asyncio
    async def test_execute_tool_handles_interrupt(self, app, di):
        """execute_tool обрабатывает FlowInterrupt."""
        from apps.flows.src.state import ExecutionState

        state = ExecutionState(
            task_id="test",
            context_id="test",
            user_id="test",
            session_id="test:test"
        )

        ask_user_config = {
            "tool_id": "test_ask_user",
            "description": "Ask user question",
            "parameters_schema": QUESTION_PARAMETERS_SCHEMA,
            "code": """
async def run(args, state):
    question = args.get("question", "")
    raise FlowInterrupt(question=question)
""",
        }
        result = await execute_tool(
            ask_user_config,
            {"question": "What is your name?"},
            state.model_dump(exclude_none=False), di=di
        )

        assert result["tool_id"] == "test_ask_user"
        assert result["result"] is None
        assert "interrupt" in result
        assert result["interrupt"]["body"]["question"] == "What is your name?"

    @pytest.mark.asyncio
    async def test_execute_tool_complex_expression(self, app, calculator_config, di):
        """execute_tool с комплексным выражением."""
        from apps.flows.src.state import ExecutionState

        state = ExecutionState(
            task_id="test",
            context_id="test",
            user_id="test",
            session_id="test:test"
        )

        result = await execute_tool(
            calculator_config,
            {"expression": "(10 + 5) * 2 - 8 / 4"},
            state.model_dump(exclude_none=False), di=di
        )

        assert result["tool_id"] == "test_calculator"
        assert "28" in result["result"]
