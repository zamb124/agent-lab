"""
Cron: unified синхронизация интеграции namespace (entities, затем custom_fields).

Параметры приходят из platform scheduler payload (см. SchedulerService.create).
"""

from __future__ import annotations

import uuid

from apps.networkle.di import Di
from apps.networkle.models.task import NetworkleTask
from apps.networkle.tasks.networkle_context import (
    build_auth_token_for_company,
    set_networkle_context,
)
from apps.networkle.tasks.task_names import SCHEDULED_NAMESPACE_INTEGRATION_UNIFIED_SYNC
from core.logging import get_logger
from core.tasks import platform_task
from core.types import JsonObject
from core.utils.time import utcnow

logger = get_logger(__name__)


@platform_task(SCHEDULED_NAMESPACE_INTEGRATION_UNIFIED_SYNC)
async def scheduled_namespace_integration_unified_sync(
    schedule_task_id: str,
    company_id: str,
    namespace: str,
    provider_id: str,
    oauth_user_id: str,
    *,
    di: Di,
) -> JsonObject:
    ns = namespace.strip()
    pid = provider_id.strip()
    uid = oauth_user_id.strip()
    if not ns:
        raise ValueError("namespace is required")
    if not pid:
        raise ValueError("provider_id is required")
    if not uid:
        raise ValueError("oauth_user_id is required")

    for job in ("entities", "custom_fields"):
        existing = await NetworkleTask.latest_active_by_payload_keys_created_at_desc(
            "namespace_integration_job",
            {"provider_id": pid, "job": job},
            ns,
            company_id,
        )
        if existing is not None:
            logger.info("networkle.scheduled_namespace_integration_unified_sync", job=job, task_id=existing.task_id)
            skip_now = utcnow()
            skip_tid = str(uuid.uuid4())
            _ = await NetworkleTask.create(
                NetworkleTask(
                    task_id=skip_tid,
                    task_type="scheduled_namespace_integration_sync",
                    status="completed",
                    stage="skipped_active_integration_job",
                    progress_pct=100,
                    company_id=company_id,
                    namespace=ns,
                    user_id=uid,
                    payload={
                        "schedule_task_id": schedule_task_id,
                        "provider_id": pid,
                        "blocking_task_id": existing.task_id,
                        "blocking_job": job,
                        "reason": "active_namespace_integration_job",
                    },
                    started_at=skip_now,
                    completed_at=skip_now,
                )
            )
            return {
                "status": "skipped",
                "reason": "active_namespace_integration_job",
                "blocking_task_id": existing.task_id,
                "blocking_job": job,
                "schedule_task_id": schedule_task_id,
            }

    sync_task_id = str(uuid.uuid4())
    sync_started = utcnow()
    _ = await NetworkleTask.create(
        NetworkleTask(
            task_id=sync_task_id,
            task_type="scheduled_namespace_integration_sync",
            status="running",
            stage="sync_entities",
            progress_pct=10,
            company_id=company_id,
            namespace=ns,
            user_id=uid,
            payload={"schedule_task_id": schedule_task_id, "provider_id": pid},
            started_at=sync_started,
        )
    )

    auth_token = await build_auth_token_for_company(company_id, uid, authz=di.authz_service)
    await set_networkle_context(
        company_id,
        ns,
        auth_token=auth_token,
        user_id=uid,
        interface_language="ru",
    )

    try:
        connector = di.integration_registry.get(pid)
        entities_stats = await connector.sync_entities(ns)
        await NetworkleTask.patch_progress(
            sync_task_id,
            company_id,
            status="running",
            stage="sync_custom_fields",
            progress_pct=50,
        )
        fields_stats = await connector.sync_custom_field_catalog(ns)

        done_patch: JsonObject = {
            "schedule_task_id": schedule_task_id,
            "provider_id": pid,
        }
        done_patch["entities_stats"] = {key: value for key, value in entities_stats.items()}
        done_patch["fields_stats"] = {key: value for key, value in fields_stats.items()}

        done_at = utcnow()
        await NetworkleTask.patch_progress(
            sync_task_id,
            company_id,
            status="completed",
            stage="completed",
            progress_pct=100,
            completed_at=done_at,
            payload_patch=done_patch,
        )

        logger.info(
            "networkle.scheduled_namespace_integration_unified_sync.done",
            company_id=company_id,
            namespace=ns,
            provider=pid,
            schedule_task_id=schedule_task_id,
            entities_stats=entities_stats,
            fields_stats=fields_stats,
        )
        return {
            "status": "completed",
            "schedule_task_id": schedule_task_id,
            "entities_stats": done_patch["entities_stats"],
            "fields_stats": done_patch["fields_stats"],
        }
    except Exception as exc:
        fail_at = utcnow()
        await NetworkleTask.patch_progress(
            sync_task_id,
            company_id,
            status="failed",
            stage="failed",
            progress_pct=100,
            error_message=str(exc),
            completed_at=fail_at,
        )
        raise
