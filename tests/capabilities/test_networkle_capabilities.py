"""Smoke: networkle.* capabilities via capability-gateway + живой NETWORKLE."""

from __future__ import annotations

import pytest

from core.capabilities import (
    CapabilityCallRequest,
    CapabilityManifest,
)
from core.capabilities.networkle_capabilities import NETWORKLE
from core.clients.networkle_client import NetworkleClient
from core.context.capability import capability_context
from tests.capabilities.capability_language_helpers import assert_domain_methods
from tests.capabilities.requests_factory import namespace_execution

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("networkle_service")]


async def test_networkle_capabilities_cover_every_client_method(sdk_manifest: CapabilityManifest) -> None:
    assert_domain_methods(sdk_manifest, NETWORKLE, NetworkleClient)


async def test_networkle_capability_create_and_get_entity(
    networkle_client,
    frontend_di,
    unique_id: str,
    sandbox_client,
) -> None:
    _ = networkle_client
    namespace = f"g_{unique_id}"
    name = f"Capability person {unique_id}"
    context = namespace_execution(namespace=namespace)

    async with capability_context(context):
        created_response = await sandbox_client.call(
            CapabilityCallRequest(
                context=context,
                name="networkle.create_entity",
                kwargs={
                    "entity_type": "contact",
                    "name": name,
                    "namespace": namespace,
                },
            )
        )
    assert created_response.status == "ok", created_response
    created = created_response.result
    assert isinstance(created, dict)
    entity = created.get("entity")
    assert isinstance(entity, dict)
    entity_id = entity.get("entity_id")
    assert isinstance(entity_id, str) and entity_id.strip()

    got_response = await sandbox_client.call(
        CapabilityCallRequest(
            context=context,
            name="networkle.get_entity",
            kwargs={"entity_id": entity_id},
        )
    )
    assert got_response.status == "ok", got_response
    body = got_response.result
    assert isinstance(body, dict)
    got_entity = body.get("entity")
    assert isinstance(got_entity, dict)
    assert got_entity.get("entity_id") == entity_id
    assert got_entity.get("name") == name


async def test_python_code_node_networkle_create_and_get_entity(
    networkle_client,
    networkle_service,
    flows_client_http,
    auth_headers_system,
    unique_id: str,
) -> None:
    _ = networkle_client, networkle_service
    name = f"Code node person {unique_id}"
    namespace = f"g_{unique_id}"
    code = (
        "async def run(args, state):\n"
        "    created = await networkle.create_entity(\n"
        '        entity_type="contact",\n'
        f"        name={name!r},\n"
        f"        namespace={namespace!r},\n"
        "    )\n"
        '    entity_id = created["entity"]["entity_id"]\n'
        "    got = await networkle.get_entity(entity_id=entity_id)\n"
        '    return {"entity_id": entity_id, "name": got["entity"]["name"]}\n'
    )
    response = await flows_client_http.post(
        "/flows/api/v1/code/execute",
        json={
            "node_type": "code",
            "node_config": {
                "node_type": "code",
                "language": "python",
                "code": code,
            },
            "state": {},
        },
        headers=auth_headers_system,
        timeout=180.0,
    )
    response.raise_for_status()
    body = response.json()
    assert body["success"] is True, body
    assert body["output_state"]["entity_id"]
    assert body["output_state"]["name"] == name
