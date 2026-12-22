"""Переход между исполнителями через Sandbox и A2A. Заданы только ответы модели."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from contextlib import AsyncExitStack

import pytest
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.state import ExecutionState
from apps.frontend.di import FrontendDi
from core.authz.models import AuthzObject
from core.identity.flow_employee import flow_employee_user_id
from core.types import require_json_object
from tests.fixtures.auth import seed_principal, service_client_asgi_auth_context
from tests.fixtures.clients import ServiceClients
from tests.fixtures.flow_graphs import dialog_graph, response_graph
from tests.fixtures.taskiq_timeouts import TASKIQ_WAIT_RESULT_TIMEOUT_SECONDS
from tests.fixtures.variables_helpers import upsert_static_variable_via_secrets_http
from tests.flows._flow_ui_session import (
    a2a_send,
    a2a_send_error,
    completed_task_id,
    input_required_task_id,
    text_message,
)
from tests.flows._flow_versions import FLOWS, publish_flow

pytestmark = [pytest.mark.asyncio, pytest.mark.real_taskiq, pytest.mark.no_service_client_patch]


async def test_handoff_employee_turn_restores_parent_identity(
    di: FlowsDi,
    frontend_di: FrontendDi,
    flows_client_http: AsyncClient,
    service_clients: ServiceClients,
    secrets_service: None,
    mock_llm_redis: Callable[[Sequence[object]], Awaitable[None]],
    unique_id: str,
) -> None:
    """После решения сотрудника родитель возобновляется от исходного пользователя."""
    owner = await seed_principal(frontend_di, unique_id=f"handoff-{unique_id}")
    reader = await seed_principal(
        frontend_di, unique_id=f"caller-{unique_id}", company_id=owner.company_id, roles=["member"]
    )
    parent_id = f"intake_{unique_id}"
    child_id = f"review_{unique_id}"
    employee_id = flow_employee_user_id(child_id)
    context_id = f"request-{unique_id}"
    parent_session = f"{parent_id}:{context_id}"
    _, child_session = di.node_constructor.handoff_orchestrator_service.build_child_session_ids(
        context_id, child_id
    )
    key = f"caption_{unique_id}"
    _ = secrets_service
    async with service_clients.open("secrets", owner.headers) as client:
        _ = await upsert_static_variable_via_secrets_http(client, key, owner.company_id)
    parent = response_graph(
        parent_id,
        (
            "async def run(args, state):\n"
            "    fields = state['variables']\n"
            "    if 'decision' not in fields:\n"
            f"        await tools.handoff_to_flow(target_flow_id='{child_id}', variables={{'case_id': 'T-1'}})\n"
            "    state['response'] = '/'.join([fields['caption'], fields['user_id'], fields['decision']])\n"
            "    return state\n"
        ),
    )
    parent["variables"] = {"caption": f"@var:{key}"}
    child = dialog_graph(flow_id=child_id, name="Review")
    nodes = child["nodes"]
    assert isinstance(nodes, dict)
    node = nodes["main"]
    assert isinstance(node, dict)
    node["llm"] = {"provider": "mock", "model": "mock-gpt-4"}
    node["tools"] = [{"tool_id": "handback_to_parent"}]
    await mock_llm_redis(
        [
            {"type": "text", "content": "Подтвердить заявку?"},
            {
                "type": "tool_call",
                "tool": "handback_to_parent",
                "args": {"response": "Готово", "variables": {"decision": "approved"}},
            },
        ]
    )
    child["employee"] = {"enabled": True, "roles": ["member"], "curator_user_ids": [owner.user_id]}

    async def wait_for_state(session_id: str, *, paused: bool) -> ExecutionState:
        async with asyncio.timeout(TASKIQ_WAIT_RESULT_TIMEOUT_SECONDS):
            while True:
                state = await di.workflow_runtime.get_state(session_id, company_id=owner.company_id)
                if state is not None:
                    if paused and state.terminal_task_state == "input-required":
                        return state
                    if state.terminal_task_state == "failed":
                        pytest.fail("Handoff task failed")
                    if not paused and state.terminal_task_state == "completed":
                        return state
                await asyncio.sleep(0.1)

    async def remove(flow_id: str) -> None:
        result = await flows_client_http.delete(FLOWS + flow_id, headers=owner.headers)
        _ = result.raise_for_status()

    async with AsyncExitStack() as cleanup:
        for flow_id, graph in ((child_id, child), (parent_id, parent)):
            _ = await publish_flow(flows_client_http, owner, graph)
            _ = cleanup.push_async_callback(remove, flow_id)
            obj = AuthzObject.flow(flow_id, company_id=owner.company_id)
            assert await di.authz_service.can_view(obj, user_id=reader.user_id)
            assert not await di.authz_service.can_edit(obj, user_id=reader.user_id)
        target = AuthzObject.flow(child_id, company_id=owner.company_id)
        assert await di.authz_service.can_view(target, user_id=employee_id)
        assert not await di.authz_service.can_edit(target, user_id=employee_id)
        first = await a2a_send(
            flows_client_http,
            flow_id=parent_id,
            auth_headers=reader.headers,
            message=text_message(context_id=context_id, text="start"),
        )
        task_id = input_required_task_id(first)
        before = await wait_for_state(child_session, paused=True)
        assert before.user_id == before.initiator_user_id == reader.user_id
        assert before.variables["case_id"] == "T-1"
        assert "caption" not in before.variables

        message = text_message(context_id=context_id, text="approve", task_id=task_id)
        # Меняем только отношения OpenFGA. Версия и состояние диалога остаются прежними.
        with service_client_asgi_auth_context(owner.headers):
            current = await FlowConfig.current_for_flow(child_id)
            assert current is not None
            restricted = current.model_copy(update={"permission": [f"reviewers-{unique_id}"]})
            await di.flow_write_service.sync_access(restricted)
        assert not await di.authz_service.can_view(target, user_id=reader.user_id)
        denial = await a2a_send_error(
            flows_client_http, flow_id=parent_id, auth_headers=reader.headers, message=message,
        )
        assert denial["code"] == -32050
        resource = require_json_object(denial["data"])
        assert (resource["entity_type"], resource["entity_id"]) == ("flow", child_id)
        unchanged = await di.workflow_runtime.get_state(child_session, company_id=owner.company_id)
        assert unchanged == before
        with service_client_asgi_auth_context(owner.headers):
            await di.flow_write_service.sync_access(current)
        assert await di.authz_service.can_view(target, user_id=reader.user_id)
        reply = await a2a_send(
            flows_client_http, flow_id=parent_id, auth_headers=reader.headers, message=message,
        )
        assert completed_task_id(reply) != task_id
        reviewed = await di.workflow_runtime.get_state(child_session, company_id=owner.company_id)
        assert reviewed is not None
        assert reviewed.user_id == employee_id
        assert reviewed.initiator_user_id == reader.user_id
        assert reviewed.handback_return_variables == {"decision": "approved"}
        resumed = await wait_for_state(parent_session, paused=False)
        assert resumed.user_id == resumed.initiator_user_id == reader.user_id
        assert resumed.interrupt is None
        assert resumed.child_workflows[child_session].status == "completed"
        assert resumed.response == f"{owner.company_id}/{reader.user_id}/approved"
        assert "case_id" not in resumed.variables and "employee_id" not in resumed.variables
