"""Общее время компании за календарный месяц UTC."""

from datetime import UTC, datetime
from pathlib import Path
from typing import ClassVar

from oxyde import Field as DbField

from core.models.base import StrictBaseModel
from core.models.platform_model import PlatformModel
from core.utils.time import Instant, utcnow

INCLUDED_MS = int((Path(__file__).resolve().parents[1] / "billing/sandbox_included_ms").read_text())
PRICE_PER_SECOND = 0.01
COMPUTE_RESOURCE = "sandbox:millisecond"


class SandboxAllowance(StrictBaseModel):
    included_ms: int
    remaining_ms: int
    price_per_second: float
    renews_at: Instant


class SandboxMonth(PlatformModel):
    """Одна строка на компанию и период. Остаток не зависит от запаздывания settlement."""

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    sandbox_month_id: str = DbField(db_pk=True, db_type="TEXT")
    elapsed_us: int = DbField(default=0, db_type="BIGINT")

    class Meta:
        is_table: bool = True
        table_name: str = "sandbox_months"

    @staticmethod
    def key(company_id: str, at: datetime) -> str:
        if not company_id.strip() or at.tzinfo is None:
            raise ValueError("company and UTC timestamp required")
        return f"{at.astimezone(UTC):%Y-%m}:{company_id}"

    @classmethod
    async def allowance(cls, company_id: str, at: datetime | None = None) -> SandboxAllowance:
        if at is None:
            at = utcnow()
        current = await cls.get(cls.key(company_id, at))
        month = at.astimezone(UTC)
        renewal = datetime(month.year + month.month // 12, month.month % 12 + 1, 1, tzinfo=UTC)
        elapsed = current.elapsed_us if current else 0
        return SandboxAllowance(
            included_ms=INCLUDED_MS, remaining_ms=max(0, INCLUDED_MS - elapsed // 1000),
            price_per_second=PRICE_PER_SECOND, renews_at=renewal,
        )
