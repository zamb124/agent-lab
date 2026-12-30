"""DI процесса sync: чат, звонки и Git-ссылки."""

from typing import Annotated

from apps.sync.realtime.speech_to_chat_workflow import SpeechToChatPoll
from apps.sync.services.audio_transcription import SyncAudioTranscription
from apps.sync.services.call_employee_service import CallEmployeeService
from apps.sync.services.call_link_service import SyncCallLinkService
from apps.sync.services.call_service import SyncCallService
from apps.sync.services.call_sessions import CallSessions
from apps.sync.services.channel_invite_service import ChannelInviteService
from apps.sync.services.channel_service import SyncChannelService
from apps.sync.services.file_tenant import sync_file_tenant_resolver
from apps.sync.services.git_service import SyncGitService
from apps.sync.services.message_service import SyncMessageService
from apps.sync.services.recording_service import SyncCallRecordingService
from apps.sync.services.support_channel_service import SupportChannelService
from apps.sync.services.support_registration import SupportRegistration
from apps.sync.services.sync_channel_access_service import SyncChannelAccessService
from apps.sync.services.thread_service import SyncThreadService
from core.authz.service import AuthzService
from core.billing.service import BillingService
from core.clients.documents_client import DocumentsClient
from core.clients.rag_client import RagClient
from core.clients.redis_client import RedisClient
from core.config.base import BaseSettings
from core.config.models import (
    CallsConfig,
    FilesConfig,
    S3Config,
    SandboxGuestConfig,
    SpeechProvidersConfig,
)
from core.di import http_di, recipe, task_di
from core.di.kit import ProcessIdentity
from core.di.platform import PlatformDi
from core.documents.tree_service import DocumentTreeService
from core.files.chunked_upload import ChunkedUploadService
from core.files.hooks import rag_index_hook
from core.files.service import FilesService
from core.worktracker.di import work_queue_access


@recipe
def speech_to_chat_poll(
    redis_client: RedisClient,
    calls: CallsConfig,
    s3: S3Config,
    files_service: FilesService,
    message_service: SyncMessageService,
    billing_service: BillingService,
) -> SpeechToChatPoll:
    return SpeechToChatPoll(
        redis_client,
        calls,
        s3,
        files_service,
        message_service,
        billing_service,
    )


@recipe
def audio_transcription(
    redis_client: RedisClient,
    voice: SpeechProvidersConfig,
    settings: BaseSettings,
) -> SyncAudioTranscription:
    return SyncAudioTranscription(
        redis_client,
        settings.transcribe_audio_redis_lock_ttl_seconds,
        voice.stt.default_language,
    )


@recipe
def call_recording_service(
    sessions: CallSessions,
    authz: AuthzService,
    channel_access: SyncChannelAccessService,
    billing_service: BillingService,
    calls: CallsConfig,
    s3: S3Config,
    settings: BaseSettings,
) -> SyncCallRecordingService:
    return SyncCallRecordingService(
        authz,
        sessions,
        channel_access,
        billing_service,
        calls,
        s3,
        settings.recording_max_duration_seconds,
    )


@recipe
def chunked_upload_service(
    identity: ProcessIdentity,
    document_tree_service: DocumentTreeService,
    redis_client: RedisClient,
    files: FilesConfig,
    s3: S3Config,
    authz: AuthzService,
    rag_client: RagClient,
    documents_client: DocumentsClient,
    sandbox_guest: SandboxGuestConfig,
) -> ChunkedUploadService:
    """Override platform recipe: tenant файла derive из канала sync."""
    return ChunkedUploadService(
        tree=document_tree_service,
        redis_client=redis_client,
        upload_session_ttl_seconds=files.upload_session_ttl_seconds,
        max_upload_bytes=files.max_upload_bytes,
        chunk_size_bytes=files.chunk_size_bytes,
        s3_enabled=s3.enabled,
        s3_bucket_name=s3.bucket_name,
        rag_index_hook=rag_index_hook(rag_client),
        files_route_segment=identity.files_route_segment,
        documents_client=documents_client,
        max_source_bytes=sandbox_guest.max_source_bytes,
        tenant_resolver=sync_file_tenant_resolver(authz),
    )


class SyncDi(
    PlatformDi,
    recipes=(
        work_queue_access,
        speech_to_chat_poll,
        audio_transcription,
        call_recording_service,
        chunked_upload_service,
    ),
):
    speech_to_chat_poll: SpeechToChatPoll
    audio_transcription: SyncAudioTranscription
    channel_access_service: SyncChannelAccessService
    channel_invite_service: ChannelInviteService
    call_recording_service: SyncCallRecordingService
    call_link_service: SyncCallLinkService
    call_sessions: CallSessions
    call_service: SyncCallService
    call_employee_service: CallEmployeeService
    channel_service: SyncChannelService
    git_service: SyncGitService
    message_service: SyncMessageService
    support_channel_service: SupportChannelService
    support_registration: SupportRegistration
    thread_service: SyncThreadService


Di = Annotated[SyncDi, http_di(SyncDi), task_di(SyncDi)]
