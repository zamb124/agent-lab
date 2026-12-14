"""code_agent end-to-end: нода в flow runtime → farm a2a → shim echo → replay.

Без моков: реальный каталог исходников через API, реальный lease на ферме
(inprocess), реальный a2a submit в ферму. Continuation-симуляция — тот же
паттерн, что test_remote_agent: механика webhook общая и покрыта там.
"""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.runtime.exceptions import RemoteTaskParked
from apps.flows.src.runtime.nodes import create_node
from core.a2a.pending_call import PlatformA2APendingCall
from core.types import JsonObject
from tests.flows.durable_runtime_harness import run_node, workflow_state
from tests.sandbox.guest.http_helpers import (
    code_agent_headers,
    create_code_agent_flow,
    ensure_code_agent_catalog,
    example_echo_cli_bytes,
    rebuild_code_agent,
    upload_code_agent_file,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(300, func_only=True)]

_INVOKE_ARGV = ["python3", "main.py"]


async def _seed_echo_catalog(
    flows_client_http: AsyncClient,
    headers: dict[str, str],
    *,
    flow_id: str,
    node_id: str,
) -> str:
    await create_code_agent_flow(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        invoke_argv=_INVOKE_ARGV,
    )
    catalog_id = await ensure_code_agent_catalog(
        flows_client_http, headers, flow_id=flow_id, node_id=node_id
    )
    _ = await upload_code_agent_file(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        original_name="main.py",
        content=example_echo_cli_bytes(),
    )
    _ = await rebuild_code_agent(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        invoke_argv=_INVOKE_ARGV,
    )
    return catalog_id


async def test_code_agent_node_submit_parks_and_replay_returns_echo(
    flows_client_http: AsyncClient,
    office_service: object,
    sandbox_service: object,
    auth_headers_system: dict[str, str],
    system_user_id: str,
    di: FlowsDi,
    unique_id: str,
) -> None:
    """Полная цепочка исполнения: node → ensure_lease → a2a submit в ферму → park → replay."""
    _ = office_service, sandbox_service
    headers = code_agent_headers(auth_headers_system)
    flow_id = f"ca_exec_{unique_id}"
    node_id = "agent"
    catalog_id = await _seed_echo_catalog(
        flows_client_http, headers, flow_id=flow_id, node_id=node_id
    )

    node_config: JsonObject = {
        "node_type": "code_agent",
        "catalog_id": catalog_id,
        "language": "python",
        "invoke_kind": "cli",
        "invoke_argv": list(_INVOKE_ARGV),
    }
    node = await create_node(
        node_id,
        node_config,
        node_constructor=di.node_constructor,
        tool_registry=di.tool_registry,
        flow_factory=di.flow_factory,
    )
    state = workflow_state(
        flow_id=flow_id,
        unique_id=f"ca-exec-{unique_id}",
        content="echo-through-flow",
    )

    # Runtime identity ноды: request_id в лог-контексте + trace_id в Context.
    from core.context import get_context, set_context
    from core.logging import bind_log_context

    context = get_context()
    assert context is not None
    # Каталог создан системным пользователем (auth_headers_system) — исполнение
    # тем же user: OpenFGA can_view на document_catalog owner-scoped.
    from core.models.identity_models import User

    _ = set_context(
        context.model_copy(
            update={
                "trace_id": f"trace-{unique_id}",
                "user": User(user_id=system_user_id, name="System Test User"),
            }
        )
    )
    _ = bind_log_context(request_id=f"req-{unique_id}")

    # Фаза 1: submit — реальный lease на ферме + SendMessage в farm a2a → парк.
    with pytest.raises(RemoteTaskParked) as exc_info:
        _ = await run_node(di=di, node=node, state=state)

    parked = exc_info.value
    assert parked.node_id == node_id
    assert "/sandbox/api/v1/guest/a2a/" in parked.base_url

    # Pending-ряд зарегистрирован — submit реально ушёл в ферму.
    row = await PlatformA2APendingCall.pending_by_id(parked.a2a_task_id)
    assert row is not None
    assert row.status == "pending"

    # Фаза 2: continuation — симулируем webhook (механика общая с remote_flow).
    attempt_id = row.continuation_kwargs["activity_attempt_id"]
    assert isinstance(attempt_id, str)
    completed = await di.workflow_runtime.record_activity_completed(
        activity_attempt_id=attempt_id,
        result_json={
            "state_delta": {},
            "result": {
                "response": "echo-through-flow",
                "status": "completed",
                "artifacts": [],
                "error": None,
            }
        },
    )
    assert completed, "activity not completed"

    # Фаза 3: replay — результат из persisted activity без повторного submit.
    result = await node.execute(state)
    assert result["response"] == "echo-through-flow"
