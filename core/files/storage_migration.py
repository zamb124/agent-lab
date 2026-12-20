"""Фоновый перенос файлов компании между хранилищами."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import ClassVar, Self

from oxyde import Field as DbField

from core.models.platform_model import PlatformModel, instant_field
from core.utils.time import utcnow


class StorageMigrationState(StrEnum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class StorageMigration(PlatformModel):
    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    storage_migration_id: str = DbField(db_pk=True)

    class Meta:
        is_table: bool = True
        table_name: str = "storage_migrations"

    company_id: str = DbField(db_index=True)
    source_storage_id: str = DbField(db_index=True)
    target_storage_id: str = DbField()
    state: str = DbField(default=StorageMigrationState.RUNNING.value, db_index=True)
    files_total: int = DbField(default=0)
    files_moved: int = DbField(default=0)
    bytes_moved: int = DbField(default=0)
    last_error: str | None = DbField(default=None, db_type="TEXT")
    cursor: str | None = DbField(default=None)
    created_at: datetime = instant_field(default_factory=utcnow)
    updated_at: datetime = instant_field(default_factory=utcnow)

    @classmethod
    async def running_for_source(cls, source_storage_id: str, *, company_id: str) -> Self | None:
        rows = await (
            cls.objects.filter(
                source_storage_id=source_storage_id, company_id=company_id,
                state=StorageMigrationState.RUNNING.value,
            )
            .limit(1)
            .all()
        )
        if not rows:
            return None
        return rows[0]
