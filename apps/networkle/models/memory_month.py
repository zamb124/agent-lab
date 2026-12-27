"""Company allowance for Linnex Memory. Monetary settlement is disabled."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import atomic, execute_raw

from apps.networkle.models.networkle_entity import NetworkleEntity
from core.clients.networkle_memory import MemoryAllowance
from core.config import is_testing
from core.errors.boundary import PlatformConflictError
from core.models.base import StrictBaseModel
from core.models.identity_models import Namespace
from core.models.platform_model import PlatformModel
from core.test_scope import resolve_test_scope
from core.utils.time import utcnow


class _FreePlan(StrictBaseModel):
    searches: int
    writes: int
    write_kib: int
    storage_mib: int


_PLAN = _FreePlan.model_validate_json(
    (Path(__file__).resolve().parents[3] / "core/billing/memory_allowance.json").read_bytes()
)
SEARCH_LIMIT = _PLAN.searches
WRITE_LIMIT = _PLAN.writes
WRITE_UNIT_BYTES = _PLAN.write_kib * 1024
STORAGE_LIMIT = _PLAN.storage_mib * 1024 * 1024


def write_units(content: str) -> int:
    return max(1, (len(content.encode()) + WRITE_UNIT_BYTES - 1) // WRITE_UNIT_BYTES)


class MemoryMonth(PlatformModel):
    """Serialize short accounting transactions per company across all banks."""

    __database_alias__: ClassVar[str | None] = "networkle"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "memory_months"

    memory_month_id: str = DbField(db_pk=True, max_length=128)
    searches: int = DbField(default=0)
    writes: int = DbField(default=0)

    @staticmethod
    def key(company_id: str, at: datetime) -> str:
        if not company_id.strip() or at.tzinfo is None:
            raise ValueError("Company and timezone required")
        # A test may exercise the real monthly limit across HTTP and worker
        # processes. Keep other tests of the same company out of that ledger.
        if is_testing() and (scope := resolve_test_scope()):
            company_id = "test:" + sha256(f"{scope}\0{company_id}".encode()).hexdigest()
        return f"{at.astimezone(UTC):%Y-%m}:{company_id}"

    @classmethod
    async def _locked(cls, company_id: str, key: str) -> Self:
        _ = await execute_raw(
            "SELECT pg_advisory_xact_lock(hashtextextended($1, 0)) IS NULL AS locked",
            [f"memory.allowance:{company_id}"], using="networkle",
        )
        return await cls.get(key) or cls(memory_month_id=key)

    @classmethod
    async def allowance(cls, company_id: str) -> MemoryAllowance:
        now = utcnow()
        row = await cls.get(cls.key(company_id, now))
        names = await Namespace.memory_bank_names_by_name_asc(company_id)
        return MemoryAllowance(
            search_limit=SEARCH_LIMIT, searches_used=row.searches if row else 0,
            write_limit=WRITE_LIMIT, writes_used=row.writes if row else 0,
            write_unit_bytes=WRITE_UNIT_BYTES,
            storage_limit_bytes=STORAGE_LIMIT,
            storage_used_bytes=await NetworkleEntity.memory_storage_bytes(company_id, names),
            renews_at=datetime(now.year + now.month // 12, now.month % 12 + 1, 1, tzinfo=UTC),
        )

    @classmethod
    @asynccontextmanager
    async def search(cls, company_id: str) -> AsyncGenerator[None]:
        """Reserve before retrieval. Release failures in the original month, outside the search."""
        key = cls.key(company_id, utcnow())
        async with atomic(using="networkle"):
            row = await cls._locked(company_id, key)
            if row.searches >= SEARCH_LIMIT:
                raise PlatformConflictError("Memory search allowance exhausted", error_code="memory_search_limit")
            row.searches += 1
            _ = await cls.set(row)
        succeeded = False
        try:
            yield
            succeeded = True
        finally:
            if not succeeded:
                async with atomic(using="networkle"):
                    row = await cls._locked(company_id, key)
                    row.searches -= 1
                    _ = await cls.set(row)

    @classmethod
    @asynccontextmanager
    async def write(cls, bank: Namespace, *, units: int) -> AsyncGenerator[str | None]:
        """Commit the write and its charge together. Yield the month for compensation."""
        if units < 0:
            raise ValueError("Invalid memory write size")
        if not bank.networkle_settings or not bank.networkle_settings.agent_memory_bank:
            yield None
            return
        company = bank.company_id
        names = await Namespace.memory_bank_names_by_name_asc(company)
        if bank.name not in names:
            raise PlatformConflictError("Memory bank unavailable")
        async with atomic(using="networkle"):
            row = await cls._locked(company, cls.key(company, utcnow()))
            if row.writes + units > WRITE_LIMIT:
                raise PlatformConflictError("Memory write allowance exhausted", error_code="memory_write_limit")
            before = await NetworkleEntity.memory_storage_bytes(company, names) if not units else 0
            yield row.memory_month_id
            used = await NetworkleEntity.memory_storage_bytes(company, names)
            if used > max(before, STORAGE_LIMIT):
                raise PlatformConflictError("Memory storage exhausted", error_code="memory_storage_limit")
            if units:
                row.writes += units
                _ = await cls.set(row)

    @classmethod
    async def refund_write(cls, company_id: str, month_id: str, units: int) -> None:
        """Return the original charge in the transaction removing a failed creation."""
        row = await cls._locked(company_id, month_id)
        if units <= 0 or row.writes < units:
            raise ValueError("Invalid memory write refund")
        row.writes -= units
        _ = await cls.set(row)
