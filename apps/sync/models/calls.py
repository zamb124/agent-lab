"""Pydantic модели для WebRTC звонков."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from core.utils.time import Instant, UTCInput

CallStatus = Literal["ringing", "active", "ended"]
CallType = Literal["video"]
CallMode = Literal["p2p", "sfu"]
ParticipantStatus = Literal["invited", "joined", "declined", "left"]


class TurnCredentials(BaseModel):
    """Временные TURN credentials для клиента (coturn REST API)."""

    username: str
    credential: str
    ttl: int
    uris: list[str]


class CallsInvitePayload(BaseModel):
    channel_id: str = Field(min_length=1)


class CallsEmployeeInvitePayload(BaseModel):
    call_id: str = Field(min_length=1)
    employee_user_id: str = Field(min_length=1)


class CallsAcceptPayload(BaseModel):
    call_id: str = Field(min_length=1)


class CallsDeclinePayload(BaseModel):
    call_id: str = Field(min_length=1)


class CallsHangupPayload(BaseModel):
    call_id: str = Field(min_length=1)


class CallsMediaPayload(BaseModel, extra="forbid"):
    """Решение Sync для конкретной сессии устройства. Никаких SDP и ICE."""

    call_id: str = Field(min_length=1)
    mode: CallMode
    participant_sid: str = Field(min_length=1, max_length=128)
    peer_sid: str | None = Field(default=None, min_length=1, max_length=128)


class CallDeviceAction(BaseModel, extra="forbid"):
    """И для входа по ссылке. Доказательство привязано к подключённому устройству."""
    proof: str = Field(min_length=43, max_length=43, repr=False)
    participant_sid: str = Field(min_length=1, max_length=128)
    action: Literal["publish", "approve_recording", "leave"]
    request_id: UUID | None = None
    recording_id: str | None = None
    speech_to_chat: bool = False


class CallsTokenResult(BaseModel):
    device_proof: str = Field(repr=False)
    token: str = Field(repr=False)
    livekit_url: str
    direct_peer: str | None
    ice: TurnCredentials | None
    speech_to_chat: bool
    recording_id: str | None


class CallParticipantRead(BaseModel):
    user_id: str
    status: ParticipantStatus
    joined_at: Instant | None = None
    left_at: Instant | None = None


class CallRead(BaseModel):
    call_id: str
    channel_id: str
    mode: CallMode
    call_type: CallType
    status: CallStatus
    livekit_room_name: str | None = None
    started_at: Instant | None = None
    ended_at: Instant | None = None
    created_at: Instant
    created_by_user_id: str
    participants: list[CallParticipantRead] = []


class CallLinkCreate(BaseModel):
    channel_id: str | None = Field(
        default=None,
        description="Канал существующего чата. Не указывать вместе с calendar_event_id.",
    )
    call_type: CallType = "video"
    ttl_hours: int = Field(default=24, ge=1, le=168)
    call_id: str | None = Field(
        default=None,
        description="Текущий звонок: та же LiveKit-комната, что у участников чата.",
    )
    calendar_event_id: str | None = Field(
        default=None,
        description="ID события platform calendar: создаётся канал calendar_meeting и ссылка.",
    )
    scheduled_title: str | None = None
    scheduled_start_at: UTCInput | None = None
    scheduled_end_at: UTCInput | None = None
    calendar_member_user_ids: list[str] | None = Field(
        default=None,
        description="Участники канала встречи (platform user_id), без создателя.",
    )
    reuse_channel_link: bool = Field(
        default=True,
        description="Для channel без calendar: вернуть существующую постоянную ссылку и продлить TTL.",
    )

    @model_validator(mode="after")
    def _calendar_or_channel(self) -> "CallLinkCreate":
        if self.calendar_event_id:
            if self.channel_id is not None:
                raise ValueError("Do not pass channel_id when calendar_event_id is set.")
            if self.scheduled_title is None or self.scheduled_title.strip() == "":
                raise ValueError("Calendar link requires scheduled_title.")
            if self.scheduled_start_at is None or self.scheduled_end_at is None:
                raise ValueError("scheduled_start_at and scheduled_end_at are required.")
            if self.scheduled_start_at >= self.scheduled_end_at:
                raise ValueError("scheduled_start_at must be earlier than scheduled_end_at.")
            if self.calendar_member_user_ids is None:
                raise ValueError("Pass calendar_member_user_ids (list, may be empty).")
            if self.call_id is not None:
                raise ValueError("call_id is incompatible with a calendar link.")
        else:
            if self.channel_id is None or self.channel_id == "":
                raise ValueError("Provide channel_id or a calendar block with calendar_event_id.")
        return self


class CallLinkRead(BaseModel):
    link_token: str
    channel_id: str
    call_type: CallType
    expires_at: Instant
    join_url: str
    title: str | None = None
    scheduled_start_at: Instant | None = None
    scheduled_end_at: Instant | None = None
    calendar_event_id: str | None = None


class CallLinkPatch(BaseModel):
    scheduled_title: str | None = None
    scheduled_start_at: UTCInput | None = None
    scheduled_end_at: UTCInput | None = None
    calendar_member_user_ids: list[str] | None = Field(
        default=None,
        description="Полная синхронизация участников канала встречи (кроме создателя ссылки).",
    )

    @model_validator(mode="after")
    def _has_update(self) -> "CallLinkPatch":
        has_schedule = (
            self.scheduled_title is not None
            or self.scheduled_start_at is not None
            or self.scheduled_end_at is not None
        )
        has_members = self.calendar_member_user_ids is not None
        if not has_schedule and not has_members:
            raise ValueError("Provide at least one field to update.")
        if (
            self.scheduled_start_at is not None
            and self.scheduled_end_at is not None
            and self.scheduled_start_at >= self.scheduled_end_at
        ):
            raise ValueError("scheduled_start_at must be earlier than scheduled_end_at.")
        return self


class CallScheduledLinkRead(BaseModel):
    link_token: str
    channel_id: str
    title: str | None
    scheduled_start_at: Instant
    scheduled_end_at: Instant
    calendar_event_id: str
    join_url: str
    expires_at: Instant


class CallLinkInfo(BaseModel):
    """Публичная информация о ссылке (без auth)."""

    link_token: str
    company_id: str
    channel_id: str
    channel_name: str | None
    creator_display_name: str
    creator_avatar_url: str | None = Field(
        default=None,
        description="URL аватара создателя ссылки (если задан в профиле).",
    )
    call_type: CallType
    expires_at: Instant


class GuestJoinRequest(BaseModel):
    guest_name: str = Field(min_length=1, max_length=64)


class CallsLinksListPayload(BaseModel):
    ids_only: bool = False
    start_at: UTCInput
    end_at: UTCInput
    channel_id: str | None = Field(default=None)
    limit: int = Field(default=200, ge=1, le=1000)
    offset: int = Field(default=0, ge=0)


class CallsLinksUpdatePayload(BaseModel):
    link_token: str = Field(min_length=1)
    body: CallLinkPatch


class CallsLinksRemovePayload(BaseModel):
    link_token: str = Field(min_length=1)


class CallsJoinInfoPayload(BaseModel):
    link_token: str = Field(min_length=1)


class CallsJoinAcceptPayload(BaseModel):
    link_token: str = Field(min_length=1)
    body: GuestJoinRequest | None = Field(default=None)


class JoinResponse(BaseModel):
    """Ответ при входе в звонок (зарегистрированный пользователь или гость)."""

    call_id: str
    call_type: CallType
    device_proof: str = Field(repr=False)
    recording_id: str | None
    speech_to_chat: bool
    livekit_token: str = Field(repr=False)
    ice: TurnCredentials | None
    livekit_url: str
    participant_identity: str
    meeting_admin_user_id: str
    mode: CallMode
    participant_names: dict[str, str] = Field(
        default_factory=dict,
        description="LiveKit participant_identity -> отображаемое имя (для гостя без карты участников компании).",
    )
