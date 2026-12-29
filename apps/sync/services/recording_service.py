"""Сценарий записи звонка Sync в LiveKit egress и S3."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from urllib.parse import urlparse
from uuid import UUID, uuid4

from livekit.api.twirp_client import TwirpError, TwirpErrorCode
from livekit.protocol.egress import EgressStatus

from apps.sync.events import event_call_recording_started, event_call_recording_stopped
from apps.sync.models.call import SyncCall
from apps.sync.models.meetings import CallRecordingRead, SyncCallRecording
from apps.sync.realtime.handlers import channel_recipient_user_ids
from apps.sync.realtime.livekit_sdk_boundary import read_livekit_egress_id
from apps.sync.realtime.task_names import SYNC_FINALIZE_RECORDING
from apps.sync.services.call_sessions import CallSessions, require_sfu
from apps.sync.services.channel_scope import require_channel_scope
from apps.sync.services.livekit_client import livekit_client
from apps.sync.services.livekit_usage_spans import trace_livekit_egress_composite_usage
from apps.sync.services.sync_channel_access_service import SyncChannelAccessService
from core.authz.service import AuthzService
from core.billing.service import BillingService
from core.config.models import CallsConfig, S3Config
from core.events import publish_events
from core.files.create_spec import FileSourceKind
from core.files.object_store.gate import FileGate
from core.logging import get_logger
from core.tasks import enqueue
from core.utils.time import format_instant, utcnow, utcnow_iso
from core.websocket import WsCommandError

logger = get_logger(__name__)


def recording_object_key(*, company_id: str, call_id: str, recording_id: str) -> str:
    return f"sync-recordings/{company_id}/{call_id}/{recording_id}.mp4"


def normalize_s3_egress_endpoint(endpoint_url: str | None) -> str | None:
    if endpoint_url is None:
        return None
    trimmed = endpoint_url.strip()
    if trimmed == "":
        return None
    parsed = urlparse(trimmed)
    if parsed.scheme == "":
        return trimmed
    if parsed.netloc == "":
        raise ValueError(f"Invalid endpoint_url for S3 egress: {endpoint_url}")
    hostname = parsed.hostname
    if hostname is None or hostname == "":
        raise ValueError(f"Invalid hostname in endpoint_url for S3 egress: {endpoint_url}")
    if hostname == "localhost" or hostname == "127.0.0.1":
        hostname = "host.docker.internal"
    if parsed.port is None:
        netloc = hostname
    else:
        netloc = f"{hostname}:{parsed.port}"
    return f"{parsed.scheme}://{netloc}"


async def enqueue_finalization(recording: SyncCallRecording) -> None:
    if not recording.started_by_user_id or recording.status != "finalizing":
        raise ValueError("Only stopped recordings with a verified initiator may be published.")
    _ = await enqueue(
        SYNC_FINALIZE_RECORDING,
        recording_id=recording.recording_id,
        company_id=recording.company_id,
        actor_user_id=recording.started_by_user_id,
        background_kind="sync_call",
    )


async def stop_and_finalize_recording(
    *,
    call: SyncCall,
    recording: SyncCallRecording,
    company_id: str,
    actor_user_id: str,
    billing_service: BillingService,
    calls: CallsConfig,
    recording_max_duration_seconds: float,
) -> CallRecordingRead:
    if recording.provider_job_id is None or recording.provider_job_id == "":
        raise ValueError(
            f"Recording {recording.recording_id} has no provider_job_id; cannot stop egress."
        )
    if recording_max_duration_seconds <= 0:
        raise ValueError("recording_max_duration_seconds must be greater than 0.")
    if recording.started_at is not None:
        max_end_at = recording.started_at + timedelta(seconds=recording_max_duration_seconds)
        logger.info(
            "call.recording.stop",
            call_id=call.call_id,
            recording_id=recording.recording_id,
            started_at=format_instant(recording.started_at),
            max_end_at=format_instant(max_end_at),
            now=utcnow_iso(),
        )
    livekit = livekit_client(calls, billing_service)
    logger.info(
        "call.recording.stop",
        call_id=call.call_id,
        recording_id=recording.recording_id,
        egress_id=recording.provider_job_id,
    )
    try:
        _ = await livekit.stop_egress(
            room_name=call.livekit_room_name,
            egress_id=recording.provider_job_id,
            company_id=company_id,
            user_id=actor_user_id,
        )
    except TwirpError as exc:
        if exc.code in (TwirpErrorCode.NOT_FOUND, TwirpErrorCode.FAILED_PRECONDITION):
            logger.warning(
                "call.recording.stop",
                call_id=call.call_id,
                recording_id=recording.recording_id,
                egress_id=recording.provider_job_id,
                code=exc.code,
                message=str(exc),
            )
        else:
            raise
    await SyncCallRecording.mark_call_recording_status(
        recording.recording_id,
        status="finalizing",
        ended_at=utcnow(),
    )
    if call.livekit_room_name:
        try:
            await livekit.set_room_status(call.livekit_room_name, call.created_by_user_id, None)
        except Exception:
            # Finalization must still run once egress has stopped. Reconciliation repairs active rooms.
            logger.exception("sync.room.recording_status_not_delivered", call_id=call.call_id)
    updated_recording = await SyncCallRecording.get(recording.recording_id)
    if updated_recording is None:
        raise RuntimeError("Recording disappeared after update.")
    if call.livekit_room_name is not None and call.livekit_room_name != "":
        if recording.started_by_user_id is None:
            raise RuntimeError("Recording started_by_user_id is required for egress billing trace")
        await trace_livekit_egress_composite_usage(
            company_id=company_id,
            user_id=recording.started_by_user_id,
            call_id=call.call_id,
            recording_id=updated_recording.recording_id,
            livekit_room_name=call.livekit_room_name,
            egress_id=recording.provider_job_id,
            started_at=recording.started_at,
            ended_at=updated_recording.ended_at,
        )
    await enqueue_finalization(updated_recording)
    return CallRecordingRead.model_validate(updated_recording.model_dump())


class SyncCallRecordingService:
    """Старт и останов записи звонка."""

    def __init__(
        self,
        authz: AuthzService,
        sessions: CallSessions,
        channel_access: SyncChannelAccessService,
        billing_service: BillingService,
        calls: CallsConfig,
        s3: S3Config,
        recording_max_duration_seconds: float,
    ) -> None:
        self._authz: AuthzService = authz
        self._sessions: CallSessions = sessions
        self._channel_access: SyncChannelAccessService = channel_access
        self._billing_service: BillingService = billing_service
        self.calls: CallsConfig = calls
        self.s3: S3Config = s3
        self.recording_max_duration_seconds: float = recording_max_duration_seconds

    async def recover_start(self, call: SyncCall, row: SyncCallRecording) -> None:
        """Caller holds the channel lock. A lost StartEgress response must never start another job."""
        if row.status != "requested" or not call.livekit_room_name:
            return
        if not row.provider_job_id:
            key = recording_object_key(
                company_id=call.company_id, call_id=call.call_id, recording_id=row.recording_id,
            )
            client = livekit_client(self.calls, self._billing_service)
            jobs = await client.list_egress(room_name=call.livekit_room_name)
            matches = [
                job.egress_id for job in jobs if job.room_name == call.livekit_room_name
                and any(out.file.filepath == key for out in job.egress.outputs)
            ]
            if not matches:
                await SyncCallRecording.mark_call_recording_status(
                    row.recording_id, status="failed", error="recording_start_unconfirmed", ended_at=utcnow(),
                )
                return
            [row.provider_job_id] = matches
            _ = await row.save(using="sync")
        if not row.started_by_user_id:
            raise ValueError("Missing recording initiator.")
        _ = await self.stop_if_started_by_actor(
            call=call, company_id=call.company_id, actor_user_id=row.started_by_user_id,
        )

    async def stop_if_started_by_actor(
        self,
        *,
        call: SyncCall,
        company_id: str,
        actor_user_id: str,
    ) -> CallRecordingRead | None:
        active = await SyncCallRecording.active_for_call(call.call_id)
        if active is None or active.started_by_user_id != actor_user_id:
            return None
        if active.status == "requested" and not active.provider_job_id:
            await self.recover_start(call, active)
            return None
        return await stop_and_finalize_recording(
            call=call,
            recording=active,
            company_id=company_id,
            actor_user_id=actor_user_id,
            billing_service=self._billing_service,
            calls=self.calls,
            recording_max_duration_seconds=self.recording_max_duration_seconds,
        )

    async def start(
        self,
        *,
        request_id: UUID | None = None,
        call_id: str,
        user_id: str,
    ) -> CallRecordingRead:
        async with self._sessions.call(call_id) as call:
            require_sfu(call)
            company_id = call.company_id
            if call.status == "ended":
                raise WsCommandError(
                    "forbidden",
                    "Cannot start recording for an ended call.",
                    error_code="forbidden",
                )
            if call.created_by_user_id != user_id:
                raise WsCommandError(
                    "forbidden",
                    "Only the meeting admin can start recording.",
                    error_code="forbidden",
                )
            if call.livekit_room_name is None or call.livekit_room_name == "":
                raise WsCommandError(
                    "forbidden",
                    f"Call {call.call_id} has no livekit_room_name.",
                    error_code="forbidden",
                )
            scope = await require_channel_scope(call.channel_id, user_id=user_id, authz=self._authz)
            if scope.tenant_company_id != company_id:
                raise WsCommandError("forbidden", "No access to the call.", error_code="forbidden")
            active = await SyncCallRecording.active_for_call(call_id)
            if active is not None:
                raise WsCommandError(
                    "forbidden", "Recording is already running.", error_code="forbidden"
                )
            if self.recording_max_duration_seconds <= 0:
                raise WsCommandError(
                    "internal",
                    "recording_max_duration_seconds must be greater than 0.",
                    error_code="internal",
                )
            if not self.s3.enabled:
                raise WsCommandError(
                    "internal",
                    "S3 is disabled: call recording to S3 is unavailable.",
                    error_code="internal",
                )
            try:
                egress_target = await FileGate().egress_target(
                    company_id,
                    FileSourceKind.SYNC_CALL_RECORDING,
                )
            except Exception as exc:
                raise WsCommandError(
                    "internal",
                    "Recording storage unavailable.",
                    error_code="internal",
                ) from exc
            recording_id = uuid4().hex
            egress_filepath = recording_object_key(company_id=company_id, call_id=call.call_id, recording_id=recording_id)
            room_client = livekit_client(self.calls, self._billing_service)
            if not await self._sessions.consume_approvals(call, request_id, room_client):
                raise WsCommandError("conflict", "No published media to record.", error_code="conflict")
            recording = SyncCallRecording(
                recording_id=recording_id,
                call_id=call.call_id,
                company_id=company_id,
                channel_id=call.channel_id,
                namespace=scope.channel.namespace,
                status="requested",
                started_by_user_id=user_id,
                storage_id=egress_target.storage_id,
                started_at=utcnow(),
            )
            _ = await SyncCallRecording.set(recording)
            try:
                egress_info = await room_client.start_recording(
                    room_name=call.livekit_room_name,
                    filepath=egress_filepath,
                    s3_access_key=egress_target.access_key_id,
                    s3_secret_key=egress_target.secret_access_key,
                    s3_region=egress_target.region_name,
                    s3_bucket=egress_target.bucket_name,
                    company_id=company_id,
                    user_id=user_id,
                    s3_endpoint=normalize_s3_egress_endpoint(egress_target.endpoint_url),
                )
                provider_job_id = read_livekit_egress_id(egress_info)
                recording.provider_job_id = provider_job_id
                _ = await recording.save(using="sync")
                async with asyncio.timeout(18):
                    while egress_info.status != EgressStatus.EGRESS_ACTIVE:
                        if egress_info.status != EgressStatus.EGRESS_STARTING:
                            raise WsCommandError("conflict", "Egress did not start.", error_code="conflict")
                        await asyncio.sleep(0.25)
                        job = await room_client.find_egress(
                            room_name=call.livekit_room_name, egress_id=provider_job_id,
                        )
                        if job is not None:
                            egress_info = job
                await room_client.set_room_status(call.livekit_room_name, call.created_by_user_id, recording_id)
                recording.status = "recording"
                recording.started_at = utcnow()
                _ = await recording.save(using="sync")
            except (Exception, asyncio.CancelledError):
                # If cleanup itself fails the reservation stays visible to the recovery loop.
                await self.recover_start(call, recording)
                raise
            logger.info(
                "call.recording.start",
                call_id=call.call_id,
                recording_id=recording_id,
                room=call.livekit_room_name,
                egress_id=provider_job_id,
            )
            out = CallRecordingRead.model_validate(recording.model_dump())
            recipients = await channel_recipient_user_ids(self._channel_access, call.channel_id)
            await publish_events(
                [
                    event_call_recording_started(
                        out, company_id=company_id, recipient_user_ids=recipients
                    ),
                ]
            )
            return out

    async def stop(
        self,
        *,
        call_id: str,
        user_id: str,
    ) -> CallRecordingRead:
        async with self._sessions.call(call_id) as call:
            require_sfu(call)
            company_id = call.company_id
            scope = await require_channel_scope(call.channel_id, user_id=user_id, authz=self._authz)
            if scope.tenant_company_id != company_id:
                raise WsCommandError("forbidden", "No access to the call.", error_code="forbidden")
            active = await SyncCallRecording.active_for_call(call_id)
            if active is None:
                raise WsCommandError(
                    "not_found", "Active recording not found.", error_code="not_found"
                )
            is_meeting_admin = call.created_by_user_id == user_id
            is_recording_starter = active.started_by_user_id == user_id
            if not is_meeting_admin and not is_recording_starter:
                raise WsCommandError(
                    "forbidden",
                    "Only the meeting admin or the user who started recording can stop it.",
                    error_code="forbidden",
                )
            out = await stop_and_finalize_recording(
                call=call,
                recording=active,
                company_id=company_id,
                actor_user_id=user_id,
                billing_service=self._billing_service,
                calls=self.calls,
                recording_max_duration_seconds=self.recording_max_duration_seconds,
            )
            recipients = await channel_recipient_user_ids(self._channel_access, call.channel_id)
            await publish_events(
                [
                    event_call_recording_stopped(
                        out, company_id=company_id, recipient_user_ids=recipients
                    ),
                ]
            )
            return out
