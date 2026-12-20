"""Таблицы platform_office."""

import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index as OxydeIndex
from oxyde import atomic, execute_raw

from core.models.platform_model import PlatformModel, instant_field
from core.utils.time import utcnow


class OfficeDocumentRevision(PlatformModel):
    """Снимок версии документа. ``file_id`` — привязка, ``revision_file_id`` — файл снимка."""

    __database_alias__: ClassVar[str | None] = "office"
    __global_model__: ClassVar[bool] = True

    revision_id: str = DbField(db_pk=True, max_length=64)
    file_id: str = DbField(max_length=128, db_index=True)
    revision_file_id: str = DbField(max_length=128)
    revision_number: int = DbField()
    created_by_user_id: str = DbField(max_length=100)
    created_at: datetime = instant_field()

    class Meta:
        is_table: bool = True
        table_name: str = "office_document_revisions"
        indexes: list[OxydeIndex] = [
            OxydeIndex(["file_id", "revision_number"]),
        ]

    @classmethod
    async def list_by_revision_number_desc(cls, file_id: str, *, limit: int | None) -> list[Self]:
        """Ревизии файла, ORDER BY revision_number DESC, не больше limit."""
        query = cls.objects.filter(file_id=file_id).order_by("-revision_number")
        if limit is not None:
            query = query.limit(limit)
        return await query.all()

    @staticmethod
    @asynccontextmanager
    async def lock_document(file_id: str) -> AsyncGenerator[None]:
        async with atomic(using="office"):
            _ = await execute_raw(
                "SELECT pg_advisory_xact_lock(hashtext($1))", [file_id], using="office",
            )
            yield

    @classmethod
    async def remove_for_document(cls, file_id: str) -> None:
        _ = await cls.objects.filter(file_id=file_id).delete(using="office")

    @classmethod
    async def append(
        cls,
        *,
        file_id: str,
        revision_file_id: str,
        created_by_user_id: str,
    ) -> Self:
        """Добавляет следующую ревизию file_id под блокировкой. Первая — номер 1."""
        if file_id == revision_file_id:
            raise ValueError("Revision must have its own file ID")
        async with cls.lock_document(file_id):
            revisions = await cls.list_by_revision_number_desc(file_id, limit=1)
            latest = revisions[0] if len(revisions) > 0 else None
            revision_number = 1 if latest is None else latest.revision_number + 1
            return await cls.objects.create(
                instance=cls(
                    revision_id=uuid.uuid4().hex,
                    file_id=file_id,
                    revision_file_id=revision_file_id,
                    revision_number=revision_number,
                    created_by_user_id=created_by_user_id,
                    created_at=utcnow(),
                )
            )
