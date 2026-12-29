"""Единая граница конкурентных изменений звонка и допуска к прямой связи."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from secrets import token_urlsafe
from uuid import UUID, uuid4

from livekit.protocol.models import ParticipantInfo

from apps.sync.models.call import SyncCall
from apps.sync.models.call_link import SyncCallLink
from apps.sync.models.call_participant import SyncCallParticipant
from apps.sync.models.calls import CallsTokenResult
from apps.sync.models.channel import SyncChannel
from apps.sync.models.channels import ChannelType
from apps.sync.models.meetings import SyncCallRecording
from apps.sync.realtime.handlers import maybe_start_speech_to_chat_poll
from apps.sync.services.livekit_client import LiveKitClient, livekit_public_url
from apps.sync.services.turn import generate_turn_credentials
from core.clients.redis_client import RedisClient
from core.config.models import CallsConfig, DatabaseConfig
from core.db.advisory_lock import session_advisory_lock
from core.identity.flow_employee import is_flow_employee_user_id
from core.models.identity_models import User
from core.utils.time import utcnow
from core.websocket import WsCommandError


def _has_recordable_media(roster: list[ParticipantInfo]) -> bool:
    return any(
        not track.muted
        for person in roster if person.permission.can_publish and not person.permission.recorder
        for track in person.tracks
    )


class CallSessions:
    def __init__(self, redis_client: RedisClient, database: DatabaseConfig) -> None:
        self._url: str | None = database.sync_url
        self._redis: RedisClient = redis_client

    async def absence_confirmed(
        self, call_id: str, user_id: str, *, present: bool, observed_at: float,
    ) -> bool:
        key = f"sync:call:absent:{call_id}:{user_id}"
        if present:
            _ = await self._redis.delete(key)
            return False
        since = await self._redis.get(key)
        if since is None:
            _ = await self._redis.set_nx(key, str(observed_at), 180)
            return False
        return observed_at - float(since) >= 60

    @staticmethod
    def _approval_key(call: SyncCall, request_id: UUID, sid: str) -> str:
        return f"sync:recording:{call.call_id}:{call.created_by_user_id}:{request_id.hex}:{sid}"

    async def approve(self, call: SyncCall, request_id: UUID, sid: str) -> None:
        key = self._approval_key(call, request_id, sid)
        if not await self._redis.set_nx(key, "1", 45):
            raise WsCommandError("conflict", "Already approved.", error_code="conflict")

    async def consume_approvals(
        self, call: SyncCall, request_id: UUID | None, client: LiveKitClient
    ) -> bool:
        if not call.livekit_room_name:
            raise WsCommandError("conflict", "Missing room.", error_code="conflict")
        roster = await client.participants(call.livekit_room_name)
        # Publication and ListParticipants use independent transports. Validate consent
        # on the final snapshot even when the first media track has only just appeared.
        until = asyncio.get_running_loop().time() + 1.5
        while roster and not _has_recordable_media(roster) and asyncio.get_running_loop().time() < until:
            await asyncio.sleep(0.1)
            roster = await client.participants(call.livekit_room_name)
        if not any(p.identity == call.created_by_user_id and p.permission.can_publish for p in roster):
            raise WsCommandError("forbidden", "Administrator is not connected.", error_code="forbidden")
        if request_id and not await self._redis.set_nx(
            f"sync:recording:{call.call_id}:consumed:{request_id.hex}", "1", 90,
        ):
            raise WsCommandError("forbidden", "Missing recording approval.", error_code="forbidden")
        for participant in roster:
            if (
                participant.identity == call.created_by_user_id
                or participant.permission.recorder
                or is_flow_employee_user_id(participant.identity)
            ):
                continue
            if (not participant.permission.can_publish or request_id is None
                or not await self._redis.getdel(self._approval_key(call, request_id, participant.sid))):
                raise WsCommandError("forbidden", "Missing recording approval.", error_code="forbidden")
        return _has_recordable_media(roster)

    @asynccontextmanager
    async def serialize(self, operation: str, resource_id: str) -> AsyncGenerator[None]:
        async with session_advisory_lock(self._url, operation, resource_id, wait_timeout=60):
            yield

    def channel(self, channel_id: str):
        return self.serialize("sync:call", channel_id)

    @asynccontextmanager
    async def call(self, call_id: str) -> AsyncGenerator[SyncCall]:
        initial = await SyncCall.require_call(call_id)
        async with self.channel(initial.channel_id):
            yield await SyncCall.require_call(call_id)


async def allow_direct(channel: SyncChannel, members: list[str]) -> bool:
    if (
        channel.channel_type != ChannelType.DIRECT.value
        or channel.speech_to_chat_enabled
        or len(members) != 2
        or len(set(members)) != 2
        or await SyncCallLink.find_persistent_for_channel(channel.channel_id) is not None
    ):
        return False
    for uid in members:
        if uid.startswith("guest:") or is_flow_employee_user_id(uid):
            return False
        member = await User.get(uid)
        if member is None or channel.company_id not in member.companies:
            return False
    return True


async def open_call(
    client: LiveKitClient,
    *,
    channel_id: str,
    company_id: str,
    owner: str,
    direct: bool,
    ringing: bool,
) -> SyncCall:
    """Вызывать под блокировкой канала. Имя комнаты не зависит от ссылки входа."""
    room = f"call-{uuid4().hex}"
    await client.create_room(room, company_id=company_id, user_id=owner)
    call = SyncCall(
        call_id=uuid4().hex,
        company_id=company_id,
        channel_id=channel_id,
        mode="p2p" if direct else "sfu",
        call_type="video",
        status="ringing" if ringing else "active",
        started_at=None if ringing else utcnow(),
        livekit_room_name=room,
        created_by_user_id=owner,
    )
    try:
        _ = await SyncCall.set(call)
    except Exception:
        await client.delete_room(room, company_id=company_id, user_id=owner)
        raise
    return call


async def issue_device(
    call: SyncCall, channel: SyncChannel, client: LiveKitClient, settings: CallsConfig,
    *, identity: str, name: str, peer: str | None = None,
) -> CallsTokenResult:
    """Issue a short-lived admission without evicting an already connected endpoint."""
    if not call.livekit_room_name or call.status == "ended" or call.channel_id != channel.channel_id:
        raise WsCommandError("conflict", "Unavailable room.", error_code="conflict")
    if identity in await client.session_ids(call.livekit_room_name):
        raise WsCommandError("conflict", "Already connected on another device.", error_code="conflict")
    recording = await SyncCallRecording.active_for_call(call.call_id)
    proof = token_urlsafe(32)
    token = client.generate_token(
        device_proof=proof,
        room_name=call.livekit_room_name,
        identity=identity,
        display_name=name,
    )
    ice = None
    if settings.turn_host and settings.turn_secret:
        ice = generate_turn_credentials(
            user_id=identity,
            turn_host=settings.turn_host,
            turn_port=settings.turn_port,
            turn_secret=settings.turn_secret,
            ttl=settings.turn_credential_ttl,
        )
    return CallsTokenResult(
        device_proof=proof,
        token=token,
        livekit_url=livekit_public_url(settings),
        direct_peer=peer,
        ice=ice,
        speech_to_chat=channel.speech_to_chat_enabled,
        recording_id=recording.recording_id if recording else None,
    )

async def join_participant(call: SyncCall, user_id: str) -> bool:
    """Общий вход по ссылке и приглашению. Только первый переход запускает обработку."""
    call_id = call.call_id
    people = await SyncCallParticipant.list_unordered_for_call(call_id)
    participant = next((p for p in people if p.user_id == user_id), None)
    if participant is None:
        _ = await SyncCallParticipant.set(
            SyncCallParticipant(
                call_participant_id=uuid4().hex,
                call_id=call_id,
                user_id=user_id,
                status="joined",
                joined_at=utcnow(),
            )
        )
    elif participant.status != "joined":
        await SyncCallParticipant.mark_call_participant_status(
            call_id,
            user_id,
            "joined",
            joined_at=utcnow(),
        )

    else:
        return False
    if call.status == "ringing" and await SyncCallParticipant.count_joined(call_id) >= 2:
        await SyncCall.mark_call_status(call_id, "active", started_at=utcnow())
        await maybe_start_speech_to_chat_poll(
            call_id=call_id, company_id=call.company_id, channel_id=call.channel_id,
            livekit_room_name=call.livekit_room_name,
        )
    return True


def require_sfu(call: SyncCall) -> None:
    if call.mode != "sfu":
        raise WsCommandError("conflict", "Server media is required.", error_code="conflict")
