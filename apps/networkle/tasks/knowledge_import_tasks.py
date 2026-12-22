"""
TaskIQ: импорт базы знаний.

Пайплайн: (1) нарезка текста → создание сущностей note (как при ручной заметке);
(2) при mode=graph — для каждой note вызывается NoteProcessingService.process()
(analyze + apply через единый конвейер). Режим notes_only — только фаза 1.
"""

from __future__ import annotations

import core.tracing.attributes as trace_attributes
from apps.networkle.di import Di
from apps.networkle.models.api import NoteProcessingConfig
from apps.networkle.models.task import NetworkleTask
from apps.networkle.services.file_text_reader import load_text_from_stored_file_id
from apps.networkle.services.knowledge_text_split import split_knowledge_text
from apps.networkle.services.networkle_task_broadcast import (
    publish_networkle_task_snapshot_for_user,
)
from apps.networkle.tasks.networkle_context import set_networkle_context
from apps.networkle.tasks.task_names import NETWORKLE_RUN_KNOWLEDGE_IMPORT
from core.a2a.submit import A2ACallPending, set_a2a_resume_context
from core.logging import get_logger
from core.tasks import platform_task
from core.tracing.operation_span import traced_operation
from core.types import JsonObject
from core.utils.time import utcnow
from core.websocket.publisher import Notification, NotificationType, notify_user

logger = get_logger(__name__)


def _payload_str_list(data: JsonObject, key: str) -> list[str]:
    value = data.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"data.{key} must be a list of strings")
    result: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ValueError(f"data.{key} must be a list of strings")
        stripped = item.strip()
        if stripped:
            result.append(stripped)
    return result


def _optional_payload_str_list(data: JsonObject, key: str) -> list[str] | None:
    if data.get(key) is None:
        return None
    return _payload_str_list(data, key)


def _payload_int(data: JsonObject, key: str, *, default: int) -> int:
    value = data.get(key)
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"data.{key} must be an integer")
    return value


def _payload_bool(data: JsonObject, key: str, *, default: bool) -> bool:
    value = data.get(key)
    if value is None:
        return default
    if not isinstance(value, bool):
        raise ValueError(f"data.{key} must be a boolean")
    return value


async def notify_task_user(
    user_id: str,
    company_id: str,
    *,
    task_id: str,
    task_type: str,
    namespace: str,
    status: str,
    stage: str,
    progress_pct: int,
    title: str,
    message: str,
) -> None:
    await notify_user(
        user_id,
        Notification(
            type=NotificationType.NETWORKLE_TASK_UPDATED,
            title=title,
            message=message,
            service="networkle",
            data={
                "task_id": task_id,
                "task_type": task_type,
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


# Без broker retry: многоэтапный импорт и WS; broker retry без идемпотентности по чанкам даёт дубли сущностей/UI.
@platform_task(NETWORKLE_RUN_KNOWLEDGE_IMPORT)
async def run_knowledge_import_task(
    task_id: str,
    company_id: str,
    auth_token: str | None,
    interface_language: str,
    *,
    di: Di,
) -> JsonObject:
    row = await NetworkleTask.by_company_and_task_id(company_id, task_id)
    if row is None:
        raise ValueError(f"Task not found: {task_id}")

    data: JsonObject = row.payload
    used_redis = data.get("source_text_sha256") is not None
    await set_networkle_context(
        company_id,
        row.namespace,
        auth_token,
        row.user_id,
        interface_language=interface_language,
    )
    entity_service = di.entity_service

    # Parked-A2A continuation: повторный прогон забирает готовые результаты по
    # dedup_key и дообрабатывает заметки по checkpoint'ам в payload.
    _ = set_a2a_resume_context(
        NETWORKLE_RUN_KNOWLEDGE_IMPORT.name,
        {
            "task_id": task_id,
            "company_id": company_id,
            "auth_token": auth_token,
            "interface_language": interface_language,
        },
        run_nonce=task_id,
    )

    def _restored_str_list(key: str) -> list[str]:
        value = data.get(key)
        return [str(item) for item in value] if isinstance(value, list) else []

    def _restored_int(key: str) -> int:
        value = data.get(key)
        return value if isinstance(value, int) else 0

    created_entity_ids: list[str] = _restored_str_list("created_entity_ids")
    created_relationship_ids: list[str] = _restored_str_list("created_relationship_ids")
    notes_created = _restored_int("notes_created_count")
    entities_from_graph = _restored_int("entities_created_count")
    relationships_created = _restored_int("relationships_created_count")
    processed_note_ids = set(_restored_str_list("processed_note_ids"))
    last_chunk_index = -1
    parked = False

    try:
        parts: list[str] = []
        if used_redis:
            pending = await di.knowledge_import_text_store.get(task_id)
            if pending and str(pending).strip():
                parts.append(str(pending).strip())
        for fid in _payload_str_list(data, "source_file_ids"):
            parts.append((await load_text_from_stored_file_id(fid)).strip())
        text = "\n\n---\n\n".join(p for p in parts if p)
        if not text.strip():
            raise ValueError("Collected import text is empty")

        await NetworkleTask.patch_progress(
            task_id,
            company_id,
            stage="splitting",
            progress_pct=25,
        )
        await publish_networkle_task_snapshot_for_user(
            user_id=row.user_id,
            task_id=task_id,
            company_id=company_id,
        )

        chunks = split_knowledge_text(
            text,
            chunk_max_chars=_payload_int(data, "chunk_max_chars", default=50_000),
            split_by_headings=_payload_bool(data, "split_by_headings", default=False),
        )
        total_chunks = len(chunks)

        pre = await NetworkleTask.by_company_and_task_id(company_id, task_id)
        if pre is not None and pre.cancel_requested:
            await NetworkleTask.patch_progress(
                task_id,
                company_id,
                status="cancelled",
                stage="cancelled",
                progress_pct=100,
                completed_at=utcnow(),
            )
            await notify_task_user(
                row.user_id,
                company_id,
                task_id=task_id,
                task_type="knowledge_import",
                namespace=row.namespace,
                status="cancelled",
                stage="cancelled",
                progress_pct=100,
                title="Импорт отменён",
                message=f"Импорт {task_id[:8]} отменён до обработки фрагментов.",
            )
            return {"status": "cancelled", "task_id": task_id}

        await NetworkleTask.patch_progress(
            task_id,
            company_id,
            stage="processing_chunks",
            progress_pct=40,
        )
        await publish_networkle_task_snapshot_for_user(
            user_id=row.user_id,
            task_id=task_id,
            company_id=company_id,
        )

        async with traced_operation(
            "networkle.worker.knowledge_import",
            event_type="networkle.worker",
            operation_category="sync_command",
            resource_type="networkle_task",
            resource_id=task_id,
            extra_attributes={
                trace_attributes.ATTR_TENANT_COMPANY_ID: company_id,
                trace_attributes.ATTR_USER_ID: row.user_id,
            },
        ):
            restored_note_ids = _restored_str_list("import_note_ids")
            import_note_ids: list[str] = list(restored_note_ids)
            mode = data.get("mode", "notes_only")

            for idx, chunk in enumerate(chunks):
                if idx < len(restored_note_ids):
                    continue
                last_chunk_index = idx
                fresh = await NetworkleTask.by_company_and_task_id(company_id, task_id)
                if fresh is None:
                    raise RuntimeError("Task row disappeared during execution")
                if fresh.cancel_requested:
                    await NetworkleTask.patch_progress(
                        task_id,
                        company_id,
                        status="cancelled",
                        stage="cancelled",
                        progress_pct=100,
                        completed_at=utcnow(),
                        payload_patch={
                            "created_entity_ids": created_entity_ids,
                            "created_relationship_ids": created_relationship_ids,
                            "notes_created_count": notes_created,
                            "entities_created_count": entities_from_graph,
                            "relationships_created_count": relationships_created,
                        },
                    )
                    await notify_task_user(
                        row.user_id,
                        company_id,
                        task_id=task_id,
                        task_type="knowledge_import",
                        namespace=row.namespace,
                        status="cancelled",
                        stage="cancelled",
                        progress_pct=100,
                        title="Импорт отменён",
                        message=f"Импорт {task_id[:8]} остановлен по запросу.",
                    )
                    return {"status": "cancelled", "task_id": task_id}

                note_title = f"Импорт {task_id[:8]} #{idx + 1}"
                note = await entity_service.create_entity(
                    "note",
                    name=note_title[:500],
                    description=chunk,
                    namespace=row.namespace,
                    user_id=row.user_id,
                    note_date=utcnow().date(),
                )
                import_note_ids.append(note.entity_id)
                created_entity_ids.append(note.entity_id)
                notes_created += 1

                chunk_pct = 40 + int(40 * (idx + 1) / max(total_chunks, 1))
                await NetworkleTask.patch_progress(
                    task_id,
                    company_id,
                    stage="processing_chunks",
                    progress_pct=min(chunk_pct, 80),
                    payload_patch={
                        "notes_created_count": notes_created,
                        "entities_created_count": entities_from_graph,
                        "relationships_created_count": relationships_created,
                        "created_entity_ids": list(created_entity_ids),
                        "created_relationship_ids": list(created_relationship_ids),
                    },
                )
                await publish_networkle_task_snapshot_for_user(
                    user_id=row.user_id,
                    task_id=task_id,
                    company_id=company_id,
                )

            if len(import_note_ids) != len(restored_note_ids):
                await NetworkleTask.patch_progress(
                    task_id,
                    company_id,
                    payload_patch={"import_note_ids": list(import_note_ids)},
                )

            if mode == "graph":
                pipeline = di.note_processing_service
                graph_config = NoteProcessingConfig(
                    extract_entity_types=_optional_payload_str_list(data, "extract_entity_types"),
                )

                for idx, note_id in enumerate(import_note_ids):
                    last_chunk_index = idx
                    fresh = await NetworkleTask.by_company_and_task_id(company_id, task_id)
                    if fresh is None:
                        raise RuntimeError("Task row disappeared during execution")
                    if fresh.cancel_requested:
                        await NetworkleTask.patch_progress(
                            task_id,
                            company_id,
                            status="cancelled",
                            stage="cancelled",
                            progress_pct=100,
                            completed_at=utcnow(),
                            payload_patch={
                                "created_entity_ids": created_entity_ids,
                                "created_relationship_ids": created_relationship_ids,
                                "notes_created_count": notes_created,
                                "entities_created_count": entities_from_graph,
                                "relationships_created_count": relationships_created,
                            },
                        )
                        await notify_task_user(
                            row.user_id,
                            company_id,
                            task_id=task_id,
                            task_type="knowledge_import",
                            namespace=row.namespace,
                            status="cancelled",
                            stage="cancelled",
                            progress_pct=100,
                            title="Импорт отменён",
                            message=f"Импорт {task_id[:8]} остановлен по запросу.",
                        )
                        return {"status": "cancelled", "task_id": task_id}

                    if note_id in processed_note_ids:
                        continue

                    result = await pipeline.process(note_id, graph_config)

                    processed_note_ids.add(note_id)
                    await NetworkleTask.patch_progress(
                        task_id,
                        company_id,
                        payload_patch={"processed_note_ids": sorted(processed_note_ids)},
                    )

                    for eid in result.created_entity_ids:
                        if eid not in created_entity_ids:
                            created_entity_ids.append(eid)
                    entities_from_graph += len(result.created_entity_ids) + len(
                        result.updated_entity_ids
                    )
                    for rid in result.created_relationship_ids:
                        if rid not in created_relationship_ids:
                            created_relationship_ids.append(rid)
                    relationships_created += len(result.created_relationship_ids)

                    graph_pct = 80 + int(15 * (idx + 1) / max(len(import_note_ids), 1))
                    await NetworkleTask.patch_progress(
                        task_id,
                        company_id,
                        stage="processing_chunks",
                        progress_pct=min(graph_pct, 95),
                        payload_patch={
                            "notes_created_count": notes_created,
                            "entities_created_count": entities_from_graph,
                            "relationships_created_count": relationships_created,
                            "created_entity_ids": list(created_entity_ids),
                            "created_relationship_ids": list(created_relationship_ids),
                        },
                    )
                    await publish_networkle_task_snapshot_for_user(
                        user_id=row.user_id,
                        task_id=task_id,
                        company_id=company_id,
                    )

        await NetworkleTask.patch_progress(
            task_id,
            company_id,
            status="completed",
            stage="completed",
            progress_pct=100,
            completed_at=utcnow(),
            payload_patch={
                "notes_created_count": notes_created,
                "entities_created_count": entities_from_graph,
                "relationships_created_count": relationships_created,
                "created_entity_ids": created_entity_ids,
                "created_relationship_ids": created_relationship_ids,
            },
        )
        await notify_task_user(
            row.user_id,
            company_id,
            task_id=task_id,
            task_type="knowledge_import",
            namespace=row.namespace,
            status="completed",
            stage="completed",
            progress_pct=100,
            title="Импорт завершён",
            message=f"Заметок: {notes_created}, сущностей: {entities_from_graph}, связей: {relationships_created}.",
        )
        return {
            "status": "completed",
            "task_id": task_id,
            "notes_created": notes_created,
            "entities_created": entities_from_graph,
            "relationships_created": relationships_created,
        }
    except A2ACallPending:
        parked = True
        await NetworkleTask.patch_progress(
            task_id,
            company_id,
            status="running",
            stage="waiting_ai",
        )
        logger.info("networkle.knowledge_import.a2a_parked", task_id=task_id)
        return {"status": "waiting_ai", "task_id": task_id}
    except Exception as exc:
        err_text = str(exc)
        logger.exception("networkle.knowledge_import", task_id=task_id)
        await NetworkleTask.patch_progress(
            task_id,
            company_id,
            status="failed",
            stage="failed",
            progress_pct=100,
            completed_at=utcnow(),
            error_message=err_text,
            payload_patch={
                "chunk_errors": [{"chunk_index": last_chunk_index, "error": err_text}],
                "notes_created_count": notes_created,
                "entities_created_count": entities_from_graph,
                "relationships_created_count": relationships_created,
                "created_entity_ids": created_entity_ids,
                "created_relationship_ids": created_relationship_ids,
            },
        )
        await notify_task_user(
            row.user_id,
            company_id,
            task_id=task_id,
            task_type="knowledge_import",
            namespace=row.namespace,
            status="failed",
            stage="failed",
            progress_pct=100,
            title="Импорт с ошибкой",
            message=err_text[:500],
        )
        raise
    finally:
        if used_redis and not parked:
            await di.knowledge_import_text_store.delete(task_id)
