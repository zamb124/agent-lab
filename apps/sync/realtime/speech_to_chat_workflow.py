"""«Речь в ленту» на сервере: LiveKit segmented egress микрофона, опрос, сообщения в канал."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import math
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse
from uuid import uuid4

import aiohttp
from livekit.api import LiveKitAPI
from livekit.api.twirp_client import TwirpError, TwirpErrorCode
from livekit.protocol.egress import EgressInfo
from livekit.protocol.models import TrackSource, TrackType
from livekit.protocol.room import ListParticipantsRequest

from apps.sync.models.call import SyncCall
from apps.sync.models.channel import SyncChannel
from apps.sync.models.messages import (
    MessageContentModel,
    MessageContentType,
    MessageCreate,
)
from apps.sync.models.speech_egress import SyncCallSpeechEgressTrack
from apps.sync.realtime.livekit_sdk_boundary import (
    read_livekit_participant_identity,
    read_livekit_track_sid,
)
from apps.sync.services.livekit_client import LiveKitClient
from apps.sync.services.livekit_usage_spans import trace_livekit_egress_segmented_usage
from apps.sync.services.message_service import SyncMessageService
from core.authz.ids import is_openfga_user_subject_id
from core.billing.service import BillingService
from core.clients.redis_client import RedisClient
from core.config.models import CallsConfig, S3Config
from core.context import clear_context, get_context, set_context
from core.errors.boundary import PlatformNotFoundError
from core.files.audio_probe import probe_audio_duration_ms_from_bytes
from core.files.audio_silence import (
    trim_leading_trailing_silence_from_bytes,
    volumedetect_max_volume_db_from_bytes,
)
from core.files.audio_transcode import transcode_audio_bytes_to_m4a_aac
from core.files.create_spec import FileCreateSpec, FilePostCreate, FileSourceKind, FileSourceRef
from core.files.models import AudioAttachmentContent, AudioTranscriptionStatus
from core.files.object_store.gate import EgressTarget, FileGate
from core.files.object_store.pool import client_for
from core.files.object_store.resolver import resolve_storage_id
from core.files.registry import default_retention_for_source
from core.files.service import FilesService
from core.http import get_httpx_client
from core.logging import get_logger
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.types import JsonValue

logger = get_logger(__name__)

_SPEECH_TO_CHAT_POLL_LOCK_RELEASE_LUA = """
if redis.call('get', KEYS[1]) == ARGV[1] then
  return redis.call('del', KEYS[1])
else
  return 0
end
"""
_SPEECH_TO_CHAT_POLL_LOCK_EXTEND_LUA = """
if redis.call('get', KEYS[1]) == ARGV[1] then
  return redis.call('expire', KEYS[1], tonumber(ARGV[2]))
else
  return 0
end
"""


def _redis_eval_int(value: JsonValue, label: str) -> int:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{label}: Redis eval returned {value!r}")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        return int(value)
    raise ValueError(f"{label}: Redis eval returned {value!r}")


@dataclass(frozen=True, slots=True)
class SpeechToChatPollOutcome:
    """Результат тика poll: нужно ли ставить следующий TaskIQ и с какой задержкой."""

    schedule_next: bool
    next_delay: Literal["normal", "lock_busy"] = "normal"


class SpeechToChatPoll:
    """Опрос segmented egress и остановка egress одного звонка.

    Redis — клиент процесса. Дефолты сегмента и lock — ``CallsConfig``.
    Бакет сегментов — ``S3Config``.
    """

    def __init__(
        self,
        redis_client: RedisClient,
        calls: CallsConfig,
        s3: S3Config,
        testing: bool,
        files_service: FilesService,
        message_service: SyncMessageService,
        billing_service: BillingService,
    ) -> None:
        self._redis: RedisClient = redis_client
        self.calls: CallsConfig = calls
        self.s3: S3Config = s3
        self.testing: bool = testing
        self._files: FilesService = files_service
        self._messages: SyncMessageService = message_service
        self._billing: BillingService = billing_service

    def poll_sleep_seconds(self, *, is_continuation: bool) -> float:
        stc = self.calls.speech_to_chat
        return float(
            stc.poll_interval_seconds if is_continuation else stc.poll_initial_delay_seconds
        )

    def lock_busy_retry_seconds(self) -> float:
        return self.calls.speech_to_chat.poll_lock_busy_retry_seconds

    async def process_new_files_for_egress_row(
        self,
        *,
        row: SyncCallSpeechEgressTrack,
        egress_info: EgressInfo | None,
        call_id: str,
    ) -> None:
        budget = self.calls.speech_to_chat.max_segments_per_poll_per_track

        livekit_entries = (
            _file_entries_from_egress_info(egress_info) if egress_info is not None else []
        )
        if len(livekit_entries) > 0:
            while budget > 0:
                fresh = await SyncCallSpeechEgressTrack.by_call_and_track(call_id, row.track_sid)
                if fresh is None:
                    return
                if fresh.segments_posted >= len(livekit_entries):
                    return
                idx = fresh.segments_posted
                loc, fn, sz = livekit_entries[idx]
                content_type = _content_type_for_segment_original_name(fn)
                await _post_segment_file_as_message(
                    row=fresh,
                    storage_url=loc,
                    original_name=fn,
                    file_size=sz,
                    content_type=content_type,
                    call_id=call_id,
                    files_service=self._files,
                    message_service=self._messages,
                    s3=self.s3,
                    calls=self.calls,
                    testing=self.testing,
                )
                segment_s3_key = f"{_speech_egress_s3_prefix(fresh)}{fn}"
                await SyncCallSpeechEgressTrack.mark_speech_egress_segments(
                    fresh.row_id,
                    idx + 1,
                    segment_s3_key,
                )
                budget -= 1
            return

        prefix = _speech_egress_s3_prefix(row)
        page_size = self.calls.speech_to_chat.s3_segment_list_page_size
        while budget > 0:
            fresh = await SyncCallSpeechEgressTrack.by_call_and_track(call_id, row.track_sid)
            if fresh is None:
                return
            page = await _audio_segment_entries_from_s3_prefix(
                s3=self.s3,
                storage_id=fresh.storage_id,
                prefix=prefix,
                start_after_key=fresh.last_segment_s3_key,
                max_keys=page_size,
            )
            if len(page) == 0:
                return
            n = fresh.segments_posted
            last_obj_key: str | None = None
            for loc, fn, sz, obj_key in page:
                if budget <= 0:
                    break
                content_type = _content_type_for_segment_original_name(fn)
                await _post_segment_file_as_message(
                    row=fresh,
                    storage_url=loc,
                    original_name=fn,
                    file_size=sz,
                    content_type=content_type,
                    call_id=call_id,
                    files_service=self._files,
                    message_service=self._messages,
                    s3=self.s3,
                    calls=self.calls,
                    testing=self.testing,
                )
                n += 1
                last_obj_key = obj_key
                budget -= 1
            if last_obj_key is None:
                return
            await SyncCallSpeechEgressTrack.mark_speech_egress_segments(
                fresh.row_id, n, last_obj_key
            )
            if len(page) < page_size:
                return

    async def run_cycle(
        self,
        *,
        call_id: str,
        company_id: str,
    ) -> SpeechToChatPollOutcome:
        """Определяет, ставить ли следующий тик TaskIQ и с обычной или увеличенной задержкой."""
        try:
            call = await SyncCall.require_company_call(call_id, company_id)
        except PlatformNotFoundError:
            return SpeechToChatPollOutcome(schedule_next=False)

        if call.status != "active":
            return SpeechToChatPollOutcome(schedule_next=False)
        if call.livekit_room_name is None or call.livekit_room_name == "":
            return SpeechToChatPollOutcome(schedule_next=False)

        channel_entity = await SyncChannel.get(call.channel_id)
        if channel_entity is None:
            raise ValueError(f"Channel {call.channel_id} not found.")
        if channel_entity.company_id != company_id:
            raise ValueError(f"Channel {call.channel_id} does not belong to the company.")
        if not channel_entity.speech_to_chat_enabled:
            return SpeechToChatPollOutcome(schedule_next=False)

        stc = self.calls.speech_to_chat
        lock_key = f"sync:stc_poll:{company_id}:{call_id}"
        token = uuid4().hex
        renew_task: asyncio.Task[None] | None = None
        try:
            acquired = await self._redis.set_nx(lock_key, token, stc.poll_lock_ttl_seconds)
            if not acquired:
                logger.debug("sync.speech_to_chat", call_id=call_id, company=company_id)
                return SpeechToChatPollOutcome(
                    schedule_next=True,
                    next_delay="lock_busy",
                )
            renew_task = asyncio.create_task(
                _stc_poll_lock_renew_loop(
                    self._redis,
                    lock_key,
                    token,
                    stc.poll_lock_ttl_seconds,
                    stc.poll_lock_refresh_interval_seconds,
                ),
            )
            inner_continue = await self._run_speech_to_chat_poll_cycle_inner(
                call_id=call_id, company_id=company_id
            )
            return SpeechToChatPollOutcome(
                schedule_next=inner_continue,
                next_delay="normal",
            )
        finally:
            if renew_task is not None:
                _ = renew_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await renew_task
            _ = await self._redis.eval(_SPEECH_TO_CHAT_POLL_LOCK_RELEASE_LUA, 1, lock_key, token)

    async def _run_speech_to_chat_poll_cycle_inner(self, *, call_id: str, company_id: str) -> bool:
        call = await SyncCall.require_company_call(call_id, company_id)
        if call.status != "active":
            return False
        if call.livekit_room_name is None or call.livekit_room_name == "":
            return False

        channel_entity = await SyncChannel.get(call.channel_id)
        if channel_entity is None:
            raise ValueError(f"Channel {call.channel_id} not found.")
        if channel_entity.company_id != company_id:
            raise ValueError(f"Channel {call.channel_id} does not belong to the company.")
        if not channel_entity.speech_to_chat_enabled:
            return False

        try:
            if not self.s3.enabled:
                raise ValueError("S3 is disabled: speech-to-chat egress to S3 is unavailable.")
            egress_target = await FileGate().egress_target(
                company_id,
                FileSourceKind.SYNC_SPEECH_SEGMENT,
            )
            ak, sk, region, bucket, endpoint = _s3_params_from_egress_target(egress_target)
        except ValueError as exc:
            logger.error("sync.speech_to_chat", exc=str(exc))
            return False

        lk = LiveKitClient(
            url=self.calls.livekit_url,
            api_key=self.calls.livekit_api_key,
            api_secret=self.calls.livekit_api_secret,
            billing_service=self._billing,
        )
        room_name = call.livekit_room_name
        base_http = _livekit_http_base(self.calls.livekit_url)
        lk_timeout = self.calls.speech_to_chat.livekit_client_timeout_seconds
        poll_timeout = aiohttp.ClientTimeout(total=lk_timeout)
        try:
            async with aiohttp.ClientSession(timeout=poll_timeout) as http_session:
                async with LiveKitAPI(
                    base_http,
                    self.calls.livekit_api_key,
                    self.calls.livekit_api_secret,
                    session=http_session,
                ) as api:
                    try:
                        res = await api.room.list_participants(
                            ListParticipantsRequest(room=room_name)
                        )
                    except TimeoutError:
                        logger.warning("sync.speech_to_chat", room=room_name)
                        return True
                    participants = list(res.participants)

                    for participant in participants:
                        identity = read_livekit_participant_identity(participant)
                        if identity is None:
                            continue
                        for track in participant.tracks:
                            if track.type != TrackType.AUDIO:
                                continue
                            if track.source not in (TrackSource.MICROPHONE, TrackSource.UNKNOWN):
                                continue
                            track_sid = read_livekit_track_sid(track)
                            if track_sid is None:
                                continue
                            existing = await SyncCallSpeechEgressTrack.by_call_and_track(
                                call_id, track_sid
                            )
                            if existing is not None:
                                continue
                            prefix = f"sync-speech/{company_id}/{call_id}/{identity}/{track_sid}/"
                            try:
                                egress_info = await lk.start_track_composite_segmented_audio_to_s3(
                                    room_name=room_name,
                                    audio_track_id=track_sid,
                                    filepath_prefix=prefix,
                                    segment_duration_seconds=speech_to_chat_segment_seconds(
                                        self.calls
                                    ),
                                    s3_access_key=ak,
                                    s3_secret_key=sk,
                                    s3_region=region,
                                    s3_bucket=bucket,
                                    company_id=company_id,
                                    user_id=identity,
                                    s3_endpoint=endpoint,
                                    api=api,
                                )
                            except TwirpError as exc:
                                logger.warning(
                                    "sync.speech_to_chat",
                                    track=track_sid,
                                    call=call_id,
                                    exc=str(exc),
                                )
                                continue
                            egress_id = egress_info.egress_id
                            if egress_id == "":
                                raise RuntimeError(
                                    "LiveKit did not return egress_id for speech-to-chat."
                                )
                            row = SyncCallSpeechEgressTrack(
                                row_id=uuid4().hex,
                                call_id=call_id,
                                company_id=company_id,
                                channel_id=call.channel_id,
                                participant_identity=identity,
                                track_sid=track_sid,
                                egress_id=egress_id,
                                storage_id=egress_target.storage_id,
                                segments_posted=0,
                            )
                            _ = await SyncCallSpeechEgressTrack.set(row)
                            logger.info(
                                "sync.speech_to_chat",
                                call_id=call_id,
                                identity=identity,
                                track=track_sid,
                                egress_id=egress_id,
                            )

                    rows = await SyncCallSpeechEgressTrack.list_by_created_at_asc_for_call(
                        call_id, company_id
                    )
                    for row in rows:
                        await self.process_new_files_for_egress_row(
                            row=row,
                            egress_info=None,
                            call_id=call_id,
                        )
        except TimeoutError:
            logger.warning("sync.speech_to_chat", room=room_name)
            return True

        return True

    async def stop_egresses(
        self,
        *,
        call_id: str,
        company_id: str,
        room_name: str,
        actor_user_id: str,
    ) -> None:
        rows = await SyncCallSpeechEgressTrack.list_by_created_at_asc_for_call(call_id, company_id)
        if len(rows) == 0:
            return
        if actor_user_id.strip() == "":
            raise ValueError("actor_user_id is required for stop_egresses.")

        lk = LiveKitClient(
            url=self.calls.livekit_url,
            api_key=self.calls.livekit_api_key,
            api_secret=self.calls.livekit_api_secret,
            billing_service=self._billing,
        )
        base_http = _livekit_http_base(self.calls.livekit_url)
        lk_timeout = self.calls.speech_to_chat.livekit_client_timeout_seconds
        stop_timeout = aiohttp.ClientTimeout(total=lk_timeout)
        async with aiohttp.ClientSession(timeout=stop_timeout) as http_session:
            async with LiveKitAPI(
                base_http,
                self.calls.livekit_api_key,
                self.calls.livekit_api_secret,
                session=http_session,
            ) as api:
                for row in rows:
                    info: EgressInfo | None = None
                    try:
                        info = await lk.stop_egress(
                            egress_id=row.egress_id,
                            company_id=company_id,
                            user_id=actor_user_id,
                            api=api,
                        )
                    except TwirpError as exc:
                        if exc.code in (
                            TwirpErrorCode.NOT_FOUND,
                            TwirpErrorCode.FAILED_PRECONDITION,
                        ):
                            logger.warning(
                                "sync.speech_to_chat", call_id=call_id, egress_id=row.egress_id
                            )
                        else:
                            raise
                    if info is None:
                        info = await _find_egress_info(
                            lk, room_name=room_name, egress_id=row.egress_id, api=api
                        )
                    if info is not None:
                        await self.process_new_files_for_egress_row(
                            row=row,
                            egress_info=info,
                            call_id=call_id,
                        )

        now = datetime.now(UTC)
        total_track_minutes = 0
        for row in rows:
            secs = (now - row.created_at).total_seconds()
            if secs > 0:
                total_track_minutes += max(1, int(math.ceil(secs / 60.0)))
        if total_track_minutes > 0:
            call_entity = await SyncCall.require_company_call(call_id, company_id)
            await trace_livekit_egress_segmented_usage(
                company_id=company_id,
                user_id=call_entity.created_by_user_id,
                call_id=call_id,
                livekit_room_name=room_name,
                billed_minutes=total_track_minutes,
            )

        await SyncCallSpeechEgressTrack.delete_for_call(call_id, company_id)
        logger.info(
            "sync.speech_to_chat",
            call_id=call_id,
            room=room_name,
            rows=len(rows),
        )


async def _stc_poll_lock_renew_loop(
    redis_client: RedisClient,
    lock_key: str,
    token: str,
    ttl_sec: int,
    interval_sec: float,
) -> None:
    try:
        while True:
            await asyncio.sleep(interval_sec)
            extended = await redis_client.eval(
                _SPEECH_TO_CHAT_POLL_LOCK_EXTEND_LUA,
                1,
                lock_key,
                token,
                str(ttl_sec),
            )
            if _redis_eval_int(extended, "speech_to_chat lock extend") != 1:
                logger.warning("sync.speech_to_chat", key=lock_key)
                break
    except asyncio.CancelledError:
        raise


def speech_to_chat_segment_seconds(calls: CallsConfig) -> int:
    """Длительность сегмента egress: `calls.speech_to_chat.segment_seconds`."""
    return calls.speech_to_chat.segment_seconds


def _livekit_http_base(ws_or_http_url: str) -> str:
    url = ws_or_http_url
    if url.startswith("ws://"):
        return "http://" + url[5:]
    if url.startswith("wss://"):
        return "https://" + url[6:]
    return url


def _normalize_storage_url_for_worker(*, storage_url: str, testing: bool) -> str:
    if not testing:
        return storage_url
    parsed = urlparse(storage_url)
    if parsed.hostname != "host.docker.internal":
        return storage_url
    if parsed.port is None:
        netloc = "localhost"
    else:
        netloc = f"localhost:{parsed.port}"
    if parsed.scheme == "":
        raise ValueError(f"Invalid storage_url without a scheme: {storage_url}")
    return f"{parsed.scheme}://{netloc}{parsed.path}"


def _content_type_for_segment_original_name(original_name: str) -> str:
    lower = original_name.lower()
    if lower.endswith(".aac"):
        return "audio/aac"
    if lower.endswith(".m4a") or lower.endswith(".mp4") or lower.endswith(".m4s"):
        return "audio/mp4"
    if lower.endswith(".ts"):
        return "video/mp2t"
    if lower.endswith(".opus") or lower.endswith(".ogg"):
        return "audio/ogg"
    if lower.endswith(".wav"):
        return "audio/wav"
    return "application/octet-stream"


_SPEECH_EGRESS_SEGMENT_SUFFIXES: tuple[str, ...] = (
    ".aac",
    ".m4a",
    ".m4s",
    ".opus",
    ".ogg",
    ".mp4",
    ".ts",
    ".wav",
)


def _speech_egress_s3_prefix(row: SyncCallSpeechEgressTrack) -> str:
    return f"sync-speech/{row.company_id}/{row.call_id}/{row.participant_identity}/{row.track_sid}/"


def _file_entries_from_egress_info(egress_info: EgressInfo) -> list[tuple[str, str, int]]:
    entries: list[tuple[str, str, int]] = []
    for fr in egress_info.file_results:
        loc_raw = fr.location
        if loc_raw == "":
            continue
        fn_raw = fr.filename
        if fn_raw == "":
            fn = "segment.bin"
        else:
            fn = fn_raw
        sz = int(fr.size)
        entries.append((loc_raw, fn, sz))
    entries.sort(key=lambda x: x[1])
    return entries


async def _audio_segment_entries_from_s3_prefix(
    *,
    s3: S3Config,
    storage_id: str,
    prefix: str,
    start_after_key: str | None,
    max_keys: int,
) -> list[tuple[str, str, int, str]]:
    """Сегменты под префиксом egress; пачка с StartAfter — без повторного чтения уже обработанных ключей."""
    if not s3.enabled:
        return []
    client = await client_for(await resolve_storage_id(storage_id))
    listed = await client.list_objects(
        prefix=prefix,
        max_keys=max_keys,
        start_after=start_after_key,
    )
    entries: list[tuple[str, str, int, str]] = []
    for obj in sorted(listed, key=lambda item: item.key):
        key = obj.key
        lower = key.lower()
        if lower.endswith(".m3u8"):
            continue
        if not any(lower.endswith(suf) for suf in _SPEECH_EGRESS_SEGMENT_SUFFIXES):
            continue
        name = key.rsplit("/", 1)[-1]
        if name == "":
            continue
        url = client.get_public_url(key)
        entries.append((url, name, obj.size, key))
    return entries


async def _find_egress_info(
    livekit_client: LiveKitClient,
    *,
    room_name: str,
    egress_id: str,
    api: LiveKitAPI | None = None,
) -> EgressInfo | None:
    items = await livekit_client.list_egress(room_name=room_name, active=None, api=api)
    for it in items:
        if it.egress_id == egress_id:
            return it
    return None


async def _http_get_segment_bytes(url: str, *, timeout_seconds: float) -> bytes:
    async with get_httpx_client(timeout=timeout_seconds) as client:
        response = await client.get(url)
        _ = response.raise_for_status()
        body = response.content
    if not body:
        raise ValueError("Empty response while downloading a speech-to-chat segment.")
    return body


async def _fetch_segment_bytes(
    *,
    s3: S3Config,
    calls: CallsConfig,
    storage_id: str,
    storage_url: str,
) -> bytes:
    """
    Сегменты лежат в object storage компании; публичный URL часто без анонимного чтения (403).
    Сначала path-style URL `{endpoint}/{bucket}/{key}` — чтение через SDK.
    """
    parsed = urlparse(storage_url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"Invalid speech-to-chat segment URL: {storage_url}")
    path = parsed.path.lstrip("/")
    if "/" in path and s3.enabled and s3.bucket_name != "":
        bucket_part, _, object_key = path.partition("/")
        if object_key != "":
            resolved = await resolve_storage_id(storage_id)
            client = await client_for(resolved)
            if bucket_part == resolved.bucket_name or bucket_part == resolved.storage_id:
                return await client.download_bytes(object_key)
    return await _http_get_segment_bytes(
        storage_url,
        timeout_seconds=calls.speech_to_chat.segment_http_download_timeout_seconds,
    )


async def _normalize_egress_audio_for_upload_pipeline(
    data: bytes, *, original_name: str, content_type: str
) -> tuple[bytes, str, str]:
    """
    Форматы сегментов egress (ADTS AAC, MPEG-TS, fMP4 .m4s) приводим к M4A+faststart,
    как после перекодирования в обычной загрузке голосового для Safari.
    Остальное оставляем — дальше тот же FilesService.create (server-side).
    """
    base_content_type = content_type.split(";")[0].strip().lower()
    suf = Path(original_name).suffix.lower()
    needs_m4a = suf in (".aac", ".m4s", ".ts") or base_content_type in (
        "audio/aac",
        "video/mp2t",
    )
    if base_content_type == "audio/mp4" and suf == ".m4s":
        needs_m4a = True
    if base_content_type == "application/octet-stream" and suf in (".aac", ".m4s", ".ts"):
        needs_m4a = True
    if not needs_m4a:
        return data, original_name, content_type
    src_suffix = suf if suf else ".aac"
    out = await transcode_audio_bytes_to_m4a_aac(data, src_suffix)
    stem = Path(original_name).stem
    if stem == "" or stem == ".":
        stem = "segment"
    return out, f"{stem}.m4a", "audio/mp4"


async def _post_segment_file_as_message(
    *,
    row: SyncCallSpeechEgressTrack,
    storage_url: str,
    original_name: str,
    file_size: int,
    content_type: str,
    call_id: str,
    files_service: FilesService,
    message_service: SyncMessageService,
    s3: S3Config,
    calls: CallsConfig,
    testing: bool,
) -> None:
    if not s3.enabled or s3.bucket_name == "":
        raise ValueError(
            "S3 is not configured: speech-to-chat cannot store the segment as a channel file."
        )

    normalized_url = _normalize_storage_url_for_worker(
        storage_url=storage_url,
        testing=testing,
    )
    raw = await _fetch_segment_bytes(
        s3=s3,
        calls=calls,
        storage_id=row.storage_id,
        storage_url=normalized_url,
    )
    if file_size > 0 and len(raw) != file_size:
        raise ValueError(
            f"Segment size does not match expected: got={len(raw)} expected={file_size} url={normalized_url}"
        )

    normalized_audio, upload_name, upload_mime = await _normalize_egress_audio_for_upload_pipeline(
        raw, original_name=original_name, content_type=content_type
    )

    stc = calls.speech_to_chat
    upload_suffix = Path(upload_name).suffix.lower() or ".bin"
    base_upload_mime = upload_mime.split(";")[0].strip().lower()
    if base_upload_mime.startswith("audio/"):
        max_vol_db = await volumedetect_max_volume_db_from_bytes(normalized_audio, upload_suffix)
        if max_vol_db < stc.speech_segment_discard_below_max_volume_db:
            logger.info(
                "sync.speech_to_chat",
                call_id=call_id,
                track=row.track_sid,
                max_volume_db=max_vol_db,
            )
            return
        normalized_audio = await trim_leading_trailing_silence_from_bytes(
            normalized_audio,
            source_suffix=upload_suffix,
            threshold_db=stc.speech_segment_trim_silence_threshold_db,
            min_silence_sec=stc.speech_segment_trim_min_silence_sec,
        )
        duration_ms = await probe_audio_duration_ms_from_bytes(normalized_audio, upload_suffix)
        if duration_ms < stc.speech_segment_min_post_duration_ms:
            logger.info(
                "sync.speech_to_chat",
                call_id=call_id,
                track=row.track_sid,
                duration_ms=duration_ms,
            )
            return
    else:
        duration_ms = await probe_audio_duration_ms_from_bytes(normalized_audio, upload_suffix)
    if duration_ms <= 0:
        raise ValueError("Failed to determine speech-to-chat segment duration.")

    checksum = hashlib.sha256(normalized_audio).hexdigest()
    company = await Company.get(row.company_id)
    if company is None:
        raise ValueError(f"company not found: {row.company_id}")
    # Гость звонка по ссылке не хранится в реестре пользователей — сообщение идёт от его identity.
    participant = await User.get(row.participant_identity)
    if participant is None:
        participant = User(
            user_id=row.participant_identity,
            name=row.participant_identity,
            active_company_id=row.company_id,
        )
    file_owner = participant
    if not is_openfga_user_subject_id(participant.user_id):
        call = await SyncCall.require_company_call(call_id, row.company_id)
        owner = await User.get(call.created_by_user_id)
        if owner is None:
            raise ValueError(f"call creator not found: {call.created_by_user_id}")
        file_owner = owner

    def speech_context(user: User) -> Context:
        return Context(
            user=user,
            host="sync-worker.local",
            session_id=f"speech_to_chat:{call_id}",
            channel="sync_speech_to_chat",
            active_company=company,
            trace_id=f"speech_to_chat:{call_id}",
        )

    previous = get_context()
    _ = set_context(speech_context(file_owner))
    try:
        file_record = await files_service.create(
            FileCreateSpec(
                source_kind=FileSourceKind.SYNC_SPEECH_SEGMENT,
                source_ref=FileSourceRef(channel_id=row.channel_id, call_id=call_id),
                retention=default_retention_for_source(FileSourceKind.SYNC_SPEECH_SEGMENT),
                post_create=FilePostCreate(is_public=False),
            ),
            normalized_audio,
            original_name=upload_name,
            content_type=upload_mime,
            content_sha256_hex=checksum,
        )
        _ = set_context(speech_context(participant))
        body = MessageCreate(
            thread_id=None,
            parent_message_id=None,
            contents=[
                MessageContentModel(
                    type=MessageContentType.FILE_AUDIO,
                    data=AudioAttachmentContent(
                        file_id=file_record.file_id,
                        original_name=file_record.original_name,
                        content_type=file_record.content_type,
                        file_size=file_record.file_size,
                        duration_ms=duration_ms,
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
        _ = await message_service.send(
            channel_id=row.channel_id,
            body=body,
            user=participant,
        )
    finally:
        if previous is not None:
            _ = set_context(previous)
        else:
            clear_context()


def _s3_params_from_egress_target(target: EgressTarget) -> tuple[str, str, str, str, str | None]:
    endpoint_raw = target.endpoint_url
    ep: str | None = None
    if endpoint_raw.strip() != "":
        trimmed = endpoint_raw.strip()
        parsed = urlparse(trimmed)
        if parsed.scheme == "":
            ep = trimmed
        elif parsed.netloc == "":
            raise ValueError(f"Invalid endpoint_url for S3 egress: {endpoint_raw}")
        else:
            hostname = parsed.hostname
            if hostname is None or hostname == "":
                raise ValueError(f"Invalid hostname in endpoint_url for S3 egress: {endpoint_raw}")
            if hostname == "localhost" or hostname == "127.0.0.1":
                hostname = "host.docker.internal"
            if parsed.port is None:
                netloc = hostname
            else:
                netloc = f"{hostname}:{parsed.port}"
            ep = f"{parsed.scheme}://{netloc}"
    if target.bucket_name == "":
        raise ValueError("S3 bucket name for egress must not be empty.")
    if target.access_key_id == "":
        raise ValueError("S3 access_key_id is not set for speech-to-chat egress.")
    if target.secret_access_key == "":
        raise ValueError("S3 secret_access_key is not set for speech-to-chat egress.")
    if target.region_name == "":
        raise ValueError("S3 region_name is not set for speech-to-chat egress.")
    return (
        target.access_key_id,
        target.secret_access_key,
        target.region_name,
        target.bucket_name,
        ep,
    )
