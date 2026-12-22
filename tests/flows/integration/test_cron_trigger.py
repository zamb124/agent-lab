"""Доставка cron в одноимённые графы двух компаний через вход Flows и Sandbox."""

from contextlib import AsyncExitStack

import pytest
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.models import FlowConfig, TriggerConfig, TriggerType
from apps.flows.src.models.a2a_projection import A2ATaskProjection
from apps.flows.src.tasks.cron_trigger_tasks import dispatch_cron_trigger
from apps.frontend.di import FrontendDi
from core.authz.models import AuthzObject
from core.context import get_context
from core.types import JsonObject, require_json_object
from tests.fixtures.auth import (
    Principal,
    seed_principal,
    service_client_asgi_auth_context,
    temporary_company_context,
)
from tests.fixtures.clients import ServiceClients
from tests.fixtures.flow_graphs import dialog_graph, scheduled_identity_graph
from tests.fixtures.variables_helpers import upsert_static_variable_via_secrets_http
from tests.flows._a2a_v1 import A2A_HEADERS, a2a_wait_task_by_id
from tests.flows._flow_ui_session import status_text
from tests.flows._flow_versions import FLOWS, publish_flow

pytestmark = [pytest.mark.asyncio, pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch]


async def _delete_flow(client: AsyncClient, actor: Principal, flow_id: str) -> None:
    deleted = await client.delete(FLOWS + flow_id, headers=actor.headers)
    _ = deleted.raise_for_status()


async def _dispatch(
    di: FlowsDi, actor: Principal, flow_id: str, schedule_task_id: str
) -> JsonObject:
    previous = get_context()
    try:
        return await dispatch_cron_trigger(
            company_id=actor.company_id,
            schedule_task_id=schedule_task_id,
            flow_id=flow_id,
            trigger_id="daily",
            di=di,
        )
    finally:
        assert get_context() is previous


async def test_cron_rechecks_owner_after_flow_deletion(
    di: FlowsDi,
    frontend_di: FrontendDi,
    flows_client_http: AsyncClient,
    unique_id: str,
) -> None:
    """Доставка после удаления графа не получает владельца одноимённого графа другой компании."""
    first = await seed_principal(frontend_di, unique_id=f"former-{unique_id}")
    second = await seed_principal(frontend_di, unique_id=f"current-{unique_id}")
    flow_id = f"removed_{unique_id}"
    graph = dialog_graph(flow_id=flow_id, name="Daily")
    schedule_id = f"daily-{unique_id}"
    _ = await publish_flow(flows_client_http, second, graph)
    try:
        _ = await publish_flow(flows_client_http, first, graph)
        with temporary_company_context(second.company_id):
            try:
                with pytest.raises(ValueError, match="cron trigger is missing"):
                    _ = await _dispatch(di, first, flow_id, schedule_id)
            finally:
                await _delete_flow(flows_client_http, first, flow_id)
            with pytest.raises(ValueError, match="has no owner"):
                _ = await _dispatch(di, first, flow_id, schedule_id)
            obj = AuthzObject.flow(flow_id, company_id=second.company_id)
            assert await di.authz_service.can_edit(obj, user_id=second.user_id)
            with pytest.raises(ValueError, match="cron trigger is missing"):
                _ = await _dispatch(di, second, flow_id, schedule_id)
        for actor in (first, second):
            assert not await A2ATaskProjection.objects.filter(
                company_id=actor.company_id, flow_id=flow_id
            ).exists()
    finally:
        await _delete_flow(flows_client_http, second, flow_id)


async def test_cron_dispatch_runs_once_for_duplicate_logical_tick(
    di: FlowsDi,
    frontend_di: FrontendDi,
    flows_client_http: AsyncClient,
    service_clients: ServiceClients,
    secrets_service: None,
    unique_id: str,
) -> None:
    """В каждой компании свой владелец, привязка и один запуск на логический интервал."""
    _ = secrets_service
    first = await seed_principal(frontend_di, unique_id=f"cron-a-{unique_id}")
    second = await seed_principal(frontend_di, unique_id=f"cron-b-{unique_id}")
    flow_id = f"cron_dispatch_{unique_id}"
    trigger_id = "daily"
    schedule_task_id = f"schedule_{unique_id}"
    label = f"caption_{unique_id}"

    async with AsyncExitStack() as cleanup:
        versions: dict[str, str] = {}
        for owner in (first, second):
            async with service_clients.open("secrets", owner.headers) as client:
                _ = await upsert_static_variable_via_secrets_http(client, label, owner.company_id)
            trigger = TriggerConfig(
                trigger_id=trigger_id,
                name="Daily cron",
                type=TriggerType.CRON,
                config={
                    "cron": "0 9 * * *",
                    "timezone": "UTC",
                    "initial_content": f"wake {owner.company_id}",
                    "initial_variables": {"source": "cron"},
                },
                post_flow_output_enabled=False,
            )
            graph = scheduled_identity_graph(flow_id, label)
            with service_client_asgi_auth_context(owner.headers):
                config = FlowConfig.model_validate(graph)
                config.triggers = {trigger_id: trigger}
                await di.flow_write_service.persist(config, previous=None)
                versions[owner.company_id] = config.version
            _ = cleanup.push_async_callback(_delete_flow, flows_client_http, owner, flow_id)

        tasks: dict[str, str] = {}
        for owner, other in ((first, second), (second, first)):
            obj = AuthzObject.flow(flow_id, company_id=owner.company_id)
            assert await di.authz_service.can_edit(obj, user_id=owner.user_id)
            assert not await di.authz_service.can_view(obj, user_id=other.user_id)
            with temporary_company_context(other.company_id):
                started = await _dispatch(di, owner, flow_id, schedule_task_id)
            assert started["status"] == "started"
            task_id, session_id = started["task_id"], started["session_id"]
            assert isinstance(task_id, str) and isinstance(session_id, str)
            tasks[owner.company_id] = task_id
            task = await a2a_wait_task_by_id(
                flows_client_http,
                {**owner.headers, **A2A_HEADERS},
                flow_id=flow_id,
                task_id=task_id,
            )
            expected = f"{owner.company_id}/{owner.user_id}/{owner.company_id}"
            assert status_text(require_json_object(task)) == expected
            state = await di.workflow_runtime.get_state(session_id, company_id=owner.company_id)
            assert state is not None
            assert state.user_id == owner.user_id
            assert state.content == f"wake {owner.company_id}"
            assert state.response == expected
            assert state.triggers[trigger_id].payload["schedule_task_id"] == schedule_task_id
            assert state.variables["source"] == "cron"

            projections = A2ATaskProjection.objects.filter(
                company_id=owner.company_id, session_id=session_id
            )
            before = await projections.get()
            assert before.owner_user_id == owner.user_id
            assert before.flow_config_version == versions[owner.company_id]
            assert await _dispatch(di, owner, flow_id, schedule_task_id) == {
                **started,
                "status": "duplicate",
            }
            after = await projections.get()
            assert after.task_id == before.task_id == task_id
            assert after.latest_sequence == before.latest_sequence
        assert tasks[first.company_id] != tasks[second.company_id]
