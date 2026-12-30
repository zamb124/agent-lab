"""One server-owned SFU participant per admission. No ambient transcription."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from time import monotonic
from typing import Literal, Protocol, final
from uuid import uuid4

from livekit import rtc
from livekit.rtc.participant import PublishDataError
from pydantic import BaseModel, Field, ValidationError

from apps.sync.models.call import SyncCall
from apps.sync.services.employee_speech import (
    INPUT_RATE,
    EmployeeAnswer,
    ask_employee,
    synthesize_answer,
    transcribe_speech,
)
from core.ai.provider_error import RouterBillingError, router_billing_error
from core.clients.redis_client import RedisClient
from core.clients.tts_client import TTSInferenceHttpError
from core.context import reset_context, set_context
from core.context.job_context import build_job_context
from core.files.media.wav_merge import wav_s16le_mono_to_pcm
from core.identity.employee_turn import (
    MAX_MEETING_NOTES,
    MAX_NOTE_CHARS,
    TURN_TTL,
    EmployeeSpeech,
    EmployeeTurn,
    employee_admission_key,
)
from core.identity.flow_employee import active_employee, is_flow_employee, is_flow_employee_user_id
from core.logging import get_logger
from core.models.identity_models import Company, User, UserStatus
from core.tasks.session_lock import SessionLockStore
from core.utils.background import run_with_log_context

logger = get_logger(__name__)

_RENEW = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('expire', KEYS[1], ARGV[2])
end
return 0
"""


class _NotesFull(ValueError):
    pass


class EmployeeCommand(BaseModel):
    action: Literal["start", "note", "send", "stop", "remove", "replay"]
    participant_sid: str = Field(min_length=1)
    track_sid: str | None = None
    reply_id: str | None = None
    notes_id: str | None = None


@dataclass(frozen=True, slots=True)
class _Capture:
    publication: rtc.RemoteTrackPublication
    key: str
    note: bool
    audience: int
    notes_id: str | None


@dataclass(frozen=True, slots=True)
class _Reply:
    """One missed reply, local to this admission. Never store mic data or send text in metadata."""

    answer: EmployeeAnswer
    requester_sid: str
    audience_version: int
    reply_id: str
    audio: bytes | None = None


_RoomEvent = Literal[
    "track_muted",
    "track_unpublished",
    "track_unsubscribed",
    "participant_disconnected",
    "participant_connected",
]


class _RoomEvents(Protocol):
    """The SDK types on/off callbacks as bare Callable."""

    def on(self, event: _RoomEvent, callback: Callable[..., None]) -> object: ...
    def off(self, event: _RoomEvent, callback: Callable[..., None]) -> None: ...


@contextmanager
def _watch_microphone(
    events: _RoomEvents, participant: rtc.RemoteParticipant, pub: rtc.RemoteTrackPublication
) -> Generator[None]:
    # A muted or removed microphone can stop emitting frames altogether.
    # Cancel this capture even if the participant immediately unmutes/rejoins.
    capture = asyncio.current_task()
    if capture is None:
        raise RuntimeError("Missing recording task")

    def on_mute(owner: rtc.Participant, publication: rtc.TrackPublication) -> None:
        if owner is participant and publication is pub and not capture.cancelling():
            _ = capture.cancel()

    def on_unpublish(publication: rtc.RemoteTrackPublication, owner: rtc.RemoteParticipant) -> None:
        on_mute(owner, publication)

    def on_unsubscribe(
        _track: rtc.Track, publication: rtc.RemoteTrackPublication, owner: rtc.RemoteParticipant
    ) -> None:
        on_mute(owner, publication)

    def on_leave(owner: rtc.RemoteParticipant) -> None:
        if owner is participant and not capture.cancelling():
            _ = capture.cancel()

    _ = events.on("track_muted", on_mute)
    _ = events.on("track_unpublished", on_unpublish)
    _ = events.on("track_unsubscribed", on_unsubscribe)
    _ = events.on("participant_disconnected", on_leave)
    try:
        yield
    finally:
        events.off("track_muted", on_mute)
        events.off("track_unpublished", on_unpublish)
        events.off("track_unsubscribed", on_unsubscribe)
        events.off("participant_disconnected", on_leave)


def microphone(participant: rtc.RemoteParticipant) -> rtc.RemoteTrackPublication:
    tracks = [
        p
        for p in participant.track_publications.values()
        if p.source == rtc.TrackSource.SOURCE_MICROPHONE
        and not p.muted
        and p.kind == rtc.TrackKind.KIND_AUDIO
    ]
    if len(tracks) != 1:
        raise ValueError("Expected one live microphone")
    return tracks[0]


@final
class EmployeeRoom:
    def __init__(self, redis: RedisClient, call: SyncCall, employee: User) -> None:
        self.redis = redis
        self.call = call
        self.employee = employee
        self.admission_id = uuid4().hex
        self.key = employee_admission_key(call.company_id, call.call_id, employee.user_id)
        self.room = rtc.Room()
        self.events: _RoomEvents = self.room
        self.closed = asyncio.Event()
        self.revoked = False
        self.finish = asyncio.Event()
        self.lock = asyncio.Lock()
        self.turn: asyncio.Task[None] | None = None
        self.speaker = ""
        self.phase = "idle"
        self.failure_id: str | None = None
        self.pending: _Reply | None = None
        self.pending_until = 0.0
        self.audience_version = 0
        self.delivering: _Reply | None = None
        self.notes: list[EmployeeSpeech] = []
        self.notes_id: str | None = None
        self.published_notes_id: str | None = None
        self.notes_until = 0.0
        self.taking_note = False

    async def _check(self) -> tuple[Company, SyncCall]:
        call = await SyncCall.require_call(self.call.call_id)
        company = await Company.get(self.call.company_id)
        employee = await User.get(self.employee.user_id)
        if (
            call.status == "ended"
            or call.company_id != self.call.company_id
            or call.livekit_room_name != self.call.livekit_room_name
            or company is None
            or employee is None
            or not active_employee(employee, company)
            or self.closed.is_set()
            or not self.room.isconnected()
            or not any(not is_flow_employee_user_id(uid) for uid in self.room.remote_participants)
        ):
            raise PermissionError("Call admission expired")
        if await self.redis.eval(_RENEW, 1, self.key, self.admission_id, 20) != 1:
            raise PermissionError("Call lease lost")
        return company, call

    async def open(self, url: str, token: str) -> None:
        await self.room.connect(url, token, rtc.RoomOptions(auto_subscribe=False))
        _, current = await self._check()
        if (
            current.created_by_user_id != self.call.created_by_user_id
            or current.created_by_user_id not in self.room.remote_participants
        ):
            raise PermissionError("Host is absent")
        _ = self.events.on("participant_connected", self._joined)
        _ = self.events.on("participant_disconnected", self._left)
        _ = self.room.local_participant.register_rpc_method("sync.employee", self.command)

    def metadata(self) -> str:
        pending = self._replayable()
        reply = self.delivering or pending
        return json.dumps(
            {
                "kind": "flow_employee",
                "phase": self.phase,
                "failure_id": self.failure_id,
                "reply_id": pending.reply_id if pending else None,
                "requester_sid": pending.requester_sid if pending else None,
                "speaker": self.speaker,
                "taking_note": self.taking_note,
                "notes_id": self.notes_id,
                "notes_count": len(self.notes),
                "created_count": reply.answer.created_count
                if reply and reply.audience_version == self.audience_version
                else 0,
                "call_id": self.call.call_id,
            }
        )

    async def _state(self, phase: str) -> None:
        if phase not in {"failed", "undelivered"}:
            self.failure_id = None
        self.phase = phase
        self.published_notes_id = self.notes_id
        await self.room.local_participant.set_metadata(self.metadata())

    def _left(self, participant: rtc.RemoteParticipant) -> None:
        if not is_flow_employee_user_id(participant.identity):
            self._discard_notes()

    def _discard_notes(self) -> None:
        self.notes.clear()
        self.notes_id = None

    def _joined(self, participant: rtc.RemoteParticipant) -> None:
        if not is_flow_employee_user_id(participant.identity):
            # A brief guest visit between two lease checks also invalidates the reply.
            self.audience_version += 1
            self._discard_notes()
            if self.delivering and self.turn and not self.turn.cancelling():
                _ = self.turn.cancel()

    def _same_listeners(self, reply: _Reply) -> bool:
        return self.audience_version == reply.audience_version and any(
            p.sid == reply.requester_sid for p in self.room.remote_participants.values()
        )

    def _replayable(self) -> _Reply | None:
        reply = self.pending
        if reply and monotonic() < self.pending_until and self._same_listeners(reply):
            return reply
        return None

    async def run(self) -> None:
        try:
            while not self.closed.is_set() and self.room.isconnected():
                try:
                    _ = await asyncio.wait_for(self.closed.wait(), timeout=3)
                except TimeoutError:
                    _ = await self._check()
                    if self.notes and monotonic() >= self.notes_until:
                        self._discard_notes()
                    if self.published_notes_id != self.notes_id:
                        await self._state(self.phase)
                    if self.pending:
                        async with self.lock:
                            if self.pending and not self._replayable():
                                self.pending = None
                                await self._state("idle")
        except PermissionError:
            logger.info("sync.employee.admission_expired", call_id=self.call.call_id)
        except Exception:
            logger.exception("sync.employee.room_failed", call_id=self.call.call_id)
        finally:
            await self.close()

    async def close(self) -> None:
        self.closed.set()
        try:
            await self._interrupt()
            self.pending = None
            self._discard_notes()
            self.events.off("participant_connected", self._joined)
            self.events.off("participant_disconnected", self._left)
            await self.room.disconnect()
        finally:
            _ = await self.redis.eval(_RENEW, 1, self.key, self.admission_id, 0)

    async def _interrupt(self) -> None:
        if self.turn is not None and not self.turn.done():
            _ = self.turn.cancel()
            _ = await asyncio.gather(self.turn, return_exceptions=True)

    async def command(self, invocation: rtc.RpcInvocationData) -> str:
        try:
            command = EmployeeCommand.model_validate_json(invocation.payload)
        except ValidationError:
            return "forbidden"
        async with self.lock:
            company, call = await self._check()
            uid = invocation.caller_identity
            if uid not in company.members or is_flow_employee_user_id(uid):
                return "forbidden"
            participant = self.room.remote_participants.get(uid)
            # Data RPC can overtake participant signalling on a late join. Never
            # bind a delayed command to a reconnect with the same user identity.
            if participant is None and command.action in {"start", "note"}:
                deadline = asyncio.get_running_loop().time() + 3
                while participant is None and asyncio.get_running_loop().time() < deadline:
                    await asyncio.sleep(0.05)
                    participant = self.room.remote_participants.get(uid)
            if participant is None or participant.sid != command.participant_sid:
                return "forbidden"
            admin = uid == call.created_by_user_id
            if self.revoked:
                return "forbidden"
            if command.action == "remove" and admin:
                self.revoked = True
                await self._interrupt()
                # Allow LiveKit to deliver the RPC acknowledgement before disconnecting.
                _ = asyncio.get_running_loop().call_later(0.25, self.closed.set)
                return "ok"
            if command.action == "stop" and (admin or uid == self.speaker):
                await self._interrupt()
                return "ok"
            if (
                command.action == "send"
                and uid == self.speaker
                and self.phase == "listening"
                and not self.finish.is_set()
            ):
                self.finish.set()
                return "ok"
            if command.action not in {"start", "note", "replay"} or (
                self.turn is not None and not self.turn.done()
            ):
                return "busy"
            speaker = await User.get(uid)
            if (
                speaker is None
                or speaker.status != UserStatus.ACTIVE
                or is_flow_employee(speaker)
                or company.company_id not in speaker.companies
                or self.closed.is_set()
            ):
                return "forbidden"
            request: _Capture | _Reply
            if command.action == "replay":
                reply = self._replayable()
                if (
                    reply is None
                    or command.reply_id != reply.reply_id
                    or participant.sid != reply.requester_sid
                ):
                    return "unavailable"
                request = reply
            else:
                if command.notes_id != self.notes_id or (
                    self.notes and monotonic() >= self.notes_until
                ):
                    return "notes_changed"
                if command.action == "note":
                    if self.pending:
                        return "busy"
                    if len(self.notes) >= MAX_MEETING_NOTES:
                        return "notes_full"
                capture = await self._capture_request(participant, command)
                if isinstance(capture, str):
                    return capture
                request = capture
            self.pending = None
            self.finish.clear()
            self.speaker = uid
            self.turn = run_with_log_context(
                self._answer(company, speaker, participant, request),
                name="sync.employee.answer",
                background_kind="call",
            )
            return "ok"

    async def _capture_request(
        self, participant: rtc.RemoteParticipant, command: EmployeeCommand
    ) -> _Capture | str:
        audience = self.audience_version
        track_sid = command.track_sid
        if not track_sid:
            return "microphone_required"
        # Signalling and data RPCs travel independently. A new publication may
        # still be in flight immediately after enabling or replacing a mic.
        # Once bound, _record never switches to a different publication.
        deadline = asyncio.get_running_loop().time() + 0.8
        while True:
            if self.room.remote_participants.get(participant.identity) is not participant:
                return "forbidden"
            try:
                pub = microphone(participant)
                if pub.sid != track_sid:
                    return "microphone_required"
                break
            except ValueError:
                if asyncio.get_running_loop().time() >= deadline:
                    return "microphone_required"
                await asyncio.sleep(0.04)
        capture_key = f"sync:mic:{self.call.call_id}:{participant.sid}"
        if not await self.redis.set_nx(capture_key, self.admission_id, ttl_seconds=45):
            return "busy"
        return _Capture(pub, capture_key, command.action == "note", audience, command.notes_id)

    async def _prepare(
        self, company: Company, speaker: User, participant: rtc.RemoteParticipant, capture: _Capture
    ) -> _Reply | None:
        self.taking_note = capture.note
        try:
            async with asyncio.timeout(40):
                pcm = await self._record(participant, capture.publication)
        finally:
            _ = await self.redis.eval(_RENEW, 1, capture.key, self.admission_id, 0)
        await self._state("transcribing")
        _ = await self._check()
        async with asyncio.timeout(TURN_TTL):
            speech = await transcribe_speech(
                company, speaker, participant.sid, capture.publication.sid, pcm
            )
        _ = await self._check()
        if (
            capture.audience != self.audience_version
            or capture.notes_id != self.notes_id
            or (self.notes and monotonic() >= self.notes_until)
            or self.room.remote_participants.get(speaker.user_id) is not participant
        ):
            raise PermissionError("Meeting audience changed during capture")
        if capture.note:
            if sum(len(note.text) for note in self.notes) + len(speech.text) > MAX_NOTE_CHARS:
                raise _NotesFull
            if not self.notes:
                self.notes_until = monotonic() + 300
            self.notes.append(speech)
            self.notes_id = uuid4().hex
            return None
        turn = EmployeeTurn(
            speaker_user_id=speech.speaker_user_id,
            participant_sid=speech.participant_sid,
            track_sid=speech.track_sid,
            text=speech.text,
            call_id=self.call.call_id,
            admission_id=self.admission_id,
            turn_id=uuid4().hex,
            employee_user_id=self.employee.user_id,
            notes=self.notes,
        )
        await self._state("thinking")
        if self.notes_id != capture.notes_id or capture.audience != self.audience_version:
            raise PermissionError("Meeting notes changed")
        self._discard_notes()
        answer = await ask_employee(self.redis, turn, company.company_id)
        return _Reply(answer, participant.sid, capture.audience, uuid4().hex)

    async def _send_failure(self, participant: rtc.RemoteParticipant, code: RouterBillingError) -> None:
        # Metadata is visible to the entire room. Send only the public code to the
        # requesting device and bind it to this failed turn, even across a rejoin.
        if self.room.remote_participants.get(participant.identity) is not participant:
            return
        try:
            async with asyncio.timeout(2):
                await self.room.local_participant.publish_data(
                    json.dumps({"id": self.failure_id, "to": participant.sid, "code": code}),
                    reliable=True, destination_identities=[participant.identity], topic="sync.employee.feedback",
                )
        except (PublishDataError, TimeoutError):
            logger.warning("sync.employee.feedback_undelivered", call_id=self.call.call_id)

    async def _answer(
        self,
        company: Company,
        speaker: User,
        participant: rtc.RemoteParticipant,
        request: _Capture | _Reply,
    ) -> None:
        final = "idle"
        billing_error: RouterBillingError | None = None
        self.failure_id = None
        reply: _Reply | None = None
        token = None
        try:
            # The participant who opened the room can differ from the current speaker.
            token = set_context(
                build_job_context(
                    company=company,
                    user=speaker,
                    host="sync-worker.local",
                    trace_id=uuid4().hex,
                    session_id=self.call.call_id,
                    channel="sync.call.employee",
                )
            )
            if isinstance(request, _Capture):
                reply = await self._prepare(company, speaker, participant, request)
                if reply is None:
                    return
            else:
                reply = request
            # The Flow may have finished a write while a new listener joined.
            # Do not synthesize, play or offer a retry to a different audience.
            if not self._same_listeners(reply):
                return
            self.delivering = reply
            audio = reply.audio
            if audio is None:
                await self._state("synthesizing")
                audio = await synthesize_answer(
                    company, speaker, reply.answer.text, reply.answer.voice
                )
                # If playout is interrupted, reuse the exact billed voice. Bound per-room memory.
                if len(audio) <= 2 * 1024 * 1024:
                    reply = replace(reply, audio=audio)
            # The room may process several questions in parallel. Serialize audible replies.
            locks = SessionLockStore(self.redis)
            floor = f"sync:play:{self.call.call_id}"
            if not await locks.try_acquire(floor, self.admission_id):
                await self._state("queued")
                await locks.wait_acquire(floor, self.admission_id)
            try:
                _ = await self._check()
                if not self._same_listeners(reply):
                    return
                async with asyncio.timeout(240):
                    await self._play(audio)
            finally:
                await locks.release(floor, self.admission_id)
            reply = None
        except _NotesFull:
            final = "notes_full"
        except Exception as exc:
            final = "failed"
            self.failure_id = uuid4().hex
            billing_error = exc.billing_error if isinstance(exc, TTSInferenceHttpError) else router_billing_error(exc)
            if billing_error:
                logger.warning("sync.employee.turn_denied", call_id=self.call.call_id, phase=self.phase, code=billing_error)
            else:
                logger.exception("sync.employee.turn_failed", call_id=self.call.call_id)
        finally:
            if token is not None:
                reset_context(token)
            self.delivering = None
            self.taking_note = False
            self.speaker = ""
            if not self.closed.is_set() and not self.revoked and self.room.isconnected():
                if reply is not None:
                    final = "undelivered"
                    # Only one retry. A replay never captures speech or invokes the Flow again.
                    if isinstance(request, _Capture) and self._same_listeners(reply):
                        # A slow synthesis must not consume the time to request a retry.
                        self.pending_until = monotonic() + TURN_TTL
                        self.pending = reply
                await self._state(final)
                if billing_error:
                    await self._send_failure(participant, billing_error)

    async def _record(
        self, participant: rtc.RemoteParticipant, pub: rtc.RemoteTrackPublication
    ) -> bytes:
        with _watch_microphone(self.events, participant, pub):
            await self._state("connecting")
            if (
                self.room.remote_participants.get(participant.identity) is not participant
                or microphone(participant) is not pub
            ):
                raise ValueError("Speaker or microphone changed")
            pub.set_subscribed(True)
            try:
                async with asyncio.timeout(5):
                    while pub.track is None:
                        await asyncio.sleep(0.03)
                track = pub.track
                if track.sid != pub.sid:
                    raise ValueError("Microphone track mismatch")
                stream = rtc.AudioStream(
                    track, sample_rate=INPUT_RATE, num_channels=1, capacity=100
                )
                try:
                    await self._state("listening")
                    pcm = bytearray()
                    async for event in stream:
                        if (
                            self.room.remote_participants.get(participant.identity)
                            is not participant
                            or microphone(participant) is not pub
                            or pub.track is not track
                            or not pub.subscribed
                        ):
                            raise ValueError("Speaker or microphone changed")
                        pcm.extend(event.frame.data.tobytes())
                        if self.finish.is_set():
                            if len(pcm) < INPUT_RATE // 2:
                                raise ValueError("Recording too short")
                            return bytes(pcm)
                    raise ValueError("Microphone disconnected")
                finally:
                    await stream.aclose()
            finally:
                if participant.track_publications.get(pub.sid) is pub:
                    pub.set_subscribed(False)

    async def _play(self, audio: bytes) -> None:
        pcm, rate = await asyncio.to_thread(wav_s16le_mono_to_pcm, audio)
        source = rtc.AudioSource(rate, 1, queue_size_ms=100)
        local = self.room.local_participant
        track = rtc.LocalAudioTrack.create_audio_track("employee", source)
        try:
            publication = await local.publish_track(
                track,
                rtc.TrackPublishOptions(
                    source=rtc.TrackSource.SOURCE_MICROPHONE,
                    # Keep sending Opus packets during the silent lead-in and tail.
                    # Both are part of this short-lived publication, not idle mic time.
                    dtx=False,
                ),
            )
            try:
                await self._state("speaking")
                await asyncio.wait_for(publication.wait_for_subscription(), timeout=5)
                # The first subscription does not mean every receiver has attached its
                # decoder. Prime the actual media path with 320 ms of silence. Leave
                # 100 ms after speech for jitter buffers before unpublishing the track.
                step = (rate // 50) * 2  # 20 ms of mono PCM16
                silence = bytes(step)
                for start in range(-16 * step, len(pcm) + 5 * step, step):
                    chunk = pcm[start : start + step] if 0 <= start < len(pcm) else silence
                    await source.capture_frame(rtc.AudioFrame(chunk, rate, 1, len(chunk) // 2))
                await source.wait_for_playout()
            finally:
                source.clear_queue()
                await local.unpublish_track(publication.sid)
        finally:
            await source.aclose()
