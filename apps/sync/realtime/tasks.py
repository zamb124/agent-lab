"""TaskIQ задачи realtime слоя Sync.

Ретраи: ``retry_on_error`` / ``max_retries`` у задачи работают только при ``SimpleRetryMiddleware``
на брокере (``core/tasks/broker.py::create_broker``).
Задачи транскрипции здесь без broker retry: удержание lock по сообщению в Redis и семантика шагов
обрабатывают временные сбои отдельно от очереди TaskIQ.
"""

from __future__ import annotations

import asyncio
from typing import Literal
from urllib.parse import urlparse

from livekit.protocol.egress import EgressStatus

import core.tracing.attributes as trace_attributes
from apps.sync.di import Di
from apps.sync.events import event_call_recording_failed, event_message_updated
from apps.sync.message_read_helpers import message_read_from_entity
from apps.sync.models.call import SyncCall
from apps.sync.models.meetings import CallRecordingRead, SyncCallRecording
from apps.sync.models.message import SyncMessage
from apps.sync.models.message_content import SyncMessageContent
from apps.sync.models.messages import (
    CallBoundaryContent,
    CallTranscriptContent,
    CallTranscriptEntry,
    MessageContentModel,
    MessageContentType,
    MessageCreate,
    MessageRead,
    TextPlainContent,
)
from apps.sync.realtime.operations import MessagesSendPayload
from apps.sync.realtime.task_names import (
    SYNC_AGGREGATE_CALL_TRANSCRIPT,
    SYNC_FINALIZE_RECORDING,
    SYNC_SPEECH_TO_CHAT_POLL,
    SYNC_TRANSCRIBE_AUDIO_MESSAGE,
    SYNC_TRANSCRIBE_VIDEO_MESSAGE,
)
from apps.sync.sender_display import guest_display_name_from_sender_id, sender_brief_for_message
from apps.sync.services.livekit_client import livekit_client
from apps.sync.services.recording_service import recording_object_key
from core.billing.service import BillingService
from core.clients.files_client import FilesClient
from core.config.models import CallsConfig, S3Config
from core.context import clear_context, get_context, set_context
from core.context.job_context import build_job_context
from core.events import publish_events
from core.files.create_spec import FileCreateSpec, FilePostCreate, FileSourceKind, FileSourceRef
from core.files.media.transcriber import MediaTranscriber
from core.files.models import (
    STT_FAILED_ERROR_CODE,
    AudioAttachmentContent,
    AudioTranscriptionStatus,
    VideoAttachmentContent,
)
from core.files.object_store.pool import client_for
from core.files.object_store.resolver import resolve_storage_id
from core.files.registry import default_retention_for_source
from core.files.service import FilesService
from core.logging import get_logger
from core.models.identity_models import Company, User
from core.tasks import enqueue, platform_task
from core.tracing.operation_span import traced_operation
from core.utils.time import utcnow

logger = get_logger(__name__)


async def _resolve_livekit_egress_result(
    *,
    room_name: str,
    timeout_seconds: float,
    billing_service: BillingService,
    calls: CallsConfig,
    expected_egress_id: str,
) -> tuple[str, str]:
    if not room_name or not expected_egress_id or timeout_seconds <= 0:
        raise ValueError("A room, egress ID and positive timeout are required.")
    client = livekit_client(calls, billing_service)
    async with asyncio.timeout(timeout_seconds):
        while True:
            job = await client.find_egress(room_name=room_name, egress_id=expected_egress_id)
            if job is not None:
                if job.status == EgressStatus.EGRESS_COMPLETE:
                    files = [result.location for result in job.file_results if result.location]
                    if len(files) != 1:
                        raise ValueError("Expected one completed recording file.")
                    return job.egress_id, files[0]
                if job.status not in (
                    EgressStatus.EGRESS_STARTING, EgressStatus.EGRESS_ACTIVE,
                    EgressStatus.EGRESS_ENDING,
                ):
                    raise RuntimeError("Recording pipeline failed.")
            await asyncio.sleep(calls.finalize_recording_egress_poll_interval_seconds)


async def _load_message_read(*, message_id: str) -> MessageRead:
    message_entity = await SyncMessage.by_message_id(message_id)
    if message_entity is None:
        raise ValueError(f"Message {message_id} not found.")
    contents = await SyncMessageContent.content_models_by_order_index_and_content_id_asc(message_id)
    sender = await sender_brief_for_message(message_entity.sender_user_id, resolve_user=True)
    return message_read_from_entity(m=message_entity, contents=contents, sender=sender)


def _is_speech_origin_text(block: MessageContentModel) -> bool:
    if block.type != MessageContentType.TEXT_PLAIN:
        return False
    if not isinstance(block.data, TextPlainContent):
        raise ValueError("text/plain: expected TextPlainContent.")
    return block.data.origin == "speech"


def _replace_audio_transcription(
    *,
    contents: list[MessageContentModel],
    status: AudioTranscriptionStatus,
    transcription_text: str | None,
    transcription_error: str | None,
) -> list[MessageContentModel]:
    transcript = (transcription_text or "").strip()
    include_speech_text = status == AudioTranscriptionStatus.DONE and transcript != ""
    replaced = False
    next_contents: list[MessageContentModel] = []
    for block in contents:
        if _is_speech_origin_text(block):
            continue
        if block.type != MessageContentType.FILE_AUDIO or replaced:
            next_contents.append(block)
            continue
        if not isinstance(block.data, AudioAttachmentContent):
            raise ValueError("file/audio: expected AudioAttachmentContent.")
        if include_speech_text:
            next_contents.append(
                MessageContentModel(
                    type=MessageContentType.TEXT_PLAIN,
                    data=TextPlainContent(body=transcript, mentions=None, origin="speech"),
                    order=0,
                )
            )
        next_contents.append(
            MessageContentModel(
                type=block.type,
                data=AudioAttachmentContent(
                    file_id=block.data.file_id,
                    original_name=block.data.original_name,
                    content_type=block.data.content_type,
                    file_size=block.data.file_size,
                    duration_ms=block.data.duration_ms,
                    waveform=block.data.waveform,
                    transcription_status=status,
                    transcription_text=transcription_text,
                    transcription_error=transcription_error,
                    source_speech_to_chat=block.data.source_speech_to_chat,
                ),
                order=0,
            )
        )
        replaced = True
    if not replaced:
        raise ValueError("Message does not contain file/audio.")
    return [
        MessageContentModel(type=block.type, data=block.data, order=index)
        for index, block in enumerate(next_contents)
    ]


def _extract_audio_info(contents: list[MessageContentModel]) -> AudioAttachmentContent:
    ordered = sorted(contents, key=lambda item: item.order)
    for block in ordered:
        if block.type != MessageContentType.FILE_AUDIO:
            continue
        if not isinstance(block.data, AudioAttachmentContent):
            raise ValueError("file/audio: expected AudioAttachmentContent.")
        return block.data
    raise ValueError("Message does not contain file/audio.")


def _replace_video_transcription(
    *,
    contents: list[MessageContentModel],
    status: AudioTranscriptionStatus,
    transcription_text: str | None,
    transcription_error: str | None,
) -> list[MessageContentModel]:
    replaced = False
    next_contents: list[MessageContentModel] = []
    for block in contents:
        if block.type != MessageContentType.FILE_VIDEO:
            next_contents.append(block)
            continue
        if replaced:
            next_contents.append(block)
            continue
        if not isinstance(block.data, VideoAttachmentContent):
            raise ValueError("file/video: expected VideoAttachmentContent.")
        next_contents.append(
            MessageContentModel(
                type=block.type,
                data=VideoAttachmentContent(
                    file_id=block.data.file_id,
                    original_name=block.data.original_name,
                    content_type=block.data.content_type,
                    file_size=block.data.file_size,
                    duration_ms=block.data.duration_ms,
                    transcription_status=status,
                    transcription_text=transcription_text,
                    transcription_error=transcription_error,
                ),
                order=block.order,
            )
        )
        replaced = True
    if not replaced:
        raise ValueError("Message does not contain file/video.")
    return next_contents


def _extract_video_info(contents: list[MessageContentModel]) -> VideoAttachmentContent:
    ordered = sorted(contents, key=lambda item: item.order)
    for block in ordered:
        if block.type != MessageContentType.FILE_VIDEO:
            continue
        if not isinstance(block.data, VideoAttachmentContent):
            raise ValueError("file/video: expected VideoAttachmentContent.")
        return block.data
    raise ValueError("Message does not contain file/video.")


async def _send_message_as_actor(
    di: Di,
    *,
    company_id: str,
    actor_user_id: str,
    payload: MessagesSendPayload,
    channel: str,
) -> MessageRead:
    """Публикация материала звонка в контексте участника через сервис сообщений."""
    company = await Company.get(company_id)
    if company is None:
        raise ValueError(f"company not found: {company_id}")
    user = await User.get(actor_user_id)
    if user is None:
        raise ValueError(f"actor user not found: {actor_user_id}")
    previous = get_context()
    _ = set_context(
        build_job_context(
            company=company,
            user=user,
            host="sync-worker.local",
            trace_id=f"{channel}:{payload.channel_id}",
            session_id=f"{channel}:{payload.channel_id}",
            channel=channel,
        )
    )
    try:
        return await di.message_service.send_from_service(
            active_company_id=company_id,
            user=user, channel_id=payload.channel_id, body=payload.body
        )
    finally:
        if previous is not None:
            _ = set_context(previous)
        else:
            clear_context()


async def _register_platform_file_record_for_call_recording(
    *,
    files_service: FilesService,
    raw_file_id: str,
    company_id: str,
    channel_id: str,
    call_id: str,
    recording_id: str,
    started_by_user_id: str,
    raw_original_name: str,
    storage_id: str,
    s3: S3Config,
) -> int:
    """
    GET /{segment}/api/v1/files/download/{id} на любом mount читает FileRepository (shared).
    Без записи здесь — 404 для плеера, скачивания и transcribe_video.
    """
    if not s3.enabled or s3.bucket_name == "":
        raise ValueError(
            "S3 is not configured: cannot register the meeting recording in FileRepository."
        )

    s3_key = recording_object_key(
        company_id=company_id,
        call_id=call_id,
        recording_id=recording_id,
    )
    s3_client = await client_for(await resolve_storage_id(storage_id))
    meta = await s3_client.get_object_metadata(s3_key)

    content_length = meta.content_length
    if content_length <= 0:
        raise ValueError(
            f"S3 head_object for meeting recording: invalid ContentLength: {content_length}"
        )
    content_type = meta.content_type.strip()
    if content_type == "":
        raise ValueError("S3 head_object for meeting recording: empty ContentType")

    previous = get_context()
    active = previous.active_company if previous is not None else None
    installed_context = active is None or active.company_id != company_id
    if installed_context:
        company = await Company.get(company_id)
        if company is None:
            raise ValueError(f"company not found: {company_id}")
        user = await User.get(started_by_user_id)
        if user is None:
            raise ValueError(f"actor user not found: {started_by_user_id}")
        _ = set_context(
            build_job_context(
                company=company,
                user=user,
                host="sync-worker.local",
                trace_id=f"sync_finalize_recording:{recording_id}",
                session_id=f"sync_finalize_recording:{recording_id}",
                channel="sync_finalize_recording",
            )
        )
    try:
        _ = await files_service.register_s3(
            FileCreateSpec(
                source_kind=FileSourceKind.SYNC_CALL_RECORDING,
                source_ref=FileSourceRef(
                    channel_id=channel_id,
                    call_id=call_id,
                    recording_id=recording_id,
                ),
                retention=default_retention_for_source(FileSourceKind.SYNC_CALL_RECORDING),
                post_create=FilePostCreate(is_public=False),
            ),
            s3_key=s3_key,
            storage_id=storage_id,
            original_name=raw_original_name,
            content_type=content_type,
            file_size=content_length,
            existing_file_id=raw_file_id,
        )
    finally:
        if installed_context:
            if previous is not None:
                _ = set_context(previous)
            else:
                clear_context()
    return content_length


async def _update_call_message(
    di: Di, call: SyncCall, message_id: str, contents: list[MessageContentModel],
) -> None:
    await SyncMessage.replace_contents(message_id, contents, utcnow())
    read = await _load_message_read(message_id=message_id)
    recipients = await di.channel_access_service.list_member_user_ids(call.channel_id)
    await publish_events([event_message_updated(
        read, company_id=call.company_id, recipient_user_ids=recipients
    )])


async def _publish_recording_ready(di: Di, call: SyncCall) -> None:
    if call.status != "ended":
        return
    for message in reversed(await SyncMessage.list_root_lane_by_call_sent_at_and_message_id_asc(
        channel_id=call.channel_id, call_id=call.call_id
    )):
        contents = await SyncMessageContent.content_models_by_order_index_and_content_id_asc(
            message.message_id
        )
        for block in contents:
            if isinstance(block.data, CallBoundaryContent) and block.data.phase == "ended":
                if not block.data.has_recording:
                    block.data.has_recording = True
                    await _update_call_message(di, call, message.message_id, contents)
                return


@platform_task(SYNC_FINALIZE_RECORDING)
async def sync_finalize_recording_task(
    recording_id: str, company_id: str, actor_user_id: str, *, di: Di
) -> None:
    async with di.call_sessions.serialize("sync:finalize", recording_id):
        await _finalize_recording(recording_id, company_id, actor_user_id, di)


async def _finalize_recording(recording_id: str, company_id: str, actor_user_id: str, di: Di) -> None:
    logger.info(
        "sync.sync_finalize_recording_task",
        recording_id=recording_id,
        company_id=company_id,
        actor=actor_user_id,
    )
    recording = await SyncCallRecording.get(recording_id)
    if recording is None or recording.company_id != company_id:
        raise ValueError(f"Recording {recording_id} not found.")
    if recording.status == "uploaded" and recording.raw_file_id:
        async with di.call_sessions.call(recording.call_id) as fresh:
            await _publish_recording_ready(di, fresh)
        return
    if recording.status != "finalizing":
        raise ValueError("Only stopped recordings can be finalized.")
    call = await SyncCall.require_call(recording.call_id)
    if call.company_id != company_id or call.channel_id != recording.channel_id:
        raise ValueError("Recording does not belong to this call.")
    company_id = call.company_id
    if call.livekit_room_name is None:
        raise ValueError(f"Call {call.call_id} has no livekit_room_name.")
    if recording.started_by_user_id is None or recording.started_by_user_id == "":
        raise ValueError("Recording has no started_by_user_id.")

    async with traced_operation(
        "sync.calls.finalize_recording",
        event_type="sync.calls",
        operation_category="livekit_egress",
        resource_type="sync_call_recording",
        resource_id=recording_id,
        extra_attributes={
            trace_attributes.ATTR_TENANT_COMPANY_ID: company_id,
            trace_attributes.ATTR_USER_ID: recording.started_by_user_id,
            trace_attributes.ATTR_CALL_ID: recording.call_id,
            trace_attributes.ATTR_CHANNEL_ID: recording.channel_id,
            trace_attributes.ATTR_LIVEKIT_ROOM: call.livekit_room_name or "",
        },
    ) as finalize_span:
        try:
            recordings = di.call_recording_service
            raw_file_id = recording.raw_file_id or recording.recording_id
            egress_timeout_seconds = recordings.calls.finalize_recording_egress_wait_timeout_seconds
            if recording.provider_job_id is None or recording.provider_job_id == "":
                raise ValueError(
                    f"Recording {recording.recording_id} has no provider_job_id to look up the egress result."
                )
            provider_job_id, raw_storage_url = await _resolve_livekit_egress_result(
                room_name=call.livekit_room_name,
                timeout_seconds=egress_timeout_seconds,
                billing_service=di.billing_service,
                calls=recordings.calls,
                expected_egress_id=recording.provider_job_id,
            )
            finalize_span.set_attribute(trace_attributes.ATTR_LIVEKIT_EGRESS_ID, provider_job_id)
            logger.info(
                "sync.sync_finalize_recording_task",
                recording_id=recording.recording_id,
                egress_id=provider_job_id,
            )
            parsed_storage_url = urlparse(raw_storage_url)
            raw_original_name = parsed_storage_url.path.rsplit("/", 1)[-1]
            if raw_original_name != f"{recording_id}.mp4":
                raise ValueError("Missing egress file name")
            recording_file_size = await _register_platform_file_record_for_call_recording(
                files_service=di.files_service,
                raw_file_id=raw_file_id,
                company_id=company_id,
                channel_id=call.channel_id,
                call_id=recording.call_id,
                recording_id=recording.recording_id,
                started_by_user_id=recording.started_by_user_id,
                raw_original_name=raw_original_name,
                storage_id=recording.storage_id,
                s3=di.call_recording_service.s3,
            )
            video_body = MessageCreate(
                thread_id=None,
                parent_message_id=None,
                contents=[
                    MessageContentModel(
                        type=MessageContentType.FILE_VIDEO,
                        data=VideoAttachmentContent(
                            file_id=raw_file_id,
                            original_name=raw_original_name,
                            content_type="video/mp4",
                            file_size=recording_file_size,
                            duration_ms=None,
                            transcription_status=AudioTranscriptionStatus.IDLE,
                            transcription_text=None,
                            transcription_error=None,
                        ),
                        order=0,
                    )
                ],
                mentioned_user_ids=None,
                call_id=recording.call_id,
            )
            send_payload = MessagesSendPayload(channel_id=recording.channel_id, body=video_body)
            for existing in await SyncMessage.list_root_lane_by_call_sent_at_and_message_id_asc(
                channel_id=recording.channel_id, call_id=recording.call_id,
            ):
                blocks = await SyncMessageContent.content_models_by_order_index_and_content_id_asc(existing.message_id)
                if any(isinstance(block.data, VideoAttachmentContent) and block.data.file_id == raw_file_id
                       for block in blocks):
                    break
            else:
                _ = await _send_message_as_actor(
                    di,
                    company_id=company_id,
                    actor_user_id=recording.started_by_user_id,
                    payload=send_payload,
                    channel="sync_finalize_recording",
                )
            await SyncCallRecording.mark_call_recording_status(
                recording.recording_id,
                status="uploaded",
                provider_job_id=provider_job_id,
                raw_file_id=raw_file_id,
            )

            logger.info(
                "sync.sync_finalize_recording_task",
                recording_id=recording.recording_id,
                channel_id=recording.channel_id,
            )
        except Exception as exc:
            logger.error(
                "sync.sync_finalize_recording_task",
                recording_id=recording_id,
                error=type(exc).__name__,
            )
            await SyncCallRecording.mark_call_recording_status(
                recording.recording_id,
                status="failed",
                error="recording_finalize_failed",
            )
            failed_row = await SyncCallRecording.get(recording_id)
            if failed_row is not None:
                failed_read = CallRecordingRead.model_validate(failed_row.model_dump())
                fail_recipients = await di.channel_access_service.list_member_user_ids(
                    failed_read.channel_id
                )
                await publish_events(
                    [
                        event_call_recording_failed(
                            failed_read,
                            company_id=company_id,
                            recipient_user_ids=fail_recipients,
                        ),
                    ],
                )
            raise

    async with di.call_sessions.call(call.call_id) as fresh:
        await _publish_recording_ready(di, fresh)


async def transcribe_audio_message_core(
    *,
    channel_id: str,
    message_id: str,
    company_id: str,
    actor_user_id: str,
    di: Di,
) -> None:
    if channel_id == "":
        raise ValueError("channel_id is required.")
    if message_id == "":
        raise ValueError("message_id is required.")
    if company_id == "":
        raise ValueError("company_id is required.")
    if actor_user_id == "":
        raise ValueError("actor_user_id is required.")

    source_message = await SyncMessage.by_message_id(message_id)
    if source_message is None:
        raise ValueError(f"Message {message_id} not found.")
    if source_message.channel_id != channel_id:
        raise ValueError("Message does not belong to the given channel.")
    if source_message.deleted_at is not None:
        raise ValueError("Cannot transcribe a deleted message.")

    source_contents = await SyncMessageContent.content_models_by_order_index_and_content_id_asc(
        message_id
    )
    audio_info = _extract_audio_info(source_contents)
    if audio_info.file_id == "":
        raise ValueError("file/audio.file_id is required.")
    if audio_info.original_name == "":
        raise ValueError("file/audio.original_name is required.")
    if audio_info.content_type == "":
        raise ValueError("file/audio.content_type is required.")

    transcription = di.audio_transcription
    token = await transcription.try_lock(company_id, message_id)
    if token is None:
        logger.info("sync.transcribe_audio", message_id=message_id)
        return
    try:
        try:
            async with traced_operation(
                "sync.stt.transcribe_audio_message",
                event_type="sync.stt",
                operation_category="stt",
                resource_type="sync_message",
                resource_id=message_id,
                extra_attributes={
                    trace_attributes.ATTR_TENANT_COMPANY_ID: company_id,
                    trace_attributes.ATTR_USER_ID: actor_user_id,
                    trace_attributes.ATTR_CHANNEL_ID: channel_id,
                },
            ) as stt_span:
                audio_bytes = await FilesClient(di.service_client, service="sync").get_bytes(
                    audio_info.file_id
                )
                if not audio_bytes:
                    raise ValueError("Audio message file is empty.")
                audio_len = len(audio_bytes)
                stt_span.set_attribute(trace_attributes.ATTR_STT_AUDIO_BYTES, audio_len)

                transcript = await MediaTranscriber(company_id=company_id).transcribe_audio(
                    audio_bytes=audio_bytes,
                    file_name=audio_info.original_name,
                    content_type=audio_info.content_type,
                    language=transcription.default_language,
                )
                stt_span.set_attribute(trace_attributes.ATTR_STT_PROVIDER, transcript.provider)
                # Пустой text — нет речи в аудио; статус DONE, UI показывает no_speech.
                done_contents = _replace_audio_transcription(
                    contents=source_contents,
                    status=AudioTranscriptionStatus.DONE,
                    transcription_text=transcript.text.strip(),
                    transcription_error=None,
                )
                await SyncMessage.replace_contents(
                    message_id=message_id,
                    contents=done_contents,
                    edited_at=utcnow(),
                )
                done_message = await _load_message_read(message_id=message_id)
                done_recipients = await di.channel_access_service.list_member_user_ids(channel_id)
                await publish_events(
                    [
                        event_message_updated(
                            done_message,
                            company_id=company_id,
                            recipient_user_ids=done_recipients,
                        ),
                    ],
                )
        except Exception as exc:
            failed_contents = _replace_audio_transcription(
                contents=source_contents,
                status=AudioTranscriptionStatus.FAILED,
                transcription_text=None,
                transcription_error=STT_FAILED_ERROR_CODE,
            )
            await SyncMessage.replace_contents(
                message_id=message_id,
                contents=failed_contents,
                edited_at=utcnow(),
            )
            failed_message = await _load_message_read(message_id=message_id)
            fail_audio_recipients = await di.channel_access_service.list_member_user_ids(channel_id)
            await publish_events(
                [
                    event_message_updated(
                        failed_message,
                        company_id=company_id,
                        recipient_user_ids=fail_audio_recipients,
                    ),
                ],
            )
            logger.warning(
                "sync.channel_id.message_id.error",
                channel_id=channel_id,
                message_id=message_id,
                error=type(exc).__name__,
            )
    finally:
        await transcription.release(company_id, message_id, token)


@platform_task(SYNC_TRANSCRIBE_AUDIO_MESSAGE)
async def sync_transcribe_audio_message_task(
    *,
    channel_id: str,
    message_id: str,
    company_id: str,
    actor_user_id: str,
    di: Di,
) -> None:
    await transcribe_audio_message_core(
        channel_id=channel_id,
        message_id=message_id,
        company_id=company_id,
        actor_user_id=actor_user_id,
        di=di,
    )


async def transcribe_video_message_core(
    *,
    channel_id: str,
    message_id: str,
    company_id: str,
    actor_user_id: str,
    di: Di,
) -> None:
    source_message = await SyncMessage.by_message_id(message_id)
    if source_message is None:
        raise ValueError(f"Message {message_id} not found.")
    if source_message.channel_id != channel_id:
        raise ValueError("Message does not belong to the given channel.")
    if source_message.deleted_at is not None:
        raise ValueError("Cannot transcribe a deleted message.")

    source_contents = await SyncMessageContent.content_models_by_order_index_and_content_id_asc(
        message_id
    )
    video_info = _extract_video_info(source_contents)
    if video_info.file_id == "":
        raise ValueError("file/video.file_id is required.")
    if video_info.original_name == "":
        raise ValueError("file/video.original_name is required.")

    try:
        async with traced_operation(
            "sync.stt.transcribe_video_message",
            event_type="sync.stt",
            operation_category="stt",
            resource_type="sync_message",
            resource_id=message_id,
            extra_attributes={
                trace_attributes.ATTR_TENANT_COMPANY_ID: company_id,
                trace_attributes.ATTR_USER_ID: actor_user_id,
                trace_attributes.ATTR_CHANNEL_ID: channel_id,
            },
        ) as video_stt_span:
            video_bytes = await FilesClient(di.service_client, service="sync").get_bytes(
                video_info.file_id
            )
            if not video_bytes:
                raise ValueError("Video message file is empty.")
            video_stt_span.set_attribute(trace_attributes.ATTR_STT_AUDIO_BYTES, len(video_bytes))

            transcript = await MediaTranscriber(company_id=company_id).transcribe_video(
                video_bytes=video_bytes,
                file_name=video_info.original_name,
                language=di.audio_transcription.default_language,
            )
            video_stt_span.set_attribute(trace_attributes.ATTR_STT_PROVIDER, transcript.provider)
            # Пустой text — нет речи; статус DONE, UI показывает no_speech.
            done_contents = _replace_video_transcription(
                contents=source_contents,
                status=AudioTranscriptionStatus.DONE,
                transcription_text=transcript.text.strip(),
                transcription_error=None,
            )
            await SyncMessage.replace_contents(
                message_id=message_id,
                contents=done_contents,
                edited_at=utcnow(),
            )
            done_message = await _load_message_read(message_id=message_id)
            done_video_recipients = await di.channel_access_service.list_member_user_ids(channel_id)
            await publish_events(
                [
                    event_message_updated(
                        done_message,
                        company_id=company_id,
                        recipient_user_ids=done_video_recipients,
                    ),
                ],
            )
    except Exception as exc:
        failed_contents = _replace_video_transcription(
            contents=source_contents,
            status=AudioTranscriptionStatus.FAILED,
            transcription_text=None,
            transcription_error=STT_FAILED_ERROR_CODE,
        )
        await SyncMessage.replace_contents(
            message_id=message_id,
            contents=failed_contents,
            edited_at=utcnow(),
        )
        failed_message = await _load_message_read(message_id=message_id)
        fail_video_recipients = await di.channel_access_service.list_member_user_ids(channel_id)
        await publish_events(
            [
                event_message_updated(
                    failed_message,
                    company_id=company_id,
                    recipient_user_ids=fail_video_recipients,
                ),
            ],
        )
        logger.warning(
            "sync.channel_id.message_id.error",
            channel_id=channel_id,
            message_id=message_id,
            error=type(exc).__name__,
        )


@platform_task(SYNC_TRANSCRIBE_VIDEO_MESSAGE)
async def sync_transcribe_video_message_task(
    *,
    channel_id: str,
    message_id: str,
    company_id: str,
    actor_user_id: str,
    di: Di,
) -> None:
    await transcribe_video_message_core(
        channel_id=channel_id,
        message_id=message_id,
        company_id=company_id,
        actor_user_id=actor_user_id,
        di=di,
    )


def _meeting_source(
    blocks: list[MessageContentModel], recordings: set[str]
) -> Literal["microphone", "recording"] | None:
    for block in blocks:
        if isinstance(block.data, AudioAttachmentContent) and block.data.source_speech_to_chat:
            return "microphone"
        if isinstance(block.data, VideoAttachmentContent) and block.data.file_id in recordings:
            return "recording"
    return None


def _transcript_text(contents: list[MessageContentModel]) -> str:
    """Реплики берём с вложений. Текст с origin=speech — их проекция в ленту."""
    parts: list[str] = []
    for block in sorted(contents, key=lambda item: item.order):
        data = block.data
        if isinstance(data, (AudioAttachmentContent, VideoAttachmentContent)):
            text = (data.transcription_text or "").strip()
            if data.transcription_status == AudioTranscriptionStatus.DONE and text:
                parts.append(text)
    return " ".join(parts)


@platform_task(SYNC_AGGREGATE_CALL_TRANSCRIPT)
async def sync_aggregate_call_transcript_task(
    *,
    channel_id: str,
    call_id: str,
    company_id: str,
    actor_user_id: str,
    di: Di,
) -> None:
    if channel_id == "" or call_id == "" or company_id == "" or actor_user_id == "":
        raise ValueError("channel_id, call_id, company_id, and actor_user_id are required.")

    call = await SyncCall.require_call(call_id)
    if call.channel_id != channel_id or call.company_id != company_id:
        raise ValueError("Invalid call scope.")
    async with di.call_sessions.serialize("sync:transcript", call_id), traced_operation(
        "sync.calls.aggregate_transcript",
        event_type="sync.calls",
        operation_category="sync_command",
        resource_type="sync_call",
        resource_id=call_id,
        extra_attributes={
            trace_attributes.ATTR_TENANT_COMPANY_ID: company_id,
            trace_attributes.ATTR_USER_ID: actor_user_id,
            trace_attributes.ATTR_CHANNEL_ID: channel_id,
            trace_attributes.ATTR_CALL_ID: call_id,
        },
    ) as aggregate_span:
        rows = await SyncMessage.list_root_lane_by_call_sent_at_and_message_id_asc(
            channel_id=channel_id,
            call_id=call_id,
        )
        meeting_files = {
            recording.raw_file_id for recording in await SyncCallRecording.list_by_created_at_desc_for_call(call_id)
            if recording.raw_file_id and recording.status == "uploaded"
        }
        aggregate_span.set_attribute("platform.sync.call_aggregate_lane_count", len(rows))
        # No shared media timeline exists. Never concatenate the composite with its microphone tracks.
        sources: dict[str, list[MessageContentModel]] = {}
        for m in rows:
            sources[m.message_id] = await SyncMessageContent.content_models_by_order_index_and_content_id_asc(
                m.message_id
            )
        prefer_mics = any(_meeting_source(blocks, meeting_files) == "microphone" for blocks in sources.values())
        mixed = prefer_mics and any(_meeting_source(blocks, meeting_files) == "recording" for blocks in sources.values())
        for m in rows:
            contents = sources[m.message_id]
            if prefer_mics and _meeting_source(contents, meeting_files) == "recording":
                continue
            if any(c.type == MessageContentType.FILE_AUDIO for c in contents):
                audio = _extract_audio_info(contents)
                if audio.transcription_status != AudioTranscriptionStatus.DONE:
                    await transcribe_audio_message_core(
                        channel_id=channel_id,
                        message_id=m.message_id,
                        company_id=company_id,
                        actor_user_id=actor_user_id,
                        di=di,
                    )
            if any(c.type == MessageContentType.FILE_VIDEO for c in contents):
                video = _extract_video_info(
                    await SyncMessageContent.content_models_by_order_index_and_content_id_asc(
                        m.message_id
                    )
                )
                if video.transcription_status != AudioTranscriptionStatus.DONE:
                    await transcribe_video_message_core(
                        channel_id=channel_id,
                        message_id=m.message_id,
                        company_id=company_id,
                        actor_user_id=actor_user_id,
                        di=di,
                    )

        transcript_entries: list[CallTranscriptEntry] = []
        aggregate_id: str | None = None
        previous_contents: list[MessageContentModel] = []
        fresh_rows = await SyncMessage.list_root_lane_by_call_sent_at_and_message_id_asc(
            channel_id=channel_id,
            call_id=call_id,
        )
        for m in fresh_rows:
            contents = await SyncMessageContent.content_models_by_order_index_and_content_id_asc(
                m.message_id
            )
            if any(isinstance(block.data, CallTranscriptContent) for block in contents):
                aggregate_id = m.message_id
                previous_contents = contents
                continue
            source = _meeting_source(contents, meeting_files)
            if source == "recording" and prefer_mics:
                continue
            if source == "microphone" and not prefer_mics:
                # A segment that arrived during aggregation belongs to the next snapshot.
                continue
            body = _transcript_text(contents)
            if not body:
                continue
            if source == "recording":
                transcript_entries.append(CallTranscriptEntry(
                    user_id=None, display_name="", timestamp=m.sent_at, text=body,
                ))
                continue
            sender = await sender_brief_for_message(m.sender_user_id, resolve_user=True)
            is_guest = guest_display_name_from_sender_id(m.sender_user_id) is not None
            transcript_entries.append(
                CallTranscriptEntry(
                    user_id=m.sender_user_id,
                    display_name=sender.display_name,
                    avatar_url=sender.avatar_url,
                    is_guest=is_guest,
                    timestamp=m.sent_at,
                    text=body,
                )
            )

        content_blocks = [
            MessageContentModel(
                type=MessageContentType.CALL_TRANSCRIPT,
                data=CallTranscriptContent(call_id=call_id, entries=transcript_entries, coverage_uncertain=mixed),
                order=0,
            ),
        ]

        if aggregate_id is not None:
            if previous_contents != content_blocks:
                await _update_call_message(di, call, aggregate_id, content_blocks)
            return
        agg_body = MessageCreate(
            thread_id=None,
            parent_message_id=None,
            contents=content_blocks,
            mentioned_user_ids=None,
            call_id=call_id,
        )
        send_payload = MessagesSendPayload(channel_id=channel_id, body=agg_body)
        _ = await _send_message_as_actor(
            di,
            company_id=company_id,
            actor_user_id=actor_user_id,
            payload=send_payload,
            channel="sync_aggregate_call_transcript",
        )


@platform_task(SYNC_SPEECH_TO_CHAT_POLL)
async def sync_speech_to_chat_poll_task(
    *,
    call_id: str,
    company_id: str,
    is_continuation: bool = False,
    delay_override_seconds: float | None = None,
    di: Di,
) -> None:
    """Первый kiq (после invite) ждёт POLL_INITIAL; следующие тики — POLL_INTERVAL.

    delay_override_seconds — если lock poll занят, следующий тик с backoff из конфига.
    """
    if delay_override_seconds is not None:
        await asyncio.sleep(delay_override_seconds)
    else:
        await asyncio.sleep(
            di.speech_to_chat_poll.poll_sleep_seconds(is_continuation=is_continuation)
        )
    call_row = await SyncCall.require_call(call_id)
    poll_user_id = call_row.created_by_user_id

    async with traced_operation(
        "sync.speech_to_chat.poll_cycle",
        event_type="sync.speech_to_chat",
        operation_category="sync_command",
        resource_type="sync_call",
        resource_id=call_id,
        extra_attributes={
            trace_attributes.ATTR_TENANT_COMPANY_ID: company_id,
            trace_attributes.ATTR_USER_ID: poll_user_id,
            trace_attributes.ATTR_CALL_ID: call_id,
        },
    ):
        outcome = await di.speech_to_chat_poll.run_cycle(call_id=call_id, company_id=company_id)
    if outcome.schedule_next:
        next_delay = (
            di.speech_to_chat_poll.lock_busy_retry_seconds()
            if outcome.next_delay == "lock_busy"
            else None
        )
        _ = await enqueue(
            SYNC_SPEECH_TO_CHAT_POLL,
            call_id=call_id,
            company_id=company_id,
            is_continuation=True,
            delay_override_seconds=next_delay,
            background_kind="sync_call",
        )
