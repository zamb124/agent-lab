"""Current SYSTEM decision for each external provider. A revocation keeps its version."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Self

from oxyde import Field as DbField

from core.models.platform_model import PlatformModel, instant_field
from core.types import JsonObject
from core.utils.time import utcnow


class FreeProviderApproval(PlatformModel):
    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    provider: str = DbField(db_pk=True, max_length=64)
    change_id: str = DbField()
    actor_id: str = DbField()
    revision: str = DbField(max_length=64)
    valid_until: datetime | None = instant_field(default=None)
    quota: JsonObject | None = DbField(default=None, db_type="JSONB")
    updated_at: datetime = instant_field(default_factory=utcnow)

    class Meta:
        is_table: bool = True
        table_name: str = "free_provider_approvals"

    @classmethod
    async def lock_by_provider(cls, provider: str, *, editing: bool) -> Self | None:
        # Parallel grants share the lock. A revocation waits for admissions already in flight.
        query = cls.objects.filter(provider=provider)
        return await (query.for_update() if editing else query.for_share()).get_or_none()
