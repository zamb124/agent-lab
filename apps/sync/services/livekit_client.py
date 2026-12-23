"""Клиент LiveKit SFU: управление комнатами и генерация access tokens."""

from __future__ import annotations

from livekit.api import (
    AccessToken,
    LiveKitAPI,
    VideoGrants,
)
from livekit.api.twirp_client import TwirpError, TwirpErrorCode
from livekit.protocol.egress import (
    EgressInfo,
    EgressStatus,
    EncodedFileOutput,
    EncodedFileType,
    EncodingOptions,
    ListEgressRequest,
    RoomCompositeEgressRequest,
    S3Upload,
    SegmentedFileOutput,
    SegmentedFileProtocol,
    SegmentedFileSuffix,
    StopEgressRequest,
    TrackCompositeEgressRequest,
)
from livekit.protocol.models import AudioCodec
from livekit.protocol.room import CreateRoomRequest, DeleteRoomRequest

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
                _ = await api.room.create_room(CreateRoomRequest(name=room_name))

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

    async def start_room_composite_egress_to_s3(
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
        audio_only: bool = False,
    ) -> EgressInfo:
        """Запускает room egress и пишет файл сразу в S3."""
        if room_name == "":
            raise ValueError("room_name is required to start egress.")
        if filepath == "":
            raise ValueError("filepath is required to start egress.")
        if s3_access_key == "":
            raise ValueError("s3_access_key is required to start egress.")
        if s3_secret_key == "":
            raise ValueError("s3_secret_key is required to start egress.")
        if s3_region == "":
            raise ValueError("s3_region is required to start egress.")
        if s3_bucket == "":
            raise ValueError("s3_bucket is required to start egress.")

        s3_upload = S3Upload(
            access_key=s3_access_key,
            secret=s3_secret_key,
            region=s3_region,
            bucket=s3_bucket,
        )
        if s3_endpoint is not None and s3_endpoint != "":
            s3_upload.endpoint = s3_endpoint
            s3_upload.force_path_style = True

        request = RoomCompositeEgressRequest(
            room_name=room_name,
            layout="grid",
            audio_only=audio_only,
            file_outputs=[
                EncodedFileOutput(
                    file_type=EncodedFileType.MP4,
                    filepath=filepath,
                    s3=s3_upload,
                )
            ],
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
                    "platform.livekit.audio_only": audio_only,
                },
            ),
        ) as span:
            async with LiveKitAPI(self._api_url(), self._api_key, self._api_secret) as api:
                info = await api.egress.start_room_composite_egress(request)
            eid = info.egress_id
            if eid:
                span.set_attribute(trace_attributes.ATTR_LIVEKIT_EGRESS_ID, eid)
            return info

    async def start_track_composite_segmented_audio_to_s3(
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
        if s3_access_key == "":
            raise ValueError("s3_access_key is required to start track composite egress.")
        if s3_secret_key == "":
            raise ValueError("s3_secret_key is required to start track composite egress.")
        if s3_region == "":
            raise ValueError("s3_region is required to start track composite egress.")
        if s3_bucket == "":
            raise ValueError("s3_bucket is required to start track composite egress.")

        s3_upload = S3Upload(
            access_key=s3_access_key,
            secret=s3_secret_key,
            region=s3_region,
            bucket=s3_bucket,
        )
        if s3_endpoint is not None and s3_endpoint != "":
            s3_upload.endpoint = s3_endpoint
            s3_upload.force_path_style = True

        segment_out = SegmentedFileOutput(
            protocol=SegmentedFileProtocol.DEFAULT_SEGMENTED_FILE_PROTOCOL,
            filename_prefix=filepath_prefix,
            segment_duration=segment_duration_seconds,
            filename_suffix=SegmentedFileSuffix.TIMESTAMP,
            s3=s3_upload,
        )
        request = TrackCompositeEgressRequest(
            room_name=room_name,
            audio_track_id=audio_track_id,
            segment_outputs=[segment_out],
            advanced=EncodingOptions(
                audio_codec=AudioCodec.AAC,
                audio_bitrate=128,
            ),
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
                info = await api.egress.start_track_composite_egress(request)
            else:
                async with LiveKitAPI(self._api_url(), self._api_key, self._api_secret) as inner:
                    info = await inner.egress.start_track_composite_egress(request)
            eid = info.egress_id
            if eid:
                span.set_attribute(trace_attributes.ATTR_LIVEKIT_EGRESS_ID, eid)
            return info

    async def find_egress(
        self, *, room_name: str, egress_id: str, api: LiveKitAPI | None = None,
    ) -> EgressInfo | None:
        items = await self.list_egress(room_name=room_name, api=api)
        return next((item for item in items if item.egress_id == egress_id and item.room_name == room_name), None)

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
                    if not room_name or (isinstance(exc, TwirpError) and exc.code != TwirpErrorCode.DEADLINE_EXCEEDED):
                        raise
                    info = await self.find_egress(room_name=room_name, egress_id=egress_id, api=client)
                    if info is None or info.status not in (EgressStatus.EGRESS_ENDING, EgressStatus.EGRESS_COMPLETE):
                        raise
                    return info

            if api is not None:
                return await stop(api)
            async with LiveKitAPI(self._api_url(), self._api_key, self._api_secret) as inner:
                return await stop(inner)

    def employee_token(self, *, room_name: str, employee: User, metadata: str) -> str:
        """Server-only credentials. Selective mic subscription and audio publishing."""
        grants = VideoGrants(
            room_join=True, room=room_name, can_publish_sources=["microphone"],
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

    def generate_token(self, *, room_name: str, identity: str, display_name: str) -> str:
        """
        Генерирует JWT access token для подключения клиента к LiveKit комнате.

        Токен подписывается api_secret и содержит VideoGrants.
        """
        if is_flow_employee_user_id(identity):
            raise PermissionError("Employees require explicit server-side admission")
        grants = VideoGrants(
            room_join=True,
            room=room_name,
            can_publish=True,
            can_subscribe=True,
            can_update_own_metadata=False,
        )
        token = (
            AccessToken(self._api_key, self._api_secret)
            .with_identity(identity)
            .with_name(display_name)
            .with_grants(grants)
        )
        return token.to_jwt()
