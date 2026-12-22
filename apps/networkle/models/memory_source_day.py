"""Закрытый журнал обнаружения публикаций. Не участвует в поиске агента."""

from datetime import date, datetime
from typing import ClassVar, Self

from oxyde import Field as DbField

from core.models.platform_model import PlatformModel, instant_field
from core.types import JsonObject
from core.utils.time import utcnow


class MemorySourceDay(PlatformModel):
    __database_alias__: ClassVar[str | None] = "networkle"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "memory_source_days"
        unique_together: list[tuple[str, str]] = [("source", "day")]

    snapshot_id: str = DbField(db_pk=True, max_length=160)
    source: str = DbField(max_length=100)
    day: date
    catalog: JsonObject = DbField(db_type="JSONB")
    checked_at: datetime = instant_field(default_factory=utcnow)

    @classmethod
    async def first_by_day_desc(cls, source: str) -> Self | None:
        return await cls.objects.filter(source=source).order_by("-day").first()
