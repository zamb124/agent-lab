"""Worktracker через подписанный API Sandbox и реальную ноду Flows."""

from __future__ import annotations

import pytest

from apps.worktracker.realtime.command_router import WORKTRACKER_CAPABILITIES
from core.capabilities import CapabilityCallRequest
from tests.sandbox.publication import signed_invocation

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.usefixtures("worktracker_http_service"),
    pytest.mark.no_test_doubles,
    pytest.mark.no_service_client_patch,
]


async def test_worktracker_capabilities_match_owner(sandbox_client) -> None:
    manifest = await sandbox_client.manifest()
    sdk = {c.name: c for c in manifest.capabilities if c.name.startswith("worktracker.")}
    assert sdk.keys() == WORKTRACKER_CAPABILITIES.keys()
    for name, entry in WORKTRACKER_CAPABILITIES.items():
        assert sdk[name].input_schema == entry.operation.payload_model.model_json_schema(), name
        assert sdk[name].title == entry.title and sdk[name].description == entry.description
        assert sdk[name].sdk_namespace == "worktracker"
        assert sdk[name].sdk_method == name.removeprefix("worktracker.")
    assert "worktracker.get_queue_by_slug" not in sdk
    assert "worktracker.delete_queue" not in sdk


async def test_worktracker_capability_create_and_get(
    signed_tool_actor: str, unique_id: str, sandbox_client,
) -> None:
    title = f"Capability task {unique_id}"
    _, context = signed_invocation(
        signed_tool_actor, unique_id, [
            "worktracker.create_manual_task", "worktracker.get", "worktracker.list",
            "worktracker.cancel", "tools.work_item_cancel",
        ],
    )
    created_response = await sandbox_client.call(
        CapabilityCallRequest(
            context=context,
            name="worktracker.create_manual_task",
            kwargs={"title": title},
        )
    )
    assert created_response.status == "ok", created_response
    created = created_response.result
    assert isinstance(created, dict)
    work_item_id = created.get("work_item_id")
    assert isinstance(work_item_id, str) and work_item_id.strip()
    assert created.get("title") == title

    got_response = await sandbox_client.call(
        CapabilityCallRequest(
            context=context,
            name="worktracker.get",
            kwargs={"work_item_id": work_item_id},
        )
    )
    assert got_response.status == "ok", got_response
    got = got_response.result
    assert isinstance(got, dict)
    assert got.get("work_item_id") == work_item_id
    assert got.get("title") == title
    listed = await sandbox_client.call(
        CapabilityCallRequest(context=context, name="worktracker.list", kwargs={"created_by_me": True, "work_item_id": work_item_id, "limit": 1})
    )
    assert listed.status == "ok", listed
    assert isinstance(listed.result, dict)
    items = listed.result["items"]
    assert isinstance(items, list) and len(items) == 1
    assert listed.result["total"] == 1
    assert items[0] == created
    cancel = CapabilityCallRequest(
        context=context, name="worktracker.cancel", kwargs={"work_item_id": work_item_id},
    )
    changed = await sandbox_client.call(cancel)
    assert changed.status == "ok" and isinstance(changed.result, dict)
    assert changed.result["state"] == "cancelled" and changed.result["work_item_id"] == work_item_id
    replay = await sandbox_client.call(cancel)
    assert replay.result == changed.result
    receipt = await sandbox_client.call(cancel.model_copy(update={"name": "tools.work_item_cancel"}))
    assert receipt.result == {
        "state": "cancelled", "work_item_id": work_item_id, "newly_terminal": False,
    }


async def test_python_code_node_worktracker_create_and_get(
    worktracker_http_service,
    flows_client_http,
    auth_headers_system,
    unique_id: str,
) -> None:
    _ = worktracker_http_service
    title = f"Code node task {unique_id}"
    code = (
        "async def run(args, state):\n"
        "    created = await worktracker.create_manual_task(title=args['title'])\n"
        "    got = await worktracker.get(work_item_id=created['work_item_id'])\n"
        "    return {'work_item_id': got['work_item_id'], 'title': got['title']}\n"
    )
    response = await flows_client_http.post(
        "/flows/api/v1/code/execute",
        json={
            "node_type": "code",
            "node_config": {"node_type": "code", "language": "python", "code": code},
            "state": {},
            "args": {"title": title},
        },
        headers=auth_headers_system,
        timeout=180.0,
    )
    response.raise_for_status()
    body = response.json()
    assert body["success"] is True, body
    assert body["output_state"]["work_item_id"]
    assert body["output_state"]["title"] == title
