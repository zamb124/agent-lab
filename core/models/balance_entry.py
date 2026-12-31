"""One immutable RUB transfer. Its two legs are projected by balance_postings."""

from datetime import datetime
from decimal import Decimal
from typing import ClassVar, Self
from uuid import uuid4

from oxyde import Field as DbField
from oxyde import Index, execute_raw
from pydantic import BaseModel

from core.models.platform_model import PlatformModel, instant_field, numeric_field, numeric_text
from core.types import require_json_object
from core.utils.time import utcnow


class AcquiringMovement(BaseModel):
    order: str
    payment: str
    kopecks: int
    historical: bool = False
    issue: str | None = None


class BalanceEntry(PlatformModel):
    """The company and the counter-account always see opposite amounts of one transfer."""

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    entry_id: str = DbField(db_pk=True)
    company_id: str = DbField()
    position: int = DbField(db_type="BIGINT")
    kind: str = DbField()
    reference: str = DbField()
    actor_id: str = DbField()
    delta: Decimal = numeric_field()
    balance_after: Decimal = numeric_field()
    spent_after: Decimal = numeric_field()
    period_start: datetime = instant_field()
    created_at: datetime = instant_field(default_factory=utcnow)

    class Meta:
        is_table: bool = True
        table_name: str = "balance_entries"
        indexes: list[Index] = [
            Index(["company_id", "position"], unique=True),
            Index(["company_id", "kind", "reference"], unique=True),
            Index(["kind", "created_at"]),
        ]

    @classmethod
    async def post(
        cls, *, company_id: str, position: int, kind: str, reference: str, actor_id: str,
        amount: Decimal, balance: Decimal, spent: Decimal, period: datetime, rollover_period: datetime | None,
    ) -> Self:
        """Caller owns the company lock. The INSERT trigger advances its projection atomically."""
        if not amount.is_finite():
            raise ValueError("Non-finite balance movement")
        if not reference.strip() or not actor_id.strip() or (kind == "period") != (rollover_period is not None):
            raise ValueError("Invalid financial attribution")
        rows = await execute_raw(
            """
            INSERT INTO balance_entries
                (entry_id,company_id,position,kind,reference,actor_id,delta,
                 balance_after,spent_after,period_start,created_at)
            SELECT $1,company_id,balance_version+1,$2::text,$3,$4,$5::text::numeric,
                   balance+$5::text::numeric,
                   CASE $2::text WHEN 'period' THEN 0 WHEN 'usage'
                        THEN current_month_spent-$5::text::numeric ELSE current_month_spent END,
                   $6::text::timestamptz,clock_timestamp()
            FROM companies WHERE company_id=$7 AND balance_version=$8
                AND balance=$9::text::numeric AND current_month_spent=$10::text::numeric
                AND billing_period_start=$11::text::timestamptz
            RETURNING entry_id, company_id, position, kind, reference, actor_id, delta::text,
                      balance_after::text,spent_after::text,period_start,created_at
            """,
            [str(uuid4()), kind, reference, actor_id, numeric_text(amount), (rollover_period or period).isoformat(),
             company_id, position, numeric_text(balance), numeric_text(spent), period.isoformat()],
            using="shared",
        )
        if not rows:
            raise ValueError("Company financial state changed")
        return cls.model_validate(rows[0])

    @classmethod
    async def for_company_by_position_asc(cls, company_id: str, *, after: int = -1, limit: int = 100) -> list[Self]:
        return await cls.objects.filter(company_id=company_id, position__gt=after).order_by("position").limit(limit).all()

    @classmethod
    async def discrepancies_by_company_id_asc(cls, company_id: str | None = None) -> dict[str, int]:
        """One MVCC snapshot. Replay every prefix, not just totals that can cancel out."""
        rows = await execute_raw(
            """
            WITH history AS (
                SELECT e.*,
                    row_number() OVER seq - 1 AS expected_position,
                    sum(delta) OVER seq AS reconstructed,
                    first_value(created_at) OVER seq AS opened,
                    sum(CASE WHEN kind='opening' THEN spent_after WHEN kind='usage' THEN -delta
                             ELSE 0 END) OVER (PARTITION BY company_id,period_start ORDER BY position) AS used,
                    lag(period_start) OVER seq AS previous_period
                FROM balance_entries e
                WHERE ($1::text IS NULL OR company_id=$1)
                WINDOW seq AS (PARTITION BY company_id ORDER BY position)
            ), faults AS (
                SELECT h.company_id FROM history h
                LEFT JOIN payment_transactions p ON h.kind IN ('tinkoff','invoice','grant','refund')
                    AND p.transaction_id=h.reference AND p.company_id=h.company_id
                LEFT JOIN usage u ON h.kind='usage' AND u.usage_id=h.reference AND u.company_id=h.company_id
                LEFT JOIN external_payment_claims x ON h.kind IN ('tinkoff','invoice','refund')
                    AND x.claim_id=p.payment_provider::text || ':' || p.external_payment_id
                WHERE h.position<>h.expected_position OR h.balance_after<>h.reconstructed OR h.used<>h.spent_after
                    OR CASE WHEN h.kind='period' THEN h.period_start<=h.previous_period
                            ELSE h.period_start<>h.previous_period END
                    OR (h.kind='usage' AND (u.cost IS DISTINCT FROM -h.delta OR u.user_id<>h.actor_id))
                    OR (h.kind IN ('invoice','tinkoff','refund','grant') AND
                        (p.amount IS DISTINCT FROM abs(h.delta) OR NOT p.balance_applied
                         OR p.payment_provider::text<>CASE WHEN h.kind='refund' THEN 'tinkoff' ELSE h.kind END
                         OR (h.kind='refund' AND p.status<>'refunded')
                         OR (h.kind<>'grant' AND x.transaction_id IS DISTINCT FROM p.transaction_id)))
                UNION ALL
                SELECT c.company_id FROM companies c
                LEFT JOIN history h ON h.company_id=c.company_id AND h.position=c.balance_version
                WHERE ($1::text IS NULL OR c.company_id=$1)
                  AND (c.balance IS DISTINCT FROM h.balance_after OR c.current_month_spent<>h.spent_after
                    OR c.billing_period_start<>h.period_start OR EXISTS (
                        SELECT 1 FROM balance_entries n WHERE n.company_id=c.company_id AND n.position>c.balance_version
                    ))
                UNION ALL
                SELECT p.company_id FROM payment_transactions p
                JOIN history o ON o.company_id=p.company_id AND o.position=0
                WHERE p.balance_applied AND (
                  (CASE WHEN p.status IN ('refunded','review') THEN p.created_at
                        ELSE coalesce(p.completed_at,p.created_at) END >= o.opened
                    AND NOT EXISTS (SELECT 1 FROM balance_entries e WHERE e.company_id=p.company_id
                      AND e.reference=p.transaction_id AND e.kind=p.payment_provider::text))
                  OR (p.status='refunded' AND coalesce(p.completed_at,p.created_at)>=o.opened
                    AND NOT EXISTS (SELECT 1 FROM balance_entries e WHERE e.company_id=p.company_id
                      AND e.reference=p.transaction_id AND e.kind='refund')))
                UNION ALL
                SELECT p.company_id FROM payment_transactions p
                LEFT JOIN external_payment_claims x
                    ON x.claim_id=p.payment_provider::text || ':' || p.external_payment_id
                WHERE ($1::text IS NULL OR p.company_id=$1) AND p.payment_provider IN ('invoice','tinkoff')
                  AND (p.balance_applied OR p.status IN ('review','refunded'))
                  AND (x.transaction_id IS DISTINCT FROM p.transaction_id OR x.payment_provider<>p.payment_provider
                    OR x.external_payment_id IS DISTINCT FROM p.external_payment_id)
                UNION ALL
                SELECT u.company_id FROM usage u
                JOIN history o ON o.company_id=u.company_id AND o.position=0
                WHERE u.cost<>0 AND u.timestamp>=o.opened AND
                  NOT EXISTS (SELECT 1 FROM balance_entries e WHERE e.company_id=u.company_id
                    AND e.reference=u.usage_id AND e.kind='usage')
            ) SELECT company_id, count(*) AS issues FROM faults GROUP BY company_id ORDER BY company_id
            """,
            [company_id], using="shared",
        )
        result: dict[str, int] = {}
        for data in rows:
            row = require_json_object(data, "payment audit")
            key, issues = row["company_id"], row["issues"]
            if not isinstance(key, str) or not isinstance(issues, int):
                raise TypeError("Invalid payment audit result")
            result[key] = issues
        return result

    @classmethod
    async def acquiring_movements(
        cls, provider: str, start: datetime, end: datetime,
    ) -> list[AcquiringMovement]:
        """Do not derive the selection from bank IDs. A missing bank row must stay visible."""
        rows = await execute_raw(
            """
            SELECT e.reference AS "order", coalesce(p.external_payment_id,'') AS payment,
                   (e.delta*100)::bigint AS kopecks, false AS historical,
                   CASE WHEN p.metadata->>'provider' IS NULL THEN 'unknown_provider'
                        WHEN x.transaction_id IS DISTINCT FROM e.reference THEN 'missing_bank_claim' END AS issue
            FROM balance_entries e LEFT JOIN payment_transactions p ON p.transaction_id=e.reference
            LEFT JOIN external_payment_claims x ON x.claim_id='tinkoff:' || p.external_payment_id
            WHERE e.kind IN ('tinkoff','refund') AND e.created_at >= $1::text::timestamptz
              AND e.created_at < $2::text::timestamptz AND
              (p.metadata->>'provider'=$3 OR p.metadata->>'provider' IS NULL)
            UNION ALL
            SELECT p.transaction_id, coalesce(p.external_payment_id,''), (p.amount*100)::bigint, true,
                   CASE WHEN p.metadata->>'provider' IS NULL THEN 'unknown_provider'
                        WHEN x.transaction_id IS DISTINCT FROM p.transaction_id THEN 'missing_bank_claim'
                        WHEN p.completed_at IS NULL OR p.status<>'success' THEN 'historical_review' END
            FROM payment_transactions p
            JOIN balance_entries opening ON opening.company_id=p.company_id AND opening.position=0
            LEFT JOIN external_payment_claims x ON x.claim_id='tinkoff:' || p.external_payment_id
            CROSS JOIN LATERAL (
                SELECT CASE WHEN p.status IN ('refunded','review') THEN p.created_at
                            ELSE coalesce(p.completed_at,p.created_at) END AS at
            ) original
            WHERE p.payment_provider='tinkoff' AND p.balance_applied
              AND (p.metadata->>'provider'=$3 OR p.metadata->>'provider' IS NULL)
              AND original.at<opening.created_at
              AND original.at>=$1::text::timestamptz AND original.at<$2::text::timestamptz
              AND NOT EXISTS (SELECT 1 FROM balance_entries e WHERE e.company_id=p.company_id
                              AND e.kind='tinkoff' AND e.reference=p.transaction_id)
            """,
            [start.isoformat(), end.isoformat(), provider], using="shared",
        )
        return [AcquiringMovement.model_validate(row) for row in rows]
