"""
Тесты для tasks.

Используется реальный Redis (через docker-compose-test.yaml).
"""

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

import apps.idle.tasks.calendar_sync_tasks as calendar_sync_tasks
from apps.flows.src.models import Edge, FlowConfig
from apps.flows.src.models.flow_dispatch import FlowDispatch, FlowRun
from apps.flows.src.tasks.flow_tasks import process_flow_task
from apps.flows.src.tasks.tool_tasks import execute_tool
from core.context import get_context, set_context
from core.integrations.models import IntegrationCredential, IntegrationProvider
from core.models.calendar_models import CalendarEvent, CalendarEventSource
from core.tasks.registry import queue_broker
from core.types import JsonObject, require_json_object
from tests.flows.fixtures.state import workflow_state
from tests.flows.fixtures.tools import inline_calculator

broker = queue_broker("flows_worker")
if broker is None:
    raise RuntimeError("flows_worker broker is not registered")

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
async def test_calendar_sync_tick_returns_zero_when_disabled(monkeypatch, idle_worker_di):
    class _FakeCalendarSync:
        enabled = False

    class _FakeDatabase:
        shared_url = "postgresql://test"

    class _FakeSettings:
        calendar_sync = _FakeCalendarSync()
        database = _FakeDatabase()

    monkeypatch.setattr(calendar_sync_tasks, "get_settings", lambda: _FakeSettings())

    result = await calendar_sync_tasks.calendar_sync_tick(di=idle_worker_di)
    assert result["integrations_total"] == 0
    assert result["notifications_sent"] == 0


@pytest.mark.asyncio
async def test_calendar_sync_tick_detects_new_events_and_sends_notification(
    monkeypatch, idle_worker_di, unique_id: str,
):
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

    def event(key: str) -> CalendarEvent:
        return CalendarEvent(
            event_id=f"{key}-{unique_id}", company_id=credential.company_id,
            source_id=key, source=CalendarEventSource.GOOGLE, kind="meeting", title=key,
            start_at=now, end_at=now + timedelta(hours=1), timezone="UTC",
        )

    existing, created = event("existing-event"), event("new-event")

    class _FakeCalendarService:
        def __init__(self) -> None:
            self._list_calls = 0

        async def run_sync(self, **kwargs):
            _ = kwargs
            return {"imported": 1, "exported": 0}

        async def list_events_by_start_at_asc(self, **kwargs):
            _ = kwargs
            self._list_calls += 1
            # Replay the same provider delta to exercise notification deduplication.
            return [existing] if self._list_calls % 2 else [existing, created]

    sent_notifications = []

    async def _notify_user(user_id, notification):
        sent_notifications.append((user_id, notification.data["event_id"]))

    async def _list_credentials(cls, provider, service, *, limit):
        _ = (cls, service, limit)
        if provider == IntegrationProvider.GOOGLE:
            return [credential]
        return []

    task_di = replace(idle_worker_di, calendar_service=_FakeCalendarService())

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
    assert first["integrations_failed"] == second["integrations_failed"] == 0
    assert second["events_new"] == 1
    assert second["notifications_sent"] == 0
    assert sent_notifications == [(credential.user_id, created.event_id)]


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
            edges=[Edge(from_node="main", to_node=None)],
        )
        await FlowConfig.create_version(flow_config)

    @pytest.mark.asyncio
    @pytest.mark.sandbox_vm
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
            content="Test message",
            context=mock_context,
            background_kind="flow_task",
        ))
        result = await process_flow_task(
            session_id=dispatch.session_id, dispatch_id=dispatch.dispatch_id, di=di,
        )

        assert result is not None
        assert "response" in result
        assert "task_state" in result

    @pytest.mark.asyncio
    @pytest.mark.sandbox_vm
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
            content="Hello",
            context=mock_context,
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
                content="Test",
                context=mock_context,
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
            edges=[Edge(from_node="main", to_node=None)],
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
                    content="Test",
                    context=mock_context,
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
            edges=[Edge(from_node="main", to_node=None)],
        )
        await FlowConfig.create_version(flow_config)

        session_id = f"interrupt_test_flow:interrupt-session-{unique_id}"
        task_id = f"task-{session_id}"
        context_id = f"interrupt-session-{unique_id}"
        state = workflow_state(
            flow_id=flow_config.flow_id,
            task_id=task_id,
            context_id=context_id,
            user_id="test-user",
            current_nodes=["main"],
            interrupt=InterruptData(
                body=UserMessageInterrupt(question="What is your name?"),
                system=InterruptSystemContext(task_id=task_id, context_id=context_id),
            ),
            content="Hello",
        )
        _ = await di.workflow_runtime.record_state_event(session_id, state)
        return session_id

    @pytest.mark.asyncio
    @pytest.mark.sandbox_vm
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
            content="My name is Test",
            is_resume=True,
            context=mock_context,
            background_kind="flow_task",
        ))
        result = await process_flow_task(
            session_id=dispatch.session_id, dispatch_id=dispatch.dispatch_id, di=di,
        )

        assert result["task_state"] == "completed"
        persisted = await di.workflow_runtime.get_state(session_id)
        assert persisted is not None
        assert persisted.response == "Resumed"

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
                content="Test answer",
                is_resume=True,
                context=mock_context,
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
            edges=[Edge(from_node="first", to_node="second")],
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
            content="hello",
            context=mock_context,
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

    @pytest.mark.asyncio
    @pytest.mark.sandbox_vm
    @pytest.mark.parametrize(("expression", "fields", "expected"), [
        pytest.param("2 + 2", {}, "4", id="addition"),
        pytest.param("10 * 5", {}, "50", id="multiplication"),
        pytest.param("7 - 3", {"some_context": "value"}, "4", id="with-state"),
        pytest.param("(10 + 5) * 2 - 8 / 4", {}, "28", id="precedence"),
    ])
    async def test_execute_tool_calculator(
        self, app, di, signed_workflow, expression, fields, expected,
    ):
        state = signed_workflow(state_fields=fields)
        result = await execute_tool(
            inline_calculator("test_calculator"), {"expression": expression}, state.model_dump(mode="json"), di=di,
        )
        assert result["tool_id"] == "test_calculator"
        assert expected in result["result"]

    @pytest.mark.asyncio
    async def test_execute_tool_raises_on_unknown_tool(self, app, di, mock_context):
        """execute_tool выбрасывает ошибку для tool без code."""
        state = workflow_state()

        previous = get_context()
        with pytest.raises(ValueError, match="code"):
            await execute_tool(
                {"tool_id": "no_code_tool"}, {}, state.model_dump(mode="json"), mock_context.to_dict(), di=di,
            )
        assert get_context() is previous

    @pytest.mark.asyncio
    @pytest.mark.sandbox_vm
    async def test_execute_tool_handles_interrupt(self, app, di, signed_workflow):
        """execute_tool обрабатывает FlowInterrupt."""
        state = signed_workflow()

        ask_user_config: JsonObject = {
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
        interrupt = require_json_object(result["interrupt"])
        assert require_json_object(interrupt["body"])["question"] == "What is your name?"
