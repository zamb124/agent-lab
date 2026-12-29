"""
Единый сервис задач NetWorkle: создание, получение, обновление статусов.

Типы задач: knowledge_import, note_analyze, note_analysis_draft_repair,
note_markdown_format, daily_summary, period_summary, namespace_integration_job.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import timedelta
from typing import TYPE_CHECKING, Literal

from apps.networkle.constants_graph import NOTE_ROOT_ENTITY_TYPE_ID
from apps.networkle.models.api import (
    KnowledgeImportCreatedEntityItem,
    MemoryRetainRequest,
    NoteProcessingConfig,
    TaskCreatedEntitiesResponse,
)
from apps.networkle.models.networkle_entity import (
    RETAIN_ATTRIBUTES,
    RETAIN_DIGEST,
    RETAIN_KEY,
    RETAIN_TASK,
    NetworkleEntity,
)
from apps.networkle.models.relationship import Relationship
from apps.networkle.models.task import NetworkleTask
from apps.networkle.services.attachment_service import attachment_records
from apps.networkle.services.entity_service import EntityService
from apps.networkle.services.knowledge_import_text_store import KnowledgeImportTextStore
from apps.networkle.services.knowledge_text_split import validate_chunk_max_chars
from apps.networkle.services.namespace_template_service import NamespaceTemplateService
from apps.networkle.services.networkle_task_broadcast import (
    broadcast_networkle_task_updated_for_user,
)
from apps.networkle.services.note_attachment_description import (
    strip_auto_merged_attachment_blocks_from_note_description,
)
from apps.networkle.services.note_markdown_format_schedule import (
    ActiveTaskExistsError,
    begin_note_markdown_format,
)
from apps.networkle.tasks.task_names import (
    NETWORKLE_PROCESS_NOTE,
    NETWORKLE_REBUILD_DAILY_SUMMARY,
    NETWORKLE_REBUILD_PERIOD_SUMMARY,
    NETWORKLE_REPAIR_NOTE_ANALYSIS_DRAFT,
    NETWORKLE_RUN_KNOWLEDGE_IMPORT,
    NETWORKLE_RUN_NAMESPACE_INTEGRATION_JOB,
)
from core.clients.networkle_memory import MemoryRetainResponse
from core.config.models import DatabaseConfig
from core.context import get_context, reset_context, resolve_namespace_or_raise, set_context
from core.db.advisory_lock import session_advisory_lock
from core.errors.boundary import PlatformConflictError
from core.i18n.service import t
from core.logging import get_logger
from core.models.context_models import Context
from core.models.i18n_models import Language
from core.models.identity_models import Company, User
from core.models.identity_models.contracts import NamespaceKind
from core.tasks import enqueue
from core.test_scope import MOCK_LLM_SIDE_EFFECT_NOTE_ANALYZE, mock_llm_side_effect_enqueue_labels
from core.types import JsonObject
from core.utils.time import format_instant, utcnow

logger = get_logger(__name__)
MAX_SOURCE_TEXT_INLINE_CHARS = 100_000
MAX_SOURCE_FILES_PER_IMPORT = 80
ALL_NAMESPACES_TASK_KEY = "__all_namespaces__"
# Нет ни progress patch, ни смены статуса дольше этого окна → запись считаем потерянной при рестарте воркера.
STALE_NETWORKLE_TASK_INACTIVITY = timedelta(minutes=10)

if TYPE_CHECKING:
    pass

KnowledgeImportMode = Literal["notes_only", "graph"]
NamespaceIntegrationJobKind = Literal["entities", "custom_fields"]


def _task_data_str_list(data: JsonObject, key: str) -> list[str]:
    raw = data.get(key)
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError(f"task data field {key!r} must be list[str]")
    out: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            raise ValueError(f"task data field {key!r} must contain only strings")
        out.append(item)
    return out


def _task_data_optional_str(data: JsonObject, key: str) -> str | None:
    raw = data.get(key)
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ValueError(f"task data field {key!r} must be str")
    return raw


def _task_data_required_str(data: JsonObject, key: str) -> str:
    value = _task_data_optional_str(data, key)
    if value is None or not value.strip():
        raise ValueError(f"No {key} in task data for retry")
    return value


def _task_data_int(data: JsonObject, key: str, default: int) -> int:
    raw = data.get(key)
    if raw is None:
        return default
    if isinstance(raw, bool):
        raise ValueError(f"task data field {key!r} must be int")
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str):
        return int(raw)
    raise ValueError(f"task data field {key!r} must be int")


def _task_data_bool(data: JsonObject, key: str, default: bool) -> bool:
    raw = data.get(key)
    if raw is None:
        return default
    if not isinstance(raw, bool):
        raise ValueError(f"task data field {key!r} must be bool")
    return raw


def _task_data_import_mode(
    data: JsonObject, key: str, default: KnowledgeImportMode
) -> KnowledgeImportMode:
    raw = data.get(key, default)
    if raw == "notes_only":
        return "notes_only"
    if raw == "graph":
        return "graph"
    raise ValueError(f"task data field {key!r} must be notes_only or graph")


def _normalize_import_file_ids(source_file_ids: list[str] | None) -> list[str]:
    from_list: list[str] = []
    if source_file_ids:
        for x in source_file_ids:
            s = str(x).strip()
            if s:
                from_list.append(s)
    seen: set[str] = set()
    out: list[str] = []
    for s in from_list:
        if s not in seen:
            seen.add(s)
            out.append(s)
    return out


class TaskService:
    def __init__(
        self,
        entity_service: EntityService,
        import_texts: KnowledgeImportTextStore,
        namespace_template_service: NamespaceTemplateService,
        database: DatabaseConfig,
    ) -> None:
        self._networkle_url: str | None = database.networkle_url
        self._entity_service: EntityService = entity_service
        self._import_texts: KnowledgeImportTextStore = import_texts
        self._namespace_template_service: NamespaceTemplateService = namespace_template_service

    def _get_company_id(self) -> str:
        ctx = get_context()
        if not ctx or not ctx.active_company:
            raise ValueError("No active company in context")
        return ctx.active_company.company_id

    def _get_user_id(self) -> str:
        ctx = get_context()
        if not ctx or not ctx.user:
            raise ValueError("No user in context")
        return ctx.user.user_id

    @staticmethod
    def _normalize_task_namespace(namespace: str | None) -> str:
        if namespace is None:
            return ALL_NAMESPACES_TASK_KEY
        normalized = namespace.strip()
        if not normalized:
            return ALL_NAMESPACES_TASK_KEY
        return normalized

    @staticmethod
    def _namespace_for_worker(task_namespace: str) -> str | None:
        if task_namespace == ALL_NAMESPACES_TASK_KEY:
            return None
        return task_namespace

    @staticmethod
    def _auth_token_from_context() -> str | None:
        ctx = get_context()
        return ctx.auth_token if ctx else None

    async def _assert_no_active_task(
        self,
        task_type: str,
        data_key_values: dict[str, str],
        namespace: str,
    ) -> None:
        """Бросает ValueError если уже есть активная (pending/running) задача того же типа с теми же ключами."""
        existing = await NetworkleTask.latest_active_by_payload_keys_created_at_desc(
            task_type, data_key_values, namespace, self._get_company_id()
        )
        if existing is not None:
            raise ActiveTaskExistsError(
                task_type,
                existing.task_id,
                dedup=data_key_values,
            )

    # ── Knowledge Import ──────────────────────────────────────────────────────

    async def start_knowledge_import(
        self,
        *,
        namespace: str,
        mode: KnowledgeImportMode,
        source_file_ids: list[str] | None,
        source_text: str | None,
        extract_entity_types: list[str] | None,
        split_by_headings: bool,
        chunk_max_chars: int,
    ) -> NetworkleTask:
        file_ids = _normalize_import_file_ids(source_file_ids)
        text_raw = source_text if source_text is not None else ""
        if len(text_raw) > MAX_SOURCE_TEXT_INLINE_CHARS:
            raise ValueError(
                f"Text is longer than {MAX_SOURCE_TEXT_INLINE_CHARS} characters: upload part of it as files"
            )
        text_stripped = text_raw.strip()
        has_text = len(text_stripped) > 0
        has_files = len(file_ids) > 0
        if not has_text and not has_files:
            raise ValueError("Provide non-empty text or at least one file")
        if len(file_ids) > MAX_SOURCE_FILES_PER_IMPORT:
            raise ValueError(f"No more than {MAX_SOURCE_FILES_PER_IMPORT} files per import")
        _ = validate_chunk_max_chars(chunk_max_chars)

        ns = namespace.strip()
        await self._entity_service.ensure_namespace_exists(ns)
        await self._assert_no_active_task("knowledge_import", {}, ns)

        task_id = str(uuid.uuid4())
        sha: str | None = None
        if has_text:
            sha = hashlib.sha256(text_raw.encode("utf-8")).hexdigest()
            await self._import_texts.store(task_id, text_raw)

        row = NetworkleTask(
            task_id=task_id,
            task_type="knowledge_import",
            status="pending",
            stage="pending",
            progress_pct=0,
            company_id=self._get_company_id(),
            namespace=ns,
            user_id=self._get_user_id(),
            payload={
                "mode": mode,
                "source_file_ids": file_ids,
                "source_text_sha256": sha,
                "split_by_headings": split_by_headings,
                "chunk_max_chars": chunk_max_chars,
                "extract_entity_types": list(extract_entity_types)
                if extract_entity_types
                else None,
                "notes_created_count": 0,
                "entities_created_count": 0,
                "relationships_created_count": 0,
                "created_entity_ids": [],
                "created_relationship_ids": [],
                "attachment_document_ids": [],
                "review_completed_at": None,
                "chunk_errors": [],
            },
        )
        try:
            row = await NetworkleTask.create(row)
        except Exception:
            if has_text:
                await self._import_texts.delete(task_id)
            raise

        ctx = get_context()
        if ctx is None:
            raise ValueError("Request context is required to start import")
        try:
            task = await enqueue(
                NETWORKLE_RUN_KNOWLEDGE_IMPORT,
                task_id=task_id,
                company_id=row.company_id,
                auth_token=self._auth_token_from_context(),
                interface_language=ctx.language.value,
                background_kind="networkle_task",
            )
            taskiq_id = str(task.task_id)
        except Exception as exc:
            await NetworkleTask.patch_progress(
                task_id,
                row.company_id,
                status="failed",
                stage="failed",
                progress_pct=0,
                completed_at=utcnow(),
                error_message=str(exc),
            )
            if has_text:
                await self._import_texts.delete(task_id)
            raise

        await NetworkleTask.patch_progress(
            task_id,
            row.company_id,
            status="running",
            stage="reading_source",
            progress_pct=10,
            started_at=utcnow(),
            taskiq_task_id=taskiq_id,
        )
        row.status = "running"
        row.stage = "reading_source"
        row.progress_pct = 10
        row.started_at = utcnow()
        row.taskiq_task_id = taskiq_id
        return row

    # ── Интеграции namespace (фоновые джобы по коннектору) ─────────────────────

    async def start_namespace_integration_job(
        self,
        *,
        namespace: str,
        provider_id: str,
        job: NamespaceIntegrationJobKind,
    ) -> NetworkleTask:
        ns = namespace.strip()
        pid = provider_id.strip()
        if not pid:
            raise ValueError("provider_id is required")
        await self._entity_service.ensure_namespace_exists(ns)
        await self._assert_no_active_task(
            "namespace_integration_job",
            {"provider_id": pid, "job": job},
            ns,
        )
        task_id = str(uuid.uuid4())
        row = NetworkleTask(
            task_id=task_id,
            task_type="namespace_integration_job",
            status="pending",
            stage="pending",
            progress_pct=0,
            company_id=self._get_company_id(),
            namespace=ns,
            user_id=self._get_user_id(),
            payload={"provider_id": pid, "job": job, "stats": {}},
        )
        row = await NetworkleTask.create(row)

        ctx = get_context()
        if ctx is None:
            raise ValueError("Request context is required to start the integration background task")
        try:
            task = await enqueue(
                NETWORKLE_RUN_NAMESPACE_INTEGRATION_JOB,
                task_id=task_id,
                company_id=row.company_id,
                auth_token=self._auth_token_from_context(),
                interface_language=ctx.language.value,
                background_kind="networkle_task",
            )
            taskiq_id = str(task.task_id)
        except Exception as exc:
            await NetworkleTask.patch_progress(
                task_id,
                row.company_id,
                status="failed",
                stage="failed",
                progress_pct=0,
                completed_at=utcnow(),
                error_message=str(exc),
            )
            raise

        await NetworkleTask.patch_progress(
            task_id,
            row.company_id,
            status="running",
            stage="running",
            progress_pct=0,
            started_at=utcnow(),
            taskiq_task_id=taskiq_id,
        )
        row.status = "running"
        row.stage = "running"
        row.progress_pct = 0
        row.started_at = utcnow()
        row.taskiq_task_id = taskiq_id
        return row

    # ── Note Analyze ──────────────────────────────────────────────────────────

    async def retain_memory(self, request: MemoryRetainRequest) -> MemoryRetainResponse:
        """Retain: заметка в названное пространство памяти и разбор в очереди networkle.

        Идемпотентен по idempotency_key: повтор не создаёт вторую заметку.
        Пространство — банк памяти (agent_memory template) или personal namespace
        собеседника (user-scope слой триумвирата, scopes.mdc); в personal типы памяти
        материализуются лениво до записи.
        """
        namespace = await self._entity_service.require_memory_writable_namespace(request.namespace)
        namespace_name = namespace.name
        if namespace.kind == NamespaceKind.PERSONAL:
            await self._namespace_template_service.ensure_memory_types_in_namespace(namespace_name)
        key = request.idempotency_key.strip()
        if key == "":
            raise ValueError("idempotency_key is required")

        if not RETAIN_ATTRIBUTES.isdisjoint(request.metadata):
            raise PlatformConflictError("Retain bookkeeping is assigned by NetWorkle")
        async with session_advisory_lock(
            self._networkle_url, "networkle.memory.retain", f"{self._get_company_id()}:{namespace_name}:{key}",
            wait_timeout=30.0,
        ):
            return await self._retain_locked(request, namespace_name, key)

    async def _retain_locked(
        self, request: MemoryRetainRequest, namespace_name: str, key: str,
    ) -> MemoryRetainResponse:
        payload = request.model_dump(mode="json", exclude={"idempotency_key"})
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        created = False
        note: NetworkleEntity | None = None
        for candidate in await NetworkleEntity.list_by_entity_type_and_attribute(
            "note", RETAIN_KEY, key
        ):
            if candidate.namespace == namespace_name:
                original = candidate.attributes.get(RETAIN_DIGEST)
                same_request = original == digest if original else candidate.description == request.content
                if not same_request:
                    raise PlatformConflictError("Memory idempotency key already used for a different request")
                note = candidate
                break
        if note is None:
            title = request.title
            if title is None or title.strip() == "":
                first_line = request.content.strip().splitlines()[0]
                title = first_line[:120]
            attributes: JsonObject = dict(request.metadata)
            attributes[RETAIN_KEY] = key
            attributes[RETAIN_DIGEST] = digest
            note = await self._entity_service.create_entity(
                entity_type="note",
                name=title,
                description=request.content,
                namespace=namespace_name,
                attributes=attributes,
                occurred_start=request.occurred_start,
                occurred_end=request.occurred_end,
            )
            created = True

        task_id_raw = (note.attributes or {}).get(RETAIN_TASK)
        task_id = task_id_raw if isinstance(task_id_raw, str) and task_id_raw != "" else None
        if task_id is None:
            task_id = await self._retain_enqueue_analysis(note, namespace_name)
        return MemoryRetainResponse(
            namespace=namespace_name,
            note_id=note.entity_id,
            task_id=task_id,
            created=created,
        )

    async def _retain_enqueue_analysis(self, note: NetworkleEntity, namespace_name: str) -> str:
        try:
            task = await self.start_note_analyze(
                note_id=note.entity_id,
                note_name=note.name,
                namespace=namespace_name,
                mode="process",
                config=NoteProcessingConfig(),
                extra_labels=mock_llm_side_effect_enqueue_labels(MOCK_LLM_SIDE_EFFECT_NOTE_ANALYZE),
            )
        except ActiveTaskExistsError:
            task_id = await self._retain_active_analysis_task_id(note.entity_id, namespace_name)
        else:
            task_id = task.task_id
        merged = dict(note.attributes or {})
        merged[RETAIN_TASK] = task_id
        _ = await self._entity_service.update_entity(note.entity_id, {"attributes": merged})
        return task_id

    async def _retain_active_analysis_task_id(self, note_id: str, namespace_name: str) -> str:
        company_id = self._get_company_id()
        for row in await NetworkleTask.list_namespace_unordered(
            company_id, namespace_name, "note_analyze"
        ):
            if row.status in ("completed", "failed", "cancelled", "rolled_back"):
                continue
            if (row.payload or {}).get("note_id") == note_id:
                return row.task_id
        raise PlatformConflictError(
            f"Note analysis is already running for note {note_id}",
            error_code="agent_memory_analysis_active",
            error_params={"note_id": note_id},
        )

    async def start_note_analyze(
        self,
        *,
        note_id: str,
        note_name: str,
        namespace: str,
        mode: str,
        config: NoteProcessingConfig,
        extra_labels: dict[str, str] | None = None,
    ) -> NetworkleTask:
        note = await self._entity_service.get_entity(note_id)
        if note is None:
            raise ValueError(f"Note not found: {note_id}")
        await self._assert_no_active_task("note_analyze", {"note_id": note_id}, namespace)
        if mode == "apply":
            draft = (note.attributes or {}).get("ai_analysis_draft")
            if not isinstance(draft, dict):
                raise ValueError("Note has no ai_analysis_draft")
        elif not strip_auto_merged_attachment_blocks_from_note_description(note.description or ""):
            if not config.include_attachments or not await attachment_records(note.company_id, note.attachment_ids):
                raise ValueError(t("networkle.note_view.analysis_no_source"))

        task_id = str(uuid.uuid4())
        row = NetworkleTask(
            task_id=task_id,
            task_type="note_analyze",
            status="pending",
            stage="pending",
            progress_pct=0,
            company_id=self._get_company_id(),
            namespace=namespace,
            user_id=self._get_user_id(),
            payload={
                "note_id": note_id,
                "note_name": note_name,
                "analysis_revision": note.analysis_revision(),
                "mode": mode,
                "config_payload": config.model_dump(mode="json"),
                "result_entities_count": None,
                "result_relationships_count": None,
            },
        )
        row = await NetworkleTask.create(row)

        ctx = get_context()
        if ctx is None:
            raise ValueError("Request context is required to start analysis")
        try:
            task = await enqueue(
                NETWORKLE_PROCESS_NOTE,
                task_id=task_id,
                note_id=note_id,
                company_id=row.company_id,
                namespace=namespace,
                auth_token=ctx.auth_token,
                user_id=row.user_id,
                interface_language=ctx.language.value,
                config_payload=config.model_dump(mode="json"),
                mode=mode,
                background_kind="networkle_task",
                extra_labels=extra_labels,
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
            stage="pending",
            started_at=utcnow(),
            taskiq_task_id=taskiq_id,
        )
        row.status = "running"
        row.started_at = utcnow()
        row.taskiq_task_id = taskiq_id
        return row

    async def start_note_analysis_draft_repair(self, *, note_id: str) -> NetworkleTask:
        note = await self._entity_service.get_entity(note_id)
        if note is None:
            raise ValueError(f"Note not found: {note_id}")
        if note.entity_type != NOTE_ROOT_ENTITY_TYPE_ID:
            raise ValueError("Expected a note (entity_type=note)")
        namespace = resolve_namespace_or_raise(note.namespace)
        await self._assert_no_active_task(
            "note_analysis_draft_repair",
            {"note_id": note_id},
            namespace,
        )
        task_id = str(uuid.uuid4())
        row = NetworkleTask(
            task_id=task_id,
            task_type="note_analysis_draft_repair",
            status="pending",
            stage="pending",
            progress_pct=0,
            company_id=self._get_company_id(),
            namespace=namespace,
            user_id=self._get_user_id(),
            payload={
                "note_id": note_id,
                "note_name": note.name or "",
            },
        )
        row = await NetworkleTask.create(row)

        ctx = get_context()
        if ctx is None or ctx.auth_token is None:
            raise ValueError("Request context is required to start draft repair")
        auth_token = ctx.auth_token
        try:
            task = await enqueue(
                NETWORKLE_REPAIR_NOTE_ANALYSIS_DRAFT,
                note_id=note_id,
                company_id=row.company_id,
                namespace=namespace,
                auth_token=auth_token,
                user_id=row.user_id,
                interface_language=ctx.language.value,
                task_id=task_id,
                background_kind="networkle_task",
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
            stage="draft_repair",
            started_at=utcnow(),
            taskiq_task_id=taskiq_id,
        )
        row.status = "running"
        row.stage = "draft_repair"
        row.started_at = utcnow()
        row.taskiq_task_id = taskiq_id
        return row

    async def start_note_markdown_format(
        self,
        *,
        note_id: str,
    ) -> NetworkleTask:
        return await begin_note_markdown_format(note_id=note_id)

    # ── Common ────────────────────────────────────────────────────────────────

    async def get_task(self, task_id: str) -> NetworkleTask | None:
        return await NetworkleTask.by_company_and_task_id(self._get_company_id(), task_id)

    async def list_tasks_by_created_at_desc(
        self,
        namespace: str | None,
        *,
        task_type: str | None = None,
        note_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[NetworkleTask]:
        ns = namespace.strip() if isinstance(namespace, str) and namespace.strip() else None
        if note_id is not None:
            return await NetworkleTask.list_for_note_by_created_at_desc(
                company_id=self._get_company_id(),
                namespace=ns,
                task_type=task_type,
                note_id=note_id,
                limit=limit,
                offset=offset,
            )
        return await NetworkleTask.list_namespace_by_created_at_desc(
            self._get_company_id(),
            ns,
            task_type,
            limit=limit,
            offset=offset,
        )

    async def count_tasks(
        self,
        namespace: str | None,
        *,
        task_type: str | None = None,
        note_id: str | None = None,
    ) -> int:
        ns = namespace.strip() if isinstance(namespace, str) and namespace.strip() else None
        if note_id is not None:
            return await NetworkleTask.count_by_note_id(
                company_id=self._get_company_id(),
                namespace=ns,
                task_type=task_type,
                note_id=note_id,
            )
        return await NetworkleTask.count_namespace(self._get_company_id(), ns, task_type)

    async def request_cancel(self, task_id: str) -> NetworkleTask:
        row = await self.get_task(task_id)
        if row is None:
            raise ValueError(f"Task not found: {task_id}")
        if row.user_id != self._get_user_id():
            raise ValueError("Only the task initiator can cancel")
        if row.status in ("completed", "failed", "rolled_back", "cancelled"):
            raise ValueError(f"Task is in status {row.status}, cancel is not available")

        if row.cancel_requested and row.status in ("pending", "running"):
            now = utcnow()
            pct = int(row.progress_pct)
            await NetworkleTask.patch_progress(
                task_id,
                row.company_id,
                status="cancelled",
                stage="cancelled",
                progress_pct=pct,
                completed_at=now,
                cancel_requested=False,
            )
            updated = await self.get_task(task_id)
            if updated is None:
                raise ValueError(f"Task not found: {task_id}")
            await broadcast_networkle_task_updated_for_user(user_id=updated.user_id, row=updated)
            return updated

        await NetworkleTask.patch_progress(task_id, row.company_id, cancel_requested=True)
        row.cancel_requested = True
        return row

    async def reconcile_stale_worker_tasks(self) -> int:
        """Закрывает зависшие active-задачи и отмены, которые воркер не обработал.

        Порядок: сначала все ``pending``/``running`` с ``cancel_requested`` → ``cancelled`` (без
        ожидания ``STALE_NETWORKLE_TASK_INACTIVITY``), затем строки без активности дольше порога →
        ``failed`` или ``cancelled``.

        Вызывается при старте процесса ``networkle_worker`` (до reclaim Redis) и HTTP-сервиса ``networkle``.
        """
        cutoff = utcnow() - STALE_NETWORKLE_TASK_INACTIVITY
        cancel_rows = await NetworkleTask.cancel_if_requested()
        stale_rows = await NetworkleTask.close_stale(cutoff=cutoff)
        rows = cancel_rows + stale_rows
        if not rows:
            return 0
        for row in rows:
            if (
                row.task_type in ("note_analyze", "note_analysis_draft_repair")
                and row.status == "failed"
            ):
                raw_note = row.payload.get("note_id")
                note_id = raw_note if isinstance(raw_note, str) and raw_note else None
                if note_id:
                    company_row = await Company.get(row.company_id)
                    if company_row is None:
                        logger.warning(
                            "networkle.reconcile_stale_task.company_missing",
                            task_id=row.task_id,
                            company_id=row.company_id,
                        )
                    else:
                        context_token = set_context(
                            Context(
                                user=User(user_id=row.user_id, name="NetWorkle worker"),
                                active_company=company_row,
                                session_id=f"networkle-reconcile:{row.company_id}",
                                channel="taskiq",
                                active_namespace=row.namespace,
                                language=Language.RU,
                            )
                        )
                        try:
                            await self._entity_service.record_note_analysis_failure(
                                note_id,
                                row.error_message or "",
                            )
                        finally:
                            reset_context(context_token)
            await broadcast_networkle_task_updated_for_user(user_id=row.user_id, row=row)
        logger.info("networkle.tasks.reconcile_stale_finished", reconciled=len(rows))
        return len(rows)

    async def rollback_task(self, task_id: str) -> NetworkleTask:
        row = await self.get_task(task_id)
        if row is None:
            raise ValueError(f"Task not found: {task_id}")
        if row.task_type != "knowledge_import":
            raise ValueError("Rollback is available only for knowledge_import tasks")
        if row.user_id != self._get_user_id():
            raise ValueError("Only the task initiator can roll back")
        if row.status == "rolled_back":
            raise ValueError("Task is already rolled back")
        if row.status == "running":
            raise ValueError("Wait for completion or cancel the task before rollback")
        created_entity_ids = _task_data_str_list(row.payload, "created_entity_ids")
        created_relationship_ids = _task_data_str_list(row.payload, "created_relationship_ids")
        if not created_entity_ids and not created_relationship_ids:
            raise ValueError("No created entities or relationships to roll back")

        for rid in reversed(created_relationship_ids):
            _ = await Relationship.delete_by_company_and_relationship_id(
                self._get_company_id(),
                rid,
            )

        for eid in reversed(created_entity_ids):
            _ = await self._entity_service.delete_entity(eid)

        await NetworkleTask.patch_progress(
            task_id,
            row.company_id,
            status="rolled_back",
            completed_at=utcnow(),
        )
        row.status = "rolled_back"
        row.completed_at = utcnow()
        logger.info("networkle.task.rolled_back.task_id", task_id=task_id)
        return row

    async def get_task_created_entities(self, task_id: str) -> TaskCreatedEntitiesResponse:
        row = await self.get_task(task_id)
        if row is None:
            raise LookupError(task_id)
        if row.user_id != self._get_user_id():
            raise ValueError("Only the task initiator can view the list")
        if row.task_type != "knowledge_import":
            raise ValueError("Entity list is available only for knowledge_import tasks")
        if row.status not in ("completed", "failed", "cancelled"):
            raise ValueError(
                f"Created-entity list is available for statuses completed, failed, cancelled; current {row.status}"
            )
        raw_ids = _task_data_str_list(row.payload, "created_entity_ids")
        rel_n = len(_task_data_str_list(row.payload, "created_relationship_ids"))
        if len(raw_ids) == 0 and rel_n == 0:
            raise ValueError("Task has no created entities or relationships")

        entities = await NetworkleEntity.list_by_ids_in_order(raw_ids)
        found_ids = {e.entity_id for e in entities}
        missing = [eid for eid in raw_ids if eid not in found_ids]
        items = [
            KnowledgeImportCreatedEntityItem(
                entity_id=e.entity_id,
                name=e.name,
                entity_type=e.entity_type,
                entity_subtype=e.entity_subtype,
                status=e.status,
            )
            for e in entities
        ]
        return TaskCreatedEntitiesResponse(
            task_id=row.task_id,
            namespace=row.namespace,
            status=row.status,
            review_completed_at=_task_data_optional_str(row.payload, "review_completed_at"),
            relationships_created_count=_task_data_int(
                row.payload, "relationships_created_count", 0
            ),
            entities=items,
            missing_entity_ids=missing,
        )

    async def complete_task_review(self, task_id: str) -> NetworkleTask:
        row = await self.get_task(task_id)
        if row is None:
            raise LookupError(task_id)
        if row.user_id != self._get_user_id():
            raise ValueError("Only the task initiator can confirm review")
        if row.task_type != "knowledge_import":
            raise ValueError("Review is available only for knowledge_import tasks")
        if row.payload.get("review_completed_at") is not None:
            return row
        if row.status not in ("completed", "failed", "cancelled"):
            raise ValueError(
                f"Confirmation is available for statuses completed, failed, cancelled; current {row.status}"
            )
        ent_n = len(_task_data_str_list(row.payload, "created_entity_ids"))
        rel_n = len(_task_data_str_list(row.payload, "created_relationship_ids"))
        if ent_n == 0 and rel_n == 0:
            raise ValueError("No created entities or relationships to confirm review")
        now = utcnow()
        await NetworkleTask.patch_progress(
            task_id,
            row.company_id,
            payload_patch={"review_completed_at": format_instant(now)},
        )
        row.payload["review_completed_at"] = format_instant(now)
        return row

    # ── Дневная / периодическая сводка ─────────────────────────────────────────────────

    async def start_daily_summary(
        self,
        *,
        namespace: str | None,
        date_str: str,
        reason: str = "manual",
    ) -> NetworkleTask:
        ns = self._normalize_task_namespace(namespace)
        worker_namespace = self._namespace_for_worker(ns)
        await self._assert_no_active_task("daily_summary", {"date_str": date_str}, ns)
        task_id = str(uuid.uuid4())
        row = NetworkleTask(
            task_id=task_id,
            task_type="daily_summary",
            status="pending",
            stage="pending",
            progress_pct=0,
            company_id=self._get_company_id(),
            namespace=ns,
            user_id=self._get_user_id(),
            payload={"date_str": date_str, "reason": reason},
        )
        row = await NetworkleTask.create(row)

        ctx = get_context()
        if ctx is None:
            raise ValueError("Request context is required to start a summary")
        try:
            task = await enqueue(
                NETWORKLE_REBUILD_DAILY_SUMMARY,
                company_id=row.company_id,
                date_str=date_str,
                namespace=worker_namespace,
                reason=reason,
                auth_token=ctx.auth_token,
                user_id=row.user_id,
                task_id=task_id,
                background_kind="networkle_task",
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
            stage="summarizing_day",
            progress_pct=10,
            started_at=utcnow(),
            taskiq_task_id=taskiq_id,
        )
        row.status = "running"
        row.started_at = utcnow()
        row.taskiq_task_id = taskiq_id
        return row

    async def start_period_summary(
        self,
        *,
        namespace: str | None,
        date_from: str,
        date_to: str,
        reason: str = "manual",
    ) -> NetworkleTask:
        ns = self._normalize_task_namespace(namespace)
        worker_namespace = self._namespace_for_worker(ns)
        await self._assert_no_active_task(
            "period_summary", {"date_from": date_from, "date_to": date_to}, ns
        )
        task_id = str(uuid.uuid4())
        row = NetworkleTask(
            task_id=task_id,
            task_type="period_summary",
            status="pending",
            stage="pending",
            progress_pct=0,
            company_id=self._get_company_id(),
            namespace=ns,
            user_id=self._get_user_id(),
            payload={"date_from": date_from, "date_to": date_to, "reason": reason},
        )
        row = await NetworkleTask.create(row)

        ctx = get_context()
        if ctx is None:
            raise ValueError("Request context is required to start a summary")
        try:
            task = await enqueue(
                NETWORKLE_REBUILD_PERIOD_SUMMARY,
                company_id=row.company_id,
                date_from=date_from,
                date_to=date_to,
                namespace=worker_namespace,
                reason=reason,
                auth_token=ctx.auth_token,
                user_id=row.user_id,
                task_id=task_id,
                background_kind="networkle_task",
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
            stage="summarizing_day",
            progress_pct=10,
            started_at=utcnow(),
            taskiq_task_id=taskiq_id,
        )
        row.status = "running"
        row.started_at = utcnow()
        row.taskiq_task_id = taskiq_id
        return row

    # ── Retry ─────────────────────────────────────────────────────────────────

    async def retry_task(self, task_id: str) -> NetworkleTask:
        """Перезапустить failed/cancelled задачу с теми же параметрами."""
        source_task = await self.get_task(task_id)
        if source_task is None:
            raise LookupError(task_id)
        if source_task.status not in ("failed", "cancelled"):
            raise ValueError(
                f"Retry is available only for failed/cancelled, current: {source_task.status}"
            )
        match source_task.task_type:
            case "knowledge_import":
                return await self._retry_knowledge_import(source_task)
            case "note_analyze":
                return await self._retry_note_analyze(source_task)
            case "note_analysis_draft_repair":
                return await self._retry_note_analysis_draft_repair(source_task)
            case "note_markdown_format":
                return await self._retry_note_markdown_format(source_task)
            case "daily_summary":
                return await self._retry_daily_summary(source_task)
            case "period_summary":
                return await self._retry_period_summary(source_task)
            case "namespace_integration_job":
                return await self._retry_namespace_integration_job(source_task)
            case _:
                raise ValueError(f"Retry for type '{source_task.task_type}' is not supported")

    async def _retry_knowledge_import(self, source_task: NetworkleTask) -> NetworkleTask:
        data = source_task.payload
        return await self.start_knowledge_import(
            namespace=source_task.namespace,
            mode=_task_data_import_mode(data, "mode", "notes_only"),
            source_file_ids=_task_data_str_list(data, "source_file_ids") or None,
            source_text=None,
            extract_entity_types=_task_data_str_list(data, "extract_entity_types") or None,
            split_by_headings=_task_data_bool(data, "split_by_headings", False),
            chunk_max_chars=_task_data_int(data, "chunk_max_chars", 50_000),
        )

    async def _retry_note_analyze(self, source_task: NetworkleTask) -> NetworkleTask:
        data = source_task.payload
        note_id = _task_data_required_str(data, "note_id")
        note = await self._entity_service.get_entity(note_id)
        if note is None:
            raise ValueError(f"Note not found: {note_id}")
        config_payload = data.get("config_payload")
        if config_payload is None:
            config_payload = {}
        elif not isinstance(config_payload, dict):
            raise ValueError("task data field 'config_payload' must be object")
        config = NoteProcessingConfig.model_validate(config_payload)
        return await self.start_note_analyze(
            note_id=note_id,
            note_name=note.name or "",
            namespace=source_task.namespace,
            mode=_task_data_required_str(data, "mode"),
            config=config,
        )

    async def _retry_note_analysis_draft_repair(self, source_task: NetworkleTask) -> NetworkleTask:
        data = source_task.payload
        note_id = _task_data_required_str(data, "note_id")
        return await self.start_note_analysis_draft_repair(note_id=note_id)

    async def _retry_note_markdown_format(self, source_task: NetworkleTask) -> NetworkleTask:
        data = source_task.payload
        note_id = _task_data_required_str(data, "note_id")
        return await self.start_note_markdown_format(note_id=note_id)

    async def _retry_daily_summary(self, source_task: NetworkleTask) -> NetworkleTask:
        data = source_task.payload
        date_str = _task_data_required_str(data, "date_str")
        return await self.start_daily_summary(
            namespace=source_task.namespace,
            date_str=date_str,
            reason="retry",
        )

    async def _retry_period_summary(self, source_task: NetworkleTask) -> NetworkleTask:
        data = source_task.payload
        date_from = _task_data_required_str(data, "date_from")
        date_to = _task_data_required_str(data, "date_to")
        return await self.start_period_summary(
            namespace=source_task.namespace,
            date_from=date_from,
            date_to=date_to,
            reason="retry",
        )

    async def _retry_namespace_integration_job(self, source_task: NetworkleTask) -> NetworkleTask:
        data = source_task.payload
        provider_raw = data.get("provider_id")
        job_raw = data.get("job")
        if not isinstance(provider_raw, str) or not provider_raw.strip():
            raise ValueError("No provider_id in integration task data")
        if job_raw not in ("entities", "custom_fields"):
            raise ValueError("No valid job in integration task data")
        job: NamespaceIntegrationJobKind = job_raw
        return await self.start_namespace_integration_job(
            namespace=source_task.namespace,
            provider_id=provider_raw.strip(),
            job=job,
        )
