"""Фоновое списание по spans с platform.billing.pending_settlement (очередь idle)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from apps.idle.di import Di
from apps.idle.tasks.task_names import (
    TASK_SPAN_BILLING_SETTLE,
    TASK_SPAN_BILLING_SETTLEMENT_TICK,
)
from core.config import get_settings
from core.context.context import reset_context, set_context
from core.logging import get_logger
from core.logging.attributes import (
    EVENT_BILLING_SETTLEMENT_LAG,
    LOG_BILLING_SETTLEMENT_LAG_MS,
    LOG_OPERATION_NAME,
)
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.tasks import enqueue, platform_task
from core.tracing.models import Span

logger = get_logger(__name__)


@platform_task(TASK_SPAN_BILLING_SETTLEMENT_TICK)
async def span_billing_settlement_tick(
    schedule_task_id: str | None = None,
    company_id: str | None = None,
    *,
    di: Di,
) -> dict[str, int]:
    _ = di
    settings = get_settings()
    cfg = settings.billing.span_settlement
    if not cfg.enabled:
        return {"spans_fetched": 0, "enqueued": 0}

    if not settings.tracing.postgres_enabled or not settings.database.tracing_url:
        raise ValueError(
            "billing.span_settlement.enabled requires tracing.postgres_enabled and database.tracing_url"
        )

    now = datetime.now(timezone.utc)
    from_time = now - timedelta(minutes=cfg.lookback_minutes)
    spans = await Span.list_pending_billing_settlement_by_start_time_and_span_id_asc(
        from_time=from_time,
        to_time=now,
        limit=cfg.batch_limit,
        company_id=company_id,
    )
    enqueued = 0
    for span in spans:
        span_company_id = span.company_id
        if span_company_id is None or span_company_id.strip() == "":
            raise ValueError(f"span {span.span_id}: pending settlement requires company_id")
        _ = await enqueue(
            TASK_SPAN_BILLING_SETTLE,
            span.span_id,
            background_kind="cron",
        )
        enqueued += 1
    logger.info(
        "idle.span_billing_settlement_tick",
        spans_fetched=len(spans),
        enqueued=enqueued,
        schedule_task_id=schedule_task_id,
        company_id=company_id,
    )
    return {"spans_fetched": len(spans), "enqueued": enqueued}


@platform_task(TASK_SPAN_BILLING_SETTLE)
async def span_billing_settle(span_id: str, *, di: Di) -> dict[str, int]:
    """Списание одного span. Ошибка пробрасывается, брокер повторяет задачу."""
    if span_id.strip() == "":
        raise ValueError("span_id is required")
    span = await Span.get(span_id)
    if span is None:
        raise ValueError(f"span {span_id} not found")
    span_company_id = span.company_id
    if span_company_id is None or span_company_id.strip() == "":
        raise ValueError(f"span {span.span_id}: pending settlement requires company_id")

    token = set_context(
        Context(
            user=User(user_id="billing-worker", name="Billing Worker"),
            active_company=Company(company_id=span_company_id, name=span_company_id),
            session_id=f"billing-settlement:{span_company_id}",
            channel="taskiq",
        )
    )
    try:
        rules_doc = await di.billing_service.load_settlement_rules_document_for_company(
            span_company_id
        )
        settled = await di.billing_service.settle_pending_span_in_job(
            span=span,
            settlement=di.span_billing_settlement,
            rules_doc=rules_doc,
        )
        if settled > 0 and span.end_time is not None:
            end_time = span.end_time
            if end_time.tzinfo is None:
                end_time = end_time.replace(tzinfo=timezone.utc)
            settlement_lag_ms = int((datetime.now(timezone.utc) - end_time).total_seconds() * 1000)
            logger.info(
                EVENT_BILLING_SETTLEMENT_LAG,
                **{
                    LOG_BILLING_SETTLEMENT_LAG_MS: settlement_lag_ms,
                    LOG_OPERATION_NAME: span.operation_name,
                    "span_id": span.span_id,
                    "company_id": span_company_id,
                },
            )
        return {"settled": settled}
    finally:
        reset_context(token)
