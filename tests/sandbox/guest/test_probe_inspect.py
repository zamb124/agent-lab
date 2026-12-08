"""Probe: воспроизвести 400 dataflow inspect с клиентской code_agent нодой."""
from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from tests.sandbox.guest.http_helpers import create_code_agent_flow

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(120, func_only=True)]


async def test_probe_dataflow_inspect_code_agent(
    flows_client: AsyncClient,
    auth_headers,
    unique_id: str,
) -> None:
    flow_id = f"probe{unique_id}"
    await create_code_agent_flow(
        flows_client,
        auth_headers,
        flow_id=flow_id,
        node_id="agent1",
        invoke_argv=[],
    )
    inspect = await flows_client.post(
        "/flows/api/v1/flows/dataflow/inspect",
        headers=auth_headers,
        json={"flow_id": flow_id, "branch_id": "default"},
        timeout=30.0,
    )
    assert inspect.status_code == 200, inspect.text[:300]


async def test_probe_inspect_inline_client_shape(
    flows_client: AsyncClient,
    auth_headers,
    unique_id: str,
) -> None:
    """Точный shape клиентской ноды из fallback-inject: type, pos_x, pos_y."""
    flow_id = f"probein{unique_id}"
    await create_code_agent_flow(
        flows_client,
        auth_headers,
        flow_id=flow_id,
        node_id="agent1",
        invoke_argv=[],
    )
    client_nodes = {
        "n_abc": {
            "node_type": "code_agent",
            "name": "code_agent",
            "pos_x": 380,
            "pos_y": 280,
            "language": "python",
            "invoke_kind": "cli",
        }
    }
    inspect = await flows_client.post(
        "/flows/api/v1/flows/dataflow/inspect",
        headers=auth_headers,
        json={
            "flow_id": flow_id,
            "branch_id": "default",
            "entry": "n_abc",
            "nodes": client_nodes,
            "edges": [],
            "variables": {},
            "triggers": {},
            "interface": None,
            "sample_state": None,
            "observed_runs": {},
        },
        timeout=30.0,
    )
    print("INLINE INSPECT STATUS:", inspect.status_code)
    print("INLINE INSPECT BODY:", inspect.text[:600])
    assert inspect.status_code == 200
