"""Сценарии приглашения, принятия, отказа и выхода из звонка Sync."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Literal

from livekit.api.twirp_client import TwirpError, TwirpErrorCode

from apps.sync.events import (
    event_call_admin_changed,
    event_call_recording_stopped,
    event_message_created,
)
from apps.sync.models.call import SyncCall
from apps.sync.models.call_participant import SyncCallParticipant
from apps.sync.models.calls import (
    CallDeviceAction,
    CallRead,
    CallsAcceptPayload,
    CallsDeclinePayload,
    CallsHangupPayload,
    CallsInvitePayload,
    CallsMediaPayload,
    CallsTokenResult,
)
from apps.sync.models.channel import SyncChannel
from apps.sync.models.meetings import CallRecordingRead, SyncCallRecording
from apps.sync.models.message import SyncMessage
from apps.sync.models.message_content import SyncMessageContent
from apps.sync.models.messages import (
    CallBoundaryContent,
    MessageContentModel,
    MessageContentType,
    MessageCreate,
)
from apps.sync.realtime.call_handlers import (
    call_read_from_entities,
    handle_call_accept,
    handle_call_decline,
    handle_call_hangup,
    handle_call_invite,
)
from apps.sync.realtime.handlers import (
    channel_recipient_user_ids,
    maybe_start_speech_to_chat_poll,
)
from apps.sync.realtime.speech_to_chat_workflow import SpeechToChatPoll
from apps.sync.services.call_sessions import CallSessions, allow_direct, issue_device, require_sfu
from apps.sync.services.channel_scope import require_channel_scope, require_unmanaged_channel
from apps.sync.services.livekit_client import livekit_client
from apps.sync.services.message_service import send_message
from apps.sync.services.recording_service import SyncCallRecordingService, enqueue_finalization
from apps.sync.services.sync_channel_access_service import SyncChannelAccessService
from core.authz.models import AuthzObject
from core.authz.service import AuthzService
from core.billing.service import BillingService
from core.clients.redis_client import RedisClient
from core.config.models import CallsConfig
from core.context import clear_context, get_context, set_context
from core.context.job_context import build_job_context
from core.events import publish_events
from core.events.contract import PlatformEvent
from core.files.models import AudioAttachmentContent
from core.identity.flow_employee import is_flow_employee_user_id
from core.logging import get_logger
from core.models.identity_models import Company, User
from core.pagination import ListResponse
from core.utils.background import finish_background_task, run_with_log_context
from core.utils.time import utcnow
from core.websocket import WsCommandError


async def boundary_event(
    call: SyncCall, phase: Literal["started", "ended"], access: SyncChannelAccessService,
) -> PlatformEvent:
    channel_id, call_id = call.channel_id, call.call_id
    company_id, sender_user_id = call.company_id, call.created_by_user_id
    channel = await SyncChannel.by_channel_id(company_id, channel_id)
    if channel is None:
        raise WsCommandError("not_found", "Missing meeting channel.", error_code="not_found")
    if phase == "started" and call.status == "active":
        await maybe_start_speech_to_chat_poll(
            call_id=call_id, company_id=company_id, channel_id=channel_id,
            livekit_room_name=call.livekit_room_name,
        )
    if phase == "ended":
        recordings = await SyncCallRecording.list_by_created_at_desc_for_call(call_id)
        has_recording = any(recording.status == "uploaded" and recording.raw_file_id for recording in recordings)
        has_speech = False
        for row in await SyncMessage.list_root_lane_by_call_sent_at_and_message_id_asc(
            channel_id=channel_id, call_id=call_id,
        ):
            contents = await SyncMessageContent.content_models_by_order_index_and_content_id_asc(
                row.message_id
            )
            if any(isinstance(block.data, AudioAttachmentContent) for block in contents):
                has_speech = True
                break
        boundary_data = CallBoundaryContent(
            call_id=call_id, phase=phase, has_recording=has_recording, has_speech=has_speech
        )
    else:
        boundary_data = CallBoundaryContent(call_id=call_id, phase=phase)
    body = MessageCreate(
        thread_id=None,
        parent_message_id=None,
        contents=[
            MessageContentModel(
                type=MessageContentType.CALL_BOUNDARY,
                data=boundary_data,
                order=0,
            )
        ],
        mentioned_user_ids=None,
        call_id=call_id,
    )
    message = await send_message(
        channel_id,
        body,
        actor_user_id=sender_user_id,
        company_id=company_id,
        resolve_user=True,
    )
    return event_message_created(
        message, company_id=company_id,
        recipient_user_ids=await channel_recipient_user_ids(access, channel_id),
        channel_type=channel.channel_type,
    )


class SyncCallService:
    """Приглашение, принятие, отказ и выход из звонка."""

    def __init__(
        self,
        authz: AuthzService,
        channel_access: SyncChannelAccessService,
        call_recording_service: SyncCallRecordingService,
        speech_to_chat_poll: SpeechToChatPoll,
        billing_service: BillingService,
        calls: CallsConfig,
        sessions: CallSessions,
    ) -> None:
        self._sessions: CallSessions = sessions
        self._authz: AuthzService = authz
        self._channel_access: SyncChannelAccessService = channel_access
        self._recordings: SyncCallRecordingService = call_recording_service
        self._speech: SpeechToChatPoll = speech_to_chat_poll
        self._billing_service: BillingService = billing_service
        self._calls: CallsConfig = calls

    async def _authorize(
        self,
        call: SyncCall,
        user_id: str,
        *,
        states: tuple[str, ...] = (),
    ) -> SyncChannel:
        if is_flow_employee_user_id(user_id):
            raise WsCommandError("forbidden", "No access to the call.", error_code="forbidden")
        scope = await require_channel_scope(call.channel_id, user_id=user_id, authz=self._authz)
        if scope.tenant_company_id != call.company_id:
            raise WsCommandError("forbidden", "Unknown call.", error_code="forbidden")
        if states:
            participants = await SyncCallParticipant.list_unordered_for_call(call.call_id)
            if not any(p.user_id == user_id and p.status in states for p in participants):
                raise WsCommandError("forbidden", "No active invitation.", error_code="forbidden")
        return scope.channel

    async def invite(
        self,
        payload: CallsInvitePayload,
        *,
        user_id: str,
    ) -> CallRead:
        async with self._sessions.channel(payload.channel_id):
            scope = await require_channel_scope(payload.channel_id, user_id=user_id, authz=self._authz)
            require_unmanaged_channel(scope.channel.channel_type)
            try:
                out, events = await handle_call_invite(
                    scope.channel,
                    actor_user_id=user_id,
                    channel_access=self._channel_access,
                    billing_service=self._billing_service,
                    calls=self._calls,
                )
            except PermissionError as exc:
                raise WsCommandError("forbidden", str(exc), error_code="forbidden") from exc
            except ValueError as exc:
                raise WsCommandError("conflict", str(exc), error_code="conflict") from exc
            if not events:
                return out
            events.append(await boundary_event(
                await SyncCall.require_call(out.call_id), "started", self._channel_access
            ))
            await publish_events(events)
            return out

    async def accept(
        self,
        payload: CallsAcceptPayload,
        *,
        user_id: str,
        company_id: str,
    ) -> CallRead:
        async with self._sessions.call(payload.call_id) as call:
            _ = await self._authorize(call, user_id, states=("invited", "left", "declined", "joined"))
            if call.status != "ended":
                participants = await SyncCallParticipant.list_unordered_for_call(call.call_id)
                if any(p.user_id == user_id and p.status == "joined" for p in participants):
                    return call_read_from_entities(call, participants)
            try:
                out, events = await handle_call_accept(
                    payload,
                    actor_user_id=user_id,
                    company_id=company_id,
                    channel_access=self._channel_access,
                )
            except ValueError as exc:
                raise WsCommandError("conflict", str(exc), error_code="conflict") from exc
            await publish_events(events)
            return out

    async def decline(
        self,
        payload: CallsDeclinePayload,
        *,
        user_id: str,
        company_id: str,
    ) -> CallRead:
        async with self._sessions.call(payload.call_id) as call:
            _ = await self._authorize(call, user_id, states=("invited",))
            try:
                out, events = await handle_call_decline(
                    payload,
                    actor_user_id=user_id,
                    company_id=company_id,
                    channel_access=self._channel_access,
                )
            except ValueError as exc:
                raise WsCommandError("conflict", str(exc), error_code="conflict") from exc
            await publish_events(events)
            return out

    async def hangup(
        self,
        payload: CallsHangupPayload,
        *,
        user_id: str,
    ) -> CallRead:
        async with self._sessions.call(payload.call_id) as call:
            _ = await self._authorize(call, user_id, states=("joined",))
            return await self._leave(call, user_id)

    async def device_action(self, call_id: str, payload: CallDeviceAction) -> None:
        async with self._sessions.call(call_id) as call:
            if not call.livekit_room_name or call.status == "ended":
                raise WsCommandError("conflict", "Inactive meeting.", error_code="conflict")
            client = livekit_client(self._calls, self._billing_service)
            identity = await client.device_identity(
                call.livekit_room_name, payload.participant_sid, payload.proof,
            )
            if not identity:
                raise WsCommandError("forbidden", "Unknown device.", error_code="forbidden")
            people = await SyncCallParticipant.list_unordered_for_call(call_id)
            if not any(p.user_id == identity and p.status == "joined" for p in people):
                raise WsCommandError("forbidden", "Not in this call.", error_code="forbidden")
            if payload.action == "publish":
                require_sfu(call)
                channel = await SyncChannel.by_channel_id(call.company_id, call.channel_id)
                recording = await SyncCallRecording.active_for_call(call_id)
                if (not channel or channel.speech_to_chat_enabled != payload.speech_to_chat
                    or payload.recording_id != (recording.recording_id if recording else None)):
                    raise WsCommandError("conflict", "Capture settings changed.", error_code="conflict")
                try:
                    await client.enable_publication(call.livekit_room_name, identity, payload.participant_sid)
                except PermissionError as exc:
                    raise WsCommandError("conflict", "Session changed.", error_code="conflict") from exc
                return
            if payload.action == "leave":
                _ = await self._leave(call, identity)
                return
            if not payload.request_id or identity == call.created_by_user_id:
                raise WsCommandError("forbidden", "Invalid approval.", error_code="forbidden")
            await self._sessions.approve(call, payload.request_id, payload.participant_sid)

    async def _leave(self, call: SyncCall, user_id: str) -> CallRead:
        payload = CallsHangupPayload(call_id=call.call_id)
        if call.status == "ended":
            raise WsCommandError("conflict", "Call is closed.", error_code="conflict")
        auto_stopped: PlatformEvent | None = None
        company_id = call.company_id
        stopped_recording = await self._recordings.stop_if_started_by_actor(
            call=call,
            company_id=company_id,
            actor_user_id=user_id,
        )
        if stopped_recording is not None:
            recipients = await channel_recipient_user_ids(self._channel_access, call.channel_id)
            auto_stopped = event_call_recording_stopped(
                stopped_recording,
                company_id=company_id,
                recipient_user_ids=recipients,
            )
        try:
            out, events, fully_ended = await handle_call_hangup(
                payload,
                actor_user_id=user_id,
                company_id=company_id,
                channel_access=self._channel_access,
                speech_to_chat_poll=self._speech,
                billing_service=self._billing_service,
                calls=self._calls,
            )
        except ValueError as exc:
            raise WsCommandError("conflict", str(exc), error_code="conflict") from exc
        if auto_stopped is not None:
            events.append(auto_stopped)
        if fully_ended:
            events.append(await boundary_event(call, "ended", self._channel_access))
        await publish_events(events)
        return out

    async def reconcile(self, call_id: str) -> None:
        """Под блокировкой перепроверяем состав. Ошибка сети не означает пустую комнату."""
        async with self._sessions.call(call_id) as call:
            if call.status == "ended" or not call.livekit_room_name:
                return
            client = livekit_client(self._calls, self._billing_service)
            try:
                roster = await client.session_ids(call.livekit_room_name)
            except TwirpError as exc:
                if exc.code != TwirpErrorCode.NOT_FOUND:
                    raise
                roster = {}
            now = utcnow()
            missing: list[str] = []
            participants = await SyncCallParticipant.list_unordered_for_call(call_id)
            if not any(person.status == "joined" for person in participants):
                # A crash while draining speech or deleting the room interrupted the last leave.
                last = next((p for p in participants if p.status == "left"), None)
                if last is not None:
                    missing.append(last.user_id)
            for person in participants:
                if person.status != "joined":
                    continue
                if await self._sessions.absence_confirmed(
                    call_id, person.user_id, present=person.user_id in roster, observed_at=now.timestamp(),
                ):
                    missing.append(person.user_id)
            active = await SyncCallRecording.active_for_call(call_id)
            overdue = bool(active and active.started_at and (
                now - active.started_at
            ).total_seconds() >= self._recordings.recording_max_duration_seconds)
            abandoned = active is not None and active.status == "requested"
            if not missing and not overdue and not abandoned:
                if call.mode == "sfu" and roster:
                    await client.set_room_status(
                        call.livekit_room_name, call.created_by_user_id,
                        active.recording_id if active else None, repair=True,
                    )
                return
            async with _meeting_job(call):
                if abandoned and active is not None:
                    await self._recordings.recover_start(call, active)
                elif overdue and active and active.started_by_user_id and active.provider_job_id:
                    stopped = await self._recordings.stop_if_started_by_actor(
                        call=call, company_id=call.company_id, actor_user_id=active.started_by_user_id,
                    )
                    if stopped:
                        await publish_events([event_call_recording_stopped(
                            stopped, company_id=call.company_id,
                            recipient_user_ids=await channel_recipient_user_ids(self._channel_access, call.channel_id),
                        )])
                for identity in missing:
                    result = await self._leave(call, identity)
                    if result.status == "ended":
                        break

    async def get_call(self, *, call_id: str, user_id: str) -> CallRead:
        try:
            call = await SyncCall.require_call(call_id)
        except ValueError as exc:
            raise WsCommandError("not_found", str(exc), error_code="not_found") from exc
        _ = await self._authorize(call, user_id)
        participants = await SyncCallParticipant.list_unordered_for_call(call_id)
        return call_read_from_entities(call, participants)

    async def list_recordings(
        self,
        *,
        call_id: str,
        user_id: str,
    ) -> ListResponse[CallRecordingRead]:
        call = await SyncCall.require_call(call_id)
        if not await self._authz.can_view(
            AuthzObject.sync_channel(call.channel_id), user_id=user_id
        ):
            raise WsCommandError("forbidden", "No access to the call.", error_code="forbidden")
        rows = await SyncCallRecording.list_by_created_at_desc_for_call(call_id)
        return ListResponse[CallRecordingRead](
            items=[CallRecordingRead.model_validate(row.model_dump()) for row in rows]
        )

    async def token(
        self,
        *,
        call_id: str,
        user: User,
    ) -> CallsTokenResult:
        async with self._sessions.call(call_id) as call:
            channel = await self._authorize(call, user.user_id, states=("joined",))
            if call.status == "ended" or not call.livekit_room_name:
                raise WsCommandError("forbidden", "Call is closed.", error_code="forbidden")
            members = await self._channel_access.list_member_user_ids(channel.channel_id)
            peer = None
            if call.mode == "p2p":
                if user.user_id in members and await allow_direct(channel, members):
                    peer = next(uid for uid in members if uid != user.user_id)
                else:
                    await SyncCall.use_sfu(call_id)
            client = livekit_client(self._calls, self._billing_service)
            return await issue_device(call, channel, client, self._calls, identity=user.user_id, name=user.name, peer=peer)

    async def media(self, payload: CallsMediaPayload, *, user_id: str) -> CallRead:
        async with self._sessions.call(payload.call_id) as call:
            channel = await self._authorize(call, user_id, states=("joined",))
            room = call.livekit_room_name
            if not room or call.status == "ended":
                raise WsCommandError("conflict", "Call is closed.", error_code="conflict")
            client = livekit_client(self._calls, self._billing_service)
            roster = await client.session_ids(room)
            sid = roster.get(user_id)
            if not sid or sid != payload.participant_sid:
                raise WsCommandError("conflict", "Session changed.", error_code="conflict")
            if call.mode == "p2p" and payload.mode == "p2p":
                people = await SyncCallParticipant.list_unordered_for_call(call.call_id)
                joined = {p.user_id for p in people if p.status == "joined"}
                members = await self._channel_access.list_member_user_ids(call.channel_id)
                if (
                    call.status == "active"
                    and joined == set(members) == set(roster)
                    and await allow_direct(channel, members)
                    and any(
                        uid != user_id and other == payload.peer_sid
                        for uid, other in roster.items()
                    )
                    and await SyncCallRecording.active_for_call(call.call_id) is None
                ):
                    return call_read_from_entities(call, people)
            if channel.speech_to_chat_enabled or await SyncCallRecording.active_for_call(call.call_id):
                raise WsCommandError("conflict", "Capture requires approval.", error_code="conflict")
            # Никогда не выдаём права от имени второго устройства.
            if call.mode == "p2p":
                await SyncCall.use_sfu(call.call_id)
            try:
                await client.enable_publication(room, user_id, sid)
            except PermissionError as exc:
                raise WsCommandError("conflict", "Session changed.", error_code="conflict") from exc
            return await self.get_call(call_id=call.call_id, user_id=user_id)

    async def transfer_admin(
        self,
        *,
        call_id: str,
        target_user_id: str,
        user_id: str,
        company_id: str,
    ) -> CallRead:
        async with self._sessions.call(call_id) as call:
            _ = await self._authorize(call, user_id, states=("joined",))
            if (
                call.company_id != company_id
                or call.status == "ended"
                or call.created_by_user_id != user_id
            ):
                raise WsCommandError(
                    "forbidden",
                    "Only the current meeting admin can transfer admin.",
                    error_code="forbidden",
                )
            if not await self._authz.can_view(
                AuthzObject.sync_channel(call.channel_id), user_id=user_id
            ):
                raise WsCommandError("forbidden", "No access to the call.", error_code="forbidden")
            if not await self._authz.can_view(
                AuthzObject.sync_channel(call.channel_id), user_id=target_user_id
            ):
                raise WsCommandError(
                    "forbidden", "New admin is not a channel member.", error_code="forbidden"
                )
            if target_user_id.startswith("guest:") or is_flow_employee_user_id(target_user_id):
                raise WsCommandError(
                    "forbidden", "Only a human member can be meeting admin.", error_code="forbidden"
                )
            participants = await SyncCallParticipant.list_unordered_for_call(call.call_id)
            target_participant = next(
                (item for item in participants if item.user_id == target_user_id), None
            )
            if target_participant is None:
                raise WsCommandError(
                    "not_found", "New admin is not among call participants.", error_code="not_found"
                )
            if target_participant.status != "joined":
                raise WsCommandError(
                    "forbidden",
                    "New admin must be an active call participant.",
                    error_code="forbidden",
                )
            await SyncCall.assign_admin(call.call_id, target_user_id)
            updated_call = await SyncCall.require_call(call.call_id)
            if updated_call.livekit_room_name:
                active = await SyncCallRecording.active_for_call(call.call_id)
                client = livekit_client(self._calls, self._billing_service)
                try:
                    await client.set_room_status(
                        updated_call.livekit_room_name, target_user_id, active.recording_id if active else None,
                    )
                except Exception:
                    get_logger(__name__).exception("sync.room.admin_status_not_delivered", call_id=call.call_id)
            updated_participants = await SyncCallParticipant.list_unordered_for_call(call.call_id)
            out = call_read_from_entities(updated_call, updated_participants)
            recipients = await channel_recipient_user_ids(self._channel_access, out.channel_id)
            await publish_events(
                [
                    event_call_admin_changed(
                        out, company_id=company_id, recipient_user_ids=recipients
                    ),
                ]
            )
            return out


@asynccontextmanager
async def _meeting_job(call: SyncCall) -> AsyncGenerator[None]:
    company = await Company.get(call.company_id)
    owner = await User.get(call.created_by_user_id)
    if company is None or owner is None:
        raise ValueError("Missing meeting owner or company.")
    previous = get_context()
    _ = set_context(build_job_context(
        company=company, user=owner, host="sync.local", channel="sync_call",
        trace_id=f"sync:reconcile:{call.call_id}", session_id=f"sync:reconcile:{call.call_id}",
    ))
    try:
        yield
    finally:
        if previous is not None:
            _ = set_context(previous)
        else:
            clear_context()


async def call_recovery_lifecycle(
    call_service: SyncCallService, redis_client: RedisClient,
) -> AsyncIterator[None]:
    """Один процесс Sync сверяет встречи с LiveKit. Сбой одной комнаты не прерывает проход."""
    logger = get_logger(__name__)

    async def run() -> None:
        while True:
            await asyncio.sleep(20)
            try:
                if not await redis_client.set_nx("sync:call:reconcile", "1", 19):
                    continue
                # Restart interrupted publication, including after the last participant left.
                before = utcnow() - timedelta(seconds=90)
                for row in await SyncCallRecording.pending_finalization_before_by_ended_at_asc(before):
                    try:
                        if await redis_client.set_nx(f"sync:finalize:resume:{row.recording_id}", "1", 180):
                            async with _meeting_job(await SyncCall.require_call(row.call_id)):
                                await enqueue_finalization(row)
                    except Exception:
                        logger.exception("sync.recording.resume_failed", recording_id=row.recording_id)
                for call in await SyncCall.open_before_by_created_at_asc(utcnow() - timedelta(seconds=60)):
                    try:
                        await call_service.reconcile(call.call_id)
                    except Exception:
                        logger.exception("sync.call.reconcile_failed", call_id=call.call_id)
            except Exception:
                logger.exception("sync.call.recovery_failed")

    task = run_with_log_context(run(), name="sync.call.recovery", background_kind="polling")
    try:
        yield
    finally:
        await finish_background_task(task)
