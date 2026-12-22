"""Вызов опубликованного снимка Documents через Flow."""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.runtime.nodes import create_node
from core.types import JsonObject
from core.utils.time import parse_instant
from tests.flows.durable_runtime_harness import run_node
from tests.flows.fixtures.state import workflow_state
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


async def test_project_publication_is_scoped_to_one_branch(
    flows_client_http: AsyncClient,
    office_service: object,
    sandbox_service: object,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    _ = office_service, sandbox_service
    client = flows_client_http
    headers = code_agent_headers(auth_headers_system)
    flow_id = f"project_branches_{unique_id}"
    url = f"/flows/api/v1/flows/{flow_id}"
    project = f"{url}/nodes/agent/code-agent"
    config = {"language": "python", "invoke_kind": "cli", "invoke_argv": _INVOKE_ARGV}
    node = {"node_type": "code_agent", **config}
    review = {"branch_id": "review"}
    graph = {
        "flow_id": flow_id, "name": flow_id, "entry": "agent",
        "nodes": {"agent": node}, "edges": [{"from_node": "agent", "to_node": None}],
        "branches": {"review": {"name": "Review", "nodes": {"agent": {**node, "name": "Review"}}}},
    }
    created = await client.post("/flows/api/v1/flows/", headers=headers, json=graph)
    assert created.status_code == 200, created.text
    try:
        published: list[str] = []
        for branch in ("default", "review"):
            params = {"branch_id": branch}
            source = await client.post(f"{project}/ensure-source", headers=headers, params=params)
            assert source.status_code == 200, source.text
            await upload_code_agent_file(
                client, headers, flow_id=flow_id, node_id="agent", branch_id=branch, original_name="main.py",
                content=example_echo_cli_bytes() + f"\n# {branch}\n".encode(),
            )
            built = await client.post(f"{project}/rebuild", headers=headers, params=params, json=config, timeout=120)
            assert built.status_code == 200, built.text
            published.append(built.json()["program_id"])
        assert published[0] != published[1]
        saved = (await client.get(url, headers=headers)).json()
        base_node = saved["nodes"]["agent"]
        branch_node = saved["branches"]["review"]["nodes"]["agent"]
        assert base_node["catalog_id"] != branch_node["catalog_id"]
        assert [base_node["program_id"], branch_node["program_id"]] == published
        for branch, program in zip(("default", "review"), published, strict=True):
            logs = await client.get(f"{project}/logs", headers=headers, params={"branch_id": branch})
            assert logs.status_code == 200, logs.text
            (entry,) = [item for item in logs.json()["items"] if item["event"] == "published"]
            assert entry["line"] == program
            assert entry["ts"].endswith("Z") and parse_instant(entry["ts"]).tzinfo is not None
        wrong = await client.delete(project, headers=headers, params={**review, "catalog_id": base_node["catalog_id"]})
        assert wrong.status_code == 400
        deleted = await client.delete(project, headers=headers, params=review)
        assert deleted.status_code == 204, deleted.text
        saved = (await client.get(url, headers=headers)).json()
        assert saved["nodes"]["agent"] == base_node
        assert saved["branches"]["review"]["nodes"]["agent"].get("program_id") is None
        status = await client.get(project, headers=headers)
        assert status.json()["build_status"] == "ready"
        assert [item["relative_path"] for item in status.json()["files"]] == ["main.py"]
    finally:
        await client.delete(url, headers=headers)
