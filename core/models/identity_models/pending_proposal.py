"""Short-lived offers and quotes. Only confirmed originals enter the immutable journal."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Literal
from uuid import uuid4

from oxyde import Field as DbField
from oxyde import execute_raw

from core.models.identity_models.legal_record import OFFER_LIFETIME, LegalRecord
from core.models.platform_model import PlatformModel, instant_field
from core.types import JsonObject


class PendingProposal(PlatformModel):
    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    proposal_id: str = DbField(db_pk=True)
    expires_at: datetime = instant_field(db_index=True)
    body: str = DbField(db_type="TEXT")
    digest: str = DbField(max_length=64)

    class Meta:
        is_table: bool = True
        table_name: str = "pending_proposals"

    @classmethod
    async def present(
        cls, *, actor_id: str, purpose: Literal["offered", "quoted"], subject_id: str, host: str, data: JsonObject,
    ) -> LegalRecord:
        original = LegalRecord.compose(
            record_id=uuid4().hex, actor_id=actor_id, purpose=purpose, subject_id=subject_id, host=host, data=data,
        )
        _ = await cls.objects.create(instance=cls(
            proposal_id=original.record_id, expires_at=original.recorded_at + OFFER_LIFETIME,
            body=original.body, digest=original.digest,
        ))
        return original

    @classmethod
    async def lock_original(cls, proposal_id: str) -> LegalRecord | None:
        """Hold through confirmation. A competing transaction may already have archived the exact bytes."""
        pending = await cls.objects.filter(proposal_id=proposal_id).for_update().get_or_none()
        if pending is None:
            return await LegalRecord.lock(proposal_id)
        original = LegalRecord.from_envelope(pending.body, pending.digest)
        if (original.record_id != proposal_id or original.purpose not in ("offered", "quoted")
                or original.recorded_at + OFFER_LIFETIME != pending.expires_at):
            raise ValueError("Invalid pending proposal")
        return original

    @classmethod
    async def archive(cls, original: LegalRecord) -> None:
        """Caller holds the row lock in the transaction that creates the receipt."""
        if not await cls.delete_by_id(original.record_id):
            raise ValueError("Missing pending proposal")
        _ = await LegalRecord.objects.create(instance=original)

    @classmethod
    async def purge_expired_by_expires_at_and_proposal_id_asc(cls) -> int:
        """Bound each batch and leave in-flight confirmations to their own transaction."""
        rows = await execute_raw(
            """
            WITH due AS (
                SELECT proposal_id FROM pending_proposals
                WHERE expires_at <= CURRENT_TIMESTAMP
                ORDER BY expires_at, proposal_id LIMIT 1000 FOR UPDATE SKIP LOCKED
            )
            DELETE FROM pending_proposals p USING due
            WHERE p.proposal_id = due.proposal_id RETURNING 1 AS removed
            """, [], using="shared",
        )
        return len(rows)
