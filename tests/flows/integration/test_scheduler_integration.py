"""Интеграционные тесты расписаний с Redis, PostgreSQL и воркерами TaskIQ."""

import asyncio
import datetime
from typing import Literal

import pytest
from a2a.types.a2a_pb2 import TASK_STATE_COMPLETED
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.models import Edge, FlowConfig
from apps.flows.src.models.a2a_projection import A2ATaskProjection
from apps.flows.src.models.scheduled_task import ContentType, ScheduledTaskInfo
from apps.flows.src.models.scheduled_task_payload import FlowScheduledTaskPayload
from apps.flows.src.services.schedule_service import ScheduleService
from apps.flows.src.state import ExecutionState
from apps.flows.src.tasks.scheduled_tasks import schedule_run
from apps.flows.src.tasks.task_names import TASK_EXECUTE_SCHEDULED
from apps.frontend.di import FrontendDi
from core.a2a import extract_text_from_task_json, task_to_json_dict
from core.authz.models import AuthzObject
from core.clients.scheduler_client import SchedulerClient
from core.clients.service_client import ServiceClient, ServiceClientError
from core.context import get_context, reset_context, set_context
from core.context.job_context import build_job_context
from core.identity.flow_employee import flow_employee_user_id
from core.models.identity_models import Company, User
from core.scheduler.models import PlatformScheduledTask, PlatformScheduleType, ScheduledTaskStatus
from core.tasks import enqueue
from core.types import require_json_object
from tests.fixtures.auth import seed_principal, service_client_asgi_auth_context
from tests.fixtures.clients import ServiceClients
from tests.fixtures.flow_graphs import dialog_graph, scheduled_identity_graph
from tests.fixtures.taskiq_timeouts import TASKIQ_WAIT_RESULT_TIMEOUT_SECONDS
from tests.fixtures.variables_helpers import upsert_static_variable_via_secrets_http
from tests.flows._flow_ui_session import completed_task_id, status_text
from tests.flows._flow_versions import FLOWS, persist_owned_flow, publish_flow
from tests.flows.fixtures.state import workflow_state

pytestmark = [
    pytest.mark.integration,
    pytest.mark.real_taskiq,
    pytest.mark.usefixtures("taskiq_worker", "taskiq_scheduler"),
]


@pytest.fixture
def scheduler_client() -> SchedulerClient:
    return SchedulerClient(ServiceClient())


@pytest.fixture
def schedule_service(scheduler_client: SchedulerClient) -> ScheduleService:
    """ScheduleService, как его собирает процесс flows: control-plane scheduler по HTTP."""
    return ScheduleService(scheduler_client=scheduler_client)


@pytest.mark.usefixtures("app")
class TestScheduleService:
    """Тесты ScheduleService напрямую."""

    @pytest.mark.asyncio
    async def test_schedule_one_time_task_creates_in_db(
        self, unique_id: str, schedule_service: ScheduleService
    ) -> None:
        """schedule_one_time_task создает запись в PostgreSQL."""

        service = schedule_service
        run_at = datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=1)
        flow_id = f"test_agent_{unique_id}"
        session_id = f"{flow_id}:{unique_id}"
        task = await service.schedule_one_time_task(
            flow_id=flow_id,
            session_id=session_id,
            user_id=f"test-user-{unique_id}",
            run_at=run_at,
            content_type=ContentType.MESSAGE,
            content="Test reminder",
            description="Test one-time task",
        )
        assert task.schedule_task_id is not None
        assert task.schedule_type == "one_time"
        assert task.content_type == "message"
        assert task.content == "Test reminder"
        assert task.status == "pending"
        saved_task = await PlatformScheduledTask.get(task.schedule_task_id)
        assert saved_task is not None
        assert (
            FlowScheduledTaskPayload.model_validate(saved_task.payload).content == "Test reminder"
        )

    @pytest.mark.asyncio
    async def test_schedule_cron_task_creates_in_db(
        self, unique_id: str, schedule_service: ScheduleService
    ) -> None:
        """schedule_cron_task создает периодическую задачу."""

        service = schedule_service
        flow_id = f"test_agent_{unique_id}"
        session_id = f"{flow_id}:{unique_id}"
        task = await service.schedule_cron_task(
            flow_id=flow_id,
            session_id=session_id,
            user_id=f"test-user-{unique_id}",
            cron="0 9 * * *",
            timezone="Europe/Moscow",
            content_type=ContentType.MESSAGE,
            content="Daily reminder",
            description="Daily morning task",
        )
        assert task.schedule_task_id is not None
        assert task.schedule_type == "cron"
        assert task.cron == "0 9 * * *"
        saved_task = await PlatformScheduledTask.get(task.schedule_task_id)
        assert saved_task is not None
        assert saved_task.cron == "0 9 * * *"
        assert saved_task.timezone == task.timezone == "Europe/Moscow"

    @pytest.mark.asyncio
    async def test_schedule_interval_task_creates_in_db(
        self, unique_id: str, schedule_service: ScheduleService
    ) -> None:
        """schedule_interval_task создает интервальную задачу."""

        service = schedule_service
        flow_id = f"test_agent_{unique_id}"
        session_id = f"{flow_id}:{unique_id}"
        task = await service.schedule_interval_task(
            flow_id=flow_id,
            session_id=session_id,
            user_id=f"test-user-{unique_id}",
            interval_minutes=30,
            content_type=ContentType.MESSAGE,
            content="Drink water",
            description="Hydration reminder",
        )
        assert task.schedule_task_id is not None
        assert task.schedule_type == "interval"
        assert task.interval_minutes == 30
        saved_task = await PlatformScheduledTask.get(task.schedule_task_id)
        assert saved_task is not None
        assert saved_task.interval_seconds == 30 * 60

    @pytest.mark.asyncio
    async def test_list_tasks_returns_session_tasks(
        self, unique_id: str, schedule_service: ScheduleService
    ) -> None:
        """list_tasks возвращает задачи сессии."""

        service = schedule_service
        flow_id = f"test_agent_{unique_id}"
        session_id = f"{flow_id}:{unique_id}"
        _ = await service.schedule_one_time_task(
            flow_id=flow_id,
            session_id=session_id,
            user_id=f"test-user-{unique_id}",
            run_at=datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=1),
            content_type=ContentType.MESSAGE,
            content="Task 1",
        )
        _ = await service.schedule_cron_task(
            flow_id=flow_id,
            session_id=session_id,
            user_id=f"test-user-{unique_id}",
            cron="0 10 * * *",
            timezone="UTC",
            content_type=ContentType.MESSAGE,
            content="Task 2",
        )
        tasks = await service.list_tasks(session_id=session_id)
        assert len(tasks) >= 2
        contents = [t.content for t in tasks]
        assert "Task 1" in contents
        assert "Task 2" in contents

    @pytest.mark.asyncio
    async def test_cancel_task_updates_status(
        self, unique_id: str, schedule_service: ScheduleService
    ) -> None:
        """cancel_task меняет статус на cancelled."""

        service = schedule_service
        flow_id = f"test_agent_{unique_id}"
        session_id = f"{flow_id}:{unique_id}"
        task = await service.schedule_one_time_task(
            flow_id=flow_id,
            session_id=session_id,
            user_id=f"test-user-{unique_id}",
            run_at=datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=1),
            content_type=ContentType.MESSAGE,
            content="To be cancelled",
        )
        success = await service.cancel_task(task.schedule_task_id)
        assert success is True
        cancelled_task = await PlatformScheduledTask.get(task.schedule_task_id)
        assert cancelled_task is not None
        assert cancelled_task.status == "cancelled"

    @pytest.mark.asyncio
    async def test_cancel_nonexistent_task_returns_false(
        self, schedule_service: ScheduleService
    ) -> None:
        """cancel_task возвращает False для несуществующей задачи."""
        service = schedule_service
        success = await service.cancel_task("nonexistent-task-id")
        assert success is False


class TestSchedulingTools:
    """Тесты scheduling tools через di.tool_registry."""

    @pytest.fixture
    def scheduled_state(self, signed_tool_actor: str, unique_id: str) -> ExecutionState:
        return workflow_state(
            flow_id=f"test_agent_{unique_id}", unique_id=unique_id, user_id=signed_tool_actor,
        )

    @pytest.mark.asyncio
    async def test_schedule_one_time_task_tool(
        self, di: FlowsDi, scheduled_state: ExecutionState
    ) -> None:
        """Tool schedule_one_time_task создает задачу."""
        tool = await di.tool_registry.materialize({"tool_id": "schedule_one_time_task"})
        state = scheduled_state
        run_at = (datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=2)).isoformat()
        result = await tool.run(
            {
                "run_at": run_at,
                "content_type": "message",
                "content": "Tool test reminder",
                "description": "Created by tool",
            },
            state,
        )
        assert isinstance(result, dict)
        assert result["content"] == "Tool test reminder"
        assert result["schedule_type"] == "one_time"
        assert len(state.scheduled_tasks) == 1
        assert state.scheduled_tasks[0]["content"] == "Tool test reminder"

    @pytest.mark.asyncio
    async def test_schedule_cron_task_tool(
        self, di: FlowsDi, scheduled_state: ExecutionState
    ) -> None:
        """Tool schedule_cron_task создает периодическую задачу."""
        tool = await di.tool_registry.materialize({"tool_id": "schedule_cron_task"})
        state = scheduled_state
        result = await tool.run(
            {
                "cron": "0 8 * * 1-5",
                "timezone": "Europe/Moscow",
                "content_type": "message",
                "content": "Weekday morning reminder",
                "description": "Work days only",
            },
            state,
        )
        assert isinstance(result, dict)
        assert result["schedule_type"] == "cron"
        assert result["cron"] == "0 8 * * 1-5"
        assert result["timezone"] == "Europe/Moscow"
        assert len(state.scheduled_tasks) == 1

    @pytest.mark.asyncio
    async def test_schedule_interval_task_tool(
        self, di: FlowsDi, scheduled_state: ExecutionState
    ) -> None:
        """Tool schedule_interval_task создает интервальную задачу."""
        tool = await di.tool_registry.materialize({"tool_id": "schedule_interval_task"})
        state = scheduled_state
        result = await tool.run(
            {"interval_minutes": 60, "content_type": "message", "content": "Hourly check"}, state
        )
        assert isinstance(result, dict)
        assert result["schedule_type"] == "interval"
        assert result["interval_minutes"] == 60
        assert len(state.scheduled_tasks) == 1

    @pytest.mark.asyncio
    async def test_list_scheduled_tasks_tool(
        self, di: FlowsDi, scheduled_state: ExecutionState
    ) -> None:
        """Tool list_scheduled_tasks показывает задачи."""
        schedule_tool = await di.tool_registry.materialize({"tool_id": "schedule_one_time_task"})
        list_tool = await di.tool_registry.materialize({"tool_id": "list_scheduled_tasks"})
        state = scheduled_state
        run_at = (datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=3)).isoformat()
        _ = await schedule_tool.run(
            {"run_at": run_at, "content_type": "message", "content": "List test task"}, state
        )
        result = await list_tool.run({}, state)
        assert isinstance(result, dict)
        items = result["items"]
        assert isinstance(items, list)
        assert any(
            isinstance(item, dict) and item.get("content") == "List test task" for item in items
        )

    @pytest.mark.asyncio
    async def test_cancel_scheduled_task_tool(
        self, di: FlowsDi, scheduled_state: ExecutionState
    ) -> None:
        """Tool cancel_scheduled_task отменяет задачу."""
        schedule_tool = await di.tool_registry.materialize({"tool_id": "schedule_one_time_task"})
        cancel_tool = await di.tool_registry.materialize({"tool_id": "cancel_scheduled_task"})
        state = scheduled_state
        run_at = (datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=4)).isoformat()
        _ = await schedule_tool.run(
            {"run_at": run_at, "content_type": "message", "content": "To cancel via tool"}, state
        )
        schedule_task_id = state.scheduled_tasks[0]["schedule_task_id"]
        result = await cancel_tool.run({"schedule_task_id": schedule_task_id}, state)
        assert isinstance(result, dict)
        assert result["cancelled"] is True
        assert result["schedule_task_id"] == schedule_task_id
        assert len(state.scheduled_tasks) == 0

    @pytest.mark.asyncio
    async def test_schedule_tool_call_task(
        self, di: FlowsDi, scheduled_state: ExecutionState
    ) -> None:
        """Можно запланировать вызов tool."""
        tool = await di.tool_registry.materialize({"tool_id": "schedule_one_time_task"})
        state = scheduled_state
        run_at = (datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=5)).isoformat()
        result = await tool.run(
            {
                "run_at": run_at,
                "content_type": "tool_call",
                "content": "calculator",
                "tool_args": {"expression": "2+2"},
                "description": "Scheduled calculation",
            },
            state,
        )
        assert isinstance(result, dict)
        assert result["content_type"] == "tool_call"
        assert result["content"] == "calculator"
        task_data = state.scheduled_tasks[0]
        assert task_data["content_type"] == "tool_call"
        assert task_data["content"] == "calculator"
        assert task_data["tool_args"] == {"expression": "2+2"}


async def _wait_for_execution(company_id: str, schedule_task_id: str) -> None:
    async with asyncio.timeout(TASKIQ_WAIT_RESULT_TIMEOUT_SECONDS):
        while True:
            updated = await PlatformScheduledTask.by_schedule_task_id(
                company_id=company_id,
                schedule_task_id=schedule_task_id,
            )
            assert updated is not None
            if updated.status in (ScheduledTaskStatus.EXECUTED, ScheduledTaskStatus.FAILED):
                break
            await asyncio.sleep(0.1)
    assert updated.status == ScheduledTaskStatus.EXECUTED, updated.error_message


class TestScheduledTaskExecution:
    """Тесты выполнения scheduled tasks через worker."""

    @pytest.mark.asyncio
    async def test_one_time_task_executes_through_a2a(
        self,
        di: FlowsDi,
        unique_id: str,
        schedule_service: ScheduleService,
        system_user_id: str,
    ):
        """Воркер расписания отправляет сообщение, завершение фиксирует воркер flow."""

        flow_id = f"scheduler_test_agent_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Scheduler Test Agent",
            entry="main",
            nodes={
                "main": {
                    "node_type": "code",
                    "code": "async def run(args, state):\n    state['response'] = f\"Received: {state.get('content', '')}\"\n    return state",
                }
            },
            edges=[Edge(from_node="main", to_node=None)],
        )
        await persist_owned_flow(di, flow_config)
        service = schedule_service
        context_id = f"scheduled:{unique_id}"
        session_id = f"{flow_id}:{context_id}"
        user_id = system_user_id
        task = await service.schedule_one_time_task(
            flow_id=flow_id,
            session_id=session_id,
            user_id=user_id,
            run_at=datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=1),
            content_type=ContentType.MESSAGE,
            content="Scheduled message test",
        )
        handle = await enqueue(
            TASK_EXECUTE_SCHEDULED,
            schedule_task_id=task.schedule_task_id,
            flow_id=flow_id,
            session_id=session_id,
            user_id=user_id,
            content_type=ContentType.MESSAGE.value,
            content="Scheduled message test",
            company_id="system",
            background_kind="background",
        )
        delivery = await handle.wait_result(timeout=TASKIQ_WAIT_RESULT_TIMEOUT_SECONDS)
        assert not delivery.is_err, delivery.error
        result = require_json_object(delivery.return_value, "scheduled delivery")
        assert (
            require_json_object(result["status"], "scheduled status")["state"]
            == "TASK_STATE_SUBMITTED"
        )
        assert result["contextId"] == context_id
        await _wait_for_execution("system", task.schedule_task_id)
        task_id = result["id"]
        assert isinstance(task_id, str)
        completed = await A2ATaskProjection.any_task_for_owner(
            company_id="system",
            owner_user_id=user_id,
            task_id=task_id,
        )
        assert completed is not None
        assert completed.context_id == context_id
        assert completed.status.state == TASK_STATE_COMPLETED
        assert (
            extract_text_from_task_json(task_to_json_dict(completed))
            == "Received: Scheduled message test"
        )

    @pytest.mark.asyncio
    @pytest.mark.no_test_doubles
    @pytest.mark.no_service_client_patch
    @pytest.mark.parametrize("action", ["cancel", "execute"])
    async def test_employee_schedule_keeps_company_and_curator_bindings_separate(
        self,
        action: Literal["cancel", "execute"],
        di: FlowsDi,
        frontend_di: FrontendDi,
        unique_id: str,
        flows_client_http: AsyncClient,
        service_clients: ServiceClients,
        secrets_service: None,
        scheduler_client: SchedulerClient,
        schedule_service: ScheduleService,
    ) -> None:
        """Фоновая задача принадлежит сотруднику. Личные значения куратора остаются у куратора."""
        _ = secrets_service
        first = await seed_principal(frontend_di, unique_id=f"schedule-a-{unique_id}")
        second = await seed_principal(frontend_di, unique_id=f"schedule-b-{unique_id}")
        label = f"label_{unique_id}"
        personal = f"curator_{unique_id}"
        context_id = f"scheduled-{unique_id}"
        for owner in (first, second):
            async with service_clients.open("secrets", owner.headers) as client:
                _ = await upsert_static_variable_via_secrets_http(client, label, owner.company_id)
                _ = await upsert_static_variable_via_secrets_http(
                    client, personal, f"personal-{owner.user_id}", secret=True, scope="user"
                )
            with service_client_asgi_auth_context(owner.headers):
                values = await di.variables_service.get_company_variables_map()
                assert values[personal] == f"personal-{owner.user_id}"

        for owner, other in ((first, second), (second, first)):
            flow_id = f"daily_{owner.company_id}"
            graph = (
                scheduled_identity_graph(flow_id, label)
                if action == "execute"
                else dialog_graph(flow_id=flow_id, name="Daily")
            )
            graph["employee"] = {
                "enabled": True,
                "roles": ["member"],
                "curator_user_ids": [owner.user_id],
            }
            version = await publish_flow(flows_client_http, owner, graph)
            employee_id = flow_employee_user_id(flow_id)
            company = AuthzObject.company(owner.company_id)
            try:
                assert await di.authz_service.can_view(company, user_id=employee_id)
                assert not await di.authz_service.can_view(
                    AuthzObject.company(other.company_id), user_id=employee_id
                )
                obj = AuthzObject.flow(flow_id, company_id=owner.company_id)
                assert await di.authz_service.can_view(obj, user_id=employee_id)
                assert not await di.authz_service.can_edit(obj, user_id=employee_id)
                tenant = await Company.get(owner.company_id)
                employee = await User.get(employee_id)
                assert tenant is not None and employee is not None
                session_id = f"{flow_id}:{context_id}"
                context = build_job_context(
                    company=tenant,
                    user=employee,
                    host="test",
                    trace_id=unique_id,
                    session_id=session_id,
                    channel="scheduler",
                )
                assert not await di.authz_service.can_admin(company, user_id=employee_id)
                assert await di.authz_service.can_admin(company, user_id=owner.user_id)

                async def create_schedule() -> ScheduledTaskInfo:
                    return await schedule_service.schedule_one_time_task(
                        flow_id=flow_id,
                        session_id=session_id,
                        user_id=employee_id,
                        run_at=datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=1),
                        content_type=ContentType.MESSAGE,
                        content="daily",
                    )

                previous = get_context()
                token = set_context(context)
                try:
                    available = await di.variables_service.get_company_variables_map()
                    assert available[label] == owner.company_id
                    assert personal not in available
                    with pytest.raises(ServiceClientError) as denied:
                        _ = await create_schedule()
                    assert denied.value.status_code == 403
                finally:
                    reset_context(token)
                assert get_context() is previous
                with service_client_asgi_auth_context(owner.headers):
                    scheduled = await create_schedule()
                    saved = await scheduler_client.get_schedule(scheduled.schedule_task_id)
                    assert saved.created_by_user_id == owner.user_id
                    assert saved.company_id == owner.company_id
                    assert FlowScheduledTaskPayload.model_validate(
                        saved.payload
                    ) == FlowScheduledTaskPayload(
                        company_id=owner.company_id,
                        schedule_task_id=scheduled.schedule_task_id,
                        flow_id=flow_id,
                        session_id=session_id,
                        user_id=employee_id,
                        content_type=ContentType.MESSAGE,
                        content="daily",
                    )
                    if action == "cancel":
                        assert saved.status == ScheduledTaskStatus.PENDING
                        cancelled = await scheduler_client.cancel_schedule(
                            scheduled.schedule_task_id
                        )
                        assert cancelled.status == ScheduledTaskStatus.CANCELLED
                        current = await scheduler_client.get_schedule(scheduled.schedule_task_id)
                        assert current.company_id == owner.company_id
                        assert current.status == ScheduledTaskStatus.CANCELLED
                    else:
                        _ = await scheduler_client.run_schedule_now(scheduled.schedule_task_id)
                if action == "cancel":
                    assert not await A2ATaskProjection.objects.filter(
                        company_id=owner.company_id, session_id=session_id
                    ).exists()
                else:
                    await _wait_for_execution(owner.company_id, scheduled.schedule_task_id)
                    completed = await A2ATaskProjection.objects.filter(
                        company_id=owner.company_id, session_id=session_id
                    ).get()
                    assert completed.owner_user_id == employee_id
                    assert completed.context_id == context_id
                    assert completed.flow_config_version == version
                    assert completed_task_id(completed.task_json) == completed.task_id
                    assert (
                        status_text(completed.task_json)
                        == f"{owner.company_id}/{employee_id}/{owner.company_id}"
                    )
            finally:
                removed = await flows_client_http.delete(FLOWS + flow_id, headers=owner.headers)
                _ = removed.raise_for_status()
            assert not await di.authz_service.can_view(company, user_id=employee_id)

    @pytest.mark.asyncio
    async def test_tool_call_task_executes_tool(
        self,
        di: FlowsDi,
        unique_id: str,
        schedule_service: ScheduleService,
        system_user_id: str,
    ):
        """Tool call задача вызывает указанный tool."""

        flow_id = f"test_agent_{unique_id}"
        flow_config = FlowConfig(
            flow_id=flow_id,
            name="Scheduler Tool Agent",
            entry="main",
            nodes={
                "main": {
                    "node_type": "code",
                    "code": "async def run(args, state):\n    return state",
                }
            },
            edges=[Edge(from_node="main", to_node=None)],
        )
        await persist_owned_flow(di, flow_config)
        service = schedule_service
        session_id = f"{flow_id}:{unique_id}"
        user_id = system_user_id
        task = await service.schedule_one_time_task(
            flow_id=flow_id,
            session_id=session_id,
            user_id=user_id,
            run_at=datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=1),
            content_type=ContentType.TOOL_CALL,
            content="calculator",
            tool_args={"expression": "10+5"},
        )
        handle = await enqueue(
            TASK_EXECUTE_SCHEDULED,
            schedule_task_id=task.schedule_task_id,
            flow_id=flow_id,
            session_id=session_id,
            user_id=user_id,
            content_type=ContentType.TOOL_CALL.value,
            content="calculator",
            tool_args={"expression": "10+5"},
            company_id="system",
            background_kind="background",
        )
        delivery = await handle.wait_result(timeout=TASKIQ_WAIT_RESULT_TIMEOUT_SECONDS)
        assert not delivery.is_err, delivery.error
        result = require_json_object(delivery.return_value, "scheduled delivery")
        assert result["tool"] == "calculator"
        assert "15" in str(result["result"])

@pytest.mark.parametrize("final_status", [ScheduledTaskStatus.CANCELLED, ScheduledTaskStatus.PAUSED])
@pytest.mark.parametrize("fails", [False, True])
async def test_flow_completion_preserves_concurrent_stop(
    unique_id: str, final_status: ScheduledTaskStatus, fails: bool,
) -> None:
    task = await PlatformScheduledTask.upsert_by_schedule_task_id(PlatformScheduledTask(
        schedule_task_id=unique_id, company_id="system", schedule_id=f"binding-{unique_id}",
        target_service="flows", task_name=TASK_EXECUTE_SCHEDULED.name,
        schedule_type=PlatformScheduleType.ONE_TIME, run_at=datetime.datetime.now(datetime.UTC),
    ))

    async def finish() -> None:
        async with schedule_run(task.company_id, task.schedule_task_id):
            assert await PlatformScheduledTask.change_schedule_status(task, final_status)
            if fails:
                raise RuntimeError("execution stopped")

    if fails:
        with pytest.raises(RuntimeError, match="execution stopped"):
            await finish()
    else:
        await finish()
    saved = await PlatformScheduledTask.by_schedule_task_id(task.company_id, unique_id)
    assert saved is not None and saved.status == final_status
    assert saved.schedule_id is None and saved.next_run_at is None and saved.error_message is None
