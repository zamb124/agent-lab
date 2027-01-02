"""One anonymous allowance per run, shared by all sessions issued for it."""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import ClassVar
from uuid import uuid4

from oxyde import Field as DbField
from oxyde import Index, atomic, execute_raw

from core.models.platform_model import PlatformModel, instant_field
from core.search.public import PublicSearchMode
from core.types import require_json_object

PUBLIC_SEARCH_ANONYMOUS_DAILY_LIMIT = 20
PUBLIC_SEARCH_RESEARCH_QUOTA_COST = 5


class SearchReservation(PlatformModel):
    """Only opaque references leave the issuer. Never store the question, IP or bearer."""

    __database_alias__: ClassVar[str | None] = "flows"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "public_search_reservations"
        indexes: list[Index] = [Index(["client_key", "slot"], unique=True), Index(["expires_at"])]

    reservation_id: str = DbField(db_pk=True)
    client_key: str = DbField()
    slot: str = DbField()
    units: int = DbField()
    spent: bool = DbField(default=False)
    expires_at: datetime = instant_field()

    @staticmethod
    async def _purge_expired() -> None:
        # Bounded garbage collection across inactive clients, without waiting
        # for another request's row. The expiry index also serves burst traffic.
        _ = await execute_raw(
            """DELETE FROM public_search_reservations WHERE reservation_id IN (
                   SELECT reservation_id FROM public_search_reservations
                    WHERE expires_at <= statement_timestamp()
                    ORDER BY expires_at LIMIT 32 FOR UPDATE SKIP LOCKED
               )""", [], using="flows",
        )

    @classmethod
    async def reserve(cls, *, client: str, mode: PublicSearchMode, run_id: str, ttl: int) -> tuple[str | None, int]:
        if mode == "source" or not run_id or not client or not 0 < ttl <= 900:
            raise ValueError("Invalid public search reservation")
        slot = hashlib.sha256(f"{mode}:{run_id}".encode()).hexdigest()
        units = PUBLIC_SEARCH_RESEARCH_QUOTA_COST if mode == "research" else 1
        async with atomic(using="flows"):
            # Serialize even the first two requests for an empty bucket. The lock
            # statement must precede the quota read at READ COMMITTED isolation.
            _ = await execute_raw(
                "SELECT pg_advisory_xact_lock(hashtextextended($1, 0)) IS NULL AS locked", [client], using="flows",
            )
            await cls._purge_expired()
            rows = await execute_raw(
                """
                WITH balance AS (
                    SELECT $4::int - coalesce(sum(units),0)::int AS remaining,
                           coalesce(bool_or(spent AND slot=$2),false) AS started
                      FROM public_search_reservations
                     WHERE client_key=$1 AND expires_at > statement_timestamp() AND (slot<>$2 OR spent)
                ), reserved AS (
                    INSERT INTO public_search_reservations AS r (reservation_id,client_key,slot,units,expires_at)
                    SELECT $3,$1,$2,$5::int,statement_timestamp()+make_interval(secs=>$6::int)
                      FROM balance WHERE NOT started AND remaining >= $5::int
                    ON CONFLICT (client_key,slot) DO UPDATE SET
                        reservation_id=CASE WHEN r.expires_at<=statement_timestamp()
                                            THEN excluded.reservation_id ELSE r.reservation_id END,
                        expires_at=greatest(r.expires_at,excluded.expires_at), units=excluded.units, spent=false
                    RETURNING reservation_id
                )
                SELECT (SELECT reservation_id FROM reserved) AS id,
                       CASE WHEN started THEN -2 WHEN remaining < $5::int THEN -1
                            ELSE remaining - $5::int END AS remaining
                  FROM balance
                """,
                [client, slot, uuid4().hex, PUBLIC_SEARCH_ANONYMOUS_DAILY_LIMIT, units, ttl], using="flows",
            )
        row = require_json_object(rows[0])
        key, remaining = row["id"], row["remaining"]
        if type(remaining) is not int or (remaining >= 0 and not isinstance(key, str)):
            raise ValueError("Unexpected search reservation response")
        return key if isinstance(key, str) else None, remaining

    @classmethod
    async def consume(cls, reservation_id: str) -> bool:
        """A nested transaction joins FlowDispatch. An aborted insert leaves the claim available."""
        async with atomic(using="flows"):
            _ = await execute_raw(
                """SELECT pg_advisory_xact_lock(hashtextextended(client_key, 0)) IS NULL AS locked
                     FROM public_search_reservations WHERE reservation_id=$1""", [reservation_id], using="flows",
            )
            rows = await execute_raw(
                """
                UPDATE public_search_reservations r SET spent=true, expires_at=coalesce((
                    SELECT min(other.expires_at) FROM public_search_reservations other
                     WHERE other.client_key=r.client_key AND other.spent AND other.expires_at>statement_timestamp()
                ), statement_timestamp()+interval '24 hours')
                WHERE r.reservation_id=$1 AND NOT spent AND expires_at>statement_timestamp()
                RETURNING reservation_id
                """, [reservation_id], using="flows",
            )
        return bool(rows)
