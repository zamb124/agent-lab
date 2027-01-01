"""Действия sync для Sandbox и Flows."""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator
from pydantic.json_schema import SkipJsonSchema

from core.capabilities.domain import AccessTarget, CapabilityDomain
from core.clients.sync_client import SyncClient
from core.clients.sync_models import (
    ChannelMessages,
    ChannelPage,
    SyncAddChannelMemberArgs,
    SyncChannelNotificationSettingsArgs,
    SyncCreateChannelArgs,
    SyncCreateThreadArgs,
    SyncDeleteMessageArgs,
    SyncEditMessageArgs,
    SyncGetThreadArgs,
    SyncListChannelMembersArgs,
    SyncListChannelsArgs,
    SyncListMessagesArgs,
    SyncListThreadMessagesArgs,
    SyncListThreadsArgs,
    SyncMarkChannelReadArgs,
    SyncMarkMessageReadArgs,
    SyncReactMessageArgs,
    SyncSendMessageArgs,
    SyncUpdateChannelArgs,
    ThreadMessages,
    ThreadPage,
)
from core.types import JsonObject


class ThreadReply(SyncSendMessageArgs, frozen=True):
    """Plain-text reply to the root of an existing Sync thread. No mentions or arbitrary recipients."""

    text: str = Field(min_length=1, max_length=4096)
    thread_id: str = Field(min_length=1, max_length=64, pattern="^[a-zA-Z0-9_-]+$")
    parent_message_id: str = Field(
        min_length=1, max_length=64, description="The thread root_message_id."
    )

    mentioned_user_ids: SkipJsonSchema[list[str] | None] = None

    @model_validator(mode="after")
    def no_mentions(self) -> Self:
        if self.mentioned_user_ids is not None:
            raise ValueError("Mentions are unavailable in proposed replies")
        return self


async def _reply_preview(client: SyncClient, args: SyncSendMessageArgs) -> JsonObject:
    if not args.thread_id:
        raise ValueError("Missing thread")
    thread = await client.get_thread(args.thread_id)
    if (
        thread["channel_id"] != args.channel_id
        or thread["root_message_id"] != args.parent_message_id
    ):
        raise ValueError("Thread does not match destination")
    return {
        "subject": thread.get("title") or args.thread_id,
        "body_field": "text",
        "channel_id": args.channel_id,
        "thread_id": args.thread_id,
        "parent_message_id": args.parent_message_id,
    }


async def _approved_reply(
    client: SyncClient, args: SyncSendMessageArgs, action_id: str
) -> JsonObject:
    return await client.send_message(args, request_id=action_id)


_SYNC_OUTPUT_SCHEMA: JsonObject = {
    "type": "object",
    "description": "Brief JSON from SyncClient (product-level fields, no HTTP envelope).",
}


SYNC = CapabilityDomain[SyncClient](
    "sync",
    target=AccessTarget("channel_id"),
    tags=["sync"],
    output=_SYNC_OUTPUT_SCHEMA,
)

SYNC.declare(
    "list_messages",
    "List Sync messages",
    "Lists root-lane messages of a Sync channel (thread_id IS NULL). Use after inbox wake or when summarizing a channel. Do not use for channel discovery — call sync_list_channels. Do not use for thread history — call sync_list_thread_messages. Optional before/after cursors from previous response. Returns items[] with message_id, text_preview, sender, cursors.",
    SyncListMessagesArgs,
    SyncClient.list_messages,
    response=ChannelMessages,
    effects=("read",),
    connected=True,
    public_schema=True,
)
SYNC.declare(
    "send_message",
    "Send Sync message",
    "Sends a text/plain Sync message as the current actor (flow employee JWT). Call only when the user explicitly asked to send. For @mention in groups pass mentioned_user_ids from team_resolve_user (wakes colleagues). Optional thread_id / parent_message_id. Returns message_id, channel_id.",
    SyncSendMessageArgs,
    SyncClient.send_message,
    effects=("external_send",),
    confirmation_floor="preview",
    review_payload=ThreadReply,
    describe=_reply_preview,
    commit=_approved_reply,
)
SYNC.declare(
    "edit_message",
    "Edit Sync message",
    "Edits own Sync message text (full contents replace with one text/plain). Use message_id from list/send. Returns updated message brief.",
    SyncEditMessageArgs,
    SyncClient.edit_message,
    effects=("update",),
    confirmation_floor="preview",
)
SYNC.declare(
    "delete_message",
    "Delete Sync message",
    "Soft-deletes a Sync message by message_id (usually own). Not for hiding history from others without cause. Returns message_id.",
    SyncDeleteMessageArgs,
    SyncClient.delete_message,
    effects=("delete",),
    confirmation_floor="approval",
)
SYNC.declare(
    "react_message",
    "React to Sync message",
    "Adds or clears an emoji reaction on a Sync message. Pass emoji to set; omit/null emoji to clear own reaction. Returns message brief with reactions.",
    SyncReactMessageArgs,
    SyncClient.react_message,
    effects=("update",),
    confirmation_floor="preview",
)
SYNC.declare(
    "mark_message_read",
    "Mark Sync message read",
    "Marks a specific message as read (status event). Does not clear channel unread_count — use sync_mark_channel_read for that. Returns message_id.",
    SyncMarkMessageReadArgs,
    SyncClient.mark_message_read,
    effects=("update",),
    confirmation_floor="preview",
)
SYNC.declare(
    "list_channels",
    "List Sync channels",
    "Lists Sync channels where the current actor is a member (sidebar). First step after inbox wake when channel_id is unknown, or for «my chats». Returns items[] with channel_id, type, name/peer, unread, last_message preview.",
    SyncListChannelsArgs,
    SyncClient.list_channels,
    response=ChannelPage,
    effects=("read",),
    connected=True,
    public_schema=True,
)
SYNC.declare(
    "list_channel_members",
    "List Sync channel members",
    "Lists members of a Sync channel. Use before @mention or add_member. Not company roster — that is team_list_members. Returns items[] with user_id, role.",
    SyncListChannelMembersArgs,
    SyncClient.list_channel_members,
    effects=("read",),
)
SYNC.declare(
    "mark_channel_read",
    "Mark Sync channel read",
    "Marks the channel root lane as read for the current actor (updates last_read_at / clears unread_count). Call after reading messages. Returns channel_id.",
    SyncMarkChannelReadArgs,
    SyncClient.mark_channel_read,
    effects=("update",),
    confirmation_floor="preview",
)
SYNC.declare(
    "create_channel",
    "Create Sync channel",
    "Creates a Sync channel: type=direct (DM with one peer user_id) or type=topic. Resolve peer via team_resolve_user first. Returns channel brief.",
    SyncCreateChannelArgs,
    SyncClient.create_channel,
    effects=("create",),
    confirmation_floor="preview",
)
SYNC.declare(
    "update_channel",
    "Update Sync channel",
    "Updates Sync channel name and/or is_private. Omit fields you do not change. Returns channel brief.",
    SyncUpdateChannelArgs,
    SyncClient.update_channel,
    effects=("update",),
    confirmation_floor="preview",
)
SYNC.declare(
    "add_channel_member",
    "Add Sync channel member",
    "Adds a company member to a Sync channel. Resolve user_id via team_resolve_user first. Returns member row.",
    SyncAddChannelMemberArgs,
    SyncClient.add_channel_member,
    effects=("update",),
    confirmation_floor="approval",
)
SYNC.declare(
    "channel_notification_settings",
    "Update Sync channel notifications",
    "Mutes or unmutes Sync channel toast notifications for the current actor. Returns channel_id and notifications_muted.",
    SyncChannelNotificationSettingsArgs,
    SyncClient.channel_notification_settings,
    effects=("update",),
    confirmation_floor="preview",
)
SYNC.declare(
    "list_threads",
    "List Sync threads",
    "Lists threads in a Sync channel. Use before reading thread history. Returns items[] with thread_id, root_message_id, title.",
    SyncListThreadsArgs,
    SyncClient.list_threads,
    response=ThreadPage,
    effects=("read",),
    connected=True,
    public_schema=True,
)
SYNC.declare(
    "get_thread",
    "Get Sync thread",
    "Gets one Sync thread by thread_id. Returns thread_id, channel_id, root_message_id.",
    SyncGetThreadArgs,
    SyncClient.get_thread,
    effects=("read",),
)
SYNC.declare(
    "create_thread",
    "Create Sync thread",
    "Creates a Sync thread from a root_message_id in the channel lane. Then send replies with sync_send_message(thread_id=...). Returns thread brief.",
    SyncCreateThreadArgs,
    SyncClient.create_thread,
    effects=("create",),
    confirmation_floor="preview",
)
SYNC.declare(
    "list_thread_messages",
    "List Sync thread messages",
    "Lists messages inside a Sync thread (not the root lane). Use after sync_list_threads / sync_get_thread. Do not use sync_list_messages for thread history. Returns items[] with message_id, text_preview, sender.",
    SyncListThreadMessagesArgs,
    SyncClient.list_thread_messages,
    response=ThreadMessages,
    effects=("read",),
    connected=True,
    public_schema=True,
)
