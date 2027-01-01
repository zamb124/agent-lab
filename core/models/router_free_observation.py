"""Last verified account limits, shared by discovery and transactional admission."""

from datetime import datetime
from typing import ClassVar

from oxyde import Field as DbField
from oxyde import execute_raw

from core.models.platform_model import PlatformModel, instant_field
from core.types import JsonObject, require_json_object


class RouterFreeObservation(PlatformModel):
    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    revision: str = DbField(db_pk=True)
    observed_at: datetime = instant_field()
    proof: JsonObject | None = DbField(default=None, db_type="JSONB")

    class Meta:
        is_table: bool = True
        table_name: str = "router_free_observations"

    @classmethod
    async def record_free_limits(cls, revision: str, observed: datetime, proof: str | None) -> None:
        """Keep a tombstone on failure. A slow earlier probe must not resurrect its allowance."""
        _ = await execute_raw(
            """
            INSERT INTO router_free_observations AS o (revision, observed_at, proof)
            VALUES ($1, $2::text::timestamptz, $3::text::jsonb)
            ON CONFLICT (revision) DO UPDATE SET observed_at = excluded.observed_at, proof = excluded.proof
            WHERE o.observed_at < excluded.observed_at
            """,
            [revision, observed.isoformat(), proof], using="shared",
        )

    @classmethod
    async def read_free_limits(cls, revision: str) -> str | None:
        rows = await execute_raw(
            """SELECT proof::text AS proof FROM router_free_observations WHERE revision=$1
               AND observed_at BETWEEN clock_timestamp() - interval '300 seconds' AND clock_timestamp()""",
            [revision], using="shared",
        )
        value = require_json_object(rows[0])["proof"] if rows else None
        return value if isinstance(value, str) else None
