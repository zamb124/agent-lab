"""LiveKit admission, exclusive microphone control, revocation and cancellation."""

import asyncio

import pytest

from core.identity.employee_turn import employee_admission_key
from core.identity.flow_employee import deactivate_flow_employee
from tests.sync.api._realtime_helpers import http_owner
from tests.sync.employee_helpers import employee_flow
from tests.sync.employee_rtc import (
    admit,
    command,
    connected,
    enable_microphone_and_camera,
    join_employee,
    join_path,
    livekit_room,
    meeting,
    microphone,
    wait_gone,
    wait_phase,
)

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.no_test_doubles,
    pytest.mark.timeout(120, func_only=True),
    pytest.mark.usefixtures("local_livekit", "sync_service", "sync_worker", "sync_database", "flows_service"),
]


@pytest.mark.parametrize("action_start", ["start", "note"])
async def test_call_admits_two_employees_and_drops_replaced_microphone(
    action_start,
    sync_auth_token,
    sync_auth_token_user2,
    company_id,
    sync_user_id,
    sync_user2_id,
    unique_id,
    di,
):
    async with (
        employee_flow(company_id, f"voice_a_{unique_id}", sync_user_id, di) as first,
        employee_flow(company_id, f"voice_b_{unique_id}", sync_user_id, di) as second,
        meeting(sync_auth_token, company_id, unique_id, sync_user2_id) as (http, call),
        connected(http, call) as room,
        http_owner(sync_auth_token_user2) as guest,
        connected(guest, call, accept=True) as other,
        microphone(other) as other_mic,
    ):
        assert other.remote_participants[sync_user_id].name == "Sync test user"
        assert (await admit(guest, call, first)).status_code == 403
        assert (await admit(http, call, sync_user2_id)).status_code == 403
        for uid in (first, second):
            response = await admit(http, call, uid)
            assert response.status_code == 204, response.text
            await wait_phase(room, uid, "idle")
            await wait_phase(other, uid, "idle")
        assert (await admit(http, call, first)).status_code == 409
        assert await command(room, first, "replay") == "unavailable"
        assert await command(room, first, action_start) == "microphone_required"
        async with microphone(room):
            wrong_user = await command(
                room, first, action_start, participant_sid=other.local_participant.sid
            )
            assert wrong_user == "forbidden"
            wrong_track = await command(room, first, action_start, track_sid=other_mic.track.sid)
            assert wrong_track == "microphone_required"
            await wait_phase(room, first, "idle")
            assert await command(room, first, action_start) == "ok"
            await wait_phase(room, first, "listening", sync_user_id)
            assert await command(room, second, "start") == "busy"
            assert await command(other, first, action_start) == "busy"
            for action in ("send", "remove", "stop"):
                assert await command(other, first, action) != "ok"
            assert await command(other, second, "start") == "ok"
            await wait_phase(room, second, "listening", sync_user2_id)
        await wait_phase(room, first, "idle")
        assert await command(room, first, "send") != "ok"
        await wait_phase(room, second, "listening", sync_user2_id)
        assert await command(room, second, "stop") == "ok"
        await wait_phase(room, second, "idle")
        async with microphone(room) as replacement:
            assert await command(room, first, action_start) == "ok"
            await wait_phase(room, first, "listening", sync_user_id)
            replacement.track.mute()
            await wait_phase(room, first, "idle")
        assert await command(room, first, "remove") == "ok"
        await wait_gone(room, first)
        assert second in room.remote_participants
        assert await command(room, second, "remove") == "ok"
        await wait_gone(room, second)


async def test_revoked_employee_leaves_during_recording(
    sync_auth_token, company_id, sync_user_id, sync_user2_id, unique_id, di
):
    flow = f"revoke_{unique_id}"
    async with (
        employee_flow(company_id, flow, sync_user_id, di) as uid,
        meeting(sync_auth_token, company_id, unique_id, sync_user2_id) as (http, call),
        connected(http, call) as room,
        microphone(room),
    ):
        (await admit(http, call, uid)).raise_for_status()
        await wait_phase(room, uid, "idle")
        assert await command(room, uid, "start") == "ok"
        await wait_phase(room, uid, "listening", sync_user_id)
        await deactivate_flow_employee(di.authz_service, flow_id=flow, company_id=company_id)
        await wait_gone(room, uid)
        assert (await admit(http, call, uid)).status_code == 403


async def test_double_invite_removal_and_readmission(
    sync_auth_token, company_id, sync_user_id, sync_user2_id, unique_id, di
):
    """Two host tabs must not issue two participants or inherit a recording."""
    async with (
        employee_flow(company_id, f"race_{unique_id}", sync_user_id, di) as uid,
        meeting(sync_auth_token, company_id, unique_id, sync_user2_id) as (http, call),
        connected(http, call) as room,
        microphone(room),
    ):
        key = employee_admission_key(company_id, call, uid)
        results = await asyncio.gather(admit(http, call, uid), admit(http, call, uid))
        assert sorted(result.status_code for result in results) == [204, 409]
        await wait_phase(room, uid, "idle")
        first = await di.redis_client.get(key)
        assert first
        assert await command(room, uid, "start") == "ok"
        await wait_phase(room, uid, "listening", sync_user_id)
        assert await command(room, uid, "remove") == "ok"
        await wait_gone(room, uid)
        second = await join_employee(di.redis_client, company_id, http, call, room, uid)
        assert second != first
        assert await command(room, uid, "send") != "ok"
        assert await command(room, uid, "start") == "ok"
        await wait_phase(room, uid, "listening", sync_user_id)
        assert await command(room, uid, "stop") == "ok"
        await wait_phase(room, uid, "idle")
    async with asyncio.timeout(12):
        while await di.redis_client.get(key):
            await asyncio.sleep(0.1)


async def test_employee_rejects_absent_host_and_unknown_target(
    sync_auth_token, company_id, sync_user_id, sync_user2_id, unique_id, di
):
    async with (
        employee_flow(company_id, f"absent_{unique_id}", sync_user_id, di) as uid,
        meeting(sync_auth_token, company_id, unique_id, sync_user2_id) as (http, call),
    ):
        key = employee_admission_key(company_id, call, uid)
        assert (await admit(http, call, uid)).status_code == 403
        assert not await di.redis_client.get(key)
        async with connected(http, call) as room:
            assert (await admit(http, call, uid + "_unknown")).status_code == 403
            await join_employee(di.redis_client, company_id, http, call, room, uid)
            assert await command(room, uid, "unsupported") != "ok"
            assert await command(room, uid, "send") != "ok"
            await wait_phase(room, uid, "idle")


async def test_simultaneous_requests_share_one_microphone_lease(
    sync_auth_token, company_id, sync_user_id, sync_user2_id, unique_id, di
):
    """Two concurrent RPCs to different SFU participants must have exactly one winner."""
    async with (
        employee_flow(company_id, f"alpha_{unique_id}", sync_user_id, di) as first,
        employee_flow(company_id, f"beta_{unique_id}", sync_user_id, di) as second,
        meeting(sync_auth_token, company_id, unique_id, sync_user2_id) as (http, call),
        connected(http, call) as room,
        microphone(room),
    ):
        for uid in (first, second):
            await join_employee(di.redis_client, company_id, http, call, room, uid)
        results = await asyncio.gather(*(command(room, uid, "start") for uid in (first, second)))
        assert sorted(results) == ["busy", "ok"]
        winner, waiting = (first, second) if results[0] == "ok" else (second, first)
        await wait_phase(room, winner, "listening", sync_user_id)
        await wait_phase(room, waiting, "idle")
        assert await command(room, winner, "stop") == "ok"
        await wait_phase(room, winner, "idle")
        assert await command(room, waiting, "start") == "ok"
        await wait_phase(room, waiting, "listening", sync_user_id)
        assert await command(room, waiting, "stop") == "ok"
        await wait_phase(room, waiting, "idle")


async def test_admin_transfer_updates_employee_controls(
    sync_auth_token, sync_auth_token_user2, company_id, sync_user_id, sync_user2_id, unique_id, di
):
    async with (
        employee_flow(company_id, f"handoff_{unique_id}", sync_user_id, di) as first,
        employee_flow(company_id, f"next_{unique_id}", sync_user_id, di) as second,
        meeting(sync_auth_token, company_id, unique_id, sync_user2_id) as (http, call),
        connected(http, call) as room,
        http_owner(sync_auth_token_user2) as guest,
        connected(guest, call, accept=True) as other,
        microphone(room),
    ):
        await join_employee(di.redis_client, company_id, http, call, room, first)
        await wait_phase(other, first, "idle")
        assert await command(room, first, "start") == "ok"
        await wait_phase(other, first, "listening", sync_user_id)
        path = f"/sync/api/v1/calls/{call}/admin/transfer"
        refused = await http.post(path, json={"call_id": call, "target_user_id": first})
        assert refused.status_code == 403
        accepted = await http.post(path, json={"call_id": call, "target_user_id": sync_user2_id})
        assert accepted.raise_for_status().json()["created_by_user_id"] == sync_user2_id
        assert (await admit(http, call, second)).status_code == 403
        assert await command(room, first, "remove") != "ok"
        assert await command(other, first, "send") != "ok"
        assert await command(other, first, "stop") == "ok"
        await wait_phase(room, first, "idle")
        await join_employee(di.redis_client, company_id, guest, call, other, second)
        assert await command(other, first, "remove") == "ok"
        await wait_gone(room, first)
        await wait_phase(room, second, "idle")


async def test_last_human_disconnect_releases_all_admissions(
    sync_auth_token, company_id, sync_user_id, sync_user2_id, unique_id, di
):
    """A browser disappearing without HTTP hangup cannot leave two bots running together."""
    async with (
        employee_flow(company_id, f"left_{unique_id}", sync_user_id, di) as first,
        employee_flow(company_id, f"right_{unique_id}", sync_user_id, di) as second,
        meeting(sync_auth_token, company_id, unique_id, sync_user2_id) as (http, call),
    ):
        async with connected(http, call) as room:
            for uid in (first, second):
                await join_employee(di.redis_client, company_id, http, call, room, uid)
        async with asyncio.timeout(12):
            for uid in (first, second):
                while await di.redis_client.get(employee_admission_key(company_id, call, uid)):
                    await asyncio.sleep(0.1)
        async with connected(http, call) as reconnected:
            for uid in (first, second):
                assert uid not in reconnected.remote_participants
                await join_employee(di.redis_client, company_id, http, call, reconnected, uid)


@pytest.mark.parametrize("anonymous", [True, False], ids=["guest", "member"])
async def test_late_link_join_uses_verified_identity(
    sync_auth_token,
    sync_auth_token_user2,
    sync_client_http,
    company_id,
    sync_user_id,
    sync_user2_id,
    unique_id,
    di,
    anonymous,
):
    """A guest copying a member's name cannot start capture or manage an employee."""
    async with (
        employee_flow(company_id, f"link_{unique_id}", sync_user_id, di) as uid,
        meeting(sync_auth_token, company_id, unique_id, sync_user2_id) as (http, call),
        connected(http, call) as host,
        http_owner(sync_auth_token_user2) as member,
    ):
        await join_employee(di.redis_client, company_id, http, call, host, uid)
        path = await join_path(http, call)
        name = "Sync test user2"
        if anonymous:
            result = await sync_client_http.post(path, json={"guest_name": name})
        else:
            result = await member.post(path)
        data = result.raise_for_status().json()
        assert data["call_id"] == call
        async with livekit_room(data["livekit_url"], data["livekit_token"]) as visitor:
            await enable_microphone_and_camera(sync_client_http, call, data["device_proof"], visitor)
            await wait_phase(visitor, uid, "idle")
            assert visitor.local_participant.name == name
            assert visitor.remote_participants[sync_user_id].name == "Sync test user"
            assert await command(visitor, uid, "remove") != "ok"
            assert await command(visitor, uid, "replay") != "ok"
            async with microphone(visitor):
                if anonymous:
                    assert visitor.local_participant.identity.startswith("guest:")
                    assert await command(visitor, uid, "start") == "forbidden"
                    assert await command(visitor, uid, "note") == "forbidden"
                    await wait_phase(host, uid, "idle")
                else:
                    assert visitor.local_participant.identity == sync_user2_id
                    assert await command(visitor, uid, "start") == "ok"
                    await wait_phase(host, uid, "listening", sync_user2_id)
                    assert await command(visitor, uid, "stop") == "ok"
                    await wait_phase(host, uid, "idle")
