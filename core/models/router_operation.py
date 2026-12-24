"""One durable admission and its settlement in the shared Billing transaction."""

from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from decimal import Decimal
from typing import ClassVar, Literal, Self
from uuid import UUID

from oxyde import Field as DbField
from oxyde import Index, atomic, execute_raw

from core.models.identity_models.company import Company
from core.models.platform_model import PlatformModel, instant_field, numeric_field
from core.models.router_project_limit import RouterProjectLimit
from core.types import JsonObject, SqlParameterValue, require_json_object
from core.utils.time import utcnow


class RouterOperation(PlatformModel):
    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    operation_id: str = DbField(db_pk=True)
    parent_id: str | None = DbField(default=None)
    selection_digest: str | None = DbField(default=None)
    model_attempt: int | None = DbField(default=None)
    company_id: str = DbField(db_index=True)
    project_id: str = DbField()
    user_id: str = DbField()
    principal_id: str = DbField()
    connection_revision: str = DbField()
    request_digest: str = DbField()
    scope_digest: str = DbField(db_unique=True)
    endpoint: str = DbField()
    model_id: str = DbField()
    model_selection: JsonObject | None = DbField(default=None, db_type="JSONB")
    cost_origin: str = DbField()
    network_path: JsonObject | None = DbField(default=None, db_type="JSONB")
    state: str = DbField(default="admitted")
    reservation_id: str | None = DbField(default=None)
    held_rub: Decimal = numeric_field(default=Decimal(0))
    charged_rub: Decimal | None = numeric_field(default=None)
    tariff: JsonObject | None = DbField(default=None, db_type="JSONB")
    receipt: JsonObject | None = DbField(default=None, db_type="JSONB")
    usage_id: str | None = DbField(default=None)
    created_at: datetime = instant_field(default_factory=utcnow)
    updated_at: datetime = instant_field(default_factory=utcnow)

    class Meta:
        is_table: bool = True
        table_name: str = "router_operations"
        indexes: list[Index] = [
            Index(["company_id", "principal_id", "created_at"]),
            Index(["company_id", "project_id", "created_at"]),
            Index(["parent_id"], where="parent_id IS NOT NULL"),
            Index(["company_id", "state"], where="held_rub > 0"),
        ]

    @classmethod
    @asynccontextmanager
    async def lock_admission(
        cls, company_id: str, lock_principal: Callable[[], Awaitable[None]] | None,
    ) -> AsyncGenerator[Company]:
        """One transaction, always principal before company. Roll back both on any failure."""
        async with atomic(using="shared"):
            if lock_principal is not None:
                await lock_principal()
            yield await Company.for_billing(company_id)

    async def insert_admission(self) -> None:
        _ = await type(self).objects.create(instance=self)

    def allows_reconnect(self) -> bool:
        return (
            self.state == "admitted" and self.receipt is None
            and self.created_at + timedelta(seconds=180) > utcnow()
        )

    async def replace_network_path(self, path: JsonObject) -> None:
        """Only under the company and operation locks, before any provider delivery."""
        self.network_path = path
        self.updated_at = utcnow()
        _ = await self.save(update_fields=["network_path", "updated_at"])

    async def save_outcome(self) -> None:
        self.updated_at = utcnow()
        _ = await self.save(update_fields=["receipt", "state", "usage_id", "held_rub", "charged_rub", "updated_at"])

    @classmethod
    async def check_storage(cls) -> None:
        """An empty ledger is healthy. The query must succeed before accepting operations."""
        _ = await cls.objects.filter().exists()

    @classmethod
    async def by_scope_digest(cls, company_id: str, digest: str) -> Self | None:
        return await cls.objects.filter(company_id=company_id, scope_digest=digest).get_or_none()

    @classmethod
    async def for_settlement(cls, company_id: str, operation_id: str) -> Self | None:
        return await cls.objects.filter(company_id=company_id, operation_id=operation_id).for_update().get_or_none()

    @classmethod
    async def held_for_company(cls, company_id: str) -> Decimal:
        held, _, _ = await cls.admission_snapshot(company_id, None, project_id=None, managed=True)
        return held

    @classmethod
    async def admission_snapshot(
        cls, company_id: str, scope: str | None, *, project_id: str | None, managed: bool,
    ) -> tuple[Decimal, Self | None, RouterProjectLimit | None]:
        """One indexed read after the company lock. BYOK never scans financial holds."""
        rows = await execute_raw(
            """
            SELECT CASE WHEN $4::boolean THEN
                (SELECT COALESCE(SUM(held_rub), 0)::text FROM router_operations
                 WHERE company_id=$1 AND held_rub > 0) ELSE '0' END AS held,
                (SELECT row_to_json(r)::text FROM router_operations r
                 WHERE r.company_id=$1 AND r.scope_digest=$2::text) AS prior,
                (SELECT (to_jsonb(p) || jsonb_build_object(
                    'managed_daily_limit_rub', p.managed_daily_limit_rub::text))::text
                 FROM router_project_limits p WHERE p.company_id=$1 AND p.project_id=$3::text) AS policy
            """,
            [company_id, scope, project_id, managed],
            using="shared",
        )
        row = require_json_object(rows[0], "router admission")
        held, prior, policy = row["held"], row["prior"], row["policy"]
        if (not isinstance(held, str) or (prior is not None and not isinstance(prior, str))
                or (policy is not None and not isinstance(policy, str))):
            raise TypeError("Invalid Router admission snapshot")
        return (
            Decimal(held),
            cls.model_validate_json(prior) if prior is not None else None,
            RouterProjectLimit.model_validate_json(policy) if policy is not None else None,
        )

    @classmethod
    async def daily_totals(
        cls, company_id: str, group: Literal["principal_id", "project_id"], ids: list[str],
        since: datetime, until: datetime,
    ) -> dict[str, tuple[Decimal, Decimal, int]]:
        """Aggregate admissions, including revoked keys. Never group by a client-supplied column."""
        if not ids:
            return {}
        column = "project_id" if group == "project_id" else "principal_id"
        placeholders = ", ".join(f"${index}" for index in range(4, 4 + len(ids)))
        rows = await execute_raw(
            f"SELECT {column}, COALESCE(SUM(charged_rub),0)::text AS charged, SUM(held_rub)::text AS held, "
            + "COUNT(*) FILTER (WHERE cost_origin='company') AS byok "
            + "FROM router_operations WHERE company_id=$1 AND created_at >= $2 AND created_at < $3 "
            + f"AND {column} IN ({placeholders}) GROUP BY {column}",
            [company_id, since, until, *ids],
            using="shared",
        )
        result: dict[str, tuple[Decimal, Decimal, int]] = {}
        for raw in rows:
            row = require_json_object(raw, "router daily budget")
            subject, charged, held, byok = row[column], row["charged"], row["held"], row["byok"]
            if not isinstance(subject, str) or not isinstance(charged, str) or not isinstance(held, str) or not isinstance(byok, int):
                raise TypeError("Invalid Router daily total")
            result[subject] = Decimal(charged), Decimal(held), byok
        return result

    @classmethod
    async def project_by_created_at_desc(
        cls, company_id: str, project_id: str, *, limit: int, key_id: str | None,
        operation_id: UUID | None, before: tuple[datetime, str] | None,
    ) -> list[Self]:
        """Bounded read of one company's project, independent of key rotation."""
        if not 1 <= limit <= 100:
            raise ValueError("Invalid Router activity limit")
        # Oxyde does not support __lt on text. Compare the exact ORDER BY pair
        # in PostgreSQL so equal timestamps cannot skip or repeat operations.
        params: list[SqlParameterValue] = [company_id, project_id, limit]
        where = "company_id = $1 AND project_id = $2"
        if before is not None:
            params.extend(before)
            where += " AND (created_at, operation_id) < ($4::timestamptz, $5::text)"
        if key_id is not None:
            params.append(key_id)
            where += f" AND principal_id = ${len(params)}"
        if operation_id is not None:
            params.append(str(operation_id))
            where += f" AND (operation_id = ${len(params)} OR parent_id = ${len(params)})"
        rows = await execute_raw(
            f"SELECT row_to_json(r)::text AS item FROM router_operations r WHERE {where} "
            + "ORDER BY created_at DESC, operation_id DESC LIMIT $3",
            params,
            using="shared",
        )
        operations: list[Self] = []
        for row in rows:
            item = require_json_object(row, "router activity")["item"]
            if not isinstance(item, str):
                raise TypeError("Invalid Router activity row")
            operations.append(cls.model_validate_json(item))
        return operations

    @classmethod
    async def pending_by_created_at_asc(cls, company_id: str, before: datetime, *, limit: int) -> list[Self]:
        if not 1 <= limit <= 500:
            raise ValueError("Invalid reconciliation page size")
        return await (
            cls.objects.filter(company_id=company_id, state__in=["admitted", "reconciliation"], created_at__lt=before)
            .order_by("created_at", "operation_id")
            .limit(limit)
            .all()
        )
