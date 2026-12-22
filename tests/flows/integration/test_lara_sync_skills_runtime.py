"""Lara Sync E2E: MockLLM loads skills and exercises Sync employee tools via run_flow."""

from __future__ import annotations

import pytest

from tests.fixtures.auth import Principal
from tests.flows.agent_skills_harness import (
    LaraTurn,
    load_skills,
    text_response,
    tool_call,
    tool_count,
    tool_json,
    tool_rows,
)
from tests.flows.fixtures.tools import captured_tool_names

pytestmark = [pytest.mark.usefixtures("app", "flows_service", "sync_service"), pytest.mark.timeout(180, func_only=True)]

_BRANCH = "sync"


@pytest.mark.asyncio
async def test_lara_sync_skill_unlocks_tools_after_load(
    lara_employee: LaraTurn,
    mock_llm_capture,
    unique_id: str,
) -> None:
    await lara_employee(
        _BRANCH,
        [
            *load_skills(
                "sync-platform",
                "sync-messaging",
                "sync-channels",
                "sync-threads",
                "team-directory",
            ),
            text_response(f"skills ready {unique_id}"),
        ]
    )
    calls = await mock_llm_capture()
    assert "sync_list_messages" not in captured_tool_names(calls[0])
    unlocked = set().union(*(captured_tool_names(call) for call in calls))
    for tool_name in (
        "sync_list_messages",
        "sync_send_message",
        "sync_list_channels",
        "sync_list_threads",
        "team_resolve_user",
    ):
        assert tool_name in unlocked


@pytest.mark.asyncio
async def test_lara_sync_messaging_lifecycle(
    lara_employee: LaraTurn,
    lara_workspace: Principal,
    lara_channel: str,
    unique_id: str,
) -> None:
    channel_id = lara_channel
    text = f"lifecycle {unique_id}"
    result1 = await lara_employee(
        _BRANCH,
        [
            *load_skills("sync-platform", "sync-messaging", "sync-channels", "team-directory"),
            tool_call("sync_list_channels"),
            tool_call("sync_list_channel_members", channel_id=channel_id),
            tool_call("sync_send_message", channel_id=channel_id, text=text),
            tool_call("sync_list_messages", channel_id=channel_id, limit=20),
            text_response("created"),
        ]
    )
    channels = tool_json(result1.tool_results["sync_list_channels"])
    assert any(
        isinstance(row, dict) and row.get("channel_id") == channel_id
        for row in tool_rows(channels["items"])
    )
    members = tool_json(result1.tool_results["sync_list_channel_members"])
    assert any(
        isinstance(row, dict) and row.get("user_id") == lara_employee.user_id
        for row in tool_rows(members["items"])
    )
    sent = tool_json(result1.tool_results["sync_send_message"])
    message_id = sent["message_id"]
    assert isinstance(message_id, str) and message_id
    listed = tool_json(result1.tool_results["sync_list_messages"])
    assert tool_count(listed) >= 1

    result2 = await lara_employee(
        _BRANCH,
        [
            *load_skills("sync-platform", "sync-messaging", "sync-channels", "team-directory"),
            tool_call(
                "sync_edit_message",
                channel_id=channel_id,
                message_id=message_id,
                text=f"{text} edited",
            ),
            tool_call(
                "sync_react_message",
                channel_id=channel_id,
                message_id=message_id,
                emoji="👍",
            ),
            tool_call(
                "sync_send_message",
                channel_id=channel_id,
                text=f"mention {unique_id}",
                mentioned_user_ids=[lara_workspace.user_id],
            ),
            tool_call("sync_mark_message_read", channel_id=channel_id, message_id=message_id),
            tool_call("sync_mark_channel_read", channel_id=channel_id),
            text_response("lifecycle done"),
        ]
    )
    edited = tool_json(result2.tool_results["sync_edit_message"])
    assert "edited" in str(edited.get("text_preview"))
    reacted = tool_json(result2.tool_results["sync_react_message"])
    assert reacted["message_id"] == message_id
    mentioned = tool_json(result2.tool_results["sync_send_message"])
    assert isinstance(mentioned["message_id"], str)
    assert tool_json(result2.tool_results["sync_mark_message_read"])["read"] is True
    assert tool_json(result2.tool_results["sync_mark_channel_read"])["read"] is True


@pytest.mark.asyncio
async def test_lara_sync_channels_create_update_mute_delete(
    lara_employee: LaraTurn,
    lara_workspace: Principal,
    unique_id: str,
) -> None:
    result1 = await lara_employee(
        _BRANCH,
        [
            *load_skills("sync-platform", "sync-channels", "sync-messaging", "team-directory"),
            tool_call(
                "sync_create_channel",
                type="topic",
                name=f"topic-{unique_id}",
                namespace=lara_employee.namespace,
            ),
            tool_call(
                "sync_create_channel",
                type="direct",
                member_ids=[lara_workspace.user_id],
            ),
            text_response("channels created"),
        ]
    )
    dm = tool_json(result1.tool_results["sync_create_channel"])
    assert isinstance(dm.get("channel_id"), str)

    # Create topic as employee for update/add/mute (employee is owner).
    result_own = await lara_employee(
        _BRANCH,
        [
            *load_skills("sync-platform", "sync-channels", "sync-messaging"),
            tool_call(
                "sync_create_channel",
                type="topic",
                name=f"owned-{unique_id}",
                namespace=lara_employee.namespace,
            ),
            text_response("owned topic"),
        ]
    )
    owned = tool_json(result_own.tool_results["sync_create_channel"])
    channel_id = owned["channel_id"]
    assert isinstance(channel_id, str)

    result2 = await lara_employee(
        _BRANCH,
        [
            *load_skills("sync-platform", "sync-channels", "sync-messaging"),
            tool_call(
                "sync_update_channel",
                channel_id=channel_id,
                name=f"renamed-{unique_id}",
            ),
            tool_call(
                "sync_add_channel_member",
                channel_id=channel_id,
                user_id=lara_workspace.user_id,
                role="member",
            ),
            tool_call(
                "sync_channel_notification_settings",
                channel_id=channel_id,
                notifications_muted=True,
            ),
            tool_call("sync_send_message", channel_id=channel_id, text=f"to-delete-{unique_id}"),
            text_response("updated"),
        ]
    )
    updated = tool_json(result2.tool_results["sync_update_channel"])
    assert updated.get("name") == f"renamed-{unique_id}"
    added = tool_json(result2.tool_results["sync_add_channel_member"])
    assert added.get("user_id") == lara_workspace.user_id
    muted = tool_json(result2.tool_results["sync_channel_notification_settings"])
    assert muted.get("notifications_muted") is True
    to_delete = tool_json(result2.tool_results["sync_send_message"])
    delete_id = to_delete["message_id"]
    assert isinstance(delete_id, str)

    result3 = await lara_employee(
        _BRANCH,
        [
            *load_skills("sync-platform", "sync-messaging", "team-directory"),
            tool_call(
                "sync_delete_message",
                channel_id=channel_id,
                message_id=delete_id,
            ),
            tool_call("team_list_members"),
            text_response("deleted"),
        ]
    )
    deleted = tool_json(result3.tool_results["sync_delete_message"])
    assert deleted.get("deleted") is True
    team = tool_json(result3.tool_results["team_list_members"])
    assert isinstance(team["items"], list) and team["items"]


@pytest.mark.asyncio
async def test_lara_sync_threads_flow(
    lara_employee: LaraTurn,
    lara_channel: str,
    unique_id: str,
) -> None:
    channel_id = lara_channel
    result1 = await lara_employee(
        _BRANCH,
        [
            *load_skills("sync-platform", "sync-messaging", "sync-threads"),
            tool_call(
                "sync_send_message",
                channel_id=channel_id,
                text=f"root-{unique_id}",
            ),
            text_response("root sent"),
        ]
    )
    root = tool_json(result1.tool_results["sync_send_message"])
    root_message_id = root["message_id"]
    assert isinstance(root_message_id, str)

    result2 = await lara_employee(
        _BRANCH,
        [
            *load_skills("sync-platform", "sync-messaging", "sync-threads"),
            tool_call(
                "sync_create_thread",
                channel_id=channel_id,
                root_message_id=root_message_id,
                title=f"thread-{unique_id}",
            ),
            tool_call("sync_list_threads", channel_id=channel_id),
            text_response("thread created"),
        ]
    )
    thread = tool_json(result2.tool_results["sync_create_thread"])
    thread_id = thread["thread_id"]
    assert isinstance(thread_id, str) and thread_id
    threads = tool_json(result2.tool_results["sync_list_threads"])
    assert any(
        isinstance(row, dict) and row.get("thread_id") == thread_id
        for row in tool_rows(threads["items"])
    )

    result3 = await lara_employee(
        _BRANCH,
        [
            *load_skills("sync-platform", "sync-messaging", "sync-threads"),
            tool_call("sync_get_thread", thread_id=thread_id),
            tool_call(
                "sync_send_message",
                channel_id=channel_id,
                text=f"in-thread-{unique_id}",
                thread_id=thread_id,
            ),
            tool_call(
                "sync_list_thread_messages",
                channel_id=channel_id,
                thread_id=thread_id,
            ),
            text_response("thread messages"),
        ]
    )
    got = tool_json(result3.tool_results["sync_get_thread"])
    assert got["thread_id"] == thread_id
    reply = tool_json(result3.tool_results["sync_send_message"])
    assert isinstance(reply["message_id"], str)
    thread_msgs = tool_json(result3.tool_results["sync_list_thread_messages"])
    assert tool_count(thread_msgs) >= 1
    assert any(
        isinstance(row, dict) and f"in-thread-{unique_id}" in str(row.get("text_preview"))
        for row in tool_rows(thread_msgs["items"])
    )
