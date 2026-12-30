"""Worktracker через подписанный API Sandbox и реальную ноду Flows."""

from __future__ import annotations

import pytest

from apps.worktracker.realtime.command_router import WORKTRACKER_CAPABILITIES
from core.capabilities import CapabilityCallRequest, CapabilityManifest
from core.clients.service_client import ServiceClientError
from core.worktracker.models import UserActor
from tests.flows.fixtures.editor import EditorCode
from tests.sandbox.publication import SandboxActor
from tests.worktracker.helpers.restricted import restricted_question

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.usefixtures("worktracker_http_service"),
    pytest.mark.no_test_doubles,
    pytest.mark.no_service_client_patch,
]


async def test_worktracker_capabilities_match_owner(sdk_manifest: CapabilityManifest) -> None:
    sdk = {c.name: c for c in sdk_manifest.capabilities if c.name.startswith("worktracker.")}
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
    context = SandboxActor(
        signed_tool_actor, unique_id, (
            "worktracker.create_manual_task", "worktracker.get", "worktracker.list",
            "worktracker.cancel", "tools.work_item_cancel",
        ),
    ).context()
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


@pytest.mark.parametrize("language", ["python"])
async def test_python_code_node_worktracker_create_and_get(
    worktracker_http_service,
    editor_code: EditorCode,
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
    output = await editor_code.run(code, args={"title": title})
    assert output["work_item_id"]
    assert output["title"] == title


async def test_worktracker_signed_access_revoked_during_session(
    signed_tool_actor: str, system_user2_id: str, unique_id: str, sandbox_client, worktracker_di,
) -> None:
    service = worktracker_di.work_item_service
    queue, item = await restricted_question(service, system_user2_id, unique_id)
    member = UserActor(user_id=signed_tool_actor)
    methods = ("worktracker.get", "worktracker.list", "worktracker.list_comments", "worktracker.claim")
    context = SandboxActor(signed_tool_actor, unique_id, methods, company_id="system").context()

    async def call(name):
        return await sandbox_client.call(CapabilityCallRequest(
            context=context, name=name, kwargs={"work_item_id": item.work_item_id},
        ))

    async def expect_hidden():
        listed = await call("worktracker.list")
        assert listed.result["total"] == 0 and listed.result["items"] == []
        for method in ("worktracker.get", "worktracker.list_comments", "worktracker.claim"):
            with pytest.raises(ServiceClientError) as denied:
                await call(method)
            assert denied.value.status_code == 404, denied.value
            assert item.title not in str(denied.value.response_text)

    await expect_hidden()
    await service.add_queue_member(
        company_id="system", work_queue_id=queue.work_queue_id, member=member, actor_user_id=system_user2_id,
    )
    try:
        assert (await call("worktracker.list")).result["total"] == 1
        assert (await call("worktracker.get")).result["title"] == item.title
        assert (await call("worktracker.list_comments")).result["items"] == []
        assert (await call("worktracker.claim")).result["assignment"]["claimed_by_user_id"] == signed_tool_actor
    finally:
        assert await service.remove_queue_member(
            company_id=queue.company_id, work_queue_id=queue.work_queue_id, member=member, actor_user_id=system_user2_id,
        )
    await expect_hidden()
