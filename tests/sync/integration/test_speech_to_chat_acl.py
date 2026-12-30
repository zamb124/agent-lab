"""ACL speech-to-chat: сегмент по call_id, без joined."""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from uuid import uuid4

import pytest

from apps.sync.di import SyncDi
from apps.sync.models.calls import CallsInvitePayload
from apps.sync.models.meetings import SyncCallRecording
from apps.sync.models.message import SyncMessage
from apps.sync.models.message_content import SyncMessageContent
from apps.sync.models.messages import (
    CallTranscriptContent,
    MessageContentModel,
    MessageContentType,
    MessageCreate,
)
from apps.sync.models.speech_egress import SyncCallSpeechEgressTrack
from apps.sync.realtime.operations import op_calls_invite
from apps.sync.realtime.speech_to_chat_workflow import SpeechToChatPoll
from apps.sync.realtime.tasks import sync_aggregate_call_transcript_task
from apps.sync.services.message_service import ensure_actor_may_send_to_channel, send_message
from core.errors.boundary import PlatformAccessDeniedError
from core.files.models import (
    AudioAttachmentContent,
    AudioTranscriptionStatus,
    FileRecord,
    VideoAttachmentContent,
)
from core.files.object_storage import PLATFORM_STORAGE_ID
from core.files.object_store.pool import client_for
from core.files.object_store.resolver import resolve_storage_id
from core.models.identity_models import User
from tests.sync.integration._helpers import create_test_topic_channel


@pytest.fixture
def di(sync_di):
    return sync_di


def _speech_audio_body(*, call_id: str | None) -> MessageCreate:
    return MessageCreate(
        thread_id=None,
        parent_message_id=None,
        contents=[
            MessageContentModel(
                type=MessageContentType.FILE_AUDIO,
                data=AudioAttachmentContent(
                    file_id="file_speech_acl",
                    original_name="seg.wav",
                    content_type="audio/wav",
                    file_size=64,
                    duration_ms=1000,
                    waveform=None,
                    transcription_status=AudioTranscriptionStatus.IDLE,
                    transcription_text=None,
                    transcription_error=None,
                    source_speech_to_chat=True,
                ),
                order=0,
            )
        ],
        mentioned_user_ids=None,
        call_id=call_id,
    )


@pytest.mark.asyncio
async def test_speech_to_chat_guest_without_joined_allowed(
    op_user: User,
    di: SyncDi,
    op_context: None,
    unique_id: str,
) -> None:
    _ = op_context
    channel_id = await create_test_topic_channel(op_user, di, unique_id, name_suffix="s2cacl")
    call = await op_calls_invite(
        CallsInvitePayload(channel_id=channel_id),
        user=op_user,
        di=di,
    )
    company_id = op_user.active_company_id
    if company_id == "":
        raise AssertionError("op_user.active_company_id обязателен")
    await ensure_actor_may_send_to_channel(
        channel_id=channel_id,
        actor_user_id="guest:deadbeef:Гость",
        body=_speech_audio_body(call_id=call.call_id),
        authz=di.authz_service,
    )


@pytest.mark.asyncio
async def test_speech_to_chat_guest_segment_posts_message(
    op_user: User,
    di: SyncDi,
    op_context: None,
    unique_id: str,
) -> None:
    """Гость не является OpenFGA user: файл сегмента принадлежит админу встречи, сообщение — гостю."""
    _ = op_context
    channel_id = await create_test_topic_channel(op_user, di, unique_id, name_suffix="s2cguest")
    call = await op_calls_invite(
        CallsInvitePayload(channel_id=channel_id),
        user=op_user,
        di=di,
    )
    company_id = op_user.active_company_id
    if company_id == "":
        raise AssertionError("op_user.active_company_id обязателен")

    guest_identity = f"guest:deadbeef:{unique_id}"
    track_sid = f"TR_test_{unique_id}"
    row = SyncCallSpeechEgressTrack(
        row_id=f"stc_row_{unique_id}",
        call_id=call.call_id,
        company_id=company_id,
        channel_id=channel_id,
        participant_identity=guest_identity,
        track_sid=track_sid,
        egress_id=f"EG_test_{unique_id}",
        storage_id=PLATFORM_STORAGE_ID,
        segments_posted=0,
    )
    _ = await SyncCallSpeechEgressTrack.set(row)

    audio_bytes = Path("tests/fixtures/sync/speech_demo.ogg").read_bytes()
    prefix = f"sync-speech/{company_id}/{call.call_id}/{track_sid}/"
    storage = await resolve_storage_id(PLATFORM_STORAGE_ID)
    s3 = await client_for(storage)
    _ = await s3.upload_bytes(b"{}", f"{prefix}manifest.json", content_type="application/json")
    for index in range(3):
        _ = await s3.upload_bytes(audio_bytes, f"{prefix}segment_{index}.ogg", content_type="audio/ogg")

    # A real, non-silent TS fragment shorter than the silence filter window.
    # It must advance the cursor without publishing an empty fourth message.
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg
    encoder = await asyncio.create_subprocess_exec(
        ffmpeg, "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i", "anoisesrc=duration=0.08:seed=8",
        "-ar", "48000", "-c:a", "aac", "-f", "mpegts", "pipe:1", stdout=asyncio.subprocess.PIPE,
    )
    fragment, _ = await encoder.communicate()
    assert encoder.returncode == 0 and fragment
    _ = await s3.upload_bytes(fragment, f"{prefix}segment_3.ts", content_type="video/mp2t")

    base = di.speech_to_chat_poll
    settings = base.calls.speech_to_chat.model_copy(update={
        "s3_segment_list_page_size": 1, "max_segments_per_poll_per_track": 1,
    })
    poll = SpeechToChatPoll(
        di.redis_client, base.calls.model_copy(update={"speech_to_chat": settings}), base.s3,
        di.files_service, di.message_service, di.billing_service,
    )
    await poll.process_new_files_for_egress_row(row=row)
    partial = await SyncCallSpeechEgressTrack.by_call_and_track(call.call_id, track_sid)
    assert partial and partial.segments_posted == 1 and partial.last_segment_s3_key == f"{prefix}segment_0.ogg"
    await poll.process_new_files_for_egress_row(row=row, drain=True)
    await poll.process_new_files_for_egress_row(row=row, drain=True)

    fresh_row = await SyncCallSpeechEgressTrack.by_call_and_track(call.call_id, track_sid)
    assert fresh_row is not None
    assert fresh_row.segments_posted == 3
    assert fresh_row.last_segment_s3_key == f"{prefix}segment_3.ts"

    # Corruption is not silence. Do not lose the broken object or advance past it.
    _ = await s3.upload_bytes(b"invalid segment", f"{prefix}segment_4.ts", content_type="video/mp2t")
    with pytest.raises(ValueError, match="volumedetect: ffmpeg failed"):
        await poll.process_new_files_for_egress_row(row=row, drain=True)
    retained = await SyncCallSpeechEgressTrack.by_call_and_track(call.call_id, track_sid)
    assert retained and retained.last_segment_s3_key == fresh_row.last_segment_s3_key
    assert retained.segments_posted == fresh_row.segments_posted

    messages = await SyncMessage.objects.filter(
        company_id=company_id,
        channel_id=channel_id,
        call_id=call.call_id,
        sender_user_id=guest_identity,
    ).all()
    assert len(messages) == 3
    files: set[str] = set()
    for message in messages:
        contents = await SyncMessageContent.content_models_by_order_index_and_content_id_asc(
            message.message_id
        )
        audio_block = next(block for block in contents if block.type == MessageContentType.FILE_AUDIO)
        assert isinstance(audio_block.data, AudioAttachmentContent)
        assert audio_block.data.source_speech_to_chat is True
        assert audio_block.data.content_type == "audio/mp4"
        assert audio_block.data.original_name.endswith(".m4a")

        file_record = await FileRecord.by_file_id(audio_block.data.file_id, company_id)
        assert file_record is not None
        assert file_record.uploaded_by == op_user.user_id
        assert file_record.catalog_id is not None
        files.add(audio_block.data.file_id)
    assert len(files) == 3


@pytest.mark.asyncio
async def test_speech_to_chat_without_call_id_raises(
    op_user: User,
    di: SyncDi,
    op_context: None,
    unique_id: str,
) -> None:
    _ = op_context
    channel_id = await create_test_topic_channel(op_user, di, unique_id, name_suffix="s2cnocall")
    company_id = op_user.active_company_id
    if company_id == "":
        raise AssertionError("op_user.active_company_id обязателен")
    with pytest.raises(PlatformAccessDeniedError, match="call_id"):
        await ensure_actor_may_send_to_channel(
            channel_id=channel_id,
            actor_user_id="guest:deadbeef:Гость",
            body=_speech_audio_body(call_id=None),
            authz=di.authz_service,
        )


@pytest.mark.asyncio
async def test_public_message_cannot_assert_speech_provenance(
    op_user: User, di: SyncDi, op_context: None, unique_id: str,
) -> None:
    from core.websocket import WsCommandError

    channel_id = await create_test_topic_channel(op_user, di, unique_id, name_suffix="provenance")
    call = await op_calls_invite(CallsInvitePayload(channel_id=channel_id), user=op_user, di=di)
    with pytest.raises(WsCommandError, match="Reserved call content"):
        await di.message_service.send(
            active_company_id=op_user.active_company_id, channel_id=channel_id, user=op_user, body=_speech_audio_body(call_id=call.call_id)
        )


@pytest.mark.asyncio
async def test_mixed_capture_aggregates_one_source_once_even_under_concurrency(
    op_user: User, di: SyncDi, op_context: None, unique_id: str,
) -> None:
    channel_id = await create_test_topic_channel(op_user, di, unique_id, name_suffix="coverage")
    call = await op_calls_invite(CallsInvitePayload(channel_id=channel_id), user=op_user, di=di)
    company_id = op_user.active_company_id
    actor = op_user.user_id
    mp4 = uuid4().hex
    _ = await SyncCallRecording.set(SyncCallRecording(
        recording_id=uuid4().hex, raw_file_id=mp4, call_id=call.call_id, company_id=company_id,
        channel_id=channel_id, started_by_user_id=actor, namespace=unique_id, status="uploaded",
    ))
    for index in range(2):
        audio = AudioAttachmentContent(
            file_id=uuid4().hex, original_name=f"part_{index}.ogg", content_type="audio/ogg",
            file_size=4096, duration_ms=1000, source_speech_to_chat=True,
            transcription_status=AudioTranscriptionStatus.DONE, transcription_text="Да.",
        )
        _ = await send_message(channel_id, MessageCreate(call_id=call.call_id, contents=[
            MessageContentModel(type=MessageContentType.FILE_AUDIO, data=audio, order=0),
        ]), actor_user_id=actor, company_id=company_id)
    video = VideoAttachmentContent(
        file_id=mp4, original_name="full.mp4", content_type="video/mp4", file_size=8192,
        transcription_status=AudioTranscriptionStatus.IDLE,
    )
    film = await send_message(channel_id, MessageCreate(call_id=call.call_id, contents=[
        MessageContentModel(type=MessageContentType.FILE_VIDEO, data=video, order=0),
    ]), actor_user_id=actor, company_id=company_id)

    async def aggregate() -> None:
        await sync_aggregate_call_transcript_task(
            di=di, channel_id=channel_id, call_id=call.call_id, company_id=company_id, actor_user_id=actor,
        )

    await asyncio.gather(aggregate(), aggregate())
    await aggregate()
    rows = await SyncMessage.list_root_lane_by_call_sent_at_and_message_id_asc(
        channel_id=channel_id, call_id=call.call_id,
    )
    [transcript] = [
        block.data for row in rows
        for block in await SyncMessageContent.content_models_by_order_index_and_content_id_asc(row.message_id)
        if isinstance(block.data, CallTranscriptContent)
    ]
    assert transcript.coverage_uncertain is True
    assert [(entry.user_id, entry.text) for entry in transcript.entries] == [(actor, "Да."), (actor, "Да.")]
    [movie] = await SyncMessageContent.content_models_by_order_index_and_content_id_asc(film.message_id)
    assert movie.data == video
