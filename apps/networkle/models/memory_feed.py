"""Состояние постраничной загрузки. Один курсор на источник внутри банка."""

from datetime import datetime
from typing import ClassVar

from oxyde import Field as DbField

from core.models.platform_model import PlatformModel, instant_field
from core.utils.time import utcnow


class MemoryFeed(PlatformModel):
    __database_alias__: ClassVar[str | None] = "networkle"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "memory_feeds"

    feed_id: str = DbField(db_pk=True, max_length=200)
    page: int = 1
    cycles: int = 0
    checked_at: datetime = instant_field(default_factory=utcnow)
