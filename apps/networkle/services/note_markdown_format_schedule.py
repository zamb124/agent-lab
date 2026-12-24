"""Постановка фоновой задачи форматирования Markdown для заметки (TaskIQ)."""

from __future__ import annotations

import uuid

from apps.networkle.config import get_networkle_settings
from apps.networkle.constants_graph import NOTE_ROOT_ENTITY_TYPE_ID
from apps.networkle.models.networkle_entity import NetworkleEntity
from apps.networkle.models.task import NetworkleTask
from apps.networkle.services.networkle_note_broadcast import broadcast_networkle_note_event
from apps.networkle.tasks.task_names import NETWORKLE_FORMAT_NOTE_DESCRIPTION_MARKDOWN
from core.authz.service import AuthzService
from core.context import get_context, resolve_namespace_or_raise
from core.files.checksum import compute_content_checksum_sha256
from core.logging import get_logger
from core.tasks import enqueue
from core.test_scope import (
    MOCK_LLM_SIDE_EFFECT_NOTE_MARKDOWN,
    mock_llm_side_effect_enqueue_labels,
)
from core.utils.time import utcnow

logger = get_logger(__name__)


class ActiveTaskExistsError(ValueError):
    """Бросается при попытке стартовать задачу, для которой уже есть активная (pending/running)."""

    def __init__(
        self,
        task_type: str,
        existing_task_id: str,
        *,
        dedup: dict[str, str] | None = None,
    ) -> None:
        super().__init__(
            f"Задача типа '{task_type}' уже выполняется (task_id={existing_task_id}). Дождитесь завершения или отмените текущую задачу."
        )
        self.task_type: str = task_type
        self.existing_task_id: str = existing_task_id
        self.dedup: dict[str, str] = dict(dedup) if dedup else {}


def _company_id() -> str:
    ctx = get_context()
    if ctx is None or ctx.active_company is None:
        raise ValueError("No active company in context")
    return ctx.active_company.company_id


def _user_id() -> str:
    ctx = get_context()
    if ctx is None:
        raise ValueError("No user in context")
    return ctx.user.user_id


async def begin_note_markdown_format(*, note_id: str, imported_text: str | None = None) -> NetworkleTask:
    note = await NetworkleEntity.get(note_id)
    if note is None:
        raise ValueError("Note not found")
    if note.entity_type != NOTE_ROOT_ENTITY_TYPE_ID:
        raise ValueError("Expected a note (entity_type=note)")
    desc = note.description
    if desc is None or not str(desc).strip():
        raise ValueError("Note text is empty")
    ns = resolve_namespace_or_raise(note.namespace)
    company_id = _company_id()
    existing = await NetworkleTask.latest_active_by_payload_keys_created_at_desc(
        "note_markdown_format",
        {"note_id": note_id},
        ns,
        company_id,
    )
    if existing is not None:
        raise ActiveTaskExistsError(
            "note_markdown_format",
            existing.task_id,
            dedup={"note_id": note_id},
        )
    task_id = str(uuid.uuid4())
    row = NetworkleTask(
        task_id=task_id,
        task_type="note_markdown_format",
        status="pending",
        stage="pending",
        progress_pct=0,
        company_id=company_id,
        namespace=ns,
        user_id=_user_id(),
        payload={
            "note_id": note_id,
            "note_name": note.name or "",
            "source_text_sha256": compute_content_checksum_sha256((imported_text if imported_text is not None else desc).encode()),
        },
    )
    row = await NetworkleTask.create(row)

    ctx = get_context()
    if ctx is None or ctx.auth_token is None:
        raise ValueError("Request context is required to start note formatting")
    auth_token = ctx.auth_token
    try:
        task = await enqueue(
            NETWORKLE_FORMAT_NOTE_DESCRIPTION_MARKDOWN,
            note_id=note_id,
            company_id=row.company_id,
            namespace=ns,
            auth_token=auth_token,
            user_id=row.user_id,
            interface_language=ctx.language.value,
            task_id=task_id,
            background_kind="networkle_task",
            extra_labels=mock_llm_side_effect_enqueue_labels(
                MOCK_LLM_SIDE_EFFECT_NOTE_MARKDOWN
            ),
        )
        taskiq_id = str(task.task_id)
    except Exception as exc:
        await NetworkleTask.patch_progress(
            task_id,
            row.company_id,
            status="failed",
            stage="failed",
            error_message=str(exc),
            completed_at=utcnow(),
        )
        raise

    await NetworkleTask.patch_progress(
        task_id,
        row.company_id,
        status="running",
        stage="format_markdown",
        started_at=utcnow(),
        taskiq_task_id=taskiq_id,
    )
    row.status = "running"
    row.stage = "format_markdown"
    row.started_at = utcnow()
    row.taskiq_task_id = taskiq_id
    return row


async def enqueue_note_markdown_format_task(
    *,
    authz: AuthzService,
    imported_text: str,
    note_id: str,
    company_id: str,
    namespace: str,
) -> bool:
    """Ставит задачу в TaskIQ. Требует активный request context (JWT, user). Возвращает True, если задача поставлена и разослан WS ``started``."""
    task = await begin_note_markdown_format(note_id=note_id, imported_text=imported_text)
    logger.info(
        "note_markdown_format_task_started",
        note_id=note_id,
        task_id=task.task_id,
        taskiq_task_id=task.taskiq_task_id,
    )

    entity = await NetworkleEntity.get(note_id)
    if entity is None:
        logger.warning(
            "note_markdown_format_started_broadcast_note_missing",
            note_id=note_id,
        )
        return False
    note_date_iso = entity.note_date.isoformat() if entity.note_date is not None else None
    await broadcast_networkle_note_event(
        company_id=company_id,
        namespace=namespace,
        note_id=note_id,
        note_date_iso=note_date_iso,
        action="updated",
        note=entity,
        authz=authz,
        skip_notification_center=True,
        markdown_format={
            "phase": "started",
            "chunks_done": 0,
            "chunks_total": 0,
        },
    )
    return True


async def schedule_note_markdown_format(
    *,
    authz: AuthzService,
    imported_text: str,
    note_id: str,
    company_id: str,
    namespace: str,
) -> bool:
    settings = get_networkle_settings()
    if not settings.note_attachment_markdown_format_enabled:
        return False
    ctx = get_context()
    if ctx is None or not ctx.auth_token:
        logger.warning(
            "note_markdown_format_schedule_skip_no_context",
            note_id=note_id,
        )
        return False
    try:
        return await enqueue_note_markdown_format_task(
            imported_text=imported_text,
            authz=authz,
            note_id=note_id,
            company_id=company_id,
            namespace=namespace,
        )
    except ActiveTaskExistsError:
        logger.info(
            "note_markdown_format_already_running",
            note_id=note_id,
        )
        return False
