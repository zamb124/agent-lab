"""ACL speech-to-chat: сегмент по call_id, без joined."""

from __future__ import annotations

from pathlib import Path

import pytest

from apps.sync.di import SyncDi
from apps.sync.models.calls import CallsInvitePayload
from apps.sync.models.message import SyncMessage
from apps.sync.models.message_content import SyncMessageContent
from apps.sync.models.messages import (
    MessageContentModel,
    MessageContentType,
    MessageCreate,
)
from apps.sync.models.speech_egress import SyncCallSpeechEgressTrack
from apps.sync.realtime.operations import op_calls_invite
from apps.sync.realtime.speech_to_chat_workflow import process_new_files_for_egress_row
from apps.sync.services.message_service import ensure_actor_may_send_to_channel
from core.files.models import AudioAttachmentContent, AudioTranscriptionStatus, FileRecord
from core.files.object_storage import PLATFORM_STORAGE_ID
from core.files.object_store.pool import client_for
from core.files.object_store.resolver import resolve_storage_id
from core.models.identity_models import User
from tests.sync.integration._helpers import create_test_topic_channel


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
    sync_di: SyncDi,
    op_context: None,
    unique_id: str,
) -> None:
    _ = op_context
    channel_id = await create_test_topic_channel(op_user, sync_di, unique_id, name_suffix="s2cacl")
    call = await op_calls_invite(
        CallsInvitePayload(channel_id=channel_id),
        user=op_user,
        di=sync_di,
    )
    company_id = op_user.active_company_id
    if company_id == "":
        raise AssertionError("op_user.active_company_id обязателен")
    await ensure_actor_may_send_to_channel(
        channel_id=channel_id,
        company_id=company_id,
        actor_user_id="guest:deadbeef:Гость",
        body=_speech_audio_body(call_id=call.call_id),
        authz=sync_di.authz_service,
    )


@pytest.mark.asyncio
async def test_speech_to_chat_guest_segment_posts_message(
    op_user: User,
    sync_di: SyncDi,
    op_context: None,
    unique_id: str,
) -> None:
    """Гость не является OpenFGA user: файл сегмента принадлежит админу встречи, сообщение — гостю."""
    _ = op_context
    channel_id = await create_test_topic_channel(
        op_user, sync_di, unique_id, name_suffix="s2cguest"
    )
    call = await op_calls_invite(
        CallsInvitePayload(channel_id=channel_id),
        user=op_user,
        di=sync_di,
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
    segment_name = f"segment_{unique_id}.ogg"
    object_key = (
        f"sync-speech/{company_id}/{call.call_id}/{guest_identity}/{track_sid}/{segment_name}"
    )
    storage = await resolve_storage_id(PLATFORM_STORAGE_ID)
    s3 = await client_for(storage)
    _ = await s3.upload_bytes(audio_bytes, object_key, content_type="audio/ogg")

    await process_new_files_for_egress_row(
        row=row,
        egress_info=None,
        call_id=call.call_id,
        files_service=sync_di.files_service,
        message_service=sync_di.message_service,
    )

    fresh_row = await SyncCallSpeechEgressTrack.by_call_and_track(call.call_id, track_sid)
    assert fresh_row is not None
    assert fresh_row.segments_posted == 1

    messages = await SyncMessage.objects.filter(
        company_id=company_id,
        channel_id=channel_id,
        call_id=call.call_id,
        sender_user_id=guest_identity,
    ).all()
    assert len(messages) == 1
    contents = await SyncMessageContent.content_models_by_order_index_and_content_id_asc(
        messages[0].message_id
    )
    audio_block = next(block for block in contents if block.type == MessageContentType.FILE_AUDIO)
    assert isinstance(audio_block.data, AudioAttachmentContent)
    assert audio_block.data.source_speech_to_chat is True

    file_record = await FileRecord.by_file_id(audio_block.data.file_id, company_id)
    assert file_record is not None
    assert file_record.uploaded_by == op_user.user_id
    assert file_record.catalog_id is not None


@pytest.mark.asyncio
async def test_speech_to_chat_without_call_id_raises(
    op_user: User,
    sync_di: SyncDi,
    op_context: None,
    unique_id: str,
) -> None:
    _ = op_context
    channel_id = await create_test_topic_channel(
        op_user, sync_di, unique_id, name_suffix="s2cnocall"
    )
    company_id = op_user.active_company_id
    if company_id == "":
        raise AssertionError("op_user.active_company_id обязателен")
    with pytest.raises(PermissionError, match="call_id"):
        await ensure_actor_may_send_to_channel(
            channel_id=channel_id,
            company_id=company_id,
            actor_user_id="guest:deadbeef:Гость",
            body=_speech_audio_body(call_id=None),
            authz=sync_di.authz_service,
        )
