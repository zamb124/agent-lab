"""Вызов опубликованного снимка Documents через Flow."""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.runtime.nodes import create_node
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

pytestmark = [pytest.mark.asyncio, pytest.mark.no_service_client_patch, pytest.mark.timeout(300, func_only=True)]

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
    _ = await ensure_code_agent_catalog(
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
    return await rebuild_code_agent(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        invoke_argv=_INVOKE_ARGV,
    )


async def test_code_agent_published_program_and_replay_return_echo(
    flows_client_http: AsyncClient,
    office_service: object,
    sandbox_service: object,
    auth_headers_system: dict[str, str],
    system_user_id: str,
    di: FlowsDi,
    unique_id: str,
) -> None:
    _ = office_service, sandbox_service
    headers = code_agent_headers(auth_headers_system)
    flow_id = f"ca_exec_{unique_id}"
    node_id = "agent"
    program_id = await _seed_echo_catalog(
        flows_client_http, headers, flow_id=flow_id, node_id=node_id
    )

    flow = await flows_client_http.get(f"/flows/api/v1/flows/{flow_id}", headers=headers)
    assert flow.status_code == 200, flow.text
    assert flow.json()["nodes"][node_id]["program_id"] == program_id

    node_config: JsonObject = {
        "node_type": "code_agent",
        "program_id": program_id,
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

    result = await run_node(di=di, node=node, state=state)
    assert result.response == "echo-through-flow"
    replay = await node.execute(state)
    assert replay["response"] == "echo-through-flow"
