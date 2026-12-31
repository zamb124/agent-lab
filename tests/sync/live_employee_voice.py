"""Explicit CPU/GPU lane: make test ONLY=voice. Requires GigaAM + Qwen3-TTS model weights.

The two prerecorded Russian inputs are spoken concurrently through separate
LiveKit clients. Assert the audio received by a different person, not just the
model script. There is no fallback to the test stack's canned STT transcript.
"""

import asyncio
import json
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from time import monotonic

import pytest
from livekit import rtc

from apps.flows.src.models.a2a_projection.task_projection import A2ATaskProjection
from apps.sync.services.employee_speech import INPUT_RATE
from core.a2a.codec import mapping_from_struct
from core.ai.runtime import transcribe_audio_bytes
from core.files.media.pcm_to_wav import pcm_s16le_mono_to_wav
from core.identity.employee_turn import EMPLOYEE_CALL_PREFIX, MAX_MEETING_NOTES
from core.models.flow_speech_settings import FlowSpeechTtsBlock
from core.models.identity_models import Company
from core.models.router_operation import RouterOperation
from core.test_scope import sync_session_test_scope
from core.worktracker.models import WorkItem
from tests.fixtures.financial import post_test_movement
from tests.flows.agent_skills_harness import text_response, tool_call
from tests.flows.fixtures.tools import captured_tool_names
from tests.sync.employee_helpers import (
    CREATE,
    DONE,
    REFUSED,
    TITLE,
    assert_created,
    create_task_script,
    employee_flow,
    set_employee_tts,
)
from tests.sync.employee_rtc import (
    admitted_meeting,
    command,
    join_employee,
    join_path,
    livekit_room,
    meeting_history,
    real_speech_models,
    speech,
    wait_gone,
    wait_phase,
)

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.no_test_doubles(allow_mock_llm=True),
    pytest.mark.e2e,
    pytest.mark.timeout(480, func_only=True),
    pytest.mark.usefixtures(
        "local_livekit",
        "sync_service",
        "sync_worker",
        "sync_database",
        "flows_service",
        "worktracker_di",
        "worktracker_http_service",
        "live_speech_ready",
    ),
]


async def question_to_synthesis(room, uid, speaker, mic, other_mic):
    assert await command(room, uid, "start") == "ok"
    await wait_phase(room, uid, "listening", speaker)
    await asyncio.gather(
        mic.say(speech("create_task.wav")), other_mic.say(speech("who_speaks.wav"))
    )
    sent = monotonic()
    assert await command(room, uid, "send") == "ok"
    assert await command(room, uid, "send") != "ok"
    phases = {}
    for phase, timeout in (
        ("transcribing", 15),
        ("thinking", 150),
        ("synthesizing", 120),
    ):
        await wait_phase(room, uid, phase, speaker, timeout=timeout)
        phases[phase] = round(monotonic() - sent, 2)
    return sent, phases


async def interrupt_answer(room, company_id, uid, speaker):
    # Cancel only after the tool has committed.
    created = await assert_created(company_id, uid, speaker)
    assert await command(room, uid, "stop") == "ok"
    await wait_phase(room, uid, "undelivered")
    metadata = json.loads(room.remote_participants[uid].metadata)
    reply_id = metadata["reply_id"]
    assert reply_id and metadata["requester_sid"] == room.local_participant.sid
    assert metadata["created_count"] == 1
    assert created not in str(metadata)
    return reply_id, created


@dataclass
class ReceivedAudio:
    pcm: bytearray = field(default_factory=bytearray)
    first: float | None = None
    last: float | None = None
    subscriptions: int = 0

    def speech_edges(self) -> tuple[int, int]:
        samples = memoryview(self.pcm).cast("h")
        assert self.first is not None
        leading = next(i for i, sample in enumerate(samples) if abs(sample) >= 512)
        trailing = next(i for i, sample in enumerate(reversed(samples)) if abs(sample) >= 512)
        return leading * 1000 // INPUT_RATE, trailing * 1000 // INPUT_RATE

    def wav(self):
        assert self.subscriptions == 1 and len(self.pcm) > INPUT_RATE // 2
        return pcm_s16le_mono_to_wav(bytes(self.pcm), sample_rate=INPUT_RATE)


@asynccontextmanager
async def observe_reply(listener, uid):
    subscribed = asyncio.Event()
    received = ReceivedAudio()
    streams = []
    ended = asyncio.Event()
    sid = None

    def subscribe(track, pub, participant):
        nonlocal sid
        if participant.identity == uid and pub.source == rtc.TrackSource.SOURCE_MICROPHONE:
            sid = pub.sid
            received.subscriptions += 1
            streams.append(rtc.AudioStream(track, sample_rate=INPUT_RATE, num_channels=1))
            subscribed.set()

    def unsubscribe(_track, pub, participant):
        # The SFU can reuse a receiver for another employee. Stop at the end
        # of this publication, even when the SDK stream keeps emitting frames.
        if participant.identity == uid and pub.sid == sid:
            ended.set()

    async def record():
        await subscribed.wait()
        async for event in streams[0]:
            if ended.is_set():
                break
            if any(abs(sample) >= 512 for sample in event.frame.data):
                received.last = monotonic()
                if received.first is None:
                    received.first = received.last
            received.pcm.extend(event.frame.data.tobytes())

    listener.on("track_subscribed", subscribe)
    listener.on("track_unsubscribed", unsubscribe)
    try:
        async with asyncio.TaskGroup() as group:
            reader = group.create_task(record())
            try:
                yield received
                await asyncio.wait_for(ended.wait(), timeout=5)
            finally:
                reader.cancel()
    finally:
        listener.off("track_subscribed", subscribe)
        listener.off("track_unsubscribed", unsubscribe)
        for stream in streams:
            await stream.aclose()


async def speak_and_listen(
    room,
    listener,
    uid,
    speaker,
    mic,
    other_mic,
    company_id,
    output: Path,
    *,
    created_count: int,
    interrupt=False,
):
    async with observe_reply(listener, uid) as audio, observe_reply(room, uid) as own:
        sent, phases = await question_to_synthesis(room, uid, speaker, mic, other_mic)
        for client in (room, listener):
            await wait_phase(client, uid, "synthesizing", speaker)
            metadata = client.remote_participants[uid].metadata
            assert json.loads(metadata)["created_count"] == created_count
            assert "wi_" not in metadata and "work_item_create" not in metadata
        interrupted = await interrupt_answer(room, company_id, uid, speaker) if interrupt else None
        if interrupted is not None:
            reply_id, _ = interrupted
            assert not audio.subscriptions
            # Even the meeting host cannot replay another person's answer.
            assert await command(listener, uid, "replay", reply_id=reply_id) == "unavailable"
            assert await command(room, uid, "replay", reply_id="stale") == "unavailable"
            assert await command(room, uid, "replay", reply_id=reply_id) == "ok"
            assert await command(room, uid, "replay", reply_id=reply_id) == "busy"
            await wait_phase(room, uid, "synthesizing", speaker, from_undelivered=True)
            phases["replay"] = round(monotonic() - sent, 2)
        await wait_phase(room, uid, "speaking", speaker, timeout=150)
        assert json.loads(room.remote_participants[uid].metadata)["created_count"] == created_count
        phases["speaking"] = round(monotonic() - sent, 2)
        ready = monotonic() - sent
        await wait_phase(room, uid, "idle", timeout=30)
        assert json.loads(room.remote_participants[uid].metadata)["created_count"] == 0
        if interrupted is not None:
            reply_id, created = interrupted
            assert await command(room, uid, "replay", reply_id=reply_id) == "unavailable"
            assert await assert_created(company_id, uid, speaker) == created
    audible_at = audio.first
    assert audible_at is not None and audible_at >= sent
    received = audio.wav()
    output.write_bytes(received)
    # Measure decoded samples on both real subscribers, not a publisher timer.
    for name, stream in (("listener", audio), ("requester", own)):
        lead, tail = stream.speech_edges()
        phases[f"{name}_lead"] = lead / 1000
        phases[f"{name}_tail"] = tail / 1000
        assert lead >= 20 and tail >= 20, (name, lead, tail)
    result = await transcribe_audio_bytes(
        company_id=company_id,
        audio_bytes=received,
        file_name="heard.wav",
        content_type="audio/wav",
    )
    assert result.provider == "inference"
    return result.text.casefold(), round(ready, 2), round(audible_at - sent, 2), phases


@pytest.fixture
async def speech_models(company_id, worktracker_di, sync_auth_token):
    from tests.fixtures.auth import Principal

    owner = Principal(sync_auth_token)
    assert owner.company_id == company_id
    async with real_speech_models(company_id), owner.context():
        yield


@pytest.mark.usefixtures("speech_models")
@pytest.mark.parametrize(
    "confirmation",
    [DONE, "Готово, задача создана. Проверьте каталог перед встречей."],
    ids=["short", "with-details"],
)
async def test_two_employees_selective_speech_and_worktracker(
    confirmation,
    sync_auth_token,
    sync_auth_token_user2,
    company_id,
    sync_user_id,
    sync_user2_id,
    unique_id,
    di,
    mock_llm_redis,
    mock_llm_capture,
    tmp_path: Path,
):
    writer = f"writer_{unique_id}"
    reader = f"reader_{unique_id}"
    async with (
        employee_flow(company_id, reader, sync_user_id, di, tools=[]) as read_uid,
        employee_flow(company_id, writer, sync_user_id, di, tools=[CREATE]) as write_uid,
        admitted_meeting(
            di.redis_client,
            sync_auth_token,
            company_id,
            sync_user2_id,
            sync_auth_token_user2,
            read_uid,
        ) as live,
    ):
        host, host_mic = live.microphones[sync_user_id]
        member, member_mic = live.microphones[sync_user2_id]
        call = live.call
        writer_admission = await join_employee(
            di.redis_client, company_id, live.http, call, host, write_uid
        )
        contexts = {}
        for flow, uid, lease in [
            (reader, read_uid, live.admission),
            (writer, write_uid, writer_admission),
        ]:
            await wait_phase(member, uid, "idle")
            contexts[flow] = f"{EMPLOYEE_CALL_PREFIX}{call}:{lease}"
            await sync_session_test_scope(di.redis_client, f"{flow}:{contexts[flow]}")
        early, correction, owner = await meeting_history(
            di, company_id, writer, write_uid, live, writer_admission, mock_llm_redis
        )
        digest = f"Орион — срок в среду. Ранее сообщил {sync_user_id}."
        for flow, uid, speaker, source, listener, mic, other in [
            (reader, read_uid, sync_user_id, host, member, host_mic, member_mic),
            (writer, write_uid, sync_user2_id, member, host, member_mic, host_mic),
        ]:
            writable = flow == writer
            await mock_llm_redis(
                [text_response(digest), *create_task_script(speaker, confirmation=confirmation)]
                if writable
                else [text_response(REFUSED)]
            )
            output = tmp_path / ("created.wav" if writable else "refused.wav")
            heard, latency, audio_latency, phases = await speak_and_listen(
                source,
                listener,
                uid,
                speaker,
                mic,
                other,
                company_id,
                output,
                created_count=int(writable),
            )
            work_item_id = None
            if writable:
                assert "задача создана" in heard, heard
                if confirmation != DONE:
                    assert "каталог" in heard and "встреч" in heard, heard
                work_item_id = await assert_created(company_id, uid, speaker)
            else:
                assert "не могу" in heard and "задач" in heard, heard
                assert not await WorkItem.list_created_desc(company_id)
            calls = await mock_llm_capture()
            captured = calls[-1]
            if writable:
                internal = calls[-3]
                assert not captured_tool_names(internal)
                assert early.text in internal["messages"][-1]["text"]
                assert correction.text not in internal["messages"][-1]["text"]
                verbatim = [msg["text"] for msg in captured["messages"]]
                assert any(digest in line for line in verbatim)
                for turn in (correction, owner):
                    assert any(turn.text in line for line in verbatim)
                assert "орион" not in heard
            else:
                assert "Орион" not in json.dumps(captured, ensure_ascii=False)
            assert (CREATE in captured_tool_names(captured)) is writable
            messages = json.dumps(captured["messages"], ensure_ascii=False).casefold()
            assert "проверить каталог" in messages and "кто сейчас говорит" not in messages
            assert uid in messages and speaker in messages
            tasks = await A2ATaskProjection.tasks_for_context_and_total_by_created_at_asc(
                company_id=company_id,
                flow_id=flow,
                context_id=contexts[flow],
                task_state=None,
                limit=5,
                offset=0,
            )
            assert tasks.total == (4 if writable else 1)
            task = tasks.items[-1]
            assert task.owner_user_id == speaker
            snapshot = await A2ATaskProjection.rebuild_task(
                company_id=company_id, task_id=task.task_id
            )
            attribution = mapping_from_struct(snapshot.history[0].metadata)
            assert attribution["participant_sid"] == source.local_participant.sid
            assert attribution["track_sid"] == mic.track.sid
            assert attribution["employee_user_id"] == uid
            assert attribution["speaker_user_id"] == speaker

            trace = {
                "call_id": call,
                "flow_id": flow,
                "employee_user_id": uid,
                "speaker_user_id": speaker,
                "participant_sid": source.local_participant.sid,
                "track_sid": mic.track.sid,
                "listener": listener.local_participant.identity,
                "a2a_task_id": task.task_id,
                "work_item_id": work_item_id,
                "created_before_audio": int(writable),
                "heard": heard,
                "phase_seconds_after_send": phases,
                "send_to_speaking_seconds": latency,
                "send_to_remote_audio_seconds": audio_latency,
            }
            output.with_suffix(".json").write_text(json.dumps(trace, ensure_ascii=False, indent=2))


@pytest.mark.usefixtures("speech_models")
@pytest.mark.parametrize(
    "scenario", ["same-room", "guest-joined", "guest-during-synthesis", "during-playback"]
)
async def test_interrupted_task_reply_replays_without_repeating_action(
    scenario,
    sync_client_http,
    sync_auth_token,
    sync_auth_token_user2,
    company_id,
    sync_user_id,
    sync_user2_id,
    unique_id,
    di,
    mock_llm_redis,
    mock_llm_capture,
    tmp_path: Path,
):
    flow = f"replay_{unique_id}"
    async with (
        employee_flow(company_id, flow, sync_user_id, di, tools=[CREATE]) as uid,
        admitted_meeting(
            di.redis_client, sync_auth_token, company_id, sync_user2_id, sync_auth_token_user2, uid
        ) as live,
    ):
        host, other = live.microphones[sync_user_id]
        member, mic = live.microphones[sync_user2_id]
        await wait_phase(member, uid, "idle")
        context = f"{EMPLOYEE_CALL_PREFIX}{live.call}:{live.admission}"
        await sync_session_test_scope(di.redis_client, f"{flow}:{context}")
        script = create_task_script(sync_user2_id)
        expected_calls = len(script)
        await mock_llm_redis(script)
        if scenario == "during-playback":
            async with observe_reply(host, uid) as original:
                await question_to_synthesis(member, uid, sync_user2_id, mic, other)
                await wait_phase(member, uid, "speaking", sync_user2_id, timeout=150)
                async with asyncio.timeout(10):
                    while original.first is None:
                        await asyncio.sleep(0.02)
                reply_id, created = await interrupt_answer(member, company_id, uid, sync_user2_id)
            async with observe_reply(host, uid) as repeated:
                started = monotonic()
                assert await command(member, uid, "replay", reply_id=reply_id) == "ok"
                await wait_phase(member, uid, "speaking", sync_user2_id, from_undelivered=True)
                await wait_phase(member, uid, "idle", timeout=30)
            assert repeated.first is not None
            received = repeated.wav()
            transcript = await transcribe_audio_bytes(
                company_id=company_id,
                audio_bytes=received,
                file_name="replayed.wav",
                content_type="audio/wav",
            )
            assert "задача создана" in transcript.text.casefold()
            assert await assert_created(company_id, uid, sync_user2_id) == created
            assert len(await mock_llm_capture()) == expected_calls
            assert await command(member, uid, "replay", reply_id=reply_id) == "unavailable"
            (tmp_path / "resumed.wav").write_bytes(received)
            (tmp_path / "resumed.json").write_text(
                json.dumps(
                    {
                        "work_item_id": created,
                        "heard": transcript.text,
                        "replay_to_remote_audio_seconds": round(repeated.first - started, 3),
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return
        if scenario in {"guest-joined", "guest-during-synthesis"}:
            path = await join_path(live.http, live.call)
            await question_to_synthesis(member, uid, sync_user2_id, mic, other)
            if scenario == "guest-joined":
                reply_id, created = await interrupt_answer(member, company_id, uid, sync_user2_id)
                expected_phase = "idle"
            else:
                created = await assert_created(company_id, uid, sync_user2_id)
                reply_id = "unavailable"
                expected_phase = "undelivered"
                assert json.loads(member.remote_participants[uid].metadata)["created_count"] == 1
            result = await sync_client_http.post(path, json={"guest_name": "Sync test user2"})
            data = result.raise_for_status().json()
            async with livekit_room(data["livekit_url"], data["livekit_token"]) as visitor:
                await wait_phase(member, uid, expected_phase, from_undelivered=True)
                await wait_phase(visitor, uid, expected_phase, from_undelivered=True)
                assert not visitor.remote_participants[uid].track_publications
                assert json.loads(visitor.remote_participants[uid].metadata)["created_count"] == 0
                assert await command(visitor, uid, "replay", reply_id=reply_id) == "forbidden"
                assert await command(member, uid, "replay", reply_id=reply_id) == "unavailable"
                assert not json.loads(member.remote_participants[uid].metadata)["reply_id"]
                assert not json.loads(member.remote_participants[uid].metadata)["created_count"]
            assert await command(member, uid, "replay", reply_id=reply_id) == "unavailable"
            assert await assert_created(company_id, uid, sync_user2_id) == created
            assert len(await mock_llm_capture()) == expected_calls
            return
        heard, _, latency, phases = await speak_and_listen(
            member,
            host,
            uid,
            sync_user2_id,
            mic,
            other,
            company_id,
            tmp_path / "replay.wav",
            created_count=1,
            interrupt=True,
        )
        assert "задача создана" in heard, heard
        work_id = await assert_created(company_id, uid, sync_user2_id)
        calls = await mock_llm_capture()
        assert len(calls) == expected_calls
        tasks = await A2ATaskProjection.tasks_for_context_and_total_by_created_at_asc(
            company_id=company_id,
            flow_id=flow,
            context_id=context,
            task_state=None,
            limit=2,
            offset=0,
        )
        assert tasks.total == 1 and tasks.items[0].owner_user_id == sync_user2_id
        (tmp_path / "replay.json").write_text(
            json.dumps(
                {
                    "work_item_id": work_id,
                    "a2a_tasks": tasks.total,
                    "model_calls": len(calls),
                    "heard": heard,
                    "phase_seconds_after_send": phases,
                    "send_to_remote_audio_seconds": latency,
                },
                ensure_ascii=False,
                indent=2,
            )
        )


@pytest.mark.usefixtures("speech_models")
async def test_simultaneous_voice_questions_keep_separate_tracks_and_take_turns(
    sync_auth_token,
    sync_auth_token_user2,
    company_id,
    sync_user_id,
    sync_user2_id,
    unique_id,
    di,
    mock_llm_redis,
    mock_llm_capture,
    tmp_path: Path,
):
    first, second = f"left_{unique_id}", f"right_{unique_id}"
    async with (
        employee_flow(company_id, first, sync_user_id, di, tools=[]) as left,
        employee_flow(company_id, second, sync_user_id, di, tools=[]) as right,
        admitted_meeting(
            di.redis_client, sync_auth_token, company_id, sync_user2_id, sync_auth_token_user2, left
        ) as live,
    ):
        host, mic1 = live.microphones[sync_user_id]
        member, mic2 = live.microphones[sync_user2_id]
        lease = await join_employee(di.redis_client, company_id, live.http, live.call, host, right)
        # One employee inherits the company's Serena, the other selects Ryan mid-call.
        await set_employee_tts(
            company_id, second, sync_user_id, FlowSpeechTtsBlock(provider="inference", voice="ryan")
        )
        pairs = [(first, left, host, live.admission), (second, right, member, lease)]
        for flow, uid, room, admission in pairs:
            await wait_phase(room, uid, "idle")
            context = f"{EMPLOYEE_CALL_PREFIX}{live.call}:{admission}"
            await sync_session_test_scope(di.redis_client, f"{flow}:{context}")
        await mock_llm_redis([text_response(REFUSED), text_response(REFUSED)])

        async def start(room, uid):
            assert await command(room, uid, "start") == "ok"
            await wait_phase(room, uid, "listening", room.local_participant.identity)

        async def send(room, uid):
            assert await command(room, uid, "send") == "ok"
            await wait_phase(room, uid, "speaking", room.local_participant.identity, timeout=250)
            await wait_phase(room, uid, "idle", timeout=30)

        async with observe_reply(host, left) as a, observe_reply(host, right) as b:
            await asyncio.gather(start(host, left), start(member, right))
            await asyncio.gather(
                mic1.say(speech("create_task.wav")), mic2.say(speech("who_speaks.wav"))
            )
            sent = monotonic()
            await asyncio.gather(send(host, left), send(member, right))
        calls = await mock_llm_capture()
        assert len(calls) == 2
        windows: dict[str, tuple[float, float]] = {}
        texts = [call["messages"][-1]["text"].casefold() for call in calls]
        for (_, uid, room, _), audio, expected, absent in (
            (pairs[0], a, "проверить каталог", "кто сейчас говорит"),
            (pairs[1], b, "кто сейчас говорит", "проверить каталог"),
        ):
            [prompt] = [text for text in texts if uid in text]
            assert expected in prompt and absent not in prompt, prompt
            assert room.local_participant.identity in prompt
            (tmp_path / f"{uid}.wav").write_bytes(audio.wav())
            assert audio.last and audio.first and audio.last - audio.first > 0.25
            windows[uid] = (audio.first, audio.last)
        report = {uid: [round(t - sent, 3) for t in interval] for uid, interval in windows.items()}
        (tmp_path / "parallel.json").write_text(json.dumps(report, indent=2))
        (_, first_end), (second_start, _) = sorted(windows.values())
        assert first_end < second_start, report
        assert not await WorkItem.list_created_desc(company_id)


@pytest.mark.usefixtures("speech_models")
@pytest.mark.parametrize(
    "scenario", ["question", "task", "guest-joined", "readmission", "full", "speaker-left"]
)
async def test_shared_voice_notes(
    scenario,
    sync_auth_token,
    sync_auth_token_user2,
    sync_client_http,
    company_id,
    sync_user_id,
    sync_user2_id,
    unique_id,
    di,
    mock_llm_redis,
    mock_llm_capture,
    tmp_path: Path,
):
    """A dictated imperative on its own is data. Only a subsequent question starts a Flow."""
    flow = f"notes_{unique_id}"
    async with (
        employee_flow(company_id, flow, sync_user_id, di, tools=[CREATE]) as uid,
        employee_flow(company_id, f"other_{unique_id}", sync_user_id, di, tools=[]) as other,
        admitted_meeting(
            di.redis_client, sync_auth_token, company_id, sync_user2_id, sync_auth_token_user2, uid
        ) as live,
    ):
        host, host_mic = live.microphones[sync_user_id]
        member, member_mic = live.microphones[sync_user2_id]
        context = f"{EMPLOYEE_CALL_PREFIX}{live.call}:{live.admission}"
        await sync_session_test_scope(di.redis_client, f"{flow}:{context}")
        await join_employee(di.redis_client, company_id, live.http, live.call, host, other)
        await wait_phase(member, uid, "idle")

        async def notes(room, count):
            async with asyncio.timeout(12):
                while True:
                    remote = room.remote_participants[uid]
                    meta = json.loads(remote.metadata)
                    assert "каталог" not in remote.metadata.casefold()
                    if meta["phase"] == "idle" and meta["notes_count"] == count:
                        assert bool(meta["notes_id"]) == bool(count)
                        return meta["notes_id"]
                    await asyncio.sleep(0.04)

        async def share(source, mic, wav, second, distractor, previous, count):
            assert await command(source, uid, "note", notes_id=previous) == "ok"
            await wait_phase(source, uid, "listening", source.local_participant.identity)
            assert json.loads(source.remote_participants[uid].metadata)["taking_note"]
            assert await command(source, other, "start") == "busy"
            await asyncio.gather(mic.say(speech(wav)), second.say(speech(distractor)))
            assert await command(source, uid, "send") == "ok"
            await wait_phase(source, uid, "idle", timeout=120)
            assert not await mock_llm_capture()
            assert not await WorkItem.list_created_desc(company_id)
            assert not json.loads(host.remote_participants[other].metadata)["notes_count"]
            return await notes(source, count)

        first = await share(
            host, host_mic, "create_task.wav", member_mic, "who_speaks.wav", None, 1
        )
        assert await notes(member, 1) == first
        assert await command(member, uid, "start") == "notes_changed"
        assert await command(member, uid, "note", notes_id=first) == "ok"
        await wait_phase(member, uid, "listening", sync_user2_id)
        assert await command(member, uid, "stop") == "ok"
        assert await notes(member, 1) == first
        if scenario == "guest-joined":
            path = await join_path(live.http, live.call)
            result = await sync_client_http.post(path, json={"guest_name": "Sync test user2"})
            data = result.raise_for_status().json()
            async with livekit_room(data["livekit_url"], data["livekit_token"]) as guest:
                await notes(host, 0)
                assert await command(guest, uid, "note") == "forbidden"
                assert await command(member, uid, "start", notes_id=first) == "notes_changed"
            assert not await mock_llm_capture()
            return
        if scenario == "speaker-left":
            # Leave without changing the employee admission.
            await member.disconnect()
            await notes(host, 0)
            assert await command(host, uid, "start", notes_id=first) == "notes_changed"
            assert not await mock_llm_capture()
            return
        if scenario == "full":
            latest = first
            for count in range(2, MAX_MEETING_NOTES + 1):
                latest = await share(
                    host, host_mic, "who_speaks.wav", member_mic, "create_task.wav", latest, count
                )
            assert await command(host, uid, "note", notes_id=latest) == "notes_full"
            assert await command(host, uid, "start", notes_id=latest) == "ok"
            await wait_phase(host, uid, "listening", sync_user_id)
            assert await command(host, uid, "stop") == "ok"
            assert await notes(host, MAX_MEETING_NOTES) == latest
            assert not await mock_llm_capture()
            return
        if scenario == "readmission":
            assert await command(host, uid, "remove") == "ok"
            await wait_gone(host, uid)
            fresh = await join_employee(
                di.redis_client, company_id, live.http, live.call, host, uid
            )
            assert fresh != live.admission
            assert await notes(host, 0) is None
            assert await command(host, uid, "start", notes_id=first) == "notes_changed"
            assert not await mock_llm_capture()
            return

        second = await share(
            member, member_mic, "who_speaks.wav", host_mic, "create_task.wav", first, 2
        )
        assert await notes(host, 2) == second and second != first
        assert await command(member, uid, "start", notes_id=first) == "notes_changed"
        write = scenario == "task"
        await mock_llm_redis(
            create_task_script(sync_user2_id)
            if write
            else [text_response("Сейчас говорит второй участник.")]
        )
        async with observe_reply(host, uid) as audio:
            assert await command(member, uid, "start", notes_id=second) == "ok"
            await wait_phase(member, uid, "listening", sync_user2_id)
            assert not json.loads(member.remote_participants[uid].metadata)["taking_note"]
            await member_mic.say(speech("create_task.wav" if write else "who_speaks.wav"))
            assert await command(member, uid, "send") == "ok"
            await wait_phase(member, uid, "speaking", sync_user2_id, timeout=200)
            await wait_phase(member, uid, "idle", timeout=30)
        assert audio.first is not None
        (tmp_path / "discussion.wav").write_bytes(audio.wav())
        assert await notes(member, 0) is None
        assert await command(member, uid, "start", notes_id=second) == "notes_changed"
        calls = await mock_llm_capture()
        prompt = calls[0]["messages"]
        envelope = json.loads(prompt[-1]["text"].splitlines()[-1])
        assert envelope["speaker"]["user_id"] == sync_user2_id
        assert envelope["addressed_to"]["user_id"] == uid
        assert ("проверить каталог" in envelope["utterance"].casefold()) == write
        assert any("Поле discussion" in msg["text"] for msg in prompt)
        one, two = envelope["discussion"]
        assert one["speaker"]["user_id"] == sync_user_id
        assert two["speaker"]["user_id"] == sync_user2_id
        assert "проверить каталог" in one["utterance"].casefold()
        assert "кто сейчас говорит" in two["utterance"].casefold()
        assert "кто сейчас говорит" not in one["utterance"].casefold()
        assert "каталог" not in two["utterance"].casefold()
        tasks = await A2ATaskProjection.tasks_for_context_and_total_by_created_at_asc(
            company_id=company_id,
            flow_id=flow,
            context_id=context,
            task_state=None,
            limit=5,
            offset=0,
        )
        assert tasks.total == 1 and tasks.items[0].owner_user_id == sync_user2_id
        snapshot = await A2ATaskProjection.rebuild_task(
            company_id=company_id, task_id=tasks.items[0].task_id
        )
        metadata = mapping_from_struct(snapshot.history[0].metadata)
        assert metadata["discussion"] == [
            {
                "speaker_user_id": room.local_participant.identity,
                "participant_sid": room.local_participant.sid,
                "track_sid": mic.track.sid,
            }
            for room, mic in [(host, host_mic), (member, member_mic)]
        ]
        if write:
            await assert_created(company_id, uid, sync_user2_id)
        else:
            assert not await WorkItem.list_created_desc(company_id)
        (tmp_path / "discussion.json").write_text(
            json.dumps(envelope, ensure_ascii=False, indent=2)
        )


@pytest.mark.usefixtures("speech_models")
@pytest.mark.parametrize("partial", [False, True], ids=["rejected", "partial"])
async def test_unconfirmed_creation_is_not_spoken_as_success(
    partial,
    sync_auth_token,
    sync_auth_token_user2,
    company_id,
    sync_user_id,
    sync_user2_id,
    unique_id,
    di,
    mock_llm_redis,
    mock_llm_capture,
    tmp_path: Path,
):
    """A bad assignee and a false model confirmation, with or without a valid parallel write."""
    flow = f"unconfirmed_{unique_id}"
    async with (
        employee_flow(company_id, flow, sync_user_id, di, tools=[CREATE]) as uid,
        admitted_meeting(
            di.redis_client, sync_auth_token, company_id, sync_user2_id, sync_auth_token_user2, uid
        ) as live,
    ):
        host, other = live.microphones[sync_user_id]
        member, mic = live.microphones[sync_user2_id]
        await wait_phase(member, uid, "idle")
        context = f"{EMPLOYEE_CALL_PREFIX}{live.call}:{live.admission}"
        await sync_session_test_scope(di.redis_client, f"{flow}:{context}")
        valid, false_confirmation = create_task_script(sync_user2_id)
        invalid = tool_call(CREATE, title=TITLE, assignee_type="user")
        batch = [invalid, valid] if partial else [invalid]
        await mock_llm_redis([{"type": "tool_calls", "calls": batch}, false_confirmation])
        heard, _, elapsed, phases = await speak_and_listen(
            member,
            host,
            uid,
            sync_user2_id,
            mic,
            other,
            company_id,
            tmp_path / "warning.wav",
            created_count=int(partial),
        )
        (tmp_path / "warning.json").write_text(
            json.dumps(
                {
                    "heard": heard,
                    "phase_seconds_after_send": phases,
                    "send_to_remote_audio_seconds": elapsed,
                    "scripted_model_reply": DONE,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        assert "задача создана" not in heard and "проверьте" in heard and "задач" in heard, heard
        assert ("не все" if partial else "не подтвержден") in heard.replace("ё", "е"), heard
        assert len(await mock_llm_capture()) == 2
        if partial:
            await assert_created(company_id, uid, sync_user2_id)
        else:
            assert not await WorkItem.list_created_desc(company_id)


@pytest.mark.usefixtures("speech_models")
async def test_employee_speech_rejects_empty_balance_privately_and_recovers(
    sync_auth_token, sync_auth_token_user2, company_id, sync_user_id, sync_user2_id, unique_id, di, mock_llm_capture,
):
    """The room is paid for at entry. The company runs out of credit before the question."""
    async with (
        employee_flow(company_id, f"balance_{unique_id}", sync_user_id, di, tools=[]) as uid,
        admitted_meeting(
            di.redis_client, sync_auth_token, company_id, sync_user2_id, sync_auth_token_user2, uid
        ) as live,
    ):
        speaker, mic = live.microphones[sync_user2_id]
        other, _ = live.microphones[sync_user_id]
        await wait_phase(speaker, uid, "idle")
        received: asyncio.Queue[rtc.DataPacket] = asyncio.Queue()
        observed: asyncio.Queue[rtc.DataPacket] = asyncio.Queue()
        speaker.on("data_received", received.put_nowait)
        other.on("data_received", observed.put_nowait)
        try:
            company = await Company.get(company_id)
            assert company and company_id != "system"
            await post_test_movement(company_id, -company.balance - 1)
            assert await command(speaker, uid, "start") == "ok"
            await wait_phase(speaker, uid, "listening", sync_user2_id)
            await mic.say(speech("who_speaks.wav"))
            assert await command(speaker, uid, "send") == "ok"
            await wait_phase(speaker, uid, "failed", timeout=30)
            await wait_phase(other, uid, "failed")
            metadata = json.loads(other.remote_participants[uid].metadata)
            assert metadata["failure_id"] and "billing" not in json.dumps(metadata)
            assert not metadata["reply_id"] and not metadata["notes_count"]
            packet = await asyncio.wait_for(received.get(), 5)
            assert packet.participant is not None
            assert packet.topic == "sync.employee.feedback" and packet.participant.identity == uid
            assert json.loads(packet.data) == {
                "code": "billing_balance_blocked", "id": metadata["failure_id"], "to": speaker.local_participant.sid,
            }
            assert await RouterOperation.held_for_company(company_id) == 0
            assert not await mock_llm_capture()

            # An explicit new capture must work on this same device and admission.
            await post_test_movement(company_id, 1001)
            assert await command(speaker, uid, "note") == "ok"
            await wait_phase(
                speaker, uid, "listening", sync_user2_id, previous_failure_id=metadata["failure_id"],
            )
            assert json.loads(speaker.remote_participants[uid].metadata)["failure_id"] is None
            await mic.say(speech("who_speaks.wav"))
            assert await command(speaker, uid, "send") == "ok"
            await wait_phase(speaker, uid, "idle", timeout=90)
            assert json.loads(speaker.remote_participants[uid].metadata)["notes_count"] == 1
            assert observed.empty() and received.empty()
            assert not await mock_llm_capture()
        finally:
            speaker.off("data_received", received.put_nowait)
            other.off("data_received", observed.put_nowait)
