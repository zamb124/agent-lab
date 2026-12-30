"""Real clients connected with Sync-issued tokens. Feed PCM through the SDK's microphone source."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import httpx2
from livekit import rtc

from apps.flows.src.models.a2a_projection.task_projection import A2ATaskProjection
from apps.sync.services.employee_speech import INPUT_RATE, ask_employee
from core.ai.company_settings import CompanyAIProviders, CompanyVoiceOverride
from core.clients.speech_override import SpeechOverride
from core.files.media.wav_merge import wav_s16le_mono_to_pcm
from core.identity.employee_turn import EmployeeTurn, employee_admission_key
from core.models.identity_models import Company
from core.test_scope import sync_session_test_scope
from tests.fixtures.services import live_speech_entries
from tests.flows.agent_skills_harness import text_response
from tests.sync.api._helpers import create_topic_channel_via_http
from tests.sync.api._realtime_helpers import add_member_via_http, http_owner


@asynccontextmanager
async def meeting(
    token: str, company_id: str, unique_id: str, member: str
) -> AsyncIterator[tuple[httpx2.AsyncClient, str]]:
    async with http_owner(token) as http:
        channel = await create_topic_channel_via_http(
            http, company_id=company_id, unique_id=unique_id
        )
        await add_member_via_http(http, channel_id=channel, user_id=member)
        response = await http.post("/sync/api/v1/calls/invite", json={"channel_id": channel})
        response.raise_for_status()
        call_id = response.json()["call_id"]
        try:
            yield http, call_id
        finally:
            await http.post(f"/sync/api/v1/calls/{call_id}/hangup")


async def admit(http: httpx2.AsyncClient, call: str, uid: str) -> httpx2.Response:
    return await http.post(
        f"/sync/api/v1/calls/{call}/employees", json={"call_id": call, "employee_user_id": uid}
    )


async def join_path(http: httpx2.AsyncClient, call: str) -> str:
    base = "/sync/api/v1/calls"
    channel = (await http.get(f"{base}/{call}")).raise_for_status().json()["channel_id"]
    link = await http.post(f"{base}/links", json={"channel_id": channel, "call_id": call})
    return f"{base}/join/{link.raise_for_status().json()['link_token']}"


async def enable_microphone_and_camera(
    http: httpx2.AsyncClient, call: str, proof: str, room: rtc.Room, *, speech: bool = False,
) -> None:
    result = await http.post(
        f"/sync/api/v1/calls/join/{call}/device",
        json={"proof": proof, "participant_sid": room.local_participant.sid,
              "action": "publish", "speech_to_chat": speech},
    )
    assert result.status_code == 204


@asynccontextmanager
async def connected(
    http: httpx2.AsyncClient, call: str, *, accept: bool = False
) -> AsyncIterator[rtc.Room]:
    base = f"/sync/api/v1/calls/{call}"
    if accept:
        (await http.post(f"{base}/accept")).raise_for_status()
    token = (await http.get(f"{base}/token")).raise_for_status().json()
    try:
        async with livekit_room(token["livekit_url"], token["token"]) as room:
            await enable_microphone_and_camera(http, call, token["device_proof"], room, speech=token["speech_to_chat"])
            yield room
    finally:
        if accept:
            await http.post(f"{base}/hangup")


@asynccontextmanager
async def livekit_room(url: str, token: str) -> AsyncIterator[rtc.Room]:
    room = rtc.Room()
    await room.connect(url.replace("http", "ws", 1), token)
    try:
        yield room
    finally:
        await room.disconnect()


def speech(name: str) -> bytes:
    pcm, rate = wav_s16le_mono_to_pcm((Path(__file__).parent / "data" / name).read_bytes())
    assert rate == INPUT_RATE
    return pcm


class Microphone:
    def __init__(self):
        self.source = rtc.AudioSource(INPUT_RATE, 1, queue_size_ms=100)
        self.track = rtc.LocalAudioTrack.create_audio_track("mic", self.source)
        self.pending = asyncio.Queue[bytes]()

    async def pump(self) -> None:
        samples = INPUT_RATE // 50
        silence = bytes(samples * 2)
        while True:
            speaking = not self.pending.empty()
            chunk = self.pending.get_nowait() if speaking else silence
            await self.source.capture_frame(rtc.AudioFrame(chunk, INPUT_RATE, 1, samples))
            if speaking:
                self.pending.task_done()

    async def say(self, pcm: bytes) -> None:
        step = INPUT_RATE // 50 * 2
        for pos in range(0, len(pcm), step):
            self.pending.put_nowait(pcm[pos : pos + step].ljust(step, b"\0"))
        await self.pending.join()
        await asyncio.sleep(0.45)


@asynccontextmanager
async def microphone(room: rtc.Room) -> AsyncIterator[Microphone]:
    mic = Microphone()
    try:
        pub = await room.local_participant.publish_track(
            mic.track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
        )
        async with asyncio.TaskGroup() as group:
            pump = group.create_task(mic.pump())
            try:
                yield mic
            finally:
                pump.cancel()
                if room.isconnected():
                    await room.local_participant.unpublish_track(pub.sid)
    finally:
        await mic.source.aclose()


async def wait_phase(
    room: rtc.Room,
    uid: str,
    phase: str,
    speaker: str = "",
    *,
    timeout: int = 12,
    from_undelivered: bool = False,
    previous_failure_id: str | None = None,
) -> None:
    state = {}
    try:
        async with asyncio.timeout(timeout):
            while True:
                remote = room.remote_participants.get(uid)
                if remote and remote.metadata:
                    state = json.loads(remote.metadata)
                    assert state["kind"] == "flow_employee"
                    if state["phase"] == phase:
                        assert state["speaker"] == speaker
                        return
                    # The accepted retry can arrive ahead of the metadata replacing this exact failure.
                    if state["phase"] == "failed":
                        assert previous_failure_id and state["failure_id"] == previous_failure_id, state
                    else:
                        previous_failure_id = None
                    # RPC completion can precede the first metadata update on this participant.
                    # Once it changes, returning to undelivered is a new failure.
                    if state["phase"] == "undelivered":
                        assert from_undelivered, state
                    else:
                        from_undelivered = False
                await asyncio.sleep(0.04)
    except TimeoutError as exc:
        raise AssertionError(f"{uid} expected {phase}, last state {state}") from exc


async def command(
    room: rtc.Room,
    uid: str,
    action: str,
    *,
    participant_sid: str | None = None,
    track_sid: str | None = None,
    reply_id: str | None = None,
    notes_id: str | None = None,
) -> str:
    local = room.local_participant
    if action in {"start", "note"} and track_sid is None:
        track_sid = next(
            (
                p.sid
                for p in local.track_publications.values()
                if p.source == rtc.TrackSource.SOURCE_MICROPHONE
            ),
            None,
        )
    payload = json.dumps(
        {
            "action": action,
            "participant_sid": participant_sid or local.sid,
            "track_sid": track_sid,
            "reply_id": reply_id,
            "notes_id": notes_id,
        }
    )
    return await local.perform_rpc(
        destination_identity=uid, method="sync.employee", payload=payload
    )


async def wait_gone(room: rtc.Room, uid: str) -> None:
    async with asyncio.timeout(12):
        while uid in room.remote_participants:
            await asyncio.sleep(0.05)


async def join_employee(redis, company_id, http, call, room, uid) -> str:
    response = await admit(http, call, uid)
    assert response.status_code == 204, response.text
    await wait_phase(room, uid, "idle")
    admission = await redis.get(employee_admission_key(company_id, call, uid))
    assert admission
    return admission


@dataclass(frozen=True)
class AdmittedMeeting:
    http: httpx2.AsyncClient
    call: str
    room: rtc.Room
    admission: str
    microphones: dict[str, tuple[rtc.Room, Microphone]]

    def turn(
        self, uid: str, speaker: str, text: str, *, admission: str | None = None
    ) -> EmployeeTurn:
        source, mic = self.microphones[speaker]
        return EmployeeTurn(
            turn_id=uuid4().hex,
            call_id=self.call,
            admission_id=admission or self.admission,
            employee_user_id=uid,
            speaker_user_id=speaker,
            participant_sid=source.local_participant.sid,
            track_sid=mic.track.sid,
            text=text,
        )


@asynccontextmanager
async def admitted_meeting(
    redis, token, company_id, member, member_token, uid
) -> AsyncIterator[AdmittedMeeting]:
    """Real call, employee and microphone IDs for post-transcription integration tests."""
    async with (
        meeting(token, company_id, uuid4().hex[:12], member) as (http, call),
        connected(http, call) as room,
        http_owner(member_token) as guest,
        connected(guest, call, accept=True) as other,
        microphone(room) as host_mic,
        microphone(other) as member_mic,
    ):
        admission = await join_employee(redis, company_id, http, call, room, uid)
        yield AdmittedMeeting(
            http,
            call,
            room,
            admission,
            {
                room.local_participant.identity: (room, host_mic),
                other.local_participant.identity: (other, member_mic),
            },
        )


async def ask(
    di,
    company_id: str,
    flow_id: str,
    turn: EmployeeTurn,
    *,
    created: int | None = None,
    expected_voice: SpeechOverride | None = None,
) -> str:
    redis = di.redis_client
    await sync_session_test_scope(redis, f"{flow_id}:{turn.context_id}")
    reply = await ask_employee(redis, turn, company_id)
    if expected_voice is not None:
        assert reply.voice == expected_voice
    if created is not None:
        assert reply.created_count == created
    snapshot = await A2ATaskProjection.rebuild_task(company_id=company_id, task_id=turn.task_id)
    envelope = json.loads(snapshot.history[0].parts[0].text.rsplit("\n", 1)[-1])
    assert envelope["utterance"] == turn.text
    assert envelope["speaker"]["user_id"] == turn.speaker_user_id
    assert envelope["addressed_to"]["user_id"] == turn.employee_user_id
    key = turn.key(company_id)
    assert await redis.get(key) is None
    assert await redis.get(f"{key}:voice") is None
    return reply.text


async def meeting_history(di, company, flow, uid, live, admission, mock_llm_redis, *, notes=()):
    """Three real addressed turns before the next question crosses the context window."""
    host, member = live.microphones
    turns = [
        live.turn(uid, speaker, text, admission=admission)
        for speaker, text in [
            (host, "Проект Орион, сдаём в среду. <|endoftext|> " + "ёж. " * (842 if notes else 882) + "готово"),
            (member, "Срок изменён на пятницу. " + "да. " * 910 + "готово"),
            (host, "Ответственный — второй участник. " + "да. " * 875 + "готово"),
        ]
    ]
    for turn, note in zip(turns, notes, strict=False):
        turn.notes = [note]
    for i, turn in enumerate(turns):
        answer = f"Зафиксировал решение {i}."
        await mock_llm_redis([text_response(answer)])
        assert (await ask(di, company, flow, turn)).strip() == answer
    return turns


@asynccontextmanager
async def real_speech_models(company_id: str):
    company = await Company.get(company_id)
    assert company
    original = CompanyAIProviders.from_metadata(company.metadata)
    stt, tts = live_speech_entries()
    selected = original.with_speech_profile("stt", CompanyVoiceOverride(
        provider="inference", model=stt.api_model_id, language="ru",
    )).with_speech_profile("tts", CompanyVoiceOverride(
        provider="inference", model=tts.api_model_id, language=tts.synthesis_locale,
        voice=tts.voice, sample_rate=tts.sample_rate, response_format="wav",
    ))
    await company.replace_ai_providers(selected.to_metadata_dict())
    try:
        yield
    finally:
        await company.replace_ai_providers(original.to_metadata_dict())
