"""One durable admission and its settlement in the shared Billing transaction."""

import json
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from decimal import Decimal
from typing import ClassVar, Literal, Self
from uuid import UUID

from oxyde import Field as DbField
from oxyde import Index, atomic, execute_raw
from oxyde.db.transaction import get_active_transaction

from core.config.models import FreeProviderQuota
from core.db.transaction import is_lock_contention, set_local_lock_timeout
from core.errors.boundary import PlatformUnavailableError
from core.models.identity_models.company import Company
from core.models.platform_model import PlatformModel, instant_field, numeric_field
from core.models.router_project_limit import RouterProjectLimit
from core.types import JsonObject, SqlParameterValue, require_json_object
from core.utils.time import parse_instant, utcnow

_ADMISSION_LOCK_MS = 1_500
# Both projections go through the JSON decoder. Preserve NUMERIC as text
# so the ledger, replay lookup and public price breakdown agree exactly.
_OPERATION_JSON = """(to_jsonb(r) || jsonb_build_object(
    'held_rub', r.held_rub::text, 'charged_rub', r.charged_rub::text
))::text"""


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
    review_stage: int = DbField(default=0)
    reservation_id: str | None = DbField(default=None)
    held_rub: Decimal = numeric_field(default=Decimal(0))
    charged_rub: Decimal | None = numeric_field(default=None)
    tariff: JsonObject | None = DbField(default=None, db_type="JSONB")
    receipt: JsonObject | None = DbField(default=None, db_type="JSONB")
    review_ticket_id: str | None = DbField(default=None)
    review_retry_at: datetime | None = instant_field(default=None)
    review_reported_at: datetime | None = instant_field(default=None)
    receipt_wire_digest: str | None = DbField(default=None, db_type="TEXT")
    pending_receipt: str | None = DbField(default=None, db_type="TEXT")
    receipt_proof: str | None = DbField(default=None, db_type="TEXT")
    receipt_retry_at: datetime | None = instant_field(default=None)
    receipt_attempts: int = DbField(default=0)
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
        try:
            async with atomic(using="shared"):
                # Both the principal and company locks must fit inside the control
                # request. PostgreSQL applies this limit to each lock separately.
                await set_local_lock_timeout("shared", _ADMISSION_LOCK_MS)
                if lock_principal is not None:
                    await lock_principal()
                yield await Company.lock_by_id(company_id)
        except RuntimeError as exc:
            if not is_lock_contention(exc):
                raise
            raise PlatformUnavailableError("Admission is busy", error_code="router_busy") from exc

    @classmethod
    async def free_pauses(cls, providers: list[str]) -> dict[str, int]:
        """A rate limit applies to this Free account, never to BYOK or another provider."""
        if not providers:
            return {}
        rows = await execute_raw(
            """
            SELECT tariff->>'provider' AS provider,
                   ceil(extract(epoch FROM max(updated_at + (receipt->>'provider_retry_after')::int
                       * interval '1 second') - statement_timestamp()))::integer AS retry_after
              FROM router_operations
             WHERE tariff->>'source' = 'platform_free'
               AND tariff->>'provider' IN (SELECT jsonb_array_elements_text($1::jsonb))
               AND state = 'rejected' AND receipt ? 'provider_retry_after'
               AND updated_at > statement_timestamp() - interval '24 hours'
             GROUP BY tariff->>'provider'
            """,
            [json.dumps(providers)], using="shared",
        )
        waits: dict[str, int] = {}
        for raw in rows:
            row = require_json_object(raw, "Free provider rejection")
            provider, delay = row["provider"], row["retry_after"]
            if not isinstance(provider, str) or type(delay) is not int:
                raise ValueError("Invalid provider delay")
            if delay > 0:
                waits[provider] = delay
        return waits

    @classmethod
    async def free_observation_time(cls) -> datetime:
        rows = await execute_raw(
            """SELECT to_char(clock_timestamp() AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"') AS observed_at""",
            [], using="shared",
        )
        return parse_instant(require_json_object(rows[0], "Free observation")["observed_at"])

    @classmethod
    async def count_free_since(cls, provider: str, since: datetime, *, exclude: str | None) -> int:
        """Charge in-flight admissions to a newly observed upstream allowance too."""
        rows = await execute_raw(
            """
            SELECT count(*) AS requests FROM router_operations
             WHERE tariff->>'source' = 'platform_free' AND tariff->>'provider' = $1
               AND created_at > $2::text::timestamptz - interval '24 hours'
               AND (state = 'admitted' OR created_at >= $2::text::timestamptz
                    OR updated_at >= $2::text::timestamptz)
               AND operation_id IS DISTINCT FROM $3::text
            """,
            [provider, since.isoformat(), exclude], using="shared",
        )
        requests = require_json_object(rows[0], "Free usage")["requests"]
        if type(requests) is not int or requests < 0:
            raise ValueError("Invalid Free usage")
        return requests

    @classmethod
    async def free_waits(cls, quotas: Mapping[str, FreeProviderQuota]) -> dict[str, int]:
        """One non-consuming snapshot for every candidate account, regardless of key and model count."""
        if not quotas:
            return {}
        rows = await execute_raw(
            """
            SELECT q.provider, w.retry_after
              FROM jsonb_to_recordset($1::jsonb) AS q(
                  provider text, requests_per_minute bigint, requests_per_day bigint, project_requests_per_minute bigint
              )
              CROSS JOIN LATERAL router_free_window(
                  q.provider, q.requests_per_minute, q.requests_per_day, q.project_requests_per_minute, NULL, NULL
              ) AS w
            """,
            [json.dumps([{"provider": name, **policy.model_dump()} for name, policy in quotas.items()])],
            using="shared",
        )
        result: dict[str, int] = {}
        for raw in rows:
            row = require_json_object(raw, "Free window")
            provider = row["provider"]
            if not isinstance(provider, str) or provider not in quotas or provider in result:
                raise ValueError("Invalid Free window provider")
            result[provider] = cls._retry_after(row)
        if len(result) != len(quotas):
            raise ValueError("Incomplete Free windows")
        return result

    @staticmethod
    def _retry_after(row: JsonObject) -> int:
        wait = row["retry_after"]
        if type(wait) is not int or not 0 <= wait <= 86400:
            raise ValueError("Invalid Free window response")
        return wait

    @classmethod
    async def free_window(
        cls, provider: str, quota: FreeProviderQuota | None, *, project: tuple[str, str],
    ) -> tuple[datetime, int]:
        """Lock exactly one account until the admission transaction commits or rolls back."""
        if get_active_transaction("shared") is None:
            raise RuntimeError("Free quota requires the admission transaction")
        company_id, project_id = project
        # The driver caches bind types per statement, even when the first use
        # has no quota. Keep all nullable parameters typed as text on the wire.
        rows = await execute_raw(
            """
            SELECT to_char(observed_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"') AS observed_at,
                   retry_after
              FROM router_free_window($1, $2::text::bigint, $3::text::bigint, $4::text::bigint, $5, $6)
            """,
            [provider, str(quota.requests_per_minute) if quota else None, str(quota.requests_per_day) if quota else None,
             str(quota.project_requests_per_minute) if quota else None, company_id, project_id],
            using="shared",
        )
        row = require_json_object(rows[0], "Free quota")
        return parse_instant(row["observed_at"]), cls._retry_after(row)

    async def insert_admission(self) -> None:
        _ = await type(self).objects.create(instance=self)

    def allows_reconnect(self) -> bool:
        return (
            self.state == "admitted" and self.receipt is None and self.pending_receipt is None
            and self.created_at + timedelta(seconds=180) > utcnow()
        )

    async def replace_network_path(self, path: JsonObject) -> None:
        """Only under the company and operation locks, before any provider delivery."""
        self.network_path = path
        self.updated_at = utcnow()
        _ = await self.save(update_fields=["network_path", "updated_at"])

    async def insert_usage(self, cost: Decimal, session_id: str | None, decision: JsonObject | None) -> str:
        """Use the same usage projection as the direct receipt writer, inside the settlement transaction."""
        if get_active_transaction("shared") is None:
            raise RuntimeError("Router usage requires the settlement transaction")
        rows = await execute_raw(
            """
            SELECT public.router_add_usage(r, $3, $4, $5::text::jsonb, $6::text::jsonb) AS usage_id
              FROM public.router_operations r WHERE r.company_id = $1 AND r.operation_id = $2
            """,
            [self.company_id, self.operation_id, str(cost), session_id,
             json.dumps(self.receipt) if self.receipt is not None else None,
             json.dumps(decision) if decision is not None else None],
            using="shared",
        )
        usage_id = require_json_object(rows[0], "Router usage")["usage_id"] if rows else None
        if not isinstance(usage_id, str) or not usage_id:
            raise ValueError("Router billing principal not found")
        return usage_id

    async def save_outcome(self) -> None:
        # free_pauses subtracts the database clock. A replica's skew must neither
        # extend a provider pause nor let another replica retry prematurely.
        pause = self.receipt is not None and "provider_retry_after" in self.receipt
        self.updated_at = await self.free_observation_time() if pause else utcnow()
        fields = ["receipt", "receipt_wire_digest", "state", "usage_id", "held_rub", "charged_rub", "updated_at"]
        if self.pending_receipt is not None:
            # Stop the lease in the same commit as the outcome. An independent
            # decision retains any undelivered original for investigation.
            self.receipt_retry_at = None
            fields.append("receipt_retry_at")
            if self.receipt is not None:
                self.pending_receipt = None
                self.receipt_proof = None
                fields.extend(["pending_receipt", "receipt_proof"])
        if self.endpoint == "audio/vad/stream" and self.state == "reconciliation" and self.review_stage:
            # Age-only notices for a live stream cannot suppress an actual interrupted-session alert.
            self.review_stage = 0
            fields.append("review_stage")
        _ = await self.save(update_fields=fields)

    @classmethod
    async def check_storage(cls) -> None:
        """Require admission contracts on the writer, without issuing or consuming a grant."""
        rows = await execute_raw(
            """
            SELECT NOT pg_catalog.pg_is_in_recovery()
               AND current_setting('transaction_read_only') = 'off'
               AND has_table_privilege(to_regclass('public.router_operations'), 'INSERT')
               AND NOT EXISTS (
                   SELECT FROM unnest(ARRAY['receipt', 'pending_receipt', 'receipt_wire_digest',
                                            'receipt_proof', 'receipt_retry_at', 'review_reported_at']) AS required(name)
                   WHERE NOT EXISTS (
                       SELECT FROM pg_catalog.pg_attribute a
                       WHERE a.attrelid = to_regclass('public.router_operations')
                         AND a.attname = required.name AND NOT a.attisdropped
                         AND has_column_privilege(a.attrelid, a.attnum, 'SELECT')
                         AND (a.attname = 'review_reported_at' OR has_column_privilege(a.attrelid, a.attnum, 'UPDATE'))
                   )
               ) AND has_function_privilege(to_regprocedure('public.router_key_access(text,boolean)'), 'EXECUTE')
               AND has_function_privilege(to_regprocedure('public.company_grant_snapshot(text,text)'), 'EXECUTE')
               AND to_regprocedure('public.router_identity(text)') IS NOT NULL
               AND has_function_privilege(to_regprocedure(
                   'public.router_add_usage(public.router_operations,text,text,jsonb,jsonb)'
               ), 'EXECUTE')
               AND has_function_privilege(to_regprocedure(
                   'public.router_free_window(text,bigint,bigint,bigint,text,text)'
               ), 'EXECUTE') AS ready
            """,
            [], using="shared",
        )
        if require_json_object(rows[0], "Router storage")["ready"] is not True:
            raise PlatformUnavailableError("Router storage is not ready", error_code="router_unavailable")

    @classmethod
    async def by_scope_digest(cls, company_id: str, digest: str) -> Self | None:
        return await cls.objects.filter(company_id=company_id, scope_digest=digest).get_or_none()

    @classmethod
    async def receipt_company_id(cls, operation_id: str) -> str:
        """Resolve the lock owner. Only the locked operation can supply the network path."""
        rows = await cls.objects.filter(operation_id=operation_id).values("company_id").all()
        if not rows:
            raise ValueError("Missing Router network binding")
        company_id = require_json_object(rows[0], "router receipt binding")["company_id"]
        if not isinstance(company_id, str) or not company_id:
            raise ValueError("Missing Router network binding")
        return company_id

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
            f"""
            SELECT CASE WHEN $4::boolean THEN
                (SELECT COALESCE(SUM(held_rub), 0)::text FROM router_operations
                 WHERE company_id=$1 AND held_rub > 0) ELSE '0' END AS held,
                (SELECT {_OPERATION_JSON} FROM router_operations r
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
            f"SELECT {_OPERATION_JSON} AS item FROM router_operations r WHERE {where} "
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
    async def claim_review_delivery_by_retry_at_asc(cls, company_id: str | None) -> list[str]:
        """Lease a bounded batch independently of flagging. No Worktracker call holds a row lock."""
        rows = await execute_raw(
            """
            WITH due AS (
                SELECT o.operation_id FROM router_operations o
                 WHERE o.state = 'reconciliation' AND o.review_stage > 0 AND o.review_reported_at IS NULL
                   AND coalesce(o.review_retry_at, o.created_at) <= statement_timestamp()
                   AND ($1::text IS NULL OR o.company_id = $1)
                 ORDER BY coalesce(o.review_retry_at, o.created_at), o.operation_id
                 LIMIT 16 FOR UPDATE SKIP LOCKED
            )
            UPDATE router_operations o SET review_retry_at = statement_timestamp() + interval '2 minutes'
              FROM due WHERE o.operation_id = due.operation_id RETURNING o.operation_id
            """,
            [company_id], using="shared",
        )
        result: list[str] = []
        for raw in rows:
            operation_id = require_json_object(raw, "Router review delivery")["operation_id"]
            if not isinstance(operation_id, str):
                raise TypeError("Invalid review operation")
            result.append(operation_id)
        return result

    @classmethod
    async def acknowledge_review(cls, operation_id: str, ticket_id: str) -> None:
        """A late settlement may have won while the ticket was in flight. Preserve its reference."""
        _ = await cls.objects.filter(operation_id=operation_id, review_reported_at__isnull=True).update(
            review_ticket_id=ticket_id, review_reported_at=utcnow(), review_retry_at=None,
        )

    @classmethod
    async def flag_overdue(cls, company_id: str | None = None) -> list[JsonObject]:
        """Only safe alert fields leave the ledger. One bounded, lock-skipping SQL statement."""
        rows = await execute_raw(
            "SELECT operation_id, company_id, review_stage, reason FROM router_review_due($1)",
            [company_id], using="shared",
        )
        return [require_json_object(row, "Router review") for row in rows]
