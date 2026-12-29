"""Обработчики realtime-команд для WebRTC звонков.

События — PlatformEvent на шине; UI читает их с Centrifugo `/realtime`.
"""

from __future__ import annotations

from uuid import uuid4

import aiohttp
from livekit.api.twirp_client import TwirpError, TwirpErrorCode

from apps.sync.events import (
    event_call_accepted,
    event_call_declined,
    event_call_ended,
    event_call_incoming,
    event_call_participant_joined,
    event_call_participant_left,
)
from apps.sync.models.call import SyncCall
from apps.sync.models.call_participant import SyncCallParticipant
from apps.sync.models.calls import (
    CallMode,
    CallParticipantRead,
    CallRead,
    CallsAcceptPayload,
    CallsDeclinePayload,
    CallsHangupPayload,
    CallStatus,
    ParticipantStatus,
)
from apps.sync.models.channel import SyncChannel
from apps.sync.models.channels import ChannelType
from apps.sync.realtime.speech_to_chat_workflow import SpeechToChatPoll
from apps.sync.services.call_sessions import allow_direct, join_participant, open_call
from apps.sync.services.livekit_client import livekit_client
from apps.sync.services.livekit_usage_spans import trace_livekit_room_session_usage
from apps.sync.services.sync_channel_access_service import SyncChannelAccessService
from core.billing.service import BillingService
from core.config.models import CallsConfig
from core.events.contract import PlatformEvent
from core.identity.flow_employee import is_flow_employee_user_id
from core.logging import get_logger
from core.models.identity_models import User
from core.utils.time import utcnow

logger = get_logger(__name__)


async def _call_event_recipients(
    channel_access: SyncChannelAccessService,
    *,
    channel_id: str,
) -> list[str]:
    return await channel_access.list_member_user_ids(channel_id)


def _call_mode(value: str) -> CallMode:
    if value == "p2p":
        return "p2p"
    if value == "sfu":
        return "sfu"
    raise ValueError(f"Unknown call mode: {value!r}")


def _call_status(value: str) -> CallStatus:
    if value == "ringing":
        return "ringing"
    if value == "active":
        return "active"
    if value == "ended":
        return "ended"
    raise ValueError(f"Unknown call status: {value!r}")


def _participant_status(value: str) -> ParticipantStatus:
    if value == "invited":
        return "invited"
    if value == "joined":
        return "joined"
    if value == "declined":
        return "declined"
    if value == "left":
        return "left"
    raise ValueError(f"Unknown participant status: {value!r}")


def call_read_from_entities(call: SyncCall, participants: list[SyncCallParticipant]) -> CallRead:
    return CallRead(
        call_id=call.call_id,
        channel_id=call.channel_id,
        mode=_call_mode(call.mode),
        call_type="video",
        status=_call_status(call.status),
        livekit_room_name=call.livekit_room_name,
        started_at=call.started_at,
        ended_at=call.ended_at,
        created_at=call.created_at,
        created_by_user_id=call.created_by_user_id,
        participants=[
            CallParticipantRead(
                user_id=p.user_id,
                status=_participant_status(p.status),
                joined_at=p.joined_at,
                left_at=p.left_at,
            )
            for p in sorted(participants, key=lambda participant: participant.user_id)
        ],
    )


async def handle_call_invite(
    channel: SyncChannel,
    *,
    actor_user_id: str,
    channel_access: SyncChannelAccessService,
    billing_service: BillingService,
    calls: CallsConfig,
) -> tuple[CallRead, list[PlatformEvent]]:
    """Создаёт звонок и событие call.incoming только для участников канала."""
    company_id = channel.company_id
    if is_flow_employee_user_id(actor_user_id):
        raise PermissionError("Employee cannot initiate a human call")
    existing = await SyncCall.find_open_in_channel(channel.channel_id)
    if existing is not None:
        participants = await SyncCallParticipant.list_unordered_for_call(existing.call_id)
        if not any(p.user_id == actor_user_id and p.status == "joined" for p in participants):
            raise ValueError("A call is already open. Join the existing call.")
        return call_read_from_entities(existing, participants), []

    member_rows = await channel_access.list_member_rows_by_user_id_asc(channel.channel_id)
    members = [uid for uid, _role in member_rows]
    member_ids = [uid for uid in members if not is_flow_employee_user_id(uid)]
    if actor_user_id not in member_ids:
        member_ids.append(actor_user_id)
    call = await open_call(
        livekit_client(calls, billing_service),
        company_id=company_id,
        channel_id=channel.channel_id,
        owner=actor_user_id,
        direct=actor_user_id in members and await allow_direct(channel, members),
        ringing=len(member_ids) > 1,
    )

    for uid in member_ids:
        participant = SyncCallParticipant(
            call_participant_id=uuid4().hex,
            call_id=call.call_id,
            user_id=uid,
            status="joined" if uid == actor_user_id else "invited",
            joined_at=utcnow() if uid == actor_user_id else None,
        )
        _ = await SyncCallParticipant.set(participant)

    participants = await SyncCallParticipant.list_unordered_for_call(call.call_id)
    call_read = call_read_from_entities(call, participants)

    creator = await User.get(actor_user_id)
    caller_display_name = creator.name if creator is not None else actor_user_id
    channel_display_name: str | None = None
    if channel.channel_type != ChannelType.DIRECT.value:
        raw_name = channel.name
        if isinstance(raw_name, str) and raw_name.strip() != "":
            channel_display_name = raw_name

    incoming = event_call_incoming(
        call_read,
        company_id=company_id,
        recipient_user_ids=member_ids,
        initiator_user_id=actor_user_id,
        caller_display_name=caller_display_name,
        incoming_channel_kind=channel.channel_type,
        channel_display_name=channel_display_name,
    )

    return call_read, [incoming]


async def handle_call_accept(
    payload: CallsAcceptPayload,
    *,
    actor_user_id: str,
    company_id: str,
    channel_access: SyncChannelAccessService,
) -> tuple[CallRead, list[PlatformEvent]]:

    call = await SyncCall.require_call(payload.call_id)
    company_id = call.company_id

    if call.status == "ended":
        raise ValueError("Call is already ended.")

    _ = await join_participant(call, actor_user_id)
    participants = await SyncCallParticipant.list_unordered_for_call(payload.call_id)
    call_read = call_read_from_entities(await SyncCall.require_call(payload.call_id), participants)

    recipients = await _call_event_recipients(channel_access, channel_id=call.channel_id)
    return (
        call_read,
        [
            event_call_accepted(
                payload.call_id,
                actor_user_id,
                company_id=company_id,
                recipient_user_ids=recipients,
            ),
            event_call_participant_joined(
                payload.call_id,
                actor_user_id,
                company_id=company_id,
                recipient_user_ids=recipients,
            ),
        ],
    )


async def handle_call_decline(
    payload: CallsDeclinePayload,
    *,
    actor_user_id: str,
    company_id: str,
    channel_access: SyncChannelAccessService,
) -> tuple[CallRead, list[PlatformEvent]]:
    call = await SyncCall.require_call(payload.call_id)
    company_id = call.company_id

    if call.status == "ended":
        raise ValueError("Call is already ended.")

    await SyncCallParticipant.mark_call_participant_status(
        payload.call_id, actor_user_id, "declined"
    )
    participants = await SyncCallParticipant.list_unordered_for_call(payload.call_id)
    call_read = call_read_from_entities(call, participants)

    recipients = await _call_event_recipients(channel_access, channel_id=call.channel_id)
    return call_read, [
        event_call_declined(
            payload.call_id,
            actor_user_id,
            company_id=company_id,
            recipient_user_ids=recipients,
        ),
    ]


async def handle_call_hangup(
    payload: CallsHangupPayload,
    *,
    actor_user_id: str,
    company_id: str,
    channel_access: SyncChannelAccessService,
    speech_to_chat_poll: SpeechToChatPoll,
    billing_service: BillingService,
    calls: CallsConfig,
) -> tuple[CallRead, list[PlatformEvent], bool]:
    """Третий элемент: звонок полностью завершён (последний участник вышел)."""
    call = await SyncCall.require_call(payload.call_id)
    company_id = call.company_id

    if call.status == "ended":
        raise ValueError("Call is already ended.")

    now = utcnow()
    await SyncCallParticipant.mark_call_participant_status(
        payload.call_id,
        actor_user_id,
        "left",
        left_at=now,
    )

    participants = await SyncCallParticipant.list_unordered_for_call(payload.call_id)
    active_count = sum(1 for p in participants if p.status == "joined")

    recipients = await _call_event_recipients(channel_access, channel_id=call.channel_id)
    events: list[PlatformEvent] = [
        event_call_participant_left(
            payload.call_id,
            actor_user_id,
            company_id=company_id,
            recipient_user_ids=recipients,
        ),
    ]

    call_fully_ended = False
    if active_count == 0:
        if call.livekit_room_name:
            await speech_to_chat_poll.stop_egresses(
                call_id=payload.call_id,
                company_id=company_id,
                room_name=call.livekit_room_name,
                actor_user_id=actor_user_id,
            )
            lk = livekit_client(calls, billing_service)
            try:
                await lk.delete_room(
                    call.livekit_room_name,
                    company_id=company_id,
                    user_id=actor_user_id,
                )
            except TwirpError as exc:
                if exc.code in (TwirpErrorCode.NOT_FOUND, TwirpErrorCode.FAILED_PRECONDITION):
                    logger.warning(
                        "sync.livekit.delete_room.room.code",
                        room=call.livekit_room_name,
                        code=exc.code,
                    )
                else:
                    raise
            except aiohttp.ClientError as exc:
                raise RuntimeError(
                    f"LiveKit delete_room: aiohttp network error room={call.livekit_room_name}"
                ) from exc

        await SyncCall.mark_call_status(payload.call_id, "ended", ended_at=now)
        ended_call = await SyncCall.require_call(payload.call_id)
        if ended_call.livekit_room_name is not None and ended_call.livekit_room_name != "":
            await trace_livekit_room_session_usage(
                company_id=company_id,
                user_id=ended_call.created_by_user_id,
                call_id=payload.call_id,
                livekit_room_name=ended_call.livekit_room_name,
                started_at=ended_call.started_at,
                ended_at=ended_call.ended_at,
            )
        final_participants = await SyncCallParticipant.list_unordered_for_call(payload.call_id)
        call_read = call_read_from_entities(ended_call, final_participants)
        events.append(
            event_call_ended(
                call_read,
                company_id=company_id,
                recipient_user_ids=recipients,
            ),
        )
        call_fully_ended = True
    else:
        call_read = call_read_from_entities(call, participants)

    return call_read, events, call_fully_ended
