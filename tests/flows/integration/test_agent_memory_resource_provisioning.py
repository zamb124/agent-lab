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
    networkle_client: AsyncClient,
    headers: dict[str, str],
) -> dict[str, JsonObject]:
    response = await networkle_client.get(
        "/networkle/api/v1/namespaces",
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
    networkle_client_http: AsyncClient,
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

    namespaces = await _memory_namespaces(networkle_client_http, auth_headers_system)
    for namespace in (flow_namespace, branch_namespace, node_namespace, branch_node_namespace):
        item = namespaces.get(namespace)
        assert item is not None, namespace
        settings = require_json_object(item["networkle_settings"], "networkle_settings")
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


async def test_loader_path_provisions_memory_namespaces_on_bundle_copy(
    tmp_path,
    di,
    networkle_di,
    unique_id: str,
) -> None:
    """Loader-path (bundle copy при init компании) обязан provision'ить банки памяти.

    Раньше ensure_flow_shape вызывался только в API write-path — бандлы,
    копируемые в компанию при init, получали memory resources без namespace,
    и recall/retain падали бы в runtime на отсутствующем пространстве.
    """
    import json as jsonlib

    from apps.flows.src.services.flows_loader import FlowsLoader
    from core.context import set_context
    from core.models.context_models import Context
    from core.models.identity_models import Company, User

    namespace = f"loader-mem-{unique_id}"
    bundle_id = f"membundle{unique_id}"
    bundle_dir = tmp_path / bundle_id
    bundle_dir.mkdir()
    flow_json = {
        "flow_id": f"memload{unique_id}",
        "name": f"Loader memory {unique_id}",
        "version": "1.0.0",
        "entry": "main",
        "nodes": {
            "main": {
                "node_type": "code",
                "language": "python",
                "code": "async def run(args, state):\n    return state\n",
            }
        },
        "edges": [{"from_node": "main", "to_node": None}],
        "branches": {},
        "resources": {
            "memory": {
                "resource_type": "agent_memory",
                "config": {"namespace": namespace},
            }
        },
    }
    (bundle_dir / "flow.json").write_text(jsonlib.dumps(flow_json), encoding="utf-8")

    company_id = "system"
    test_context = Context(
        user=User(user_id="test_user", name="Test User"),
        active_company=Company(company_id=company_id, name="System", subdomain=""),
        session_id=f"loader_mem_{unique_id}",
        channel="test",
    )
    set_context(test_context)

    loader = FlowsLoader(
        bundles_dir=tmp_path,
        registry_path=tmp_path / "registry.yaml",
        flow_access_service=di.flow_access_service,
        files_service=di.files_service,
        agent_memory_provisioner=di.agent_memory_provisioner,
    )
    flow_id = await loader._load_flow_bundle(bundle_id)
    assert flow_id == f"memload{unique_id}"

    # strict: namespace обязан существовать в NETWORKLE как банк памяти — не после
    # первого runtime-запроса, а в момент копирования бандла в компанию
    from core.models.identity_models import Namespace

    ns = await Namespace.by_name(namespace)
    assert ns is not None, f"namespace {namespace} не создан loader-path provisioning"
    assert ns.company_id == company_id
    settings = ns.networkle_settings
    assert settings is not None
    assert settings.agent_memory_bank is True, "namespace не является agent_memory bank"

    # типы памяти на месте — банк пригоден для retain/recall сразу
    from apps.networkle.models.entity_type import EntityType

    types = await EntityType.objects.filter(namespace=namespace).all()
    type_ids = {t.type_id for t in types}
    assert {"fact", "observation", "mental_model"} <= type_ids, f"memory types missing: {type_ids}"

    # контроль: loader БЕЗ provisioner банк не создаёт — геп доказан регрессией
    namespace2 = f"loader-noprov-{unique_id}"
    bundle2 = tmp_path / f"membundle2{unique_id}"
    bundle2.mkdir()
    flow_json2 = dict(flow_json)
    flow_json2["flow_id"] = f"memload2{unique_id}"
    flow_json2["resources"] = {"memory": {"resource_type": "agent_memory", "config": {"namespace": namespace2}}}
    (bundle2 / "flow.json").write_text(jsonlib.dumps(flow_json2), encoding="utf-8")
    loader_bare = FlowsLoader(
        bundles_dir=tmp_path,
        registry_path=tmp_path / "registry.yaml",
        flow_access_service=di.flow_access_service,
        files_service=di.files_service,
    )
    _ = await loader_bare._load_flow_bundle(f"membundle2{unique_id}")
    ns2 = await Namespace.by_name(namespace2)
    assert ns2 is None, "loader без provisioner не должен создавать банк — контрольный эксперимент сломан"
