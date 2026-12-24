"""TaskIQ: форматирование description заметки через общий TextTransformService."""

from __future__ import annotations

from apps.networkle.constants_graph import NOTE_ROOT_ENTITY_TYPE_ID
from apps.networkle.di import Di
from apps.networkle.models.networkle_entity import NetworkleEntity, index_networkle_entity
from apps.networkle.models.task import NetworkleTask
from apps.networkle.services.networkle_note_broadcast import broadcast_networkle_note_event
from apps.networkle.services.networkle_task_broadcast import (
    publish_networkle_task_snapshot_for_user,
)
from apps.networkle.tasks.networkle_context import set_networkle_context
from apps.networkle.tasks.task_names import NETWORKLE_FORMAT_NOTE_DESCRIPTION_MARKDOWN
from core.ai.router_flow import ProxyScope, ProxyTurn
from core.config import get_settings
from core.files.checksum import compute_content_checksum_sha256
from core.logging import get_logger
from core.tasks import platform_task
from core.text_transforms.chunking import split_text_into_markdown_chunks
from core.text_transforms.strip_outer_markdown_fence import strip_outer_markdown_code_fence
from core.types import JsonObject
from core.utils.time import utcnow

logger = get_logger(__name__)


async def _journal_terminal_markdown(
    *,
    task_id: str,
    company_id: str,
    snapshot_user_id: str,
    status: str,
    stage: str,
    progress_pct: int,
    error_message: str | None = None,
    payload_patch: JsonObject | None = None,
) -> None:
    now = utcnow()
    await NetworkleTask.patch_progress(
        task_id,
        company_id,
        status=status,
        stage=stage,
        progress_pct=progress_pct,
        completed_at=now,
        error_message=error_message,
        payload_patch=payload_patch,
    )
    await publish_networkle_task_snapshot_for_user(
        user_id=snapshot_user_id,
        task_id=task_id,
        company_id=company_id,
    )


@platform_task(NETWORKLE_FORMAT_NOTE_DESCRIPTION_MARKDOWN)
async def format_note_description_markdown_task(
    note_id: str,
    company_id: str,
    namespace: str,
    auth_token: str,
    user_id: str,
    interface_language: str,
    task_id: str,
    *,
    di: Di,
) -> JsonObject:
    """
    Форматирует заметку через общий TextTransformService. Модель выбирается через
    company capability ``llm_format_markdown`` с платформенным linnex_llm default-route.
    """
    await set_networkle_context(company_id, namespace, auth_token, user_id, interface_language=interface_language)
    row = await NetworkleTask.by_company_and_task_id(company_id, task_id)
    if row is None:
        raise ValueError(f"NetWorkle task not found: {task_id}")
    if (row.task_type != "note_markdown_format" or row.user_id != user_id
            or row.namespace != namespace or row.payload.get("note_id") != note_id):
        raise ValueError("Note formatting task does not match its authorized owner or resource")
    snapshot_user_id = row.user_id
    await NetworkleTask.patch_progress(
        task_id, company_id, status="running", stage="format_markdown", progress_pct=25, started_at=utcnow(),
    )
    await publish_networkle_task_snapshot_for_user(
        user_id=snapshot_user_id, task_id=task_id, company_id=company_id,
    )

    entity = await NetworkleEntity.get(note_id)
    if entity is None:
        msg = f"Заметка не найдена: {note_id}"
        await _journal_terminal_markdown(
            task_id=task_id,
            company_id=company_id,
            snapshot_user_id=snapshot_user_id,
            status="failed",
            stage="failed",
            progress_pct=100,
            error_message=msg,
        )
        raise ValueError(msg)
    if entity.entity_type != NOTE_ROOT_ENTITY_TYPE_ID:
        await _journal_terminal_markdown(
            task_id=task_id,
            company_id=company_id,
            snapshot_user_id=snapshot_user_id,
            status="completed",
            stage="skipped_not_note",
            progress_pct=100,
            payload_patch={"markdown_format_result": "skipped_not_note"},
        )
        return {"status": "skipped_not_note", "note_id": note_id}

    if entity.company_id != company_id:
        msg = (
            f"note_markdown_format company mismatch: entity={entity.company_id} task={company_id}"
        )
        await _journal_terminal_markdown(
            task_id=task_id,
            company_id=company_id,
            snapshot_user_id=snapshot_user_id,
            status="failed",
            stage="failed",
            progress_pct=100,
            error_message=msg,
        )
        raise ValueError(msg)

    desc = entity.description
    if desc is None or not str(desc).strip():
        await _journal_terminal_markdown(
            task_id=task_id,
            company_id=company_id,
            snapshot_user_id=snapshot_user_id,
            status="completed",
            stage="skipped_empty_description",
            progress_pct=100,
            payload_patch={"markdown_format_result": "skipped_empty_description"},
        )
        return {"status": "skipped_empty_description", "note_id": note_id}

    async def skip_stale() -> JsonObject:
        logger.info("note_markdown_format_skip_stale_description", note_id=note_id)
        await _journal_terminal_markdown(
            task_id=task_id,
            company_id=company_id,
            snapshot_user_id=snapshot_user_id,
            status="completed",
            stage="skipped_stale",
            progress_pct=100,
            payload_patch={"markdown_format_result": "skipped_stale"},
        )
        return {"status": "skipped_stale", "note_id": note_id}

    if row.payload.get("source_text_sha256") != compute_content_checksum_sha256(desc.encode()):
        return await skip_stale()

    chunk_lim = int(get_settings().text_transforms.markdown_max_chunk_chars)
    chunks_total = len(split_text_into_markdown_chunks(str(desc).strip(), chunk_lim)) or 1
    try:
        turn = ProxyTurn.for_request(
            company_id=company_id, user_id=user_id, request_id=task_id,
            scope=ProxyScope(kind="note_markdown", namespace=namespace, resource_id="notes"),
        )
        markdown_raw = await di.text_transform_service.format_markdown(str(desc).strip(), turn=turn)
    except Exception as exc:
        logger.warning(
            "note_markdown_format_failed",
            note_id=note_id,
            error=str(exc),
        )
        await _journal_terminal_markdown(
            task_id=task_id,
            company_id=company_id,
            snapshot_user_id=snapshot_user_id,
            status="failed",
            stage="failed",
            progress_pct=100,
            error_message=str(exc),
        )
        raise

    markdown = strip_outer_markdown_code_fence(markdown_raw.strip())
    if not markdown:
        msg = "note_markdown_format: пустой markdown"
        await _journal_terminal_markdown(
            task_id=task_id,
            company_id=company_id,
            snapshot_user_id=snapshot_user_id,
            status="failed",
            stage="failed",
            progress_pct=100,
            error_message=msg,
        )
        raise ValueError(msg)

    chunks_processed = chunks_total
    original_description = str(desc)
    merged = await NetworkleEntity.update_description_if_current(
        note_id,
        expected_description=original_description,
        description=markdown,
    )
    if merged is None:
        return await skip_stale()

    await index_networkle_entity(
        di.networkle_rag_provider,
        merged,
        replace=True,
    )
    await _journal_terminal_markdown(
        task_id=task_id,
        company_id=company_id,
        snapshot_user_id=snapshot_user_id,
        status="completed",
        stage="completed",
        progress_pct=100,
        payload_patch={
            "markdown_format_result": "completed",
            "chunks_total": chunks_total,
            "chunks_processed": chunks_processed,
        },
    )

    note_date_iso = merged.note_date.isoformat() if merged.note_date is not None else None
    await broadcast_networkle_note_event(
        company_id=merged.company_id,
        namespace=merged.namespace,
        note_id=merged.entity_id,
        note_date_iso=note_date_iso,
        action="updated",
        note=merged,
        authz=di.authz_service,
        skip_notification_center=False,
        markdown_format={
            "phase": "complete",
            "chunks_done": chunks_processed,
            "chunks_total": chunks_total,
        },
    )

    return {
        "status": "completed",
        "note_id": note_id,
        "chunks_total": chunks_total,
        "chunks_processed": chunks_processed,
    }
