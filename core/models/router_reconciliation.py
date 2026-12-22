"""Evidence from the authority that resolved a Router hold."""

from datetime import datetime
from typing import ClassVar

from oxyde import Field as DbField

from core.models.platform_model import PlatformModel, instant_field
from core.types import JsonObject
from core.utils.time import utcnow


class RouterReconciliation(PlatformModel):
    """An immutable attestation for an inconclusive operation, separate from its original receipt."""

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    operation_id: str = DbField(db_pk=True)
    company_id: str = DbField(db_index=True)
    evidence_digest: str = DbField(db_unique=True)
    authority_id: str = DbField()
    decision: JsonObject = DbField(db_type="JSONB")
    created_at: datetime = instant_field(default_factory=utcnow)

    class Meta:
        is_table: bool = True
        table_name: str = "router_reconciliations"

    async def insert_decision(self) -> None:
        _ = await type(self).objects.create(instance=self)
