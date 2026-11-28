"""Лок STT и язык процесса Sync: один Redis клиента, без второго соединения."""

from datetime import UTC, datetime

import pytest

from apps.sync.di import SyncDi
from apps.sync.models.channel import SyncChannel
from apps.sync.models.message import SyncMessage
from apps.sync.models.message_content import SyncMessageContent
from apps.sync.models.messages import MessageContentModel, MessageContentType
from apps.sync.realtime.tasks import transcribe_audio_message_core, transcribe_video_message_core
from apps.sync.services.audio_transcription import SyncAudioTranscription
from core.config import get_settings
from core.di.kit import check_di
from core.files.models import (
    STT_FAILED_ERROR_CODE,
    AudioAttachmentContent,
    AudioTranscriptionStatus,
    VideoAttachmentContent,
)


def test_sync_di_builds_audio_transcription() -> None:
    plan = check_di(SyncDi)
    assert any(step.label == "@recipe audio_transcription" for step in plan.steps)


def test_process_language_and_ttl_come_from_settings(sync_di: SyncDi) -> None:
    settings = get_settings()
    transcription = sync_di.audio_transcription
    assert transcription.default_language == settings.voice.stt.default_language.strip()
    assert transcription.lock_ttl_seconds == settings.transcribe_audio_redis_lock_ttl_seconds
    assert transcription.lock_ttl_seconds > 0
    assert transcription.default_language != ""


def test_constructor_rejects_blank_language_and_non_positive_ttl(sync_di: SyncDi) -> None:
    redis_client = sync_di.redis_client
    with pytest.raises(
        ValueError,
        match="transcribe_audio_redis_lock_ttl_seconds must be greater than 0.",
    ):
        _ = SyncAudioTranscription(redis_client, 0, "ru")
    with pytest.raises(
        ValueError,
        match="transcribe_audio_redis_lock_ttl_seconds must be greater than 0.",
    ):
        _ = SyncAudioTranscription(redis_client, -1, "ru")
    with pytest.raises(ValueError, match="voice.stt.default_language is required."):
        _ = SyncAudioTranscription(redis_client, 60, "")
    with pytest.raises(ValueError, match="voice.stt.default_language is required."):
        _ = SyncAudioTranscription(redis_client, 60, "   ")
    trimmed = SyncAudioTranscription(redis_client, 60, "  en  ")
    assert trimmed.default_language == "en"
    assert trimmed.lock_ttl_seconds == 60


@pytest.mark.asyncio
async def test_lock_uses_process_redis_and_ignores_foreign_token(sync_di: SyncDi) -> None:
    transcription = sync_di.audio_transcription
    company_id = "co lock"
    message_id = "msg lock"
    key = transcription.lock_key(company_id, message_id)
    token = await transcription.try_lock(company_id, message_id)
    assert token is not None
    assert await sync_di.redis_client.get(key) == token
    ttl = await sync_di.redis_client.ttl(key)
    assert 0 < ttl <= transcription.lock_ttl_seconds
    assert await transcription.try_lock(company_id, message_id) is None
    await transcription.release(company_id, message_id, "other-token")
    assert await sync_di.redis_client.get(key) == token
    await transcription.release(company_id, message_id, f" {token}")
    assert await sync_di.redis_client.get(key) == token
    await transcription.release(company_id, message_id, token)
    assert await sync_di.redis_client.get(key) is None
    again = await transcription.try_lock(company_id, message_id)
    assert again is not None
    assert again != token
    await transcription.release(company_id, message_id, again)
    assert await sync_di.redis_client.get(key) is None


def test_lock_key_rejects_blank_ids(sync_di: SyncDi) -> None:
    transcription = sync_di.audio_transcription
    with pytest.raises(ValueError, match="company_id is required."):
        _ = transcription.lock_key("", "message")
    with pytest.raises(ValueError, match="message_id is required."):
        _ = transcription.lock_key("company", "")


@pytest.mark.asyncio
async def test_release_rejects_blank_token(sync_di: SyncDi) -> None:
    with pytest.raises(ValueError, match="token is required."):
        await sync_di.audio_transcription.release("company", "message", "")


async def _audio_message(
    *,
    company_id: str,
    channel_id: str,
    message_id: str,
    file_id: str,
) -> None:
    channel = SyncChannel(
        channel_id=channel_id,
        company_id=company_id,
        namespace="default",
        channel_type="topic",
        name="audio",
        is_private=False,
        created_at=datetime.now(tz=UTC),
        created_by_user_id="u1",
    )
    _ = await SyncChannel.objects.create(instance=channel)
    _ = await SyncMessage.create_with_contents(
        message_id=message_id,
        company_id=company_id,
        channel_id=channel_id,
        thread_id=None,
        parent_message_id=None,
        sender_user_id="u1",
        status="sent",
        sent_at=datetime.now(tz=UTC),
        contents=[
            MessageContentModel(
                type=MessageContentType.FILE_AUDIO,
                data=AudioAttachmentContent(
                    file_id=file_id,
                    original_name="voice.ogg",
                    content_type="audio/ogg",
                    file_size=4,
                    duration_ms=1000,
                ),
                order=0,
            ),
        ],
    )


@pytest.mark.asyncio
async def test_transcribe_audio_validation_does_not_take_the_lock(
    sync_di: SyncDi,
    company_id: str,
    unique_id: str,
) -> None:
    channel_id = f"{unique_id}_ch"
    message_id = f"{unique_id}_missing"
    with pytest.raises(ValueError, match="channel_id is required."):
        await transcribe_audio_message_core(
            channel_id="",
            message_id=message_id,
            company_id=company_id,
            actor_user_id="u1",
            di=sync_di,
        )
    with pytest.raises(ValueError, match="actor_user_id is required."):
        await transcribe_audio_message_core(
            channel_id=channel_id,
            message_id=message_id,
            company_id=company_id,
            actor_user_id="",
            di=sync_di,
        )
    with pytest.raises(ValueError, match=f"Message {message_id} not found."):
        await transcribe_audio_message_core(
            channel_id=channel_id,
            message_id=message_id,
            company_id=company_id,
            actor_user_id="u1",
            di=sync_di,
        )
    assert (
        await sync_di.redis_client.get(sync_di.audio_transcription.lock_key(company_id, message_id))
        is None
    )

    await _audio_message(
        company_id=company_id,
        channel_id=channel_id,
        message_id=f"{unique_id}_empty_file",
        file_id="",
    )
    with pytest.raises(ValueError, match="file/audio.file_id is required."):
        await transcribe_audio_message_core(
            channel_id=channel_id,
            message_id=f"{unique_id}_empty_file",
            company_id=company_id,
            actor_user_id="u1",
            di=sync_di,
        )
    with pytest.raises(ValueError, match="Message does not belong to the given channel."):
        await transcribe_audio_message_core(
            channel_id=f"{unique_id}_other",
            message_id=f"{unique_id}_empty_file",
            company_id=company_id,
            actor_user_id="u1",
            di=sync_di,
        )
    await SyncMessage.soft_delete(f"{unique_id}_empty_file", datetime.now(tz=UTC))
    with pytest.raises(ValueError, match="Cannot transcribe a deleted message."):
        await transcribe_audio_message_core(
            channel_id=channel_id,
            message_id=f"{unique_id}_empty_file",
            company_id=company_id,
            actor_user_id="u1",
            di=sync_di,
        )
    assert (
        await sync_di.redis_client.get(
            sync_di.audio_transcription.lock_key(company_id, f"{unique_id}_empty_file")
        )
        is None
    )


@pytest.mark.asyncio
async def test_busy_lock_skips_stt_and_failure_releases_process_client(
    sync_di: SyncDi,
    company_id: str,
    unique_id: str,
) -> None:
    channel_id = f"{unique_id}_ch_busy"
    message_id = f"{unique_id}_msg_busy"
    file_id = f"{unique_id}_missing_file"
    await _audio_message(
        company_id=company_id,
        channel_id=channel_id,
        message_id=message_id,
        file_id=file_id,
    )
    await sync_di.channel_access_service.set_member(channel_id, user_id="u1", relation="member")
    transcription = sync_di.audio_transcription
    key = transcription.lock_key(company_id, message_id)
    held = await transcription.try_lock(company_id, message_id)
    assert held is not None
    await transcribe_audio_message_core(
        channel_id=channel_id,
        message_id=message_id,
        company_id=company_id,
        actor_user_id="u1",
        di=sync_di,
    )
    assert await sync_di.redis_client.get(key) == held
    skipped = await SyncMessageContent.content_models_by_order_index_and_content_id_asc(message_id)
    assert len(skipped) == 1
    assert isinstance(skipped[0].data, AudioAttachmentContent)
    assert skipped[0].data.transcription_status == AudioTranscriptionStatus.IDLE
    assert skipped[0].data.transcription_error is None
    await transcription.release(company_id, message_id, held)

    await transcribe_audio_message_core(
        channel_id=channel_id,
        message_id=message_id,
        company_id=company_id,
        actor_user_id="u1",
        di=sync_di,
    )
    assert await sync_di.redis_client.get(key) is None
    failed = await SyncMessageContent.content_models_by_order_index_and_content_id_asc(message_id)
    assert len(failed) == 1
    assert isinstance(failed[0].data, AudioAttachmentContent)
    assert failed[0].data.transcription_status == AudioTranscriptionStatus.FAILED
    assert failed[0].data.transcription_error == STT_FAILED_ERROR_CODE
    assert failed[0].data.transcription_text is None
    probe = await transcription.try_lock(company_id, f"{message_id}_probe")
    assert probe is not None
    await transcription.release(company_id, f"{message_id}_probe", probe)


@pytest.mark.asyncio
async def test_transcribe_video_validation_reads_no_lock(
    sync_di: SyncDi,
    company_id: str,
    unique_id: str,
) -> None:
    channel_id = f"{unique_id}_vch"
    message_id = f"{unique_id}_vmissing"
    with pytest.raises(ValueError, match=f"Message {message_id} not found."):
        await transcribe_video_message_core(
            channel_id=channel_id,
            message_id=message_id,
            company_id=company_id,
            actor_user_id="u1",
            di=sync_di,
        )
    channel = SyncChannel(
        channel_id=channel_id,
        company_id=company_id,
        namespace="default",
        channel_type="topic",
        name="video",
        is_private=False,
        created_at=datetime.now(tz=UTC),
        created_by_user_id="u1",
    )
    _ = await SyncChannel.objects.create(instance=channel)
    _ = await SyncMessage.create_with_contents(
        message_id=f"{unique_id}_vempty",
        company_id=company_id,
        channel_id=channel_id,
        thread_id=None,
        parent_message_id=None,
        sender_user_id="u1",
        status="sent",
        sent_at=datetime.now(tz=UTC),
        contents=[
            MessageContentModel(
                type=MessageContentType.FILE_VIDEO,
                data=VideoAttachmentContent(
                    file_id="",
                    original_name="clip.mp4",
                    content_type="video/mp4",
                    file_size=8,
                ),
                order=0,
            ),
        ],
    )
    with pytest.raises(ValueError, match="file/video.file_id is required."):
        await transcribe_video_message_core(
            channel_id=channel_id,
            message_id=f"{unique_id}_vempty",
            company_id=company_id,
            actor_user_id="u1",
            di=sync_di,
        )
