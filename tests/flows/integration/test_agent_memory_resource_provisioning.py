# -*- coding: utf-8 -*-
"""Материализация agent_memory namespace при записи flow resource."""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient, Response

from core.types import JsonObject, parse_json_value, require_json_object

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(120)]

_CODE = "async def run(args, state):\n    return state\n"


def _json(response: Response) -> JsonObject:
    return require_json_object(parse_json_value(response.text, "http response"), "http response")


def _memory_resource(namespace: str) -> JsonObject:
    return {
        "resource_type": "agent_memory",
        "config": {"namespace": namespace},
    }


def _code_node(*, namespace: str | None = None) -> JsonObject:
    node: JsonObject = {
        "node_type": "code",
        "language": "python",
        "code": _CODE,
    }
    if namespace is not None:
        node["resources"] = {"memory": _memory_resource(namespace)}
    return node


async def _memory_namespaces(
    crm_client: AsyncClient,
    headers: dict[str, str],
) -> dict[str, JsonObject]:
    response = await crm_client.get(
        "/crm/api/v1/namespaces",
        params={"limit": 500, "offset": 0},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    payload = _json(response)
    items = payload.get("items")
    if not isinstance(items, list):
        raise AssertionError("namespaces response items must be a list")
    result: dict[str, JsonObject] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        if isinstance(name, str):
            result[name] = require_json_object(item, "namespace item")
    return result


async def test_agent_memory_resources_provision_namespaces_on_flow_write(
    flows_client_http: AsyncClient,
    crm_client_http: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    flow_id = f"memprov{unique_id}"
    flow_namespace = f"mem-flow-{unique_id}"
    branch_namespace = f"mem-branch-{unique_id}"
    node_namespace = f"mem-node-{unique_id}"
    branch_node_namespace = f"mem-brnode-{unique_id}"
    branch_node = _code_node(namespace=branch_node_namespace)
    response = await flows_client_http.post(
        "/flows/api/v1/flows/",
        headers=auth_headers_system,
        json={
            "flow_id": flow_id,
            "name": f"Memory provisioning {unique_id}",
            "entry": "start",
            "nodes": {"start": _code_node(namespace=node_namespace)},
            "edges": [{"from_node": "start", "to_node": None}],
            "resources": {"memory": _memory_resource(flow_namespace)},
            "branches": {
                "memory_branch": {
                    "name": "Memory branch",
                    "entry": "start",
                    "nodes": {"start": branch_node},
                    "nodes_mode": "merge",
                    "edges": [{"from_node": "start", "to_node": None}],
                    "edges_mode": "merge",
                    "resources": {"memory": _memory_resource(branch_namespace)},
                    "resources_mode": "merge",
                }
            },
        },
    )
    assert response.status_code == 200, response.text

    namespaces = await _memory_namespaces(crm_client_http, auth_headers_system)
    for namespace in (flow_namespace, branch_namespace, node_namespace, branch_node_namespace):
        item = namespaces.get(namespace)
        assert item is not None, namespace
        settings = require_json_object(item["crm_settings"], "crm_settings")
        assert settings["agent_memory_bank"] is True

    _ = await flows_client_http.delete(f"/flows/api/v1/flows/{flow_id}", headers=auth_headers_system)


async def test_agent_memory_resource_empty_namespace_is_invalid(
    flows_client_http: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    response = await flows_client_http.post(
        "/flows/api/v1/flows/",
        headers=auth_headers_system,
        json={
            "flow_id": f"membad{unique_id}",
            "name": f"Bad memory {unique_id}",
            "entry": "start",
            "nodes": {"start": _code_node()},
            "edges": [{"from_node": "start", "to_node": None}],
            "resources": {"memory": _memory_resource("")},
        },
    )
    assert response.status_code == 400, response.text
