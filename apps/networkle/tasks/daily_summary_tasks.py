"""
TaskIQ задачи пересчета Daily Summary для NetWorkle.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import core.tracing.attributes as trace_attributes
from apps.networkle.di import Di
from apps.networkle.models.networkle_entity import NetworkleEntity
from apps.networkle.models.task import NETWORKLE_TASK_TERMINAL_STATUSES, NetworkleTask
from apps.networkle.services.namespace_notification_recipients import (
    normalize_namespace_for_broadcast,
)
from apps.networkle.services.networkle_summary_broadcast import (
    broadcast_networkle_daily_summary_updated,
)
from apps.networkle.services.networkle_task_broadcast import (
    publish_networkle_task_snapshot_for_user,
)
from apps.networkle.services.task_service import ALL_NAMESPACES_TASK_KEY
from apps.networkle.tasks.networkle_context import (
    build_auth_token_for_company,
    set_networkle_context,
)
from apps.networkle.tasks.task_names import (
    NETWORKLE_REBUILD_DAILY_SUMMARY,
    NETWORKLE_REBUILD_PERIOD_SUMMARY,
    NETWORKLE_RECONCILE_DAILY_SUMMARY,
)
from core.a2a.submit import A2ACallPending, set_a2a_resume_context
from core.logging import get_logger
from core.tasks import platform_task
from core.tracing.operation_span import traced_operation
from core.types import JsonObject
from core.utils.time import utcnow
from core.websocket.publisher import Notification, NotificationType, notify_company

logger = get_logger(__name__)


async def _notify_daily_summary_updated(
    company_id: str,
    date_str: str,
    namespace: str | None,
    summary_state: JsonObject,
    *,
    di: Di,
) -> None:
    await broadcast_networkle_daily_summary_updated(
        company_id=company_id,
        namespace=namespace,
        date_str=date_str,
        state=summary_state,
        authz=di.authz_service,
    )
    normalized_namespace = normalize_namespace_for_broadcast(namespace)

    notification_data: JsonObject = {
        "event": "networkle/daily_summary/updated",
        "company_id": company_id,
        "namespace": normalized_namespace,
        "date": date_str,
        "summary_state": summary_state,
    }
    await notify_company(
        company_id=company_id,
        notification=Notification(
            type=NotificationType.NETWORKLE_DAILY_SUMMARY_UPDATED,
            title="Daily Summary обновлён",
            title_i18n_key="networkle:notifications.daily_summary_updated_title",
            message=f"Обновлена сводка за {date_str}",
            message_i18n_key="networkle:notifications.daily_summary_updated_message",
            message_i18n_vars={"date": date_str},
            service="networkle",
            action_url="/networkle/notes",
            action_label_i18n_key="networkle:notifications.open_networkle",
            data=notification_data,
        ),
    )


async def _snapshot_networkle_task_if_present(
    *,
    task_id: str,
    company_id: str,
) -> None:
    row = await NetworkleTask.by_company_and_task_id(company_id, task_id)
    if row is None:
        logger.warning(
            "networkle_summary_rebuild_task_row_missing",
            task_id=task_id,
            company_id=company_id,
        )
        return
    await publish_networkle_task_snapshot_for_user(
        user_id=row.user_id,
        task_id=task_id,
        company_id=company_id,
    )


@platform_task(NETWORKLE_REBUILD_DAILY_SUMMARY)
async def rebuild_daily_summary_task(
    company_id: str,
    date_str: str,
    namespace: str | None = None,
    reason: str = "event",
    auth_token: str | None = None,
    user_id: str | None = None,
    task_id: str | None = None,
    a2a_nonce: str | None = None,
    *,
    di: Di,
) -> JsonObject:
    """Пересчитывает и сохраняет summary в Redis state.

    task_id — опциональный идентификатор записи NetworkleTask для обновления прогресса.
    a2a_nonce — nonce прогона для dedup припаркованных A2A-вызовов (resume).
    """
    resolved_auth_token = auth_token
    if resolved_auth_token is None:
        resolved_auth_token = await build_auth_token_for_company(
            company_id=company_id, user_id=user_id, authz=di.authz_service
        )
    await set_networkle_context(
        company_id=company_id,
        namespace=namespace,
        auth_token=resolved_auth_token,
        user_id=user_id,
    )
    run_nonce = task_id or a2a_nonce or str(uuid.uuid4())
    _ = set_a2a_resume_context(
        NETWORKLE_REBUILD_DAILY_SUMMARY.name,
        {
            "company_id": company_id,
            "date_str": date_str,
            "namespace": namespace,
            "reason": reason,
            "auth_token": resolved_auth_token,
            "user_id": user_id,
            "task_id": task_id,
            "a2a_nonce": run_nonce,
        },
        run_nonce=run_nonce,
    )
    if task_id:
        journal = await NetworkleTask.by_company_and_task_id(company_id, task_id)
        if journal is None:
            raise ValueError(f"NetWorkle task not found: {task_id}")
        if journal.status in NETWORKLE_TASK_TERMINAL_STATUSES:
            logger.info(
                "networkle.worker.rebuild_daily_summary_skip_terminal",
                task_id=task_id,
                journal_status=journal.status,
                company_id=company_id,
            )
            return {"skipped": True, "journal_status": journal.status, "task_id": task_id}

        await NetworkleTask.patch_progress(
            task_id,
            company_id,
            status="running",
            stage="summarizing_day",
            progress_pct=50,
            started_at=utcnow(),
        )
        await _snapshot_networkle_task_if_present(
            task_id=task_id, company_id=company_id
        )

    try:
        async with traced_operation(
            "networkle.worker.rebuild_daily_summary",
            event_type="networkle.worker",
            operation_category="sync_command",
            extra_attributes={
                trace_attributes.ATTR_TENANT_COMPANY_ID: company_id,
                "platform.networkle.summary_date": date_str,
                "platform.networkle.summary_namespace": namespace or "",
            },
        ):
            state = await di.entity_service.rebuild_daily_summary(
                date_str=date_str,
                namespace=namespace,
            )
    except A2ACallPending:
        if task_id:
            await NetworkleTask.patch_progress(
                task_id,
                company_id,
                status="running",
                stage="waiting_ai",
                progress_pct=60,
            )
            await _snapshot_networkle_task_if_present(
                task_id=task_id, company_id=company_id
            )
        logger.info(
            "networkle.summary.daily_a2a_parked",
            task_id=task_id,
            company_id=company_id,
            date=date_str,
        )
        return {"status": "waiting_ai", "date": date_str}
    except Exception as exc:
        if task_id:
            await NetworkleTask.patch_progress(
                task_id,
                company_id,
                status="failed",
                stage="failed",
                progress_pct=100,
                error_message=str(exc),
                completed_at=utcnow(),
            )
            await _snapshot_networkle_task_if_present(
                task_id=task_id, company_id=company_id
            )
        raise

    if task_id:
        await NetworkleTask.patch_progress(
            task_id,
            company_id,
            status="completed",
            stage="completed",
            progress_pct=100,
            completed_at=utcnow(),
        )
        await _snapshot_networkle_task_if_present(
            task_id=task_id, company_id=company_id
        )

    if state.get("revalidating") is False and state.get("stale") is False:
        await _notify_daily_summary_updated(
            company_id=company_id,
            date_str=date_str,
            namespace=namespace,
            summary_state=state,
            di=di,
        )
    logger.info("networkle.summary.daily_rebuilt", company_id=company_id, namespace=namespace, date=date_str, reason=reason)
    return state


@platform_task(NETWORKLE_REBUILD_PERIOD_SUMMARY)
async def rebuild_period_summary_task(
    company_id: str,
    date_from: str,
    date_to: str,
    namespace: str | None = None,
    reason: str = "event",
    auth_token: str | None = None,
    user_id: str | None = None,
    task_id: str | None = None,
    a2a_nonce: str | None = None,
    *,
    di: Di,
) -> JsonObject:
    """Пересчитывает и сохраняет period summary в Redis и S3."""
    resolved_auth_token = auth_token
    if resolved_auth_token is None:
        resolved_auth_token = await build_auth_token_for_company(
            company_id=company_id, user_id=user_id, authz=di.authz_service
        )
    await set_networkle_context(
        company_id=company_id,
        namespace=namespace,
        auth_token=resolved_auth_token,
        user_id=user_id,
    )
    run_nonce = task_id or a2a_nonce or str(uuid.uuid4())
    _ = set_a2a_resume_context(
        NETWORKLE_REBUILD_PERIOD_SUMMARY.name,
        {
            "company_id": company_id,
            "date_from": date_from,
            "date_to": date_to,
            "namespace": namespace,
            "reason": reason,
            "auth_token": resolved_auth_token,
            "user_id": user_id,
            "task_id": task_id,
            "a2a_nonce": run_nonce,
        },
        run_nonce=run_nonce,
    )
    if task_id:
        journal = await NetworkleTask.by_company_and_task_id(company_id, task_id)
        if journal is None:
            raise ValueError(f"NetWorkle task not found: {task_id}")
        if journal.status in NETWORKLE_TASK_TERMINAL_STATUSES:
            logger.info(
                "networkle.worker.rebuild_period_summary_skip_terminal",
                task_id=task_id,
                journal_status=journal.status,
                company_id=company_id,
            )
            return {"skipped": True, "journal_status": journal.status, "task_id": task_id}

        await NetworkleTask.patch_progress(
            task_id,
            company_id,
            status="running",
            stage="summarizing_day",
            progress_pct=50,
            started_at=utcnow(),
        )
        await _snapshot_networkle_task_if_present(
            task_id=task_id, company_id=company_id
        )

    try:
        async with traced_operation(
            "networkle.worker.rebuild_period_summary",
            event_type="networkle.worker",
            operation_category="sync_command",
            extra_attributes={
                trace_attributes.ATTR_TENANT_COMPANY_ID: company_id,
                "platform.networkle.period_from": date_from,
                "platform.networkle.period_to": date_to,
            },
        ):
            state = await di.entity_service.rebuild_period_summary(
                date_from=date_from,
                date_to=date_to,
                namespace=namespace,
            )
    except A2ACallPending:
        if task_id:
            await NetworkleTask.patch_progress(
                task_id,
                company_id,
                status="running",
                stage="waiting_ai",
                progress_pct=60,
            )
            await _snapshot_networkle_task_if_present(
                task_id=task_id, company_id=company_id
            )
        logger.info(
            "networkle.summary.period_a2a_parked",
            task_id=task_id,
            company_id=company_id,
        )
        return {"status": "waiting_ai", "date_from": date_from, "date_to": date_to}
    except Exception as exc:
        if task_id:
            await NetworkleTask.patch_progress(
                task_id,
                company_id,
                status="failed",
                stage="failed",
                progress_pct=100,
                error_message=str(exc),
                completed_at=utcnow(),
            )
            await _snapshot_networkle_task_if_present(
                task_id=task_id, company_id=company_id
            )
        raise

    if task_id:
        await NetworkleTask.patch_progress(
            task_id,
            company_id,
            status="completed",
            stage="completed",
            progress_pct=100,
            completed_at=utcnow(),
        )
        await _snapshot_networkle_task_if_present(
            task_id=task_id, company_id=company_id
        )

    if state.get("revalidating") is False and state.get("stale") is False:
        await _notify_daily_summary_updated(
            company_id=company_id,
            date_str=date_from,
            namespace=namespace,
            summary_state={
                "period": True,
                "date_from": date_from,
                "date_to": date_to,
                "summary": state.get("summary", ""),
                "entities": state.get("entities", []),
                "generated_at": state.get("generated_at"),
            },
            di=di,
        )
    logger.info("networkle.summary.period_rebuilt", company_id=company_id, namespace=namespace, date_from=date_from, date_to=date_to, reason=reason)
    return state


@platform_task(NETWORKLE_RECONCILE_DAILY_SUMMARY)
async def reconcile_daily_summary_task(
    days_back: int = 1,
    schedule_task_id: str | None = None,
    company_id: str | None = None,
    *,
    di: Di,
) -> JsonObject:
    """
    Периодическая reconcile-задача.

    Перебирает компании/namespace/даты с заметками за последние N дней
    и ставит пересчет по event-driven пути с дедупликацией.
    """
    _ = company_id
    since_date = utcnow().date() - timedelta(days=days_back)

    company_ids = await NetworkleEntity.list_note_company_ids_since_by_company_id_asc(since_date)

    enqueued_count = 0
    total_rows_processed = 0
    for cid in company_ids:
        company_rows = await NetworkleEntity.list_note_company_namespace_dates_since(since_date, cid)

        total_rows_processed += len(company_rows)
        tick_id = str(uuid.uuid4())
        tick_started = utcnow()
        _ = await NetworkleTask.create(
            NetworkleTask(
                task_id=tick_id,
                task_type="reconcile_daily_summary_tick",
                status="running",
                stage="running",
                progress_pct=10,
                company_id=cid,
                namespace=ALL_NAMESPACES_TASK_KEY,
                user_id="system",
                payload={
                    "schedule_task_id": schedule_task_id,
                    "days_back": days_back,
                    "distinct_note_day_rows": len(company_rows),
                    "enqueued": 0,
                },
                started_at=tick_started,
            )
        )
        enqueued_company = 0
        for row_company_id, row_namespace, row_note_date in company_rows:
            await set_networkle_context(company_id=row_company_id, namespace=row_namespace)
            queued = await di.entity_service.enqueue_daily_summary_rebuild(
                date_str=row_note_date.isoformat(),
                namespace=row_namespace,
            )
            if queued:
                enqueued_company += 1
        tick_done = utcnow()
        await NetworkleTask.patch_progress(
            tick_id,
            cid,
            status="completed",
            stage="completed",
            progress_pct=100,
            completed_at=tick_done,
            payload_patch={"enqueued": enqueued_company},
        )
        enqueued_count += enqueued_company

    logger.info(
        "networkle.daily_summary.reconcile_finished",
        rows=total_rows_processed,
        enqueued=enqueued_count,
        days_back=days_back,
        companies=len(company_ids),
    )
    return {
        "rows": total_rows_processed,
        "enqueued": enqueued_count,
        "days_back": days_back,
        "companies": len(company_ids),
    }
