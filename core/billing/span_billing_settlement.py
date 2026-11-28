"""Идемпотентность списания: уникальность (span_id, rule_id) на UsageRecord."""

from __future__ import annotations

from core.models.billing_models import UsageRecord


class SpanBillingSettlement:
    async def get_usage_id(self, span_id: str, rule_id: str) -> str | None:
        row = await UsageRecord.by_span_and_rule(span_id, rule_id)
        if row is None:
            return None
        return row.usage_id

    async def mark(self, span_id: str, rule_id: str, usage_id: str) -> None:
        """Привязывает уже записанный usage к паре span/rule. Пара уже есть — no-op."""
        existing = await UsageRecord.by_span_and_rule(span_id, rule_id)
        if existing is not None:
            return
        row = await UsageRecord.get(usage_id)
        if row is None:
            raise ValueError(
                f"usage {usage_id} not found for settlement {span_id}/{rule_id}"
            )
        row.span_id = span_id
        row.rule_id = rule_id
        _ = await row.save()
