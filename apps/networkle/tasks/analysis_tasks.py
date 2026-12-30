"""
TaskIQ: анализ заметки (analyze / apply / process).

Задача всегда создаётся через TaskService.start_note_analyze, получает task_id.
Обновляет этапы в networkle_tasks и шлёт WebSocket-уведомления на каждом переходе.
"""

from __future__ import annotations

from pydantic import ValidationError

import core.tracing.attributes as trace_attributes
from apps.networkle.di import Di
from apps.networkle.models.api import NoteProcessingConfig
from apps.networkle.models.task import NetworkleTask
from apps.networkle.services.entity_service import (
    AnalysisFailure,
    ApplyAnalysisDraftEntityFailuresError,
)
from apps.networkle.services.networkle_task_broadcast import (
    publish_networkle_task_snapshot_for_user,
)
from apps.networkle.taskiq_analyze_errors import format_validation_for_taskiq
from apps.networkle.tasks.networkle_context import set_networkle_context
from apps.networkle.tasks.task_names import NETWORKLE_DOCUMENT_PROGRESS, NETWORKLE_PROCESS_NOTE
from core.a2a.submit import A2ACallPending, set_a2a_resume_context
from core.errors.boundary import PlatformConflictError
from core.logging import get_logger
from core.tasks import platform_task
from core.tracing.operation_span import traced_operation
from core.types import JsonObject, require_json_object
from core.utils.time import utcnow
from core.websocket.publisher import Notification, NotificationType, notify_user

logger = get_logger(__name__)


@platform_task(NETWORKLE_DOCUMENT_PROGRESS)
async def document_progress(task_id: str, company_id: str, user_id: str, completed_parts: int) -> None:
    if await NetworkleTask.advance_document(task_id, company_id, user_id, completed_parts):
        await publish_networkle_task_snapshot_for_user(user_id=user_id, task_id=task_id, company_id=company_id)


async def _notify_analyze_stage(
    user_id: str,
    company_id: str,
    *,
    task_id: str,
    namespace: str,
    status: str,
    stage: str,
    progress_pct: int,
    message: str,
) -> None:
    await notify_user(
        user_id,
        Notification(
            type=NotificationType.NETWORKLE_TASK_UPDATED,
            title="Анализ заметки",
            message=message,
            service="networkle",
            data={
                "task_id": task_id,
                "task_type": "note_analyze",
                "namespace": namespace,
                "status": status,
                "stage": stage,
                "progress_pct": progress_pct,
            },
        ),
    )
    await publish_networkle_task_snapshot_for_user(
        user_id=user_id,
        task_id=task_id,
        company_id=company_id,
    )


# Без broker retry: этапы анализа и WS; повтор без отдельной идемпотентности по task_id даёт дубли UI.
@platform_task(NETWORKLE_PROCESS_NOTE)
async def process_note_task(
    task_id: str,
    note_id: str,
    company_id: str,
    namespace: str,
    auth_token: str | None,
    user_id: str,
    interface_language: str,
    config_payload: JsonObject,
    mode: str,
    *,
    di: Di,
) -> JsonObject:
    """mode: 'analyze' | 'apply' | 'process'."""
    await set_networkle_context(company_id, namespace, auth_token, user_id, interface_language=interface_language)
    _ = set_a2a_resume_context(
        NETWORKLE_PROCESS_NOTE.name,
        {
            "task_id": task_id,
            "note_id": note_id,
            "company_id": company_id,
            "namespace": namespace,
            "auth_token": auth_token,
            "user_id": user_id,
            "interface_language": interface_language,
            "config_payload": config_payload,
            "mode": mode,
        },
        run_nonce=task_id,
    )
    pipeline = di.note_processing_service

    try:
        config = NoteProcessingConfig.model_validate(config_payload)
    except ValidationError as exc:
        raise ValueError(format_validation_for_taskiq(exc)) from exc

    async def _progress(stage: str, pct: int, msg: str = "") -> None:
        nonlocal last_stage, last_pct
        if pct < last_pct:
            return
        last_stage, last_pct = stage, pct
        await NetworkleTask.patch_progress(
            task_id, company_id,
            status="running", stage=stage, progress_pct=pct,
        )
        await _notify_analyze_stage(
            user_id,
            company_id,
            task_id=task_id,
            namespace=namespace,
            status="running",
            stage=stage,
            progress_pct=pct,
            message=msg or stage,
        )

    async def _check_cancel() -> bool:
        task_row = await NetworkleTask.by_company_and_task_id(company_id, task_id)
        if task_row is not None and task_row.cancel_requested:
            await NetworkleTask.patch_progress(
                task_id, company_id,
                status="cancelled", stage="cancelled", progress_pct=100,
                completed_at=utcnow(),
            )
            await _notify_analyze_stage(
                user_id,
                company_id,
                task_id=task_id,
                namespace=namespace,
                status="cancelled",
                stage="cancelled",
                progress_pct=100,
                message="Задача отменена",
            )
            return True
        return False

    task = await NetworkleTask.by_company_and_task_id(company_id, task_id)
    if task is None or task.status in {"completed", "cancelled", "failed"}:
        return {"status": "ignored", "task_id": task_id}
    last_stage, last_pct = task.stage, task.progress_pct
    revision = task.payload.get("analysis_revision")
    expected = revision if isinstance(revision, str) else None
    if await _check_cancel():
        return {"status": "cancelled", "task_id": task_id}

    try:
        await di.entity_service.clear_note_analysis_error(note_id, expected_revision=expected)
        async with traced_operation(
            f"networkle.worker.note_{mode}",
            event_type="networkle.worker",
            operation_category="sync_command",
            resource_type="networkle_task",
            resource_id=task_id,
            extra_attributes={
                trace_attributes.ATTR_TENANT_COMPANY_ID: company_id,
                trace_attributes.ATTR_USER_ID: user_id,
            },
        ):
            if mode == "analyze":
                await _progress("reading_attachments", 15, "Чтение вложений")
                if await _check_cancel():
                    return {"status": "cancelled", "task_id": task_id}
                result = await pipeline.analyze(note_id, config, progress_cb=_progress, expected_revision=expected)
                result_data = require_json_object(
                    result.model_dump(mode="json"), "note_processing.analyze_result"
                )
                entities_count = len(result.entities)
                rel_count = len(result.relationships)
            elif mode == "apply":
                await _progress("applying", 88, "Применение черновика")
                if await _check_cancel():
                    return {"status": "cancelled", "task_id": task_id}
                result = await pipeline.apply(note_id, progress_cb=_progress)
                result_data = require_json_object(
                    result.model_dump(mode="json"), "note_processing.apply_result"
                )
                entities_count = len(result.created_entity_ids) + len(result.updated_entity_ids)
                rel_count = len(result.created_relationship_ids)
            elif mode == "process":
                await _progress("reading_attachments", 15, "Чтение вложений")
                if await _check_cancel():
                    return {"status": "cancelled", "task_id": task_id}
                result = await pipeline.process(note_id, config, progress_cb=_progress, expected_revision=expected)
                _ = await di.suggest_service.create_memory_contradiction_suggests_for_note(
                    note_id, result.created_relationship_ids
                )
                result_data = require_json_object(
                    result.model_dump(mode="json"), "note_processing.process_result"
                )
                entities_count = len(result.created_entity_ids) + len(result.updated_entity_ids)
                rel_count = len(result.created_relationship_ids)
            else:
                raise ValueError(f"Unknown mode: {mode}")
    except A2ACallPending:
        if last_stage != "summarizing":
            await _progress("waiting_ai", 60, "Ожидание ответа AI")
        logger.info("networkle.note.a2a_parked", task_id=task_id, note_id=note_id, mode=mode)
        return {"status": "waiting_ai", "task_id": task_id}
    except ApplyAnalysisDraftEntityFailuresError as exc:
        failures_payload: list[dict[str, str]] = [
            {
                "draft_entity_id": did,
                "entity_name": name if name is not None else "",
                "entity_type": etype if etype is not None else "",
                "message": msg,
            }
            for did, name, etype, msg in exc.failures
        ]
        err_msg = str(exc)
        await NetworkleTask.patch_progress(
            task_id,
            company_id,
            status="failed",
            stage="failed",
            progress_pct=100,
            error_message=err_msg,
            completed_at=utcnow(),
        )
        await di.entity_service.record_note_analysis_failure(
            note_id,
            err_msg,
            apply_failures=failures_payload,
        )
        await _notify_analyze_stage(
            user_id,
            company_id,
            task_id=task_id,
            namespace=namespace,
            status="failed",
            stage="failed",
            progress_pct=100,
            message=err_msg[:200],
        )
        raise ValueError(err_msg) from exc
    except ValidationError as exc:
        err_msg = format_validation_for_taskiq(exc)
        await NetworkleTask.patch_progress(
            task_id, company_id,
            status="failed", stage="failed", progress_pct=100,
            error_message=err_msg,
            completed_at=utcnow(),
        )
        await di.entity_service.record_note_analysis_failure(note_id, err_msg, expected_revision=expected)
        await _notify_analyze_stage(
            user_id,
            company_id,
            task_id=task_id,
            namespace=namespace,
            status="failed",
            stage="failed",
            progress_pct=100,
            message=err_msg[:200],
        )
        raise ValueError(err_msg) from exc
    except Exception as exc:
        if mode in {"analyze", "process"} and not isinstance(exc, (AnalysisFailure, PlatformConflictError)):
            exc = AnalysisFailure("unavailable")
        err_msg = str(exc)
        logger.exception("networkle.note_analyze", task_id=task_id, note_id=note_id)
        await NetworkleTask.patch_progress(
            task_id, company_id,
            status="failed", stage="failed", progress_pct=100,
            error_message=err_msg,
            completed_at=utcnow(),
        )
        await di.entity_service.record_note_analysis_failure(
            note_id, err_msg, expected_revision=expected,
            failure={
                "code": exc.code, "task_id": task_id,
                "extract_entity_types": config_payload.get("extract_entity_types"),
                "extract_relationship_types": config_payload.get("extract_relationship_types"),
            } if isinstance(exc, AnalysisFailure) else None,
        )
        await _notify_analyze_stage(
            user_id,
            company_id,
            task_id=task_id,
            namespace=namespace,
            status="failed",
            stage="failed",
            progress_pct=100,
            message=err_msg[:200],
        )
        raise

    await NetworkleTask.patch_progress(
        task_id, company_id,
        status="completed", stage="completed", progress_pct=100,
        completed_at=utcnow(),
        payload_patch={
            "result_entities_count": entities_count,
            "result_relationships_count": rel_count,
        },
    )
    await _notify_analyze_stage(
        user_id,
        company_id,
        task_id=task_id,
        namespace=namespace,
        status="completed",
        stage="completed",
        progress_pct=100,
        message=f"Найдено сущностей: {entities_count}, связей: {rel_count}",
    )
    return result_data
