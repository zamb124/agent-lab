"""Запись звонка Sync: таблица и ответ API."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Literal, Self

from oxyde import Field as DbField
from oxyde import Index
from pydantic import BaseModel

from core.models.platform_model import PlatformModel, instant_field
from core.utils.time import Instant, utcnow

RecordingStatus = Literal["requested", "recording", "finalizing", "uploaded", "failed"]


class SyncCallRecording(PlatformModel):
    """Строка ``sync_call_recordings``, алиас ``sync``, ``__global_model__``.

    ``raw_file_id`` — идентификатор FileRecord в платформенном Files.
    Для загрузки применяется стандартный files/download с проверкой доступа.
    """

    __database_alias__: ClassVar[str | None] = "sync"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "sync_call_recordings"
        indexes: list[Index] = [
            Index(["company_id"]),
            Index(["call_id"]),
            Index(["channel_id"]),
            Index(["status"]),
            Index(["company_id", "namespace"]),
        ]

    recording_id: str = DbField(db_pk=True, max_length=64)
    call_id: str = DbField(max_length=64)
    company_id: str = DbField(max_length=100)
    channel_id: str = DbField(max_length=64)
    namespace: str = DbField(max_length=100)
    status: str = DbField(default="requested", max_length=24)
    created_at: datetime = instant_field(default_factory=utcnow)
    started_by_user_id: str | None = DbField(default=None, max_length=64)
    provider_job_id: str | None = DbField(default=None, max_length=128)
    storage_id: str = DbField(default="platform", max_length=64)
    raw_file_id: str | None = DbField(default=None, max_length=64)
    started_at: datetime | None = instant_field(default=None)
    ended_at: datetime | None = instant_field(default=None)
    error: str | None = DbField(default=None, db_type="TEXT")

    @classmethod
    async def mark_call_recording_status(
        cls,
        recording_id: str,
        *,
        status: str,
        provider_job_id: str | None = None,
        raw_file_id: str | None = None,
        error: str | None = None,
        ended_at: datetime | None = None,
    ) -> None:
        query = cls.objects.filter(recording_id=recording_id)
        if provider_job_id is not None or raw_file_id is not None:
            if (
                provider_job_id is None
                or raw_file_id is None
                or error is not None
                or ended_at is not None
            ):
                raise ValueError("recording status patch fields do not match a known update")
            _ = await query.update(
                using="sync",
                status=status,
                provider_job_id=provider_job_id,
                raw_file_id=raw_file_id,
            )
            return
        if error is not None:
            if ended_at is not None:
                _ = await query.update(using="sync", status=status, error=error, ended_at=ended_at)
            else:
                _ = await query.update(using="sync", status=status, error=error)
            return
        if ended_at is not None:
            _ = await query.update(using="sync", status=status, ended_at=ended_at)
            return
        _ = await query.update(using="sync", status=status)

    @classmethod
    async def list_by_created_at_desc_for_call(cls, call_id: str) -> list[Self]:
        """Записи звонка, ORDER BY created_at DESC. Предела нет."""
        return (
            await cls.objects.filter(
                call_id=call_id,
            )
            .order_by("-created_at")
            .all()
        )

    @classmethod
    async def pending_finalization_before_by_ended_at_asc(cls, before: datetime) -> list[Self]:
        return await cls.objects.filter(status="finalizing", ended_at__lt=before).order_by("ended_at").all()

    @classmethod
    async def active_for_call(cls, call_id: str) -> Self | None:
        return await cls.objects.filter(
            call_id=call_id,
            status__in=["requested", "recording"],
        ).get_or_none()


class CallRecordingRead(BaseModel):
    recording_id: str
    call_id: str
    channel_id: str
    namespace: str
    started_by_user_id: str | None = None
    status: RecordingStatus
    provider_job_id: str | None = None
    raw_file_id: str | None = None
    started_at: Instant | None = None
    ended_at: Instant | None = None
    created_at: Instant
    error: str | None = None
