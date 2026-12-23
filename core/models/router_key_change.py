"""Append-only record of a Router key lifecycle transition."""

from datetime import datetime
from typing import ClassVar, Literal

from oxyde import Field as DbField
from oxyde import Index

from core.models.platform_model import PlatformModel, instant_field
from core.utils.time import utcnow

RouterKeyAction = Literal["issued", "paused", "resumed", "revoked"]


class RouterKeyChange(PlatformModel):
    """Append-only journal. No secret, hash, prefix or user-entered key name."""

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    change_id: str = DbField(db_pk=True)
    company_id: str = DbField()
    key_id: str = DbField()
    revision: int = DbField()
    actor_id: str = DbField()
    action: str = DbField()
    created_at: datetime = instant_field(default_factory=utcnow)

    class Meta:
        is_table: bool = True
        table_name: str = "router_key_changes"
        indexes: list[Index] = [Index(["company_id", "key_id", "revision"], unique=True)]

    @classmethod
    async def append(
        cls, *, company_id: str, key_id: str, revision: int, actor_id: str,
        action: RouterKeyAction,
    ) -> None:
        _ = await cls.objects.create(instance=cls(
            change_id=f"{key_id}:{revision}", company_id=company_id, key_id=key_id,
            actor_id=actor_id, action=action, revision=revision,
        ))
