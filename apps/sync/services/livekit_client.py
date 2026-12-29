"""Клиент LiveKit SFU: управление комнатами и генерация access tokens."""

from __future__ import annotations

import json
from datetime import timedelta
from hashlib import sha256
from secrets import compare_digest

from livekit.api import (
    AccessToken,
    LiveKitAPI,
    VideoGrants,
)
from livekit.api.twirp_client import TwirpError, TwirpErrorCode
from livekit.protocol.egress import (
    AudioConfig,
    AudioRoute,
    EgressInfo,
    EgressStatus,
    EncodedFileType,
    EncodingOptions,
    FileOutput,
    ListEgressRequest,
    MediaSource,
    Output,
    S3Upload,
    SegmentedFileOutput,
    SegmentedFileSuffix,
    StartEgressRequest,
    StopEgressRequest,
    StorageConfig,
    TemplateSource,
)
from livekit.protocol.models import AudioCodec, ParticipantInfo, ParticipantPermission
from livekit.protocol.room import (
    CreateRoomRequest,
    DeleteRoomRequest,
    ListParticipantsRequest,
    ListRoomsRequest,
    UpdateParticipantRequest,
    UpdateRoomMetadataRequest,
)

import core.tracing.attributes as trace_attributes
from core.billing.service import (
    BALANCE_BLOCK_OPERATION_LIVEKIT_EGRESS,
    BALANCE_BLOCK_OPERATION_LIVEKIT_ROOM,
    BillingService,
)
from core.config.models import CallsConfig
from core.identity.flow_employee import is_flow_employee_user_id
from core.logging import get_logger
from core.models.identity_models import User
from core.platform_brand.resolver import resolve_context_host, resolve_livekit_public_url
from core.tracing.operation_span import traced_operation
from core.types import OtelAttributeValue
from core.utils.domain import is_local

logger = get_logger(__name__)


def _room_status(admin: str, recording_id: str | None) -> str:
    """The room is scoped to one call. No transcript, user profile or capability goes to guests."""
    return json.dumps({"admin": admin, "recording_id": recording_id}, separators=(",", ":"))


def livekit_client(calls: CallsConfig, billing_service: BillingService) -> LiveKitClient:
    return LiveKitClient(
        url=calls.livekit_url,
        api_key=calls.livekit_api_key,
        api_secret=calls.livekit_api_secret,
        billing_service=billing_service,
    )


def livekit_public_url(calls: CallsConfig) -> str:
    host = resolve_context_host()
    if host is not None and not is_local(host):
        try:
            return resolve_livekit_public_url(host)
        except ValueError as exc:
            logger.info(
                "sync_livekit_public_url_host_unresolved",
                host=host,
                error=str(exc),
            )
    configured = calls.livekit_public_url or calls.livekit_url
    if str(configured).strip() == "":
        raise ValueError("calls.livekit_public_url or calls.livekit_url must be configured")
    return str(configured).strip()


def _livekit_traced_attrs(
    *,
    company_id: str,
    user_id: str,
    base: dict[str, OtelAttributeValue],
) -> dict[str, OtelAttributeValue]:
    cid = company_id.strip()
    uid = user_id.strip()
    if cid == "":
        raise ValueError("company_id is required for a traced LiveKit operation.")
    if uid == "":
        raise ValueError("user_id is required for a traced LiveKit operation.")
    return {
        trace_attributes.ATTR_TENANT_COMPANY_ID: cid,
        trace_attributes.ATTR_USER_ID: uid,
        **base,
    }


def _egress_storage(
    access_key: str, secret_key: str, region: str, bucket: str, endpoint: str | None,
) -> StorageConfig:
    if not all((access_key, secret_key, region, bucket)):
        raise ValueError("Incomplete S3 storage for egress.")
    upload = S3Upload(access_key=access_key, secret=secret_key, region=region, bucket=bucket)
    if endpoint:
        upload.endpoint = endpoint
        upload.force_path_style = True
    return StorageConfig(s3=upload)


class LiveKitClient:
    """Тонкая обёртка над livekit-api SDK для управления SFU-комнатами."""

    def __init__(
        self,
        *,
        url: str,
        api_key: str,
        api_secret: str,
        billing_service: BillingService,
    ) -> None:
        if url.strip() == "":
            raise ValueError("calls.livekit_url must be configured")
        if api_key.strip() == "":
            raise ValueError("livekit_api_key is not set in configuration")
        if api_secret.strip() == "":
            raise ValueError("livekit_api_secret is not set in configuration")
        self._url: str = url
        self._api_key: str = api_key
        self._api_secret: str = api_secret
        self._billing_service: BillingService = billing_service

    def _api_url(self) -> str:
        """Преобразует ws(s):// → http(s):// для server-side Twirp API."""
        url = self._url
        if url.startswith("ws://"):
            return "http://" + url[5:]
        if url.startswith("wss://"):
            return "https://" + url[6:]
        return url

    async def create_room(self, room_name: str, *, company_id: str, user_id: str) -> None:
        """Создаёт LiveKit комнату. Если уже существует — не ошибка."""
        await self._billing_service.require_balance_for_billable_operation(
            company_id,
            user_id,
            operation_code=BALANCE_BLOCK_OPERATION_LIVEKIT_ROOM,
            notification_service="sync",
        )
        async with traced_operation(
            "livekit.room.create",
            event_type="livekit.room",
            operation_category="livekit",
            extra_attributes=_livekit_traced_attrs(
                company_id=company_id,
                user_id=user_id,
                base={
                    trace_attributes.ATTR_LIVEKIT_OPERATION: "create_room",
                    trace_attributes.ATTR_LIVEKIT_ROOM: room_name,
                },
            ),
        ):
            async with LiveKitAPI(self._api_url(), self._api_key, self._api_secret) as api:
                _ = await api.room.create_room(CreateRoomRequest(
                    name=room_name, metadata=_room_status(user_id, None),
                ))

    async def set_room_status(
        self, room: str, admin: str, recording_id: str | None, *, repair: bool = False,
    ) -> None:
        """Room metadata carries the same meeting state to people without a Sync event subscription."""
        expected = _room_status(admin, recording_id)
        async with LiveKitAPI(self._api_url(), self._api_key, self._api_secret) as api:
            if repair:
                result = await api.room.list_rooms(ListRoomsRequest(names=[room]))
                if not any(item.name == room and item.metadata != expected for item in result.rooms):
                    return
            _ = await api.room.update_room_metadata(UpdateRoomMetadataRequest(room=room, metadata=expected))

    async def delete_room(self, room_name: str, *, company_id: str, user_id: str) -> None:
        """Удаляет LiveKit комнату."""
        async with traced_operation(
            "livekit.room.delete",
            event_type="livekit.room",
            operation_category="livekit",
            extra_attributes=_livekit_traced_attrs(
                company_id=company_id,
                user_id=user_id,
                base={
                    trace_attributes.ATTR_LIVEKIT_OPERATION: "delete_room",
                    trace_attributes.ATTR_LIVEKIT_ROOM: room_name,
                },
            ),
        ):
            async with LiveKitAPI(self._api_url(), self._api_key, self._api_secret) as api:
                _ = await api.room.delete_room(DeleteRoomRequest(room=room_name))

    async def list_egress(
        self,
        *,
        room_name: str,
        active: bool | None = None,
        api: LiveKitAPI | None = None,
    ) -> list[EgressInfo]:
        """Возвращает egress-процессы для комнаты."""
        if room_name == "":
            raise ValueError("room_name is required for list_egress.")
        request = ListEgressRequest(room_name=room_name)
        if active is not None:
            request.active = active
        if api is not None:
            response = await api.egress.list_egress(request)
            return list(response.items)
        async with LiveKitAPI(self._api_url(), self._api_key, self._api_secret) as inner:
            response = await inner.egress.list_egress(request)
        return list(response.items)

    async def start_recording(
        self,
        *,
        room_name: str,
        filepath: str,
        s3_access_key: str,
        s3_secret_key: str,
        s3_region: str,
        s3_bucket: str,
        company_id: str,
        user_id: str,
        s3_endpoint: str | None = None,
    ) -> EgressInfo:
        """Запускает room egress и пишет файл сразу в S3."""
        if room_name == "":
            raise ValueError("room_name is required to start egress.")
        if filepath == "":
            raise ValueError("filepath is required to start egress.")
        request = StartEgressRequest(
            room_name=room_name,
            template=TemplateSource(layout="grid"),
            outputs=[Output(file=FileOutput(file_type=EncodedFileType.MP4, filepath=filepath))],
            storage=_egress_storage(s3_access_key, s3_secret_key, s3_region, s3_bucket, s3_endpoint),
        )
        await self._billing_service.require_balance_for_billable_operation(
            company_id,
            user_id,
            operation_code=BALANCE_BLOCK_OPERATION_LIVEKIT_EGRESS,
            notification_service="sync",
        )
        async with traced_operation(
            "livekit.egress.room_composite_s3",
            event_type="livekit.egress",
            operation_category="livekit_egress",
            extra_attributes=_livekit_traced_attrs(
                company_id=company_id,
                user_id=user_id,
                base={
                    trace_attributes.ATTR_LIVEKIT_OPERATION: "start_room_composite_egress",
                    trace_attributes.ATTR_LIVEKIT_ROOM: room_name,
                },
            ),
        ) as span:
            async with LiveKitAPI(self._api_url(), self._api_key, self._api_secret) as api:
                info = await api.egress.start_egress(request)
            eid = info.egress_id
            if eid:
                span.set_attribute(trace_attributes.ATTR_LIVEKIT_EGRESS_ID, eid)
            return info

    async def start_speech_segments(
        self,
        *,
        room_name: str,
        audio_track_id: str,
        filepath_prefix: str,
        segment_duration_seconds: int,
        s3_access_key: str,
        s3_secret_key: str,
        s3_region: str,
        s3_bucket: str,
        company_id: str,
        user_id: str,
        s3_endpoint: str | None = None,
        api: LiveKitAPI | None = None,
    ) -> EgressInfo:
        """Сегментированный egress одного аудиотрека (микрофон) в S3 для «речи в ленту»."""
        if room_name == "":
            raise ValueError("room_name is required to start track composite egress.")
        if audio_track_id == "":
            raise ValueError("audio_track_id is required to start track composite egress.")
        if filepath_prefix == "":
            raise ValueError("filepath_prefix is required to start track composite egress.")
        if segment_duration_seconds <= 0:
            raise ValueError("segment_duration_seconds must be greater than 0.")
        request = StartEgressRequest(
            room_name=room_name,
            media=MediaSource(audio=AudioConfig(routes=[AudioRoute(track_id=audio_track_id)])),
            outputs=[Output(segments=SegmentedFileOutput(
                filename_prefix=filepath_prefix,
                segment_duration=segment_duration_seconds,
                filename_suffix=SegmentedFileSuffix.TIMESTAMP,
            ))],
            advanced=EncodingOptions(audio_codec=AudioCodec.AAC, audio_bitrate=128),
            storage=_egress_storage(s3_access_key, s3_secret_key, s3_region, s3_bucket, s3_endpoint),
        )
        await self._billing_service.require_balance_for_billable_operation(
            company_id,
            user_id,
            operation_code=BALANCE_BLOCK_OPERATION_LIVEKIT_EGRESS,
            notification_service="sync",
        )
        async with traced_operation(
            "livekit.egress.track_composite_segmented",
            event_type="livekit.egress",
            operation_category="livekit_egress",
            extra_attributes=_livekit_traced_attrs(
                company_id=company_id,
                user_id=user_id,
                base={
                    trace_attributes.ATTR_LIVEKIT_ROOM: room_name,
                    "platform.livekit.audio_track_id": audio_track_id,
                },
            ),
        ) as span:
            if api is not None:
                info = await api.egress.start_egress(request)
            else:
                async with LiveKitAPI(self._api_url(), self._api_key, self._api_secret) as inner:
                    info = await inner.egress.start_egress(request)
            eid = info.egress_id
            if eid:
                span.set_attribute(trace_attributes.ATTR_LIVEKIT_EGRESS_ID, eid)
            return info

    async def find_egress(
        self,
        *,
        room_name: str,
        egress_id: str,
        api: LiveKitAPI | None = None,
    ) -> EgressInfo | None:
        items = await self.list_egress(room_name=room_name, api=api)
        return next(
            (item for item in items if item.egress_id == egress_id and item.room_name == room_name),
            None,
        )

    async def stop_egress(
        self,
        *,
        egress_id: str,
        room_name: str | None,
        company_id: str,
        user_id: str,
        api: LiveKitAPI | None = None,
    ) -> EgressInfo:
        """Останавливает egress-процесс по id."""
        if egress_id == "":
            raise ValueError("egress_id is required for stop_egress.")
        request = StopEgressRequest(egress_id=egress_id)
        async with traced_operation(
            "livekit.egress.stop",
            event_type="livekit.egress",
            operation_category="livekit_egress",
            extra_attributes=_livekit_traced_attrs(
                company_id=company_id,
                user_id=user_id,
                base={trace_attributes.ATTR_LIVEKIT_EGRESS_ID: egress_id},
            ),
        ):

            async def stop(client: LiveKitAPI) -> EgressInfo:
                try:
                    return await client.egress.stop_egress(request)
                except (TimeoutError, TwirpError) as exc:
                    # A timed-out StopEgress may have committed. Do not repeat the
                    # command or let an unconfirmed recording proceed to billing.
                    if not room_name or (
                        isinstance(exc, TwirpError) and exc.code != TwirpErrorCode.DEADLINE_EXCEEDED
                    ):
                        raise
                    info = await self.find_egress(
                        room_name=room_name, egress_id=egress_id, api=client
                    )
                    if info is None or info.status not in (
                        EgressStatus.EGRESS_ENDING,
                        EgressStatus.EGRESS_COMPLETE,
                    ):
                        raise
                    return info

            if api is not None:
                return await stop(api)
            async with LiveKitAPI(self._api_url(), self._api_key, self._api_secret) as inner:
                return await stop(inner)

    def employee_token(self, *, room_name: str, employee: User, metadata: str) -> str:
        """Server-only credentials. Selective mic subscription and audio publishing."""
        grants = VideoGrants(
            room_join=True,
            room=room_name,
            can_publish_sources=["microphone"],
            can_update_own_metadata=True,
        )
        # Admit with an AI label from the very first participant update.
        return (
            AccessToken(self._api_key, self._api_secret)
            .with_identity(employee.user_id)
            .with_name(employee.name)
            .with_metadata(metadata)
            .with_grants(grants)
            .to_jwt()
        )

    async def participants(self, room_name: str) -> list[ParticipantInfo]:
        async with LiveKitAPI(self._api_url(), self._api_key, self._api_secret) as api:
            roster = await api.room.list_participants(ListParticipantsRequest(room=room_name))
            return list(roster.participants)

    async def session_ids(self, room_name: str) -> dict[str, str]:
        return {p.identity: p.sid for p in await self.participants(room_name)}

    async def device_identity(self, room_name: str, sid: str, proof: str) -> str | None:
        digest = sha256(proof.encode()).hexdigest()
        for p in await self.participants(room_name):
            if p.sid == sid and not p.permission.can_update_metadata and compare_digest(
                p.attributes.get("sync.device", ""), digest
            ):
                return p.identity
        return None

    async def enable_publication(self, room_name: str, identity: str, sid: str) -> None:
        """Выдать право только запрашивающему клиенту. SID перепроверяется после RPC."""
        async with LiveKitAPI(self._api_url(), self._api_key, self._api_secret) as api:
            request = UpdateParticipantRequest(
                room=room_name,
                identity=identity,
                permission=ParticipantPermission(
                    can_publish=True, can_subscribe=True, can_publish_data=True
                ),
            )
            updated = await api.room.update_participant(request)
            if updated.sid != sid or not updated.permission.can_publish:
                request.permission.can_publish = False
                _ = await api.room.update_participant(request)
                raise PermissionError("Participant session changed")

    def generate_token(
        self, *, room_name: str, identity: str, display_name: str, device_proof: str
    ) -> str:
        if is_flow_employee_user_id(identity):
            raise PermissionError("Employees require explicit server-side admission")
        grants = VideoGrants(
            room_join=True,
            room=room_name,
            can_publish=False,
            can_publish_data=True,
            can_subscribe=True,
            can_update_own_metadata=False,
        )
        token = (
            AccessToken(self._api_key, self._api_secret)
            .with_identity(identity)
            .with_attributes({"sync.device": sha256(device_proof.encode()).hexdigest()})
            .with_ttl(timedelta(minutes=2))
            .with_name(display_name)
            .with_grants(grants)
        )
        return token.to_jwt()
