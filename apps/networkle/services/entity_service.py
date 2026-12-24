"""
Сервис для работы с entities.

Единый сервис для всех типов entities (note, task, contact, organization и т. д.).
Включает AI-анализ с составными промптами и каскадное удаление через Saga.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
import uuid
from collections import deque
from collections.abc import Awaitable, Callable, Mapping
from contextlib import nullcontext
from datetime import date, datetime, timedelta
from typing import ClassVar, Literal, NotRequired, TypedDict

from oxyde import atomic
from oxyde.exceptions import UniqueViolationError
from pydantic import BaseModel, ConfigDict, Field, ValidationError

import core.tracing.attributes as trace_attributes
from apps.idle.tasks.task_names import TASK_A2A_CALL_FINISHED
from apps.networkle.constants_graph import (
    COMPANY_ENTITY_TYPE,
    IN_CONTEXT_RELATIONSHIP_TYPE,
    NOTE_ROOT_ENTITY_TYPE_ID,
    NOTE_VOICE_RELATIONSHIP_TYPE,
    PLATFORM_COMPANY_ID_ATTR,
    PLATFORM_USER_ID_ATTR,
)
from apps.networkle.events import (
    NETWORKLE_ENTITY_CREATED,
    NETWORKLE_ENTITY_DELETED,
    NETWORKLE_ENTITY_UPDATED,
    publish_networkle_entity_event,
)
from apps.networkle.models.access_request import AccessRequest
from apps.networkle.models.api import (
    AIAnalysisDraftApplyResult,
    AIAnalysisDraftPatchRequest,
    AIAnalysisDraftRepairFlowResult,
    AIAnalysisDraftStored,
    AIAnalysisRelationshipDraft,
    AIAnalyzeRelationshipExtracted,
    AIAnalyzeRequest,
    AIAnalyzeResponse,
    AIExtractedEntity,
    DeduplicateResult,
    DraftEntityPatch,
    MemoryImportResponse,
    MemoryRecallRequest,
    NamespacesReflectCitation,
    NamespacesReflectResponse,
)
from apps.networkle.models.company_mapping import CompanyMapping
from apps.networkle.models.entity_type import EntityType
from apps.networkle.models.memory_contracts import MemoryPublishRequest
from apps.networkle.models.memory_month import MemoryMonth, write_units
from apps.networkle.models.memory_policy import MemoryPolicy
from apps.networkle.models.memory_release import MemoryRelease
from apps.networkle.models.networkle_entity import (
    MEMORY_FILE_EVIDENCE,
    MEMORY_PASSAGE_HASH,
    MEMORY_SOURCE_ATTRIBUTES,
    NetworkleEntity,
    entity_namespace,
    index_networkle_entity,
    resolve_networkle_company_id,
)
from apps.networkle.models.relationship import Relationship
from apps.networkle.models.relationship_type import RelationshipType
from apps.networkle.models.task import NetworkleTask
from apps.networkle.services.attachment_service import AttachmentService
from apps.networkle.services.daily_summary_artifact_service import DailySummaryArtifactService
from apps.networkle.services.daily_summary_cache_service import DailySummaryCacheService
from apps.networkle.services.entity_response_enrichment import (
    build_entity_responses_with_semantic_index,
)
from apps.networkle.services.file_text_reader import load_text_and_name_from_stored_file_id
from apps.networkle.services.memory_evidence import (
    current_evidence,
    ensure_proof_edge,
    preview_import,
)
from apps.networkle.services.networkle_note_broadcast import broadcast_networkle_note_event
from apps.networkle.services.networkle_summary_broadcast import (
    broadcast_networkle_daily_summary_updated,
    broadcast_networkle_period_summary_updated,
)
from apps.networkle.services.note_attachment_description import (
    ATTACHMENT_SUMMARIZE_CHUNK_MAX_CHARS,
    ATTACHMENT_SUMMARIZE_MERGE_PASS_THRESHOLD_CHARS,
    merge_attachment_extracted_into_description,
    split_text_into_summarize_chunks,
    truncate_attachment_text_for_note,
)
from apps.networkle.services.publication_search import recall_release
from apps.networkle.services.saga import EntityDeletionSaga, SagaCompensationError, SagaStep
from apps.networkle.services.user_person_service import UserPersonService
from apps.networkle.system_templates import SYSTEM_RELATIONSHIP_TYPE_TEMPLATES
from apps.networkle.tasks.task_names import (
    NETWORKLE_REBUILD_DAILY_SUMMARY,
    NETWORKLE_REBUILD_PERIOD_SUMMARY,
)
from core.a2a import (
    iter_artifact_parts_from_task_json,
    iter_json_parts,
    part_json_has_data,
    part_json_has_text,
)
from core.a2a.pending_call import PendingCallStatus, PlatformA2APendingCall
from core.a2a.submit import A2ACallPending, a2a_resume_nonce, submit_a2a_call
from core.authz.errors import AuthzDenied
from core.authz.models import AuthzCheckItem, AuthzObject, AuthzSubject
from core.authz.service import AuthzService
from core.authz.types import AuthzRelation
from core.clients.a2a_client import A2AClient, A2AClientError
from core.clients.networkle_memory import (
    MemoryBankPolicy,
    MemoryCatalog,
    MemoryPublication,
    MemoryPublicationRef,
    MemoryRecallItem,
    MemoryRecallResponse,
    PublicationRecallRequest,
)
from core.clients.networkle_models import (
    NetworkleMemoryImportArgs,
    NetworkleMemoryReflectArgs,
    NetworkleMergeEntitiesArgs,
)
from core.context import get_context, require_context, resolve_namespace_or_raise
from core.errors.boundary import PlatformConflictError, PlatformNotFoundError
from core.files.checksum import compute_content_checksum_sha256
from core.llm_context import (
    LLMContextBudgetError,
    LLMContextCompiler,
    LLMContextCompileRequest,
    LLMContextPatch,
)
from core.llm_context.resolver import resolve_llm_context_policy
from core.llm_context.token_counter import SimpleTokenCounter
from core.logging import get_logger
from core.models.i18n_models import Language
from core.models.identity_models import SYSTEM_COMPANY_ID, NamespaceNetworkleSettings
from core.models.identity_models.contracts import NamespaceKind
from core.models.identity_models.namespace import Namespace
from core.namespace import NamespaceService, personal_namespace_name
from core.pagination import CursorPage, encode_cursor
from core.rag import BaseRAGProvider
from core.rag.constants import RAG_IN_PROCESS_PROVIDER_ID
from core.rag.models import RAGMetadataFilter, RAGSearchOptions, RAGSearchResult
from core.rag.post_retrieval_rerank import (
    RerankScoreCache,
    apply_rerank_after_retrieve_by_score_desc,
)
from core.rag.search_options_resolver import resolve_platform_search_options
from core.rag_indexing_schema import SearchChannelsDefaults
from core.scopes import (
    SCOPE_ATTR,
    SCOPE_FLOW_ID_ATTR,
    SCOPE_SESSION_ID_ATTR,
    SCOPE_SUBJECT_USER_ID_ATTR,
    ScopeContext,
    artifact_visible_in_context,
    initiator_from_context,
    scope_context_for_execution,
    scope_context_from_context,
)
from core.tasks import enqueue
from core.test_scope import (
    MOCK_LLM_SIDE_EFFECT_NETWORKLE_SUMMARY,
    mock_llm_side_effect_enqueue_labels,
)
from core.tracing.operation_span import traced_operation
from core.types import (
    JsonObject,
    JsonValue,
    model_json_object,
    parse_json_value,
    require_json_object,
    require_json_value,
)
from core.utils.time import format_instant, parse_calendar_day, parse_utc_input, utcnow, utcnow_iso

logger = get_logger(__name__)
from apps.networkle.config import get_networkle_settings  # noqa: E402
from apps.networkle.services.networkle_entity_access_service import NetworkleEntityAccessService  # noqa: E402
from apps.networkle.services.networkle_work_item_service import (  # noqa: E402
    NetworkleTaskWorkSeed,
    NetworkleWorkItemService,
)
from apps.networkle.services.note_markdown_format_schedule import (  # noqa: E402
    schedule_note_markdown_format,
)
from core.config import get_settings  # noqa: E402
from core.utils.chunked_async import map_reduce_tree, run_chunked_map  # noqa: E402
from core.worktracker.models import UserActor  # noqa: E402


class EntityTypePromptField(TypedDict):
    name: str
    label: str
    required: bool
    description: NotRequired[str]
    type: NotRequired[str]
    values: NotRequired[list[JsonValue]]


def _as_json_object(value: JsonValue) -> JsonObject | None:
    if isinstance(value, dict):
        return value
    return None


def _json_object_from_fragment(fragment: str) -> JsonObject | None:
    try:
        parsed = parse_json_value(fragment, "json")
    except ValueError:
        return None
    return _as_json_object(parsed)


_ANALYZE_ENTITY_DESCRIPTION_MIN_LEN = 12

_AI_NOTE_ANALYSIS_ERROR_MAX_LEN = 8000

_RESOLVED_NOTE_NEIGHBOR_REL_TYPES: frozenset[str] = frozenset(
    {
        "linked",
        "mentions",
        IN_CONTEXT_RELATIONSHIP_TYPE,
        NOTE_VOICE_RELATIONSHIP_TYPE,
    }
)

SUMMARY_ALL_NAMESPACES_TASK_KEY = "__all_namespaces__"
_DAILY_SUMMARY_CARD_SNIPPET_MAX = 500

_A2A_STRUCTURED_DATA_KEYS: frozenset[str] = frozenset(
    {
        "entities",
        "relationships",
        NOTE_ROOT_ENTITY_TYPE_ID,
        "summary",
        "structured_output",
        "is_duplicate",
        "decisions",
        "citations",
        "insufficient_evidence",
        "action",
        "patch_entities",
    }
)

_ANALYZE_LLM_CONTEXT_NODE = LLMContextPatch(profile="compact", budget="medium")

_ANALYZE_PROMPT_STATIC_PREFIX = """# NetWorkle Text Analyzer

## ЯЗЫК ОТВЕТА

## ВХОД

## РАЗРЕШЁННЫЕ ИДЕНТИФИКАТОРЫ СУЩНОСТЕЙ

## ТИПЫ ENTITIES (промпты извлечения)

## РАЗРЕШЁННЫЕ ИДЕНТИФИКАТОРЫ СВЯЗЕЙ

## ТИПЫ RELATIONSHIPS (промпты)

## ПОЛЯ РЕЗУЛЬТАТА

## АБСОЛЮТНЫЕ ЗАПРЕТЫ

## КАЧЕСТВО

## ВЛОЖЕНИЯ
"""

_ANALYZE_BUDGET_USER_MESSAGE = (
    "Текст заметки с вложениями слишком большой для AI-анализа. "
    "Сократите текст, уменьшите число вложений или разделите материал на несколько заметок."
)

_INTERFACE_LANGUAGE_NAMES_RU: dict[str, str] = {
    Language.RU.value: "русском",
    Language.EN.value: "английском",
}


def _networkle_llm_interface_language_vars() -> dict[str, str]:
    ctx = get_context()
    if ctx is None:
        raise ValueError("Context is not set: NetWorkle LLM requires Context with UI language")
    code = ctx.language.value
    if code not in _INTERFACE_LANGUAGE_NAMES_RU:
        raise ValueError(f"Unsupported UI language for NetWorkle LLM: {code!r}")
    return {
        "interface_language_code": code,
        "interface_language_name": _INTERFACE_LANGUAGE_NAMES_RU[code],
    }


def _iter_iso_dates_inclusive(date_from: str, date_to: str) -> list[str]:
    start = parse_calendar_day(date_from)
    end = parse_calendar_day(date_to)
    if end < start:
        raise ValueError("date_to must be >= date_from")
    out: list[str] = []
    cur = start
    while cur <= end:
        out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out


def _clamp_period_dates_for_summary(
    date_from: str, date_to: str, max_days: int
) -> tuple[str, str, bool]:
    """
    Оставляет не более max_days последних дней интервала (усечение с начала периода).
    """
    days = _iter_iso_dates_inclusive(date_from, date_to)
    if len(days) <= max_days:
        return date_from, date_to, False
    tail = days[-max_days:]
    return tail[0], tail[-1], True


def _canonical_json(obj: JsonValue | date) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str)


ANALYSIS_DRAFT_APPLY_MAX_ROUNDS = 3

EntityMergeScalar = str | date | None

_MERGE_SCALAR_KEYS: tuple[str, ...] = (
    "name",
    "description",
    "status",
    "entity_subtype",
    "note_date",
)


def _a2a_call_id_fragment(value: JsonValue) -> str:
    """Короткий стабильный фрагмент dedup call_id из входных данных вызова."""
    return hashlib.sha1(
        json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()[:16]


class ApplyAnalysisDraftEntityFailuresError(Exception):
    """После всех раундов ретраев часть строк черновика не сохранилась."""

    def __init__(
        self,
        failures: list[tuple[str, str | None, str | None, str]],
    ) -> None:
        """
        failures: (draft_entity_id, name, entity_type, сообщение об ошибке)
        """
        self.failures: list[tuple[str, str | None, str | None, str]]
        self.failures = failures
        parts = [
            f"draft_entity_id={did} name={name!r} type={etype!r}: {msg}"
            for did, name, etype, msg in failures
        ]
        super().__init__("Не удалось применить строки черновика: " + "; ".join(parts))


class SchemaValidationError(ValueError):
    """Атрибуты сущности не соответствуют required_fields / типам из EntityType."""

    def __init__(self, field_errors: list[dict[str, str]]) -> None:
        self.field_errors: list[dict[str, str]]
        self.field_errors = field_errors
        parts = [f"{e['field']}: {e['error']}" for e in field_errors]
        super().__init__("Schema validation failed: " + ", ".join(parts))


def _extract_entity_type_fields(entity_type: EntityType) -> list[EntityTypePromptField]:
    """Собирает список полей сущности с описанием для передачи в LLM."""
    result: list[EntityTypePromptField] = []
    schemas: list[tuple[JsonObject, bool]] = [
        (entity_type.required_fields or {}, True),
        (entity_type.optional_fields or {}, False),
    ]
    for schema, required in schemas:
        for name, raw_defn in schema.items():
            defn = _as_json_object(raw_defn)
            if defn is None:
                continue
            label_raw = defn.get("label")
            field: EntityTypePromptField = {
                "name": name,
                "label": label_raw if isinstance(label_raw, str) and label_raw.strip() else name,
                "required": required,
            }
            description = defn.get("description")
            if isinstance(description, str) and description.strip():
                field["description"] = description
            json_type = defn.get("type")
            if isinstance(json_type, str) and json_type.strip():
                field["type"] = json_type.strip()
            values = defn.get("values")
            if json_type == "enum" and isinstance(values, list):
                field["values"] = values
            result.append(field)
    return result


class _AnalyzePipelineState(BaseModel):
    """Промежуточное состояние analyze до выдачи draft-id связям (только сервис)."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    note: AIExtractedEntity | None = None
    entities: list[AIExtractedEntity] = Field(default_factory=list)
    relationships_extracted: list[AIAnalyzeRelationshipExtracted] = Field(default_factory=list)
    attachment_summaries: list[JsonObject] = Field(default_factory=list)


_DRAFT_ONLY_ENTITY_ATTR_KEYS: frozenset[str] = frozenset({"platform_ai_draft_task_completed"})


def _strip_draft_only_entity_attrs(attrs: JsonObject | None) -> JsonObject:
    out = dict(attrs or {})
    for k in _DRAFT_ONLY_ENTITY_ATTR_KEYS:
        _ = out.pop(k, None)
    return out


class EntityService:
    """
    Сервис для работы с entities в NetWorkle.

    Основные функции:
    - CRUD operations для любого типа entity
    - AI анализ текста с составными промптами
    - Извлечение entities и relationships
    - Каскадное удаление через Saga pattern
    """

    def __init__(
        self,
        rag: BaseRAGProvider,
        rerank_score_cache: RerankScoreCache,
        namespace_service: NamespaceService,
        attachment_service: AttachmentService,
        a2a_client: A2AClient,
        daily_summary_cache_service: DailySummaryCacheService,
        daily_summary_artifact_service: DailySummaryArtifactService,
        user_person_service: UserPersonService,
        authz: AuthzService,
        entity_access: NetworkleEntityAccessService,
        networkle_work_item_service: NetworkleWorkItemService,
    ) -> None:
        self._rag: BaseRAGProvider = rag
        self._rerank_score_cache: RerankScoreCache = rerank_score_cache
        self._namespace_service: NamespaceService = namespace_service
        self._attachment_service: AttachmentService = attachment_service
        self._a2a_client: A2AClient = a2a_client
        self._daily_summary_cache_service: DailySummaryCacheService = daily_summary_cache_service
        self._daily_summary_artifact_service: DailySummaryArtifactService = (
            daily_summary_artifact_service
        )
        self._user_person_service: UserPersonService = user_person_service
        self._authz: AuthzService = authz
        self._entity_access: NetworkleEntityAccessService = entity_access
        self._networkle_work_item_service: NetworkleWorkItemService = networkle_work_item_service

    def _get_company_id(self) -> str:
        context = get_context()
        if not context or not context.active_company:
            raise ValueError("No active company in context")
        return context.active_company.company_id

    @staticmethod
    def _get_user_id() -> str:
        context = get_context()
        if not context or not context.user:
            raise ValueError("No user in context")
        return str(context.user.user_id)

    @staticmethod
    def execution_scope_context_or_none() -> ScopeContext | None:
        """ScopeContext текущего исполнения — канон `core.scopes.scope_context_for_execution`."""
        return scope_context_for_execution(get_context())

    @staticmethod
    def entity_scope_visible(entity: NetworkleEntity, scope_ctx: ScopeContext | None) -> bool:
        """Видимость артефакта в контексте исполнения — канон `core.scopes.artifact_visible_in_context`."""
        return artifact_visible_in_context(entity.attributes or {}, scope_ctx)

    async def _platform_company_entity_ids(self) -> frozenset[str]:
        """ID NetWorkle-сущностей активной платформенной компании (атрибут platform_company_id)."""
        company_id = self._get_company_id()
        rows = await NetworkleEntity.list_by_entity_type_and_attribute(
            entity_type=COMPANY_ENTITY_TYPE,
            attribute_key=PLATFORM_COMPANY_ID_ATTR,
            attribute_value=company_id,
            company_id=company_id,
        )
        return frozenset(row.entity_id for row in rows)

    @staticmethod
    def _normalize_namespace(namespace: str | None) -> str | None:
        if namespace is None:
            return None
        if namespace.strip() == "":
            return None
        return namespace

    @staticmethod
    def _resolve_namespace_for_write(namespace: str | None) -> str:
        """
        Резолв namespace для записи в NetWorkle.

        Сначала пытается нормализовать explicit-аргумент (strip + None-coerce).
        Если намерения caller'а нет — берёт `Context.active_namespace` через
        `resolve_namespace_or_raise()`. Тихий fallback на `"default"` запрещён
        (Zero-Guess): запись в `"default"` без явного указания скрывала bug
        cross-namespace утечки данных.
        """
        normalized = EntityService._normalize_namespace(namespace)
        if normalized is not None:
            return normalized
        return resolve_namespace_or_raise()

    async def _ensure_namespace_exists(self, namespace: str) -> None:
        _ = await self._namespace_service.ensure_exists(namespace)

    async def ensure_namespace_exists(self, namespace: str) -> None:
        await self._ensure_namespace_exists(namespace)

    async def _ensure_entity_type_allowed_in_namespace(
        self,
        entity_type: str,
        namespace: str,
        entity_subtype: str | None = None,
    ) -> None:
        if entity_type == NOTE_ROOT_ENTITY_TYPE_ID:
            sub_clean = entity_subtype.strip() if isinstance(entity_subtype, str) else ""
            if sub_clean == "":
                return

        entity_type_model = await EntityType.by_company_namespace_and_type_id(
            company_id=self._get_company_id(),
            namespace=namespace,
            type_id=entity_type,
        )
        if entity_type_model is None:
            raise ValueError(f"Entity type not found: {entity_type}")

        sub_clean = entity_subtype.strip() if isinstance(entity_subtype, str) else ""
        if sub_clean:
            subtype_model = await EntityType.by_company_namespace_and_type_id(
                company_id=self._get_company_id(),
                namespace=namespace,
                type_id=sub_clean,
            )
            if subtype_model is None:
                raise ValueError(f"Entity subtype not found: {sub_clean}")

    async def _validate_entity_attributes(
        self,
        entity_type: str,
        attributes: JsonObject,
        namespace: str,
        entity_subtype: str | None = None,
    ) -> None:
        """Проверяет attributes сущности на соответствие required_fields / optional_fields типа.

        Перед проверкой приводит значения полей с type integer/number из строковой формы,
        если это однозначно (типичный вывод LLM).
        """
        if entity_type == NOTE_ROOT_ENTITY_TYPE_ID:
            sub_clean = entity_subtype.strip() if isinstance(entity_subtype, str) else ""
            if sub_clean == "":
                return

        type_id = entity_subtype or entity_type
        entity_type_model = await EntityType.by_company_namespace_and_type_id(
            company_id=self._get_company_id(),
            namespace=namespace,
            type_id=type_id,
        )
        if entity_type_model is None:
            raise ValueError(f"Entity type not found: {type_id}")

        required = entity_type_model.required_fields or {}
        optional = entity_type_model.optional_fields or {}

        def _field_spec(field_name: str) -> JsonObject | None:
            req = _as_json_object(required.get(field_name))
            if req is not None:
                return req
            return _as_json_object(optional.get(field_name))

        for attr_key in list(attributes.keys()):
            val = attributes.get(attr_key)
            if val is None:
                continue
            spec = _field_spec(attr_key)
            if spec is None:
                continue
            expected_type_raw = spec.get("type")
            if not isinstance(expected_type_raw, str):
                continue
            expected_type = expected_type_raw.strip()
            if not expected_type:
                continue
            attributes[attr_key] = self._coerce_attribute_value_for_schema(val, expected_type)

        if not required:
            return

        errors: list[dict[str, str]] = []
        for field_name, raw_field_spec in required.items():
            if field_name not in attributes or attributes[field_name] is None:
                errors.append({"field": field_name, "error": "required"})
                continue
            field_spec = _as_json_object(raw_field_spec)
            expected_type = field_spec.get("type") if field_spec is not None else None
            if isinstance(expected_type, str) and expected_type:
                value = attributes[field_name]
                type_valid = self._check_field_type(value, expected_type)
                if not type_valid:
                    errors.append({"field": field_name, "error": f"expected type {expected_type}"})

        if errors:
            raise SchemaValidationError(errors)

    @staticmethod
    def _parse_decimal_string_for_schema(raw: str) -> float | None:
        """Разбор строки в float для полей integer/number (пробелы, NBSP, запятые)."""
        s = raw.strip().replace("\u00a0", "")
        if s == "":
            return None
        compact = s.replace(" ", "")
        candidates = [
            compact,
            compact.replace(",", "."),
            compact.replace(",", ""),
        ]
        for cand in candidates:
            try:
                return float(cand)
            except ValueError:
                continue
        return None

    @staticmethod
    def _coerce_attribute_value_for_schema(value: JsonValue, expected_type: str) -> JsonValue:
        """Приводит значение к JSON-типу поля там, где это однозначно (числа из строк)."""
        if expected_type == "integer":
            if isinstance(value, bool):
                return value
            if isinstance(value, int):
                return value
            if isinstance(value, float):
                return int(value) if value.is_integer() else value
            if isinstance(value, str):
                parsed = EntityService._parse_decimal_string_for_schema(value)
                if parsed is None:
                    return value
                if not parsed.is_integer():
                    return value
                return int(parsed)
            return value

        if expected_type == "number":
            if isinstance(value, bool):
                return value
            if isinstance(value, (int, float)):
                return float(value)
            if isinstance(value, str):
                parsed = EntityService._parse_decimal_string_for_schema(value)
                if parsed is None:
                    return value
                return float(parsed)
            return value

        return value

    @staticmethod
    def _check_field_type(value: JsonValue, expected_type: str) -> bool:
        if expected_type == "string":
            return isinstance(value, str)
        if expected_type == "integer":
            if isinstance(value, bool):
                return False
            return isinstance(value, int)
        if expected_type == "number":
            if isinstance(value, bool):
                return False
            return isinstance(value, (int, float))
        if expected_type == "boolean":
            return isinstance(value, bool)
        if expected_type == "array":
            return isinstance(value, list)
        if expected_type in {"object", "external_refs"}:
            return isinstance(value, dict)
        return True

    @staticmethod
    def _draft_repair_field_type_rules_doc() -> str:
        return (
            "В спецификации полей типов сущностей ключ type задаёт JSON-тип значения атрибута: "
            "string, integer, number, boolean, array, object, external_refs. "
            "Для enum используйте type=enum и массив values из строк. "
            "Числовые поля в черновике должны быть JSON-числами (не строками); "
            "при сохранении строковые значения с однозначным числовым смыслом приводятся к integer/number."
        )

    @staticmethod
    def _build_filter_operator_matrix() -> dict[str, set[str]]:
        return {
            "string": {"$eq", "$ne", "$contains", "$in", "$nin"},
            "text": {"$eq", "$ne", "$contains", "$in", "$nin"},
            "enum": {"$eq", "$ne", "$in", "$nin"},
            "integer": {"$eq", "$ne", "$gt", "$gte", "$lt", "$lte", "$in", "$nin"},
            "number": {"$eq", "$ne", "$gt", "$gte", "$lt", "$lte", "$in", "$nin"},
            "boolean": {"$eq", "$ne", "$in", "$nin"},
            "date": {"$eq", "$ne", "$gt", "$gte", "$lt", "$lte", "$in", "$nin"},
            "datetime": {"$eq", "$ne", "$gt", "$gte", "$lt", "$lte", "$in", "$nin"},
            "array": {"$contains", "$in", "$nin"},
            "object": {"$eq", "$ne"},
            "external_refs": {"$eq", "$ne"},
        }

    @staticmethod
    def _build_system_field_types() -> dict[str, str]:
        return {
            "entity_type": "string",
            "entity_subtype": "string",
            "namespace": "string",
            "status": "string",
            "user_id": "string",
            "name": "text",
            "description": "text",
            "note_date": "date",
            "created_at": "datetime",
            "tags": "array",
        }

    @staticmethod
    def _collect_entity_type_field_specs(
        entity_type_model: EntityType,
    ) -> dict[str, JsonObject]:
        field_specs: dict[str, JsonObject] = {}
        required_fields = entity_type_model.required_fields or {}
        optional_fields = entity_type_model.optional_fields or {}
        for field_name, raw_spec in {**required_fields, **optional_fields}.items():
            spec = _as_json_object(raw_spec)
            if spec is not None:
                field_specs[field_name] = spec
        return field_specs

    @staticmethod
    def validate_filter_value_type(field_type: str, operator: str, value: JsonValue) -> None:
        def _validate_scalar(candidate: JsonValue) -> None:
            if field_type in {"string", "text", "enum"}:
                if not isinstance(candidate, str):
                    raise ValueError(f"Filter value must be string for field type {field_type}")
                return
            if field_type == "integer":
                if not isinstance(candidate, int) or isinstance(candidate, bool):
                    raise ValueError("Filter value must be integer")
                return
            if field_type == "number":
                if not isinstance(candidate, (int, float)) or isinstance(candidate, bool):
                    raise ValueError("Filter value must be number")
                return
            if field_type == "boolean":
                if not isinstance(candidate, bool):
                    raise ValueError("Filter value must be boolean")
                return
            if field_type == "date":
                if not isinstance(candidate, str):
                    raise ValueError("Date filter value must be ISO date string")
                _ = parse_calendar_day(candidate)
                return
            if field_type == "datetime":
                if not isinstance(candidate, str):
                    raise ValueError("Datetime filter value must be ISO datetime string")
                _ = parse_utc_input(candidate)
                return
            if field_type == "array":
                if not isinstance(candidate, (str, int, float, bool)):
                    raise ValueError("Array filter scalar value must be primitive")
                return
            if field_type == "object":
                if not isinstance(candidate, dict):
                    raise ValueError("Object filter value must be object")
                return
            if field_type == "external_refs":
                if not isinstance(candidate, dict):
                    raise ValueError("external_refs filter value must be object")
                return

        if operator in {"$in", "$nin"}:
            if not isinstance(value, list):
                raise ValueError(f"{operator} requires non-empty array value")
            values = value
            if len(values) == 0:
                raise ValueError(f"{operator} requires non-empty array value")
            for item in values:
                _validate_scalar(item)
            return

        if field_type == "array" and operator == "$contains":
            if not isinstance(value, (str, int, float, bool)):
                raise ValueError("$contains for array field requires primitive value")
            return

        _validate_scalar(value)

    async def resolve_filter_field_types(
        self,
        *,
        namespace: str,
        entity_type: str | None,
        entity_subtype: str | None,
        filters: JsonObject | None,
    ) -> dict[str, str]:
        if filters is None:
            return {}

        system_field_types = self._build_system_field_types()
        field_specs: dict[str, JsonObject] = {}
        type_id = entity_subtype or entity_type
        if type_id is not None:
            entity_type_model = await EntityType.by_company_namespace_and_type_id(
                company_id=self._get_company_id(),
                namespace=namespace,
                type_id=type_id,
            )
            if entity_type_model is None:
                raise ValueError(f"Entity type not found: {type_id}")
            field_specs = self._collect_entity_type_field_specs(entity_type_model)
        operator_matrix = self._build_filter_operator_matrix()
        used_field_types: dict[str, str] = {}

        def _resolve_field_type(field_name: str) -> str:
            if field_name in system_field_types:
                return system_field_types[field_name]
            if not field_name.startswith("attributes."):
                raise ValueError(f"Unsupported filter field: {field_name}")
            if type_id is None:
                raise ValueError(
                    "entity_type or entity_subtype is required for attributes.* filters"
                )
            attr_name = field_name.split(".", 1)[1]
            field_spec = field_specs.get(attr_name)
            if field_spec is None:
                raise ValueError(f"Attribute field '{attr_name}' is not defined in schema")
            field_type = field_spec.get("type")
            if not isinstance(field_type, str) or field_type.strip() == "":
                raise ValueError(f"Field '{attr_name}' has invalid schema type")
            return field_type

        def _validate_node(node: JsonObject) -> None:
            and_children = node.get("$and")
            if and_children is not None:
                if not isinstance(and_children, list):
                    raise ValueError("$and must be an array")
                for raw_child in and_children:
                    child = _as_json_object(raw_child)
                    if child is None:
                        raise ValueError("$and children must be objects")
                    _validate_node(child)
                return
            or_children = node.get("$or")
            if or_children is not None:
                if not isinstance(or_children, list):
                    raise ValueError("$or must be an array")
                for raw_child in or_children:
                    child = _as_json_object(raw_child)
                    if child is None:
                        raise ValueError("$or children must be objects")
                    _validate_node(child)
                return

            field_name = node.get("field")
            if not isinstance(field_name, str):
                raise ValueError("Filter leaf field must be a string")
            operator = node.get("op")
            if not isinstance(operator, str):
                raise ValueError("Filter leaf op must be a string")
            value = node.get("value")
            field_type = _resolve_field_type(field_name)
            allowed_ops = operator_matrix.get(field_type, {"$eq", "$ne"})
            if operator not in allowed_ops:
                raise ValueError(
                    f"Operator '{operator}' is not allowed for field type '{field_type}'"
                )
            self.validate_filter_value_type(field_type, operator, value)
            used_field_types[field_name] = field_type

        _validate_node(filters)
        return used_field_types

    async def _load_namespace_networkle_settings(self, namespace: str) -> NamespaceNetworkleSettings:
        ns = await self._namespace_service.get(namespace)
        if ns is None or ns.networkle_settings is None:
            return NamespaceNetworkleSettings()
        return ns.networkle_settings

    async def _validate_voice_target(self, entity_id: str, company_id: str) -> None:
        ent = await NetworkleEntity.get(entity_id)
        if ent is None or ent.company_id != company_id:
            raise ValueError(f"Voice entity not found: {entity_id}")
        et = await EntityType.by_company_namespace_and_type_id(
            company_id=company_id,
            namespace=ent.namespace,
            type_id=ent.entity_type,
        )
        if et is None or not et.is_voice_target:
            raise ValueError(
                f"Type {ent.entity_type!r} cannot be a note voice (is_voice_target=False)"
            )

    async def _validate_context_target(self, entity_id: str, company_id: str) -> None:
        ent = await NetworkleEntity.get(entity_id)
        if ent is None or ent.company_id != company_id:
            raise ValueError(f"Context entity not found: {entity_id}")
        et = await EntityType.by_company_namespace_and_type_id(
            company_id=company_id,
            namespace=ent.namespace,
            type_id=ent.entity_type,
        )
        if et is None or not et.is_context_anchor:
            raise ValueError("Note context must be a type with the context-anchor flag")

    async def get_note_voice_entity_id(self, note_id: str) -> str | None:
        """Возвращает entity_id автора заметки (note_voice relationship), если есть."""
        return await Relationship.any_target_entity_id_by_source_and_type(
            self._get_company_id(),
            note_id,
            NOTE_VOICE_RELATIONSHIP_TYPE,
        )

    async def _resolve_voice_entity_id_for_note(
        self,
        *,
        namespace: str,
        user_id: str,
        company_id: str,
        voice_entity_id: str | None,
        voice_entity_in_payload: bool,
    ) -> str | None:
        if voice_entity_in_payload:
            if voice_entity_id is None:
                return None
            await self._validate_voice_target(voice_entity_id, company_id)
            return voice_entity_id
        settings = await self._load_namespace_networkle_settings(namespace)
        mode = settings.default_note_voice
        if mode == "none":
            return None
        if mode == "self":
            return await self._user_person_service.get_or_create_person_entity_id(
                user_id, company_id
            )
        last_id = await self._user_person_service.resolve_last_voice_entity_id(
            user_id, company_id, namespace
        )
        if last_id:
            await self._validate_voice_target(last_id, company_id)
            return last_id
        return await self._user_person_service.get_or_create_person_entity_id(user_id, company_id)

    async def _resolve_context_entity_id_for_note(
        self,
        *,
        namespace: str,
        company_id: str,
        context_entity_id: str | None,
        context_entity_in_payload: bool,
    ) -> str | None:
        if context_entity_in_payload:
            if context_entity_id is None:
                return None
            await self._validate_context_target(context_entity_id, company_id)
            return context_entity_id
        settings = await self._load_namespace_networkle_settings(namespace)
        anchor = settings.default_context_entity_id
        if anchor is None or anchor.strip() == "":
            return None
        await self._validate_context_target(anchor, company_id)
        return anchor

    async def _sync_note_graph_edges(
        self,
        *,
        note_id: str,
        namespace: str,
        user_id: str,
        resolved_voice_id: str | None,
        resolved_context_id: str | None,
    ) -> None:
        company_id = self._get_company_id()
        _ = await Relationship.delete_by_source_and_types(
            company_id,
            note_id,
            [NOTE_VOICE_RELATIONSHIP_TYPE, IN_CONTEXT_RELATIONSHIP_TYPE],
        )
        now = utcnow()
        if resolved_voice_id:
            voice_row = Relationship(
                relationship_id=str(uuid.uuid4()),
                source_entity_id=note_id,
                target_entity_id=resolved_voice_id,
                relationship_type=NOTE_VOICE_RELATIONSHIP_TYPE,
                namespace=namespace,
                weight=1.0,
                confidence=1.0,
                attributes={},
                company_id=company_id,
                created_at=now,
                updated_at=now,
            )
            await self._create_system_relationship(voice_row)
            await self._user_person_service.record_last_voice_entity(
                user_id, namespace, resolved_voice_id
            )
        if resolved_context_id:
            ctx_row = Relationship(
                relationship_id=str(uuid.uuid4()),
                source_entity_id=note_id,
                target_entity_id=resolved_context_id,
                relationship_type=IN_CONTEXT_RELATIONSHIP_TYPE,
                namespace=namespace,
                weight=1.0,
                confidence=1.0,
                attributes={},
                company_id=company_id,
                created_at=now,
                updated_at=now,
            )
            await self._create_system_relationship(ctx_row)

    async def _create_system_relationship(self, row: Relationship) -> None:
        """Idempotent create: concurrent note_voice/in_context writers share the unique edge."""
        _ = await Relationship.ensure_edge(row)

    async def apply_imported_note_graph_links(
        self,
        *,
        note_id: str,
        namespace: str,
        context_parent_entity_id: str,
        user_id: str,
    ) -> None:
        ns = self._resolve_namespace_for_write(namespace)
        company_id = self._get_company_id()
        note = await NetworkleEntity.get(note_id)
        if note is None:
            raise ValueError(f"Note not found: {note_id}")
        mention_ids = self.extract_linked_entity_ids_from_description(note.description or "")
        await self._sync_note_mention_links(note_id, mention_ids, ns)
        resolved_voice = await self._resolve_voice_entity_id_for_note(
            namespace=ns,
            user_id=user_id,
            company_id=company_id,
            voice_entity_id=None,
            voice_entity_in_payload=False,
        )
        await self._sync_note_graph_edges(
            note_id=note_id,
            namespace=ns,
            user_id=user_id,
            resolved_voice_id=resolved_voice,
            resolved_context_id=context_parent_entity_id,
        )

    async def resolved_entity_ids_for_note(self, note_id: str) -> list[str]:
        note = await NetworkleEntity.get(note_id)
        if note is None:
            raise ValueError(f"Note not found: {note_id}")
        from_text = self.extract_linked_entity_ids_from_description(note.description or "")
        rels = await Relationship.list_touching_in_company_unordered(
            note_id,
            self._get_company_id(),
        )
        from_edges: list[str] = []
        for rel in rels:
            if rel.source_entity_id != note_id:
                continue
            if rel.relationship_type not in _RESOLVED_NOTE_NEIGHBOR_REL_TYPES:
                continue
            from_edges.append(rel.target_entity_id)
        seen: set[str] = {note_id}
        out: list[str] = []
        for eid in from_text + from_edges:
            if eid in seen:
                continue
            seen.add(eid)
            out.append(eid)
        return out

    def _synthetic_entity_description_for_analyze(self, row: NetworkleEntity) -> str:
        parts: list[str] = []
        nm = (row.name or "").strip()
        if nm:
            parts.append(nm)
        parts.append(f"type={row.entity_type}")
        attrs = row.attributes or {}
        for key in (
            "email",
            "phone",
            "stage",
            "source",
            "first_name",
            "last_name",
            "display_name",
            "price",
        ):
            v = attrs.get(key)
            if v is None:
                continue
            s = str(v).strip()
            if s:
                parts.append(f"{key}={s}")
        return " ".join(parts)

    def _effective_description_for_analyze_inject(self, row: NetworkleEntity) -> str:
        raw = row.description if isinstance(row.description, str) else ""
        if len(raw.strip()) >= _ANALYZE_ENTITY_DESCRIPTION_MIN_LEN:
            return raw.strip()
        syn = self._synthetic_entity_description_for_analyze(row).strip()
        if len(syn) >= _ANALYZE_ENTITY_DESCRIPTION_MIN_LEN:
            return syn
        return f"{syn} id={row.entity_id}"

    async def _list_notes_for_date(
        self, date_str: str, namespace: str | None = None
    ) -> list[NetworkleEntity]:
        query_filters: JsonObject = {
            "field": "note_date",
            "op": "$eq",
            "value": date_str,
        }
        eff_type = self._list_by_cursor_note_family_type(
            NOTE_ROOT_ENTITY_TYPE_ID,
            None,
            self._normalize_namespace(namespace),
        )
        page = await NetworkleEntity.cursor_page_by_created_at_and_entity_id_desc(
            entity_type=eff_type,
            entity_subtype=None,
            namespace=self._normalize_namespace(namespace),
            filters=query_filters,
            filter_field_types={"note_date": "date"},
            limit=1000,
        )
        return page.items

    @staticmethod
    def build_note_source_version(notes: list[NetworkleEntity]) -> JsonObject:
        latest = max((note.updated_at for note in notes), default=None)
        return {
            "notes_count": len(notes),
            "max_updated_at": format_instant(latest) if latest is not None else None,
        }

    async def _collect_notes_and_source_version(
        self,
        date_str: str,
        namespace: str | None = None,
    ) -> tuple[list[NetworkleEntity], JsonObject]:
        notes = await self._list_notes_for_date(date_str=date_str, namespace=namespace)
        source_version = self.build_note_source_version(notes)
        return notes, source_version

    async def sync_task_work_item(
        self,
        entity: NetworkleEntity,
        seed: NetworkleTaskWorkSeed,
        *,
        user_id: str,
        entity_subtype: str | None = None,
    ) -> None:
        """Создать/синхронизировать парный WorkItem(networkle_activity) для NetWorkle-задачи."""
        resolved_subtype = entity_subtype if entity_subtype is not None else entity.entity_subtype
        _ = await self._networkle_work_item_service.sync_for_task(
            company_id=entity.company_id,
            entity_id=entity.entity_id,
            namespace=entity.namespace,
            title=entity.name,
            description=entity.description or "",
            seed=seed,
            created_by=UserActor(user_id=user_id),
            entity_subtype=resolved_subtype,
        )

    async def _delete_task_work_item(self, entity: NetworkleEntity) -> None:
        """Удалить парный WorkItem NetWorkle-задачи при удалении графового узла."""
        await self._networkle_work_item_service.delete_for_task(
            company_id=entity.company_id, entity_id=entity.entity_id
        )

    async def create_entity(
        self,
        entity_type: str,
        name: str,
        description: str | None = None,
        entity_subtype: str | None = None,
        attributes: JsonObject | None = None,
        tags: list[str] | None = None,
        voice_entity_id: str | None = None,
        context_entity_id: str | None = None,
        voice_entity_in_payload: bool = False,
        context_entity_in_payload: bool = False,
        user_id: str | None = None,
        namespace: str | None = None,
        priority: str | None = None,
        due_date: date | None = None,
        assignees: list[str] | None = None,
        note_date: date | None = None,
        occurred_start: datetime | None = None,
        occurred_end: datetime | None = None,
        attachment_ids: list[str] | None = None,
        source_entity_id: str | None = None,
        source_company_id: str | None = None,
        status: str | None = None,
        relevance: float | None = None,
        stable_id: str | None = None,
    ) -> NetworkleEntity:
        """Создает новую entity"""
        if stable_id is None and attributes and not MEMORY_SOURCE_ATTRIBUTES.isdisjoint(attributes):
            raise PlatformConflictError("Use memory import to attach a document passage")

        if user_id is None or user_id.strip() == "":
            context = get_context()
            if not context or not context.user:
                raise ValueError("user_id is required (no user in context)")
            user_id = context.user.user_id

        namespace = self._resolve_namespace_for_write(namespace)
        await self.require_mutable_namespace(namespace)
        destination = await self._namespace_service.ensure_exists(namespace)

        storage_type, storage_subtype = await self._resolve_storage_type_for_note_family(
            entity_type,
            entity_subtype,
            namespace,
        )
        entity_type = storage_type
        entity_subtype = storage_subtype

        await self._ensure_entity_type_allowed_in_namespace(
            entity_type=entity_type,
            namespace=namespace,
            entity_subtype=entity_subtype,
        )
        # Work-семантика задачи живёт в парном WorkItem; на NetWorkle-узле её нет.
        work_board_status: str | None = None
        if entity_type == "task":
            base_attrs: JsonObject = dict(attributes or {})
            raw_status = base_attrs.pop("status", None)
            if isinstance(raw_status, str) and raw_status.strip():
                work_board_status = raw_status.strip()
            attributes = base_attrs
        await self._validate_entity_attributes(
            entity_type=entity_type,
            attributes=attributes or {},
            namespace=namespace,
            entity_subtype=entity_subtype,
        )

        if entity_type == NOTE_ROOT_ENTITY_TYPE_ID and note_date is None:
            note_date = utcnow().date()
        elif isinstance(note_date, datetime):
            note_date = note_date.date()

        if (
            occurred_start is not None
            and occurred_end is not None
            and occurred_end < occurred_start
        ):
            raise ValueError("occurred_end must be greater than or equal to occurred_start")

        if status is None:
            status = "active"
        elif status == "":
            raise ValueError("status must be a string")

        if relevance is None:
            relevance = 1.0

        entity = NetworkleEntity(
            user_id=user_id,
            entity_id=stable_id or str(uuid.uuid4()),
            entity_type=entity_type,
            entity_subtype=entity_subtype,
            name=name,
            description=description,
            attributes=attributes or {},
            tags=tags or [],
            attachment_ids=attachment_ids or [],
            company_id=self._get_company_id(),
            namespace=namespace,
            note_date=note_date,
            occurred_start=occurred_start,
            occurred_end=occurred_end,
            source_entity_id=source_entity_id,
            source_company_id=source_company_id,
            status=status,
            relevance=relevance,
        )

        attachment_text_merged = False
        if entity.entity_type == NOTE_ROOT_ENTITY_TYPE_ID and entity.attachment_ids:
            merged_desc: str | None = entity.description
            for fid in entity.attachment_ids:
                try:
                    text, att_name = await load_text_and_name_from_stored_file_id(fid)
                except Exception as exc:
                    logger.warning(
                        "networkle.note.create.attachment.text.extract",
                        entity_id=entity.entity_id,
                        file_id=fid,
                        error=str(exc),
                    )
                    continue
                if text.strip():
                    attachment_text_merged = True
                merged_desc = merge_attachment_extracted_into_description(
                    merged_desc,
                    att_name,
                    text,
                )
            entity.description = merged_desc

        units = write_units(entity.description or entity.name)
        async with MemoryMonth.write(destination, units=units) as month_id:
            entity = await NetworkleEntity.create(entity)
        try:
            await index_networkle_entity(self._rag, entity, replace=False)
            await self._entity_access.sync_entity_created(entity)
        except (Exception, asyncio.CancelledError):
            async with atomic(using="networkle"):
                removed = await NetworkleEntity.delete_returning(entity.entity_id)
                if removed is not None and month_id is not None:
                    await MemoryMonth.refund_write(entity.company_id, month_id, units)
            if removed is not None:
                _ = await self._rag.delete_document(entity_namespace(removed), removed.entity_id)
            raise
        logger.info("networkle.entity.created", entity_id=entity.entity_id, entity_type=entity.full_type)

        if entity.entity_type == "task":
            create_seed_fields: dict[str, object] = {}
            if priority is not None:
                create_seed_fields["priority"] = priority
            if due_date is not None:
                create_seed_fields["due_date"] = due_date
            if assignees is not None:
                create_seed_fields["assignees"] = assignees
            if work_board_status is not None:
                create_seed_fields["board_status"] = work_board_status
            await self.sync_task_work_item(
                entity,
                NetworkleTaskWorkSeed.model_validate(create_seed_fields),
                user_id=user_id,
                entity_subtype=entity.entity_subtype,
            )

        if attachment_text_merged:
            _ = await schedule_note_markdown_format(
                authz=self._authz,
                note_id=entity.entity_id,
                company_id=entity.company_id,
                namespace=entity.namespace,
            )

        if entity.entity_type == NOTE_ROOT_ENTITY_TYPE_ID:
            company_id = self._get_company_id()
            resolved_voice = await self._resolve_voice_entity_id_for_note(
                namespace=namespace,
                user_id=user_id,
                company_id=company_id,
                voice_entity_id=voice_entity_id,
                voice_entity_in_payload=voice_entity_in_payload,
            )
            resolved_context = await self._resolve_context_entity_id_for_note(
                namespace=namespace,
                company_id=company_id,
                context_entity_id=context_entity_id,
                context_entity_in_payload=context_entity_in_payload,
            )
            await self._sync_note_graph_edges(
                note_id=entity.entity_id,
                namespace=namespace,
                user_id=user_id,
                resolved_voice_id=resolved_voice,
                resolved_context_id=resolved_context,
            )

        if entity.entity_type == NOTE_ROOT_ENTITY_TYPE_ID and entity.note_date is not None:
            _ = await self.enqueue_daily_summary_rebuild(
                date_str=entity.note_date.isoformat(),
                namespace=entity.namespace,
            )

        if entity.entity_type == NOTE_ROOT_ENTITY_TYPE_ID:
            note_date_iso = entity.note_date.isoformat() if entity.note_date is not None else None
            await broadcast_networkle_note_event(
                company_id=entity.company_id,
                namespace=entity.namespace,
                note_id=entity.entity_id,
                note_date_iso=note_date_iso,
                action="created",
                note=entity,
                authz=self._authz,
            )

        await publish_networkle_entity_event(NETWORKLE_ENTITY_CREATED, entity)

        return entity

    async def get_entity(
        self,
        entity_id: str,
    ) -> NetworkleEntity | None:
        """Получает entity по ID"""

        return await NetworkleEntity.get(entity_id)

    @staticmethod
    def _entity_merge_scalar_value(entity: NetworkleEntity, key: str) -> EntityMergeScalar:
        match key:
            case "name":
                return entity.name
            case "description":
                return entity.description
            case "status":
                return entity.status
            case "entity_subtype":
                return entity.entity_subtype
            case "note_date":
                return entity.note_date
            case _:
                raise ValueError(f"Unsupported merge scalar key: {key}")

    @staticmethod
    def _set_entity_merge_scalar_value(
        entity: NetworkleEntity, key: str, value: EntityMergeScalar
    ) -> None:
        match key:
            case "name":
                if not isinstance(value, str):
                    raise ValueError("name must be a string")
                entity.name = value
            case "description":
                if value is not None and not isinstance(value, str):
                    raise ValueError("description must be a string or null")
                entity.description = value
            case "status":
                if not isinstance(value, str):
                    raise ValueError("status must be a string")
                entity.status = value
            case "entity_subtype":
                if value is not None and not isinstance(value, str):
                    raise ValueError("entity_subtype must be a string or null")
                entity.entity_subtype = value
            case "note_date":
                if value is not None and not isinstance(value, date):
                    raise ValueError("note_date must be a date or null")
                entity.note_date = value
            case _:
                raise ValueError(f"Unsupported merge scalar key: {key}")

    async def merge_entities(self, body: NetworkleMergeEntitiesArgs) -> tuple[NetworkleEntity, str]:
        """
        Сливает source в survivor: переносит связи и права, объединяет поля по выбору,
        удаляет source. survivor сохраняет entity_id и entity_type (тип source может отличаться).
        """
        survivor_id = body.survivor_entity_id.strip()
        source_id = body.source_entity_id.strip()
        if survivor_id == source_id:
            raise ValueError("survivor_entity_id and source_entity_id must differ")

        survivor = await NetworkleEntity.get(survivor_id)
        source = await NetworkleEntity.get(source_id)
        if survivor is None:
            raise ValueError(f"Survivor entity not found: {survivor_id}")
        if source is None:
            raise ValueError(f"Source entity not found: {source_id}")

        company_id = self._get_company_id()
        if survivor.company_id != company_id or source.company_id != company_id:
            raise ValueError("Entities must belong to the active company")
        if any(not MEMORY_SOURCE_ATTRIBUTES.isdisjoint(row.attributes) for row in (source, survivor)):
            raise PlatformConflictError("Use memory import to correct a document passage")
        await self.require_mutable_namespace(survivor.namespace)
        await self.require_mutable_namespace(source.namespace)

        if survivor.namespace != source.namespace:
            raise ValueError("Different namespace: merge is forbidden")

        if (
            survivor.entity_type == NOTE_ROOT_ENTITY_TYPE_ID
            and source.entity_type == NOTE_ROOT_ENTITY_TYPE_ID
        ):
            raise ValueError("Merging two notes is not supported")

        mapping_survivor = await CompanyMapping.for_entity(survivor_id)
        mapping_source = await CompanyMapping.for_entity(source_id)
        if mapping_survivor is not None or mapping_source is not None:
            raise ValueError("Merging an entity from company_mapping is forbidden")

        for ent, role in ((survivor, "survivor"), (source, "source")):
            attrs = ent.attributes or {}
            if attrs.get(PLATFORM_USER_ID_ATTR):
                raise ValueError(f"Merging a personal contact entity ({role}) is forbidden")

        scalar_choices = dict(body.scalar_choices)
        attr_choices = dict(body.attribute_choices)

        conflict_scalar_keys: set[str] = set()
        merged_scalars: dict[str, EntityMergeScalar] = {}
        for key in _MERGE_SCALAR_KEYS:
            av = self._entity_merge_scalar_value(survivor, key)
            bv = self._entity_merge_scalar_value(source, key)
            if _canonical_json(av) == _canonical_json(bv):
                merged_scalars[key] = av
            else:
                conflict_scalar_keys.add(key)
                if key not in scalar_choices:
                    raise ValueError(
                        f"Conflict on field {key}: set scalar_choices[{key!r}] "
                        + "equal to 'survivor' or 'source'"
                    )
                side = scalar_choices[key]
                if side not in ("survivor", "source"):
                    raise ValueError(f"Invalid scalar_choices[{key!r}]: {side!r}")
                merged_scalars[key] = av if side == "survivor" else bv

        extra_scalar = set(scalar_choices) - conflict_scalar_keys
        if extra_scalar:
            raise ValueError(
                "Extra keys in scalar_choices (no conflict): " + ", ".join(sorted(extra_scalar))
            )

        sa = dict(survivor.attributes or {})
        sb = dict(source.attributes or {})
        # Zero-trust: scope-штампы никогда не перетекают со source (scopes.mdc) — иначе merge
        # в обход op-валидации переносил бы чужое измерение на survivor или снимал защиту
        # de-scoping'ом. Штамп survivor неизменен merge'ем по построению.
        scope_stamp_keys = {SCOPE_ATTR, SCOPE_SUBJECT_USER_ID_ATTR, SCOPE_SESSION_ID_ATTR, SCOPE_FLOW_ID_ATTR}
        all_attr_keys = (set(sa.keys()) | set(sb.keys())) - (scope_stamp_keys - set(sa.keys()))
        conflict_attr_keys: set[str] = set()
        merged_attrs: JsonObject = {}
        for k in sorted(all_attr_keys):
            a_has = k in sa
            b_has = k in sb
            if a_has and not b_has:
                merged_attrs[k] = sa[k]
            elif b_has and not a_has:
                merged_attrs[k] = sb[k]
            elif _canonical_json(sa[k]) == _canonical_json(sb[k]):
                merged_attrs[k] = sa[k]
            else:
                conflict_attr_keys.add(k)
                if k not in attr_choices:
                    raise ValueError(f"Conflict on attributes[{k!r}]: set attribute_choices")
                side = attr_choices[k]
                if side not in ("survivor", "source"):
                    raise ValueError(f"Invalid attribute_choices[{k!r}]: {side!r}")
                merged_attrs[k] = sa[k] if side == "survivor" else sb[k]

        extra_attr = set(attr_choices) - conflict_attr_keys
        if extra_attr:
            raise ValueError(
                "Extra keys in attribute_choices (no conflict): " + ", ".join(sorted(extra_attr))
            )

        def _coerce_str_list(value: JsonValue | None) -> list[str]:
            if value is None:
                return []
            if not isinstance(value, list):
                raise ValueError("Expected a list of strings")
            merged: list[str] = []
            for item in value:
                if not isinstance(item, str):
                    raise ValueError("Expected a list of strings")
                merged.append(item)
            return merged

        def _union_str_lists(a: JsonValue | None, b: JsonValue | None) -> list[str]:
            merged: list[str] = []
            merged.extend(_coerce_str_list(a))
            merged.extend(_coerce_str_list(b))
            return list(dict.fromkeys(merged))

        merged_tags = _union_str_lists(survivor.tags, source.tags)
        merged_attachments = _union_str_lists(survivor.attachment_ids, source.attachment_ids)

        _ = await Relationship.update_source_and_target_entity_id(
            company_id,
            source_id,
            survivor_id,
        )
        await Relationship.delete_loops_and_duplicate_edges(survivor_id)

        _ = await NetworkleEntity.update_source_entity_id(company_id, source_id, survivor_id)

        _ = await AccessRequest.update_entity_resource_id(
            company_id,
            source_id,
            survivor_id,
        )
        await AccessRequest.delete_duplicate_pending_for_entity(survivor_id)

        survivor_for_authz = await NetworkleEntity.get(survivor_id)
        if survivor_for_authz is None:
            raise ValueError("Survivor entity not found after merge")
        await self._entity_access.sync_entity_merged(
            source=source,
            survivor=survivor_for_authz,
        )

        source_fresh = await NetworkleEntity.get(source_id)
        if source_fresh is None:
            raise ValueError("Source entity disappeared before merge completed")
        source_fresh.attachment_ids = []
        source_fresh.updated_at = utcnow()
        source_fresh = await NetworkleEntity.update_loaded(source_fresh)
        await index_networkle_entity(self._rag, source_fresh, replace=True)

        surv = await NetworkleEntity.get(survivor_id)
        if surv is None:
            raise ValueError("Survivor entity not found after relationship transfer")
        for key in _MERGE_SCALAR_KEYS:
            self._set_entity_merge_scalar_value(surv, key, merged_scalars[key])
        surv.tags = merged_tags
        surv.attributes = merged_attrs
        surv.attachment_ids = merged_attachments
        surv.updated_at = utcnow()
        await self._ensure_namespace_exists(surv.namespace)
        await self._ensure_entity_type_allowed_in_namespace(
            entity_type=surv.entity_type,
            namespace=surv.namespace,
            entity_subtype=surv.entity_subtype,
        )
        surv = await NetworkleEntity.update_loaded(surv)
        await index_networkle_entity(self._rag, surv, replace=True)

        _ = await self._delete_entity_with_saga(source_id)

        # Парный WorkItem source-узла больше не нужен (узел удалён); survivor сохраняет свой.
        if source.entity_type == "task":
            await self._networkle_work_item_service.delete_for_task(
                company_id=company_id, entity_id=source_id
            )

        out = await NetworkleEntity.get(survivor_id)
        if out is None:
            raise ValueError("Survivor entity not found after merge")
        return (out, source_id)

    async def update_entity(
        self,
        entity_id: str,
        updates: Mapping[str, JsonValue | date],
        voice_entity_id: str | None = None,
        voice_entity_in_payload: bool = False,
        context_entity_id: str | None = None,
        context_entity_in_payload: bool = False,
    ) -> NetworkleEntity:
        """Обновляет entity.

        ``updates["attributes"]`` — полный новый JSONB-документ, не shallow merge:
        отсутствующий ключ удаляется. Частичный merge — на call site.
        """

        entity = await NetworkleEntity.get(entity_id)
        if not entity:
            raise ValueError(f"Entity not found: {entity_id}")

        requested_attributes = updates.get("attributes")
        if not MEMORY_SOURCE_ATTRIBUTES.isdisjoint(entity.attributes) or (
            isinstance(requested_attributes, dict) and not MEMORY_SOURCE_ATTRIBUTES.isdisjoint(requested_attributes)
        ):
            raise PlatformConflictError("Use memory import to correct a document passage")
        note_date_before = entity.note_date.isoformat() if entity.note_date is not None else None
        namespace_before = entity.namespace
        is_note = entity.entity_type == NOTE_ROOT_ENTITY_TYPE_ID
        attachment_ids_before = list(entity.attachment_ids or []) if is_note else []

        next_namespace_raw = updates["namespace"] if "namespace" in updates else entity.namespace
        if next_namespace_raw is not None and not isinstance(next_namespace_raw, str):
            raise ValueError("namespace must be a string or null")
        next_namespace = self._resolve_namespace_for_write(next_namespace_raw)
        await self.require_mutable_namespace(namespace_before)
        await self.require_mutable_namespace(next_namespace)
        next_entity_type_raw = (
            updates["entity_type"] if "entity_type" in updates else entity.entity_type
        )
        if not isinstance(next_entity_type_raw, str) or not next_entity_type_raw.strip():
            raise ValueError("entity_type is required")
        next_entity_type = next_entity_type_raw
        next_entity_subtype_raw = (
            updates["entity_subtype"] if "entity_subtype" in updates else entity.entity_subtype
        )
        if next_entity_subtype_raw is not None and not isinstance(next_entity_subtype_raw, str):
            raise ValueError("entity_subtype must be a string or null")
        next_entity_subtype = next_entity_subtype_raw
        destination = await self._namespace_service.ensure_exists(next_namespace)
        await self._ensure_entity_type_allowed_in_namespace(
            entity_type=next_entity_type,
            namespace=next_namespace,
            entity_subtype=next_entity_subtype,
        )
        update_attributes_raw = updates.get("attributes")
        if update_attributes_raw is None:
            update_attributes: JsonObject = {}
        else:
            if not isinstance(update_attributes_raw, dict):
                raise ValueError("attributes must be an object or null")
            update_attributes = update_attributes_raw
        if "attributes" in updates:
            attributes_for_validation = update_attributes
        else:
            attributes_for_validation = dict(entity.attributes or {})
        await self._validate_entity_attributes(
            entity_type=next_entity_type,
            attributes=attributes_for_validation,
            namespace=next_namespace,
            entity_subtype=next_entity_subtype,
        )

        for key, value in updates.items():
            if not hasattr(entity, key):
                continue
            if key == "entity_subtype" and value is None:
                setattr(entity, key, None)
                continue
            if value is not None:
                setattr(entity, key, value)
        if (
            entity.occurred_start is not None
            and entity.occurred_end is not None
            and entity.occurred_end < entity.occurred_start
        ):
            raise ValueError("occurred_end must be greater than or equal to occurred_start")
        entity.namespace = next_namespace
        if "attributes" in updates:
            entity.attributes = update_attributes

        # Для задачи канбан-статус живёт в WorkItem, а не в attributes NetWorkle-узла.
        task_board_status: str | None = None
        task_board_status_in_seed = False
        if next_entity_type == "task":
            task_attrs = dict(entity.attributes or {})
            if "status" in update_attributes:
                task_board_status_in_seed = True
                raw_task_status = task_attrs.pop("status", None)
                if isinstance(raw_task_status, str) and raw_task_status.strip():
                    task_board_status = raw_task_status.strip()
                else:
                    task_board_status = None
            elif "status" in task_attrs:
                # status на NetWorkle-узле task не канон (живёт в WorkItem); при update attributes
                # снимаем ключ с узла, в WorkItem не пишем.
                if "attributes" in updates:
                    _ = task_attrs.pop("status", None)
            entity.attributes = task_attrs

        if is_note and "attachment_ids" in updates:
            prior = frozenset(attachment_ids_before)
            added = [x for x in (entity.attachment_ids or []) if x not in prior]
            merged_desc: str | None = entity.description
            for fid in added:
                try:
                    text, att_name = await load_text_and_name_from_stored_file_id(fid)
                except Exception as exc:
                    logger.warning(
                        "networkle.note.update.new.attachment.text",
                        entity_id=entity_id,
                        file_id=fid,
                        error=str(exc),
                    )
                    continue
                merged_desc = merge_attachment_extracted_into_description(
                    merged_desc,
                    att_name,
                    text,
                )
            entity.description = merged_desc

        entity.updated_at = utcnow()
        units = write_units(entity.description or entity.name) if next_namespace != namespace_before else 0
        async with MemoryMonth.write(destination, units=units):
            entity = await NetworkleEntity.update_loaded(entity)
        await index_networkle_entity(self._rag, entity, replace=True)

        if entity.namespace != namespace_before:
            # FGA-переход: TTU-цепь читается по link-тюплу — без переписи сущность
            # видна аудитории старого пространства (утечка в personal наружу)
            await self._entity_access.sync_entity_namespace_changed(entity)

        logger.info("networkle.entity.updated", entity_id=entity_id)

        if entity.entity_type == "task":
            update_seed_fields: dict[str, object] = {}
            if "priority" in updates:
                update_priority = updates.get("priority")
                update_seed_fields["priority"] = (
                    update_priority if isinstance(update_priority, str) else None
                )
            if "due_date" in updates:
                update_due = updates.get("due_date")
                update_seed_fields["due_date"] = (
                    update_due if isinstance(update_due, date) else None
                )
            if "assignees" in updates:
                update_assignees = updates.get("assignees")
                update_seed_fields["assignees"] = (
                    [str(a) for a in update_assignees] if isinstance(update_assignees, list) else []
                )
            if task_board_status_in_seed:
                update_seed_fields["board_status"] = task_board_status
            await self.sync_task_work_item(
                entity,
                NetworkleTaskWorkSeed.model_validate(update_seed_fields),
                user_id=entity.user_id,
                entity_subtype=entity.entity_subtype,
            )

        if is_note:
            note_date_after = entity.note_date.isoformat() if entity.note_date is not None else None
            namespace_after = entity.namespace

            if note_date_before is not None:
                _ = await self.enqueue_daily_summary_rebuild(
                    date_str=note_date_before,
                    namespace=namespace_before,
                )
            if note_date_after is not None and (
                note_date_after != note_date_before or namespace_after != namespace_before
            ):
                _ = await self.enqueue_daily_summary_rebuild(
                    date_str=note_date_after,
                    namespace=namespace_after,
                )
            if (
                note_date_after is not None
                and note_date_after == note_date_before
                and namespace_after == namespace_before
            ):
                _ = await self.enqueue_daily_summary_rebuild(
                    date_str=note_date_after,
                    namespace=namespace_after,
                )

            note_date_iso = entity.note_date.isoformat() if entity.note_date is not None else None
            await broadcast_networkle_note_event(
                company_id=entity.company_id,
                namespace=entity.namespace,
                note_id=entity.entity_id,
                note_date_iso=note_date_iso,
                action="updated",
                note=entity,
                authz=self._authz,
            )

            company_id = self._get_company_id()
            uid = entity.user_id
            ns = entity.namespace
            if voice_entity_in_payload:
                resolved_voice = await self._resolve_voice_entity_id_for_note(
                    namespace=ns,
                    user_id=uid,
                    company_id=company_id,
                    voice_entity_id=voice_entity_id,
                    voice_entity_in_payload=True,
                )
            else:
                resolved_voice = await Relationship.any_target_entity_id_by_source_and_type(
                    company_id,
                    entity.entity_id,
                    NOTE_VOICE_RELATIONSHIP_TYPE,
                )
            if context_entity_in_payload:
                resolved_context = await self._resolve_context_entity_id_for_note(
                    namespace=ns,
                    company_id=company_id,
                    context_entity_id=context_entity_id,
                    context_entity_in_payload=True,
                )
            else:
                resolved_context = await Relationship.any_target_entity_id_by_source_and_type(
                    company_id,
                    entity.entity_id,
                    IN_CONTEXT_RELATIONSHIP_TYPE,
                )
            await self._sync_note_graph_edges(
                note_id=entity.entity_id,
                namespace=ns,
                user_id=uid,
                resolved_voice_id=resolved_voice,
                resolved_context_id=resolved_context,
            )
            if "description" in updates:
                mention_ids = self.extract_linked_entity_ids_from_description(
                    entity.description or ""
                )
                await self._sync_note_mention_links(entity.entity_id, mention_ids, ns)

        await publish_networkle_entity_event(NETWORKLE_ENTITY_UPDATED, entity)

        return entity

    async def list_entities(
        self,
        entity_type: str | None = None,
        entity_subtype: str | None = None,
        namespace: str | None = None,
        filters: JsonObject | None = None,
        filter_field_types: dict[str, str] | None = None,
        limit: int = 100,
        cursor: str | None = None,
    ) -> CursorPage[NetworkleEntity]:
        """
        Получает список entities с cursor-пагинацией и фильтрацией по грантам.

        Oversample стратегия: запрашиваем кратно больше строк из БД,
        фильтруем по ACL и дозагружаем при нехватке, чтобы клиент
        всегда получал ровно ``limit`` читаемых записей (или меньше,
        если данных в БД не осталось).
        """
        user_id = self._get_user_id()
        company_id = self._get_company_id()

        eff_entity_type = self._list_by_cursor_note_family_type(
            entity_type,
            entity_subtype,
            namespace,
        )

        oversample_factor = 3
        max_iterations = 3
        readable: list[NetworkleEntity] = []
        current_cursor = cursor
        db_has_more = True
        scope_ctx = self.execution_scope_context_or_none()

        for _ in range(max_iterations):
            page = await NetworkleEntity.cursor_page_by_created_at_and_entity_id_desc(
                entity_type=eff_entity_type,
                entity_subtype=entity_subtype,
                namespace=namespace,
                filters=filters,
                filter_field_types=filter_field_types,
                limit=limit * oversample_factor,
                cursor=current_cursor,
            )
            entities = page.items
            repo_cursor = page.next_cursor
            repo_has_more = page.has_more
            filtered = await self._entity_access.batch_filter_readable(
                entities,
                user_id,
                company_id,
                query_namespace=namespace,
            )
            # Zero-trust видимость: scope-штампованные артефакты (память) фильтруются
            # тем же конвейером refill, что FGA — пагинация всегда отдаёт limit видимых
            filtered = [e for e in filtered if self.entity_scope_visible(e, scope_ctx)]
            readable.extend(filtered)
            db_has_more = repo_has_more

            if len(readable) >= limit or not repo_has_more:
                break
            current_cursor = repo_cursor

        result = readable[:limit]
        has_more = len(readable) > limit or db_has_more

        next_cursor = None
        if result and has_more:
            last = result[-1]
            next_cursor = encode_cursor(last.created_at, last.entity_id)

        return CursorPage[NetworkleEntity](items=result, next_cursor=next_cursor, has_more=has_more)

    async def get_timeline_bounds(
        self,
        entity_type: str | None = None,
        entity_subtype: str | None = None,
        namespace: str | None = None,
    ) -> JsonObject:
        """Возвращает границы timeline по created_at."""
        (
            min_created_at,
            max_created_at,
            total_entities,
        ) = await NetworkleEntity.created_at_bounds_and_count(
            entity_type=entity_type,
            entity_subtype=entity_subtype,
            namespace=namespace,
        )
        return {
            "min_created_at": format_instant(min_created_at) if min_created_at else None,
            "max_created_at": format_instant(max_created_at) if max_created_at else None,
            "total_entities": total_entities,
        }

    @staticmethod
    def _get_related_entity_id(relationship: Relationship, current_entity_id: str) -> str:
        if relationship.source_entity_id == current_entity_id:
            return relationship.target_entity_id
        if relationship.target_entity_id == current_entity_id:
            return relationship.source_entity_id
        raise ValueError(
            f"Relationship {relationship.relationship_id} does not include entity {current_entity_id}"
        )

    async def _build_entity_component_relationships(
        self,
        root_entity_id: str,
    ) -> dict[str, list[Relationship]]:
        queue: deque[str] = deque([root_entity_id])
        visited: set[str] = set()
        relationships_by_entity: dict[str, list[Relationship]] = {}

        while queue:
            entity_id = queue.popleft()
            if entity_id in visited:
                continue
            visited.add(entity_id)

            relationships = await Relationship.list_touching_in_company_unordered(
                entity_id,
                self._get_company_id(),
            )
            relationships_by_entity[entity_id] = relationships

            for relationship in relationships:
                related_entity_id = self._get_related_entity_id(relationship, entity_id)
                if related_entity_id not in visited:
                    queue.append(related_entity_id)

        return relationships_by_entity

    async def _collect_exclusive_related_entities_for_note(
        self,
        note_entity_id: str,
    ) -> list[str]:
        """
        Возвращает все сущности, созданные этой заметкой, которые не имеют связей с ДРУГИМИ заметками.

        Логика:
        1. Строим граф связей заметки
        2. Для каждой сущности проверяем: есть ли связи с ДРУГИМИ заметками (entity_type == NOTE_ROOT_ENTITY_TYPE_ID и entity_id != note_entity_id)
        3. Если нет таких связей - сущность подлежит удалению

        Это защищает от удаления сущностей, которые связаны с другими заметками.
        """
        relationships_by_entity = await self._build_entity_component_relationships(note_entity_id)
        component_order = list(relationships_by_entity.keys())

        logger.info(
            "networkle.entity.note_exclusive.started",
            note_entity_id=note_entity_id,
            component_order=component_order,
        )

        # Получаем source_entity_id и entity_type для всех сущностей в компоненте
        entities = await NetworkleEntity.list_across_companies_by_ids(component_order)
        source_entity_id_map = {e.entity_id: e.source_entity_id for e in entities}
        entity_type_map = {e.entity_id: e.entity_type for e in entities}

        logger.info(
            "networkle.entity.note_exclusive.source_map",
            source_entity_id_map=source_entity_id_map,
        )
        logger.info(
            "networkle.entity.note_exclusive.type_map",
            entity_type_map=entity_type_map,
        )

        exclusive_entity_ids: list[str] = []

        for entity_id in component_order:
            if entity_id == note_entity_id:
                continue

            # Сущность должна быть создана этой заметкой
            if source_entity_id_map.get(entity_id) != note_entity_id:
                logger.info(
                    "networkle.entity.note_exclusive.not_created_by_note",
                    entity_id=entity_id,
                    source_entity_id=source_entity_id_map.get(entity_id),
                )
                continue

            # Проверяем связи с ДРУГИМИ заметками
            relationships = relationships_by_entity.get(entity_id, [])
            has_other_note_connection = False
            other_note_connections: list[str] = []

            for relationship in relationships:
                related_entity_id = self._get_related_entity_id(relationship, entity_id)
                related_type = entity_type_map.get(related_entity_id)

                # Если связанная сущность - заметка и это НЕ текущая заметка
                if related_type == NOTE_ROOT_ENTITY_TYPE_ID and related_entity_id != note_entity_id:
                    has_other_note_connection = True
                    other_note_connections.append(f"{related_entity_id} (type=note)")

            if not has_other_note_connection:
                exclusive_entity_ids.append(entity_id)
                logger.info(
                    "networkle.entity.note_exclusive.deletable",
                    entity_id=entity_id,
                )
            else:
                logger.info(
                    "networkle.entity.note_exclusive.linked_to_other_notes",
                    entity_id=entity_id,
                    other_note_connections=other_note_connections,
                )

        logger.info(
            "networkle.entity.note_exclusive.finished",
            exclusive_entity_ids=exclusive_entity_ids,
        )
        return exclusive_entity_ids

    async def get_exclusive_related_entities_for_note(
        self,
        note_entity_id: str,
    ) -> list[JsonObject]:
        """Возвращает список сущностей, которые будут удалены каскадно вместе с заметкой."""
        exclusive_entity_ids = await self._collect_exclusive_related_entities_for_note(
            note_entity_id
        )
        if not exclusive_entity_ids:
            return []

        entities = await NetworkleEntity.list_across_companies_by_ids(exclusive_entity_ids)
        return [
            {
                "entity_id": entity.entity_id,
                "name": entity.name,
                "entity_type": entity.entity_type,
                "entity_subtype": entity.entity_subtype,
                "namespace": entity.namespace,
                "description": entity.description,
            }
            for entity in entities
        ]

    async def _delete_entity_with_saga(
        self,
        entity_id: str,
    ) -> NetworkleEntity:
        entity = await NetworkleEntity.get(entity_id)
        if not entity:
            raise ValueError(f"Entity not found for deletion: {entity_id}")

        saga = EntityDeletionSaga()
        deleted_relationships: list[Relationship] = []

        async def delete_relationships() -> None:
            nonlocal deleted_relationships
            relationships = await Relationship.list_touching_in_company_unordered(
                entity_id,
                self._get_company_id(),
            )
            deleted_relationships = relationships.copy()
            deleted = await Relationship.delete_touching_in_company(
                entity_id,
                self._get_company_id(),
            )
            logger.info(
                "networkle.relationship.deleted_for_entity",
                entity_id=entity_id,
                count=deleted,
            )

        async def restore_relationships() -> None:
            for relationship in deleted_relationships:
                _ = await Relationship.ensure_edge(relationship)

        async def delete_attachments() -> None:
            _ = await self._attachment_service.delete_all_attachments(entity_id)

        async def restore_attachments() -> None:
            pass

        async def delete_entity_from_db() -> None:
            await self._entity_access.sync_entity_deleted(entity)
            removed = await NetworkleEntity.delete_returning(entity_id)
            if removed is not None:
                _ = await self._rag.delete_document(entity_namespace(removed), removed.entity_id)

        async def restore_entity_to_db() -> None:
            restored = await NetworkleEntity.create(entity)
            await index_networkle_entity(self._rag, restored, replace=False)
            await self._entity_access.sync_entity_created(restored)

        saga.add_step(
            SagaStep(
                name="Delete relationships",
                execute_fn=delete_relationships,
                compensate_fn=restore_relationships,
            )
        )
        saga.add_step(
            SagaStep(
                name="Delete attachments",
                execute_fn=delete_attachments,
                compensate_fn=restore_attachments,
            )
        )
        saga.add_step(
            SagaStep(
                name="Delete entity",
                execute_fn=delete_entity_from_db,
                compensate_fn=restore_entity_to_db,
            )
        )

        try:
            _ = await saga.execute()
        except SagaCompensationError as compensation_error:
            logger.critical(
                "networkle.entity.cascade_delete.compensation_failed",
                extra={
                    "entity_id": entity_id,
                    "entity_type": entity.entity_type,
                    "company_id": entity.company_id,
                    "failed_steps": [name for name, _ in compensation_error.failures],
                    "failure_details": [
                        f"{name}: {type(err).__name__}: {err}"
                        for name, err in compensation_error.failures
                    ],
                },
            )
            raise
        return entity

    async def delete_entity(
        self,
        entity_id: str,
    ) -> bool:
        """
        Каскадное удаление entity через Saga pattern.

        Для note: удаляет саму заметку и эксклюзивно связанные сущности.
        Эксклюзивная сущность - та, у которой после удаления note не остается связей
        с сущностями вне удаляемого подграфа и которая была создана этой заметкой.
        """
        entity = await NetworkleEntity.get(entity_id)
        if not entity:
            logger.warning("networkle.entity.delete_missing", entity_id=entity_id)
            return False
        await self.require_mutable_namespace(entity.namespace)

        if entity.entity_type == NOTE_ROOT_ENTITY_TYPE_ID:
            exclusive_related_entity_ids = await self._collect_exclusive_related_entities_for_note(
                entity_id
            )
            for related_entity_id in exclusive_related_entity_ids:
                related_entity = await NetworkleEntity.get(related_entity_id)
                if related_entity is None:
                    logger.info(
                        "networkle.entity.note_exclusive.already_deleted",
                        note_entity_id=entity_id,
                        entity_id=related_entity_id,
                    )
                    continue
                if related_entity.entity_type == "task":
                    await self._delete_task_work_item(related_entity)
                _ = await self._delete_entity_with_saga(related_entity_id)
                logger.info(
                    "networkle.entity.note_exclusive.related_deleted",
                    note_entity_id=entity_id,
                    entity_id=related_entity_id,
                )

            _ = await self._delete_entity_with_saga(entity_id)
            logger.info(
                "networkle.entity.note_deleted",
                entity_id=entity_id,
                exclusive_count=len(exclusive_related_entity_ids),
            )
        else:
            if entity.entity_type == "task":
                await self._delete_task_work_item(entity)
            _ = await self._delete_entity_with_saga(entity_id)
            logger.info("networkle.entity.deleted", entity_id=entity_id)

        if entity.entity_type == NOTE_ROOT_ENTITY_TYPE_ID and entity.note_date is not None:
            _ = await self.enqueue_daily_summary_rebuild(
                date_str=entity.note_date.isoformat(),
                namespace=entity.namespace,
            )

        if entity.entity_type == NOTE_ROOT_ENTITY_TYPE_ID:
            note_date_iso = entity.note_date.isoformat() if entity.note_date is not None else None
            await broadcast_networkle_note_event(
                company_id=entity.company_id,
                namespace=entity.namespace,
                note_id=entity_id,
                note_date_iso=note_date_iso,
                action="deleted",
                authz=self._authz,
            )

        await publish_networkle_entity_event(NETWORKLE_ENTITY_DELETED, entity)

        return True

    async def search_similar(
        self,
        query: str,
        entity_type: str | None = None,
        entity_subtype: str | None = None,
        namespace: str | None = None,
        filters: JsonObject | None = None,
        filter_field_types: dict[str, str] | None = None,
        limit: int = 10,
        company_id: str | None = None,
    ) -> list[tuple[NetworkleEntity, float]]:
        cid = resolve_networkle_company_id(company_id)
        resolved_namespace = resolve_namespace_or_raise(namespace)
        actx = get_context()
        if actx is None or actx.user.user_id.strip() == "":
            raise ValueError("User context is required for NetWorkle semantic search.")
        user_id = actx.user.user_id.strip()
        async with traced_operation(
            "networkle.semantic.search_entities",
            event_type="networkle.search",
            operation_category="embedding",
            extra_attributes={
                trace_attributes.ATTR_TENANT_COMPANY_ID: cid,
                trace_attributes.ATTR_USER_ID: user_id,
                trace_attributes.ATTR_NETWORKLE_QUERY_MODE: "semantic_vector",
                trace_attributes.ATTR_NETWORKLE_ENTITY_TYPE: entity_type or "",
                "platform.networkle.search_limit": limit,
                "platform.networkle.namespace": resolved_namespace,
            },
        ) as search_span:
            search_filters: RAGMetadataFilter = {"company_id": cid}
            if entity_type is not None and entity_type != "":
                search_filters["entity_type"] = entity_type
            settings = get_settings()
            retrieve_limit = max(limit * 4, limit)
            resolved_search_options = resolve_platform_search_options(
                document_indexing=settings.rag.document_indexing,
                per_channel_top_k=retrieve_limit * 3,
                overrides=RAGSearchOptions(
                    channels=SearchChannelsDefaults(semantic=True, lexical=False),
                    rerank=True,
                ),
            )
            search_results = await self._rag.search(
                namespace_id=resolved_namespace,
                query=query,
                limit=retrieve_limit,
                filters=search_filters,
                search_options=resolved_search_options,
            )
            search_results = await apply_rerank_after_retrieve_by_score_desc(
                results=search_results,
                query=query,
                provider_name=RAG_IN_PROCESS_PROVIDER_ID,
                request_rerank=resolved_search_options.rerank,
                profile_sd=None,
                settings=settings,
                request_rerank_max_candidates=resolved_search_options.rerank_max_candidates,
                score_cache=self._rerank_score_cache,
            )
            if len(search_results) == 0:
                logger.info("networkle.entity.similarity_empty", query_preview=query[:50])
                search_span.set_attribute("platform.networkle.search_hits_raw", 0)
                return []
            resolved_order: list[str] = []
            score_by_resolved: dict[str, float] = {}
            for item in search_results:
                entity_id = item.document_id
                if entity_id not in score_by_resolved:
                    score_by_resolved[entity_id] = item.score
                    resolved_order.append(entity_id)
                elif item.score > score_by_resolved[entity_id]:
                    score_by_resolved[entity_id] = item.score
            matched = await NetworkleEntity.list_by_ids_and_filters(
                company_id=cid,
                entity_ids=resolved_order,
                entity_type=entity_type,
                entity_subtype=entity_subtype,
                namespace=namespace,
                filters=filters,
                filter_field_types=filter_field_types,
            )
            entities_by_id = {row.entity_id: row for row in matched}
            scored_entities: list[tuple[NetworkleEntity, float]] = []
            for document_id in resolved_order:
                row = entities_by_id.get(document_id)
                if row is None:
                    continue
                score = score_by_resolved[document_id]
                scored_entities.append((row, max(0.0, min(1.0, float(score)))))
                if len(scored_entities) >= limit:
                    break
            search_span.set_attribute("platform.networkle.search_results_count", len(scored_entities))
            logger.info(
                "networkle.entity.search_similarity",
                query_preview=query[:50],
                result_count=len(scored_entities),
            )
            return scored_entities

    async def search_entities(
        self,
        query: str,
        entity_type: str | None = None,
        entity_subtype: str | None = None,
        namespace: str | None = None,
        filters: JsonObject | None = None,
        filter_field_types: dict[str, str] | None = None,
        limit: int = 100,
    ) -> list[tuple[NetworkleEntity, float]]:
        """Семантический поиск entities с фильтрацией по грантам. Возвращает (entity, score)."""
        results = await self.search_similar(
            query=query,
            entity_type=entity_type,
            entity_subtype=entity_subtype,
            namespace=namespace,
            filters=filters,
            filter_field_types=filter_field_types,
            limit=limit,
        )
        entities = [entity for entity, _ in results]
        user_id = self._get_user_id()
        company_id = self._get_company_id()
        readable = await self._entity_access.batch_filter_readable(
            entities, user_id, company_id, query_namespace=namespace
        )
        scope_ctx = self.execution_scope_context_or_none()
        readable_ids = {e.entity_id for e in readable if self.entity_scope_visible(e, scope_ctx)}
        return [(e, score) for e, score in results if e.entity_id in readable_ids]

    async def hybrid_search_by_score_desc(
        self,
        query: str,
        entity_type: str | None = None,
        entity_subtype: str | None = None,
        namespace: str | None = None,
        filters: JsonObject | None = None,
        filter_field_types: dict[str, str] | None = None,
        limit: int = 100,
    ) -> list[tuple[NetworkleEntity, float, str]]:
        """Гибридный поиск RRF (tsvector + pgvector) с фильтрацией по грантам."""
        k = 60
        rrf_max = 2.0 / (k + 1)
        fts_entities = await NetworkleEntity.list_fts_ranked_pairs_by_fts_rank_desc(
            query,
            entity_type,
            entity_subtype,
            namespace,
            filters,
            filter_field_types,
            limit * 3,
        )
        semantic_entities = await self.search_similar(
            query,
            entity_type,
            entity_subtype,
            namespace,
            filters,
            filter_field_types,
            limit * 3,
        )
        # Честная отсечка до RRF-фьюжна: rank fusion разрушает абсолютный скор —
        # мусор на rank 1 одного канала получал бы 50% как релевантный хит.
        # Семантика ниже порога — это шум, а не слабый ответ: «не знаю» лучше выдумки.
        semantic_entities = [
            (entity, score)
            for entity, score in semantic_entities
            if score >= self._HYBRID_SEMANTIC_MIN_SCORE
        ]
        fts_ranks: dict[str, int] = {}
        fts_map: dict[str, NetworkleEntity] = {}
        for rank, (entity, _) in enumerate(fts_entities, start=1):
            fts_ranks[entity.entity_id] = rank
            fts_map[entity.entity_id] = entity
        sem_ranks: dict[str, int] = {}
        sem_map: dict[str, NetworkleEntity] = {}
        for rank, (entity, _) in enumerate(semantic_entities, start=1):
            sem_ranks[entity.entity_id] = rank
            sem_map[entity.entity_id] = entity
        scored: list[tuple[str, float, str]] = []
        for entity_id in set(fts_ranks) | set(sem_ranks):
            rrf_score = 0.0
            in_fts = entity_id in fts_ranks
            in_sem = entity_id in sem_ranks
            if in_fts:
                rrf_score += 1.0 / (k + fts_ranks[entity_id])
            if in_sem:
                rrf_score += 1.0 / (k + sem_ranks[entity_id])
            match_type = "hybrid" if in_fts and in_sem else ("text" if in_fts else "semantic")
            scored.append((entity_id, rrf_score, match_type))
        scored.sort(key=lambda item: item[1], reverse=True)
        entity_pool = {**fts_map, **sem_map}
        results: list[tuple[NetworkleEntity, float, str]] = []
        for entity_id, rrf_score, match_type in scored[:limit]:
            results.append((entity_pool[entity_id], min(1.0, rrf_score / rrf_max), match_type))
        entities = [entity for entity, _, _ in results]
        user_id = self._get_user_id()
        company_id = self._get_company_id()
        readable = await self._entity_access.batch_filter_readable(
            entities, user_id, company_id, query_namespace=namespace
        )
        scope_ctx = self.execution_scope_context_or_none()
        readable_ids = {e.entity_id for e in readable if self.entity_scope_visible(e, scope_ctx)}
        return [(e, score, mt) for e, score, mt in results if e.entity_id in readable_ids]

    async def text_search(
        self,
        query: str,
        entity_type: str | None = None,
        entity_subtype: str | None = None,
        namespace: str | None = None,
        filters: JsonObject | None = None,
        filter_field_types: dict[str, str] | None = None,
        limit: int = 100,
    ) -> list[tuple[NetworkleEntity, float]]:
        """FTS поиск с ранжированием по ts_rank и фильтрацией по грантам."""
        results = await NetworkleEntity.list_fts_ranked_pairs_by_fts_rank_desc(
            query=query,
            entity_type=entity_type,
            entity_subtype=entity_subtype,
            namespace=namespace,
            filters=filters,
            filter_field_types=filter_field_types,
            limit=limit,
        )
        entities = [entity for entity, _ in results]
        user_id = self._get_user_id()
        company_id = self._get_company_id()
        readable = await self._entity_access.batch_filter_readable(
            entities, user_id, company_id, query_namespace=namespace
        )
        scope_ctx = self.execution_scope_context_or_none()
        readable_ids = {e.entity_id for e in readable if self.entity_scope_visible(e, scope_ctx)}
        return [(e, score) for e, score in results if e.entity_id in readable_ids]

    _HYBRID_SEMANTIC_MIN_SCORE: ClassVar[float] = 0.1
    _MEMORY_ENTITY_TYPES: ClassVar[frozenset[str]] = frozenset(
        {"fact", "observation", "mental_model"}
    )
    _MEMORY_RRF_K: ClassVar[int] = 60
    _MEMORY_BUDGET_SHAPE: ClassVar[dict[str, tuple[int, int]]] = {
        "narrow": (8, 1),
        "standard": (16, 2),
        "wide": (32, 2),
    }
    _SOURCE_EXCERPT_CHARS: ClassVar[int] = 1200

    async def _ensure_memory_relationship_types(self) -> None:
        """Seed-if-missing supports/supersedes для компании — типы нужны extraction в банке памяти.

        Новые компании получают их из SYSTEM_RELATIONSHIP_TYPE_TEMPLATES при init;
        здесь — материализация для компаний, созданных до появления типов.
        """
        company_id = self._get_company_id()
        memory_type_ids = {"supports", "supersedes", "superseded_by"}
        existing = await RelationshipType.list_unordered(company_id, include_system=True)
        existing_ids = {rt.type_id for rt in existing}
        for template in SYSTEM_RELATIONSHIP_TYPE_TEMPLATES:
            if template["type_id"] not in memory_type_ids or template["type_id"] in existing_ids:
                continue
            rel_type = RelationshipType(
                type_id=template["type_id"],
                company_id=company_id,
                name=template["name"],
                description=template.get("description"),
                prompt=template.get("prompt"),
                is_directed=template.get("is_directed", True),
                inverse_type_id=template.get("inverse_type_id"),
                icon=template.get("icon"),
                color=template.get("color"),
                is_system=True,
                weight_default=template.get("weight_default", 1.0),
                created_at=utcnow(),
            )
            try:
                _ = await RelationshipType.create(rel_type)
            except UniqueViolationError:
                continue  # гонка seed-if-missing — строку создал параллельный запрос

    @staticmethod
    def _require_memory_editor() -> None:
        context = require_context()
        if context.flow_id or context.session_id:
            raise AuthzDenied("Memory administration requires a direct request")

    async def memory_catalog(self) -> MemoryCatalog:
        context = require_context()
        company = self._get_company_id()
        await self._authz.require_can_view(AuthzObject.company(company))
        can_manage = (
            not (context.flow_id or context.session_id) and await self._authz.check_company_admin()
        )
        locked = set(await MemoryPolicy.list_read_only_by_namespace_asc(company))
        banks: list[MemoryBankPolicy] = []
        offset = 0
        while True:
            page = await self._namespace_service.list_company_workspaces(limit=100, offset=offset)
            names = [
                ns.name for ns in page if ns.networkle_settings and ns.networkle_settings.agent_memory_bank
            ]
            checks = [
                AuthzCheckItem(
                    subject=AuthzSubject.user(context.user.user_id),
                    relation=AuthzRelation.CAN_VIEW,
                    obj=AuthzObject.platform_namespace(company, name),
                    correlation_id=str(index),
                )
                for index, name in enumerate(names)
            ]
            allowed = await self._authz.batch_check(checks)
            banks.extend(
                MemoryBankPolicy(namespace=name, read_only=name in locked)
                for name, visible in zip(names, allowed, strict=True)
                if visible
            )
            if len(page) < 100:
                break
            offset += len(page)
        return MemoryCatalog(
            allowance=await MemoryMonth.allowance(company) if can_manage else None,
            banks=banks,
            publications=await MemoryRelease.list_current_by_title_asc(),
            can_manage=can_manage,
            can_publish=can_manage and company == SYSTEM_COMPANY_ID,
        )

    async def get_memory_policy(self, namespace: str) -> MemoryBankPolicy:
        company = self._get_company_id()
        await self._authz.require_can_view(AuthzObject.company(company))
        return MemoryBankPolicy(
            namespace=namespace, read_only=await MemoryPolicy.is_read_only(company, namespace)
        )

    async def set_memory_policy(self, policy: MemoryBankPolicy) -> MemoryBankPolicy:
        self._require_memory_editor()
        await self._authz.require_company_admin()
        company = self._get_company_id()
        await self._authz.require_can_edit(
            AuthzObject.platform_namespace(company, policy.namespace)
        )
        ns = await self._namespace_service.get(policy.namespace)
        if ns is None or ns.networkle_settings is None or not ns.networkle_settings.agent_memory_bank:
            raise PlatformNotFoundError("Memory bank not found")
        await MemoryPolicy.set_read_only(company, policy.namespace, policy.read_only)
        return policy

    async def _require_memory_publisher(self) -> str:
        self._require_memory_editor()
        company = self._get_company_id()
        if company != SYSTEM_COMPANY_ID:
            raise AuthzDenied("Publishing requires the system company")
        await self._authz.require_company_admin()
        return company

    async def publish_memory(self, request: MemoryPublishRequest) -> MemoryPublication:
        publisher = await self._require_memory_publisher()
        release, _ = await MemoryRelease.publish(publisher, request)
        return release.publication()

    async def withdraw_memory(self, request: MemoryPublicationRef) -> MemoryPublicationRef:
        publisher = await self._require_memory_publisher()
        await MemoryRelease.revoke(publisher, request.publication_id, request.revision)
        return request

    async def read_memory_publication(self, request: PublicationRecallRequest) -> MemoryRecallResponse:
        await self._authz.require_can_view(AuthzObject.company(self._get_company_id()))
        row = (
            await MemoryRelease.first_by_revision_desc(request.publication_id)
            if request.revision is None
            else await MemoryRelease.get(f"{request.publication_id}/{request.revision}")
        )
        if row is None or row.withdrawn or row.publication_id != request.publication_id:
            raise PlatformNotFoundError("Memory publication unavailable")
        async with MemoryMonth.search(self._get_company_id()):
            return await recall_release(row, request)

    async def require_agent_memory_bank(self, namespace_name: str) -> Namespace:
        """Пространство-банк памяти или ошибка. Пустое имя — ValueError, чужое/не банк — boundary error."""
        name = namespace_name.strip()
        if name == "":
            raise ValueError("namespace is required")
        namespace = await self._namespace_service.get(name)
        if namespace is None:
            raise PlatformNotFoundError(
                f"Memory namespace not found: {name}",
                error_code="agent_memory_namespace_not_found",
                error_params={"namespace": name},
            )
        networkle_settings = namespace.networkle_settings
        if networkle_settings is None or networkle_settings.agent_memory_bank is not True:
            raise PlatformConflictError(
                f"Namespace '{name}' is not an agent memory bank",
                error_code="agent_memory_namespace_conflict",
                error_params={"namespace": name},
            )
        return namespace

    async def require_mutable_relationship(self, namespace: str, source: str, target: str) -> None:
        rows = await NetworkleEntity.list_by_entity_ids_unordered([source, target])
        for name in {namespace, *(row.namespace for row in rows)}:
            await self.require_mutable_namespace(name)

    async def require_mutable_namespace(self, name: str | None) -> None:
        if name and await MemoryPolicy.is_read_only(self._get_company_id(), name):
            raise PlatformConflictError(
                f"Memory bank {name} is read-only",
                error_code="agent_memory_read_only",
                error_params={"namespace": name},
            )

    async def _memory_namespaces(
        self, name: str, read_scope: str, initiator: str | None
    ) -> list[str]:
        names = [name]
        if read_scope == "company":
            workspaces = await self._namespace_service.list_company_workspaces(limit=200)
            names.extend(ws.name for ws in workspaces if ws.name != name)
        if read_scope != "bank" and initiator:
            personal = await self._namespace_service.get(personal_namespace_name(initiator))
            if personal and personal.name not in names:
                names.append(personal.name)
        return names

    async def require_memory_writable_namespace(self, namespace_name: str) -> Namespace:
        """Пространство для retain: банк памяти ИЛИ personal namespace (scopes.mdc триумвират).

        user-scope слой пишет в personal пространство собеседника — оно не обязано
        быть банком: личное пространство человека хостит его память о нём наряду
        с другим личным контентом. Типы памяти материализует вызывающий код
        (ensure_memory_types_in_namespace) до записи.
        """
        name = namespace_name.strip()
        if name == "":
            raise ValueError("namespace is required")
        namespace = await self._namespace_service.get(name)
        if namespace is None:
            raise PlatformNotFoundError(
                f"Memory namespace not found: {name}",
                error_code="agent_memory_namespace_not_found",
                error_params={"namespace": name},
            )
        await self.require_mutable_namespace(name)
        if namespace.kind == NamespaceKind.PERSONAL:
            return namespace
        networkle_settings = namespace.networkle_settings
        if networkle_settings is None or networkle_settings.agent_memory_bank is not True:
            raise PlatformConflictError(
                f"Namespace '{name}' is not an agent memory bank",
                error_code="agent_memory_namespace_conflict",
                error_params={"namespace": name},
            )
        return namespace

    async def _ensure_memory_entity(
        self, *, stable_id: str, namespace: str, entity_type: str, name: str, attributes: JsonObject,
    ) -> NetworkleEntity:
        """The NetWorkle primary key arbitrates concurrent retries, including interrupted batches."""
        row = await NetworkleEntity.get(stable_id)
        if row is None:
            try:
                row = await self.create_entity(
                    stable_id=stable_id, namespace=namespace, entity_type=entity_type, name=name,
                    attributes=attributes,
                )
                return row
            except UniqueViolationError:
                row = await NetworkleEntity.get(stable_id)
                if row is None:
                    raise
        if (
            row.company_id != self._get_company_id() or row.namespace != namespace or row.entity_type != entity_type
            or row.name.casefold() != name.casefold()
            or any(row.attributes.get(key) != value for key, value in attributes.items())
        ):
            raise PlatformConflictError("A memory identifier already belongs to different content")
        return row

    async def import_memory(self, request: NetworkleMemoryImportArgs) -> MemoryImportResponse:
        bank = await self.require_agent_memory_bank(request.namespace)
        company = self._get_company_id()
        await self.require_mutable_namespace(bank.name)
        await self._authz.require_can_edit(AuthzObject.platform_namespace(company, bank.name))
        result = await preview_import(request, self._authz)
        if request.preview_digest is None:
            return result
        await self._ensure_memory_relationship_types()
        for item in result.items:
            proof = item.evidence
            fact = await self._ensure_memory_entity(
                namespace=bank.name, entity_type="fact", stable_id=item.fact_id, name=item.subject,
                attributes={"kind": "world", MEMORY_PASSAGE_HASH: compute_content_checksum_sha256(item.excerpt.encode())},
            )
            note = await self._ensure_memory_entity(
                namespace=bank.name, entity_type="note", stable_id=proof.note_id, name=item.subject,
                attributes={MEMORY_FILE_EVIDENCE: proof.model_dump(mode="json")},
            )
            edge = await ensure_proof_edge(bank.name, "supports", note.entity_id, fact.entity_id)
            item.relationship_id = edge.relationship_id
            if proof.replaces:
                _ = await ensure_proof_edge(bank.name, "supersedes", note.entity_id, proof.replaces)
        result.committed = True
        return result

    async def recall_memory(self, request: MemoryRecallRequest) -> MemoryRecallResponse:
        """Recall агента: FTS + semantic + graph 1-2 hop + occurred window, RRF, rerank, max_tokens.

        Область поиска задаёт ресурс. Личная память и сессия берутся из контекста.
        """
        namespace = await self.require_agent_memory_bank(request.namespace)
        async with MemoryMonth.search(self._get_company_id()):
            namespaces, items = await self._retrieve_memory_items(request, namespace.name, is_memory_bank=True)
        return MemoryRecallResponse(
            namespace=namespace.name,
            namespaces=namespaces,
            recall_mission=(
                namespace.networkle_settings.agent_memory_recall_mission
                if namespace.networkle_settings
                else None
            ),
            items=items,
        )

    @staticmethod
    def _memory_recall_content(entity: NetworkleEntity) -> str:
        description = entity.description
        if isinstance(description, str) and description.strip() != "":
            return description.strip()
        return entity.name

    async def _memory_recall_graph_arm(
        self,
        fts_ranked: list[tuple[NetworkleEntity, float]],
        semantic_ranked: list[tuple[NetworkleEntity, float]],
        *,
        depth: int,
        width: int,
        type_filter: frozenset[str] | None = None,
        scope_filter: Callable[[NetworkleEntity], bool] | None = None,
    ) -> list[tuple[NetworkleEntity, float]]:
        """Расширение графа на один-два хопа от сущностей первых рук. confidence поднимает ребро, weight — цена пути."""
        seed_ids: list[str] = []
        for entity, _ in [*fts_ranked, *semantic_ranked]:
            if entity.entity_id not in seed_ids:
                seed_ids.append(entity.entity_id)
        if len(seed_ids) == 0:
            return []
        seed_namespaces = {entity.namespace for entity, _ in [*fts_ranked, *semantic_ranked]}
        frontier = list(seed_ids)
        graph_hits: dict[str, tuple[NetworkleEntity, float]] = {}
        visited = set(seed_ids)
        for hop in range(1, depth + 1):
            incident = await Relationship.incident_edges_by_entity_id(frontier)
            hop_scores: dict[str, float] = {}
            for source_id, edges in incident.items():
                for edge in edges:
                    neighbor = (
                        edge.target_entity_id
                        if edge.source_entity_id == source_id
                        else edge.source_entity_id
                    )
                    if neighbor == source_id:
                        continue
                    hop_weight = edge.confidence / (1.0 + max(edge.weight, 0.0)) / hop
                    if hop_weight > hop_scores.get(neighbor, 0.0):
                        hop_scores[neighbor] = hop_weight
            rows = await NetworkleEntity.list_by_entity_ids_unordered(list(hop_scores))
            candidates = [
                row for row in rows
                if row.namespace in seed_namespaces
                and (type_filter is None or row.entity_type in type_filter)
                and (scope_filter is None or scope_filter(row))
            ]
            readable = await self._entity_access.batch_filter_readable(
                candidates, self._get_user_id(), self._get_company_id()
            )
            readable.sort(key=lambda row: (-hop_scores[row.entity_id], row.entity_id))
            for row in readable:
                weight = hop_scores[row.entity_id]
                previous = graph_hits.get(row.entity_id)
                if previous is None or previous[1] < weight:
                    graph_hits[row.entity_id] = (row, weight)
            frontier = [row.entity_id for row in readable if row.entity_id not in visited][:width]
            if not frontier:
                break
            visited.update(frontier)
        return sorted(graph_hits.values(), key=lambda pair: (-pair[1], pair[0].entity_id))[:width]

    async def _memory_recall_time_arm(
        self,
        request: MemoryRecallRequest,
        namespaces: list[str],
        width: int,
        *,
        scope_filter: Callable[[NetworkleEntity], bool] | None = None,
    ) -> list[tuple[NetworkleEntity, float]]:
        if request.occurred_start is None and request.occurred_end is None:
            return []
        rows: list[NetworkleEntity] = []
        for ns in namespaces:
            rows.extend(
                await NetworkleEntity.list_window_overlap_by_occurred_start_desc(
                    namespace=ns,
                    entity_types=sorted(self._MEMORY_ENTITY_TYPES),
                    occurred_start=request.occurred_start,
                    occurred_end=request.occurred_end,
                    limit=width,
                )
            )
        rows = await self._entity_access.batch_filter_readable(
            rows, self._get_user_id(), self._get_company_id()
        )
        if scope_filter is not None:
            rows = [row for row in rows if scope_filter(row)]
        rows.sort(key=lambda row: row.occurred_start or row.created_at, reverse=True)
        ranked: list[tuple[NetworkleEntity, float]] = []
        total = max(len(rows), 1)
        for index, row in enumerate(rows[:width]):
            ranked.append((row, 1.0 - index / total))
        return ranked

    def _memory_recall_rrf_merge(
        self,
        arms: dict[str, list[tuple[NetworkleEntity, float]]],
    ) -> list[tuple[NetworkleEntity, float, list[str]]]:
        ranks: dict[str, dict[str, int]] = {}
        entities: dict[str, NetworkleEntity] = {}
        for arm_name, ranked in arms.items():
            arm_ranks: dict[str, int] = {}
            for position, (entity, _) in enumerate(ranked, start=1):
                if entity.entity_id in arm_ranks:
                    continue
                arm_ranks[entity.entity_id] = position
                _ = entities.setdefault(entity.entity_id, entity)
            ranks[arm_name] = arm_ranks
        merged: list[tuple[NetworkleEntity, float, list[str]]] = []
        for entity_id, entity in entities.items():
            score = 0.0
            match_types: list[str] = []
            for arm_name, arm_ranks in ranks.items():
                rank = arm_ranks.get(entity_id)
                if rank is None:
                    continue
                score += 1.0 / (self._MEMORY_RRF_K + rank)
                match_types.append(arm_name)
            merged.append((entity, score, match_types))
        merged.sort(key=lambda item: item[1], reverse=True)
        return merged

    async def _memory_recall_rerank(
        self,
        merged: list[tuple[NetworkleEntity, float, list[str]]],
        query: str,
        max_candidates: int,
    ) -> list[tuple[NetworkleEntity, float, list[str]]]:
        if len(merged) == 0:
            return []
        pool = merged[:max_candidates]
        rag_results: list[RAGSearchResult] = []
        for entity, score, _ in pool:
            rag_results.append(
                RAGSearchResult(
                    content=self._memory_recall_content(entity),
                    document_id=entity.entity_id,
                    document_name=entity.name,
                    namespace=entity.namespace,
                    score=score,
                    chunk_id=entity.entity_id,
                )
            )
        reranked = await apply_rerank_after_retrieve_by_score_desc(
            results=rag_results,
            query=query,
            provider_name=RAG_IN_PROCESS_PROVIDER_ID,
            request_rerank=None,
            profile_sd=None,
            settings=get_settings(),
            request_rerank_max_candidates=max_candidates,
            score_cache=self._rerank_score_cache,
        )
        order = {item.document_id: position for position, item in enumerate(reranked)}
        score_by_id = {item.document_id: item.score for item in reranked}
        pool.sort(key=lambda item: order.get(item[0].entity_id, len(order)))
        out: list[tuple[NetworkleEntity, float, list[str]]] = []
        for entity, score, match_types in pool:
            out.append((entity, score_by_id.get(entity.entity_id, score), match_types))
        out.extend(merged[max_candidates:])
        return out

    async def _memory_recall_drop_superseded_observations(
        self,
        reranked: list[tuple[NetworkleEntity, float, list[str]]],
    ) -> list[tuple[NetworkleEntity, float, list[str]]]:
        """Вытесненные наблюдения уходят из ответа: на узел указывает более новое supersedes.

        Текущее наблюдение — узел observation без входящего supersedes; история
        формулировки остаётся в графе и видна человеку в NetWorkle.
        """
        observation_ids = [e.entity_id for e, _s, _m in reranked if e.entity_type == "observation"]
        if not observation_ids:
            return reranked
        incident = await Relationship.incident_edges_by_entity_id(
            observation_ids, relationship_types=["supersedes"]
        )
        superseded_ids = {
            edge.target_entity_id
            for edges in incident.values()
            for edge in edges
            if edge.target_entity_id in observation_ids
        }
        if not superseded_ids:
            return reranked
        return [row for row in reranked if row[0].entity_id not in superseded_ids]

    async def _memory_recall_build_items(
        self,
        ranked: list[tuple[NetworkleEntity, float, list[str]]],
        request: MemoryRecallRequest | NetworkleMemoryReflectArgs,
        namespaces: set[str],
        scope_filter: Callable[[NetworkleEntity], bool],
    ) -> list[MemoryRecallItem]:
        """Mental model в начало ответа, затем остальные; обрезка по max_tokens."""
        counter = SimpleTokenCounter()
        entities = [entity for entity, _, _ in ranked]
        evidence_map = await self._memory_recall_evidence_ids(entities)
        source_ids = {sid for entity in entities if (sid := self._memory_recall_source_note_id(entity))}
        source_ids.update(sid for ids in evidence_map.values() for sid in ids)
        source_notes: dict[str, NetworkleEntity] = {}
        if source_ids:
            rows = await NetworkleEntity.list_by_entity_ids_unordered(list(source_ids))
            readable = await self._entity_access.batch_filter_readable(
                [row for row in rows if row.namespace in namespaces and scope_filter(row)],
                self._get_user_id(), self._get_company_id(),
            )
            source_notes = {row.entity_id: row for row in readable}

        file_proofs = await current_evidence(entities, evidence_map, source_notes, self._authz)
        mental: list[MemoryRecallItem] = []
        rest: list[MemoryRecallItem] = []
        for entity, score, match_types in ranked:
            proofs = file_proofs.get(entity.entity_id, [])
            if MEMORY_PASSAGE_HASH in entity.attributes and not proofs:
                continue
            note_id = self._memory_recall_source_note_id(entity)
            item = MemoryRecallItem(
                entity_id=entity.entity_id,
                namespace=entity.namespace,
                entity_type=entity.entity_type,
                entity_subtype=entity.entity_subtype,
                name=entity.name,
                content=self._memory_recall_content(entity),
                occurred_start=entity.occurred_start,
                occurred_end=entity.occurred_end,
                score=score,
                match_types=match_types,
                evidence_entity_ids=[sid for sid in evidence_map.get(entity.entity_id, []) if sid in source_notes],
                source_note_id=note_id if note_id in source_notes else None,
                source_excerpt=(
                    self._memory_recall_source_excerpt(entity, source_notes)
                    if isinstance(request, MemoryRecallRequest) and request.include_source
                    else None
                ),
            )
            if proofs:
                item.content = proofs[0].excerpt
                if isinstance(request, NetworkleMemoryReflectArgs) or request.include_source:
                    item.file_evidence = [proof.evidence for proof in proofs]
                item.evidence_entity_ids = [proof.evidence.note_id for proof in proofs]
                item.source_note_id = item.evidence_entity_ids[0]
                item.source_excerpt = None
            if entity.entity_type == "mental_model":
                mental.append(item)
            else:
                rest.append(item)
        ordered = [*mental, *rest]
        if isinstance(request, NetworkleMemoryReflectArgs):
            return ordered  # Reflection budgets complete rows by layer.
        items: list[MemoryRecallItem] = []
        used = 0
        for item in ordered:
            cost = counter.count_text(item.content) + counter.count_text(item.name) + 16
            if item.source_excerpt is not None:
                cost += counter.count_text(item.source_excerpt)
            if used + cost > request.max_tokens:
                continue
            used += cost
            items.append(item)
        for item in items:
            if item.entity_id in file_proofs:
                item.alternative_fact_ids = [
                    other.entity_id for other in items if other.entity_id in file_proofs and other.entity_id != item.entity_id
                    and other.namespace == item.namespace and other.name.casefold() == item.name.casefold()
                ]
        return items

    async def _memory_recall_evidence_ids(self, entities: list[NetworkleEntity]) -> dict[str, list[str]]:
        observation_ids = [e.entity_id for e in entities if e.entity_type == "observation" or MEMORY_PASSAGE_HASH in e.attributes]
        if len(observation_ids) == 0:
            return {}
        incident = await Relationship.incident_edges_by_entity_id(
            observation_ids, relationship_types=["supports"]
        )
        evidence: dict[str, list[str]] = {}
        for entity_id, edges in incident.items():
            ids: list[str] = []
            for edge in edges:
                neighbor = (
                    edge.target_entity_id
                    if edge.source_entity_id == entity_id
                    else edge.source_entity_id
                )
                if neighbor not in ids:
                    ids.append(neighbor)
            evidence[entity_id] = ids
        return evidence

    @staticmethod
    def _memory_recall_source_note_id(entity: NetworkleEntity) -> str | None:
        attributes = entity.attributes or {}
        raw = attributes.get("source_entity_id")
        if isinstance(raw, str) and raw != "":
            return raw
        if entity.source_entity_id is not None and entity.source_entity_id != "":
            return entity.source_entity_id
        return None

    def _memory_recall_source_excerpt(
        self, entity: NetworkleEntity, source_notes: dict[str, NetworkleEntity]
    ) -> str | None:
        source_id = self._memory_recall_source_note_id(entity)
        if source_id is not None and source_id not in source_notes:
            return None
        attributes = entity.attributes or {}
        quote = attributes.get("quote")
        if isinstance(quote, str) and quote.strip() != "":
            return quote.strip()[: self._SOURCE_EXCERPT_CHARS]
        if source_id is None:
            return None
        note = source_notes.get(source_id)
        if note is None or not isinstance(note.description, str):
            return None
        return note.description.strip()[: self._SOURCE_EXCERPT_CHARS]

    async def reflect_namespace(
        self, request: NetworkleMemoryReflectArgs
    ) -> NamespacesReflectResponse:
        """Reflect: рассуждение над графом пространства с цитатами на живые сущности.

        Универсальная операция любого namespace — досье по запросу; банк памяти
        добавляет слои mental_model/observation/fact, миссию и disposition.
        Retrieval — те же руки, что recall; цитаты валидируются против реально
        retrieved: галлюцинированные entity_id отбраковываются.
        """
        name = request.namespace.strip()
        if name == "":
            raise ValueError("namespace is required")
        namespace = await self._namespace_service.get(name)
        if namespace is None:
            raise PlatformNotFoundError(
                f"Reflect namespace not found: {name}",
                error_code="namespaces_reflect_namespace_not_found",
                error_params={"namespace": name},
            )
        networkle_settings = namespace.networkle_settings
        is_memory_bank = networkle_settings is not None and networkle_settings.agent_memory_bank is True

        async with MemoryMonth.search(self._get_company_id()) if is_memory_bank else nullcontext():
            _, ranked = await self._retrieve_memory_items(
                request, namespace.name, is_memory_bank=is_memory_bank
            )
        layers, layers_used, tokens_spent = self._reflect_build_evidence_layers(
            ranked, request.max_tokens
        )

        mission = ""
        disposition_json = "{}"
        if networkle_settings is not None and is_memory_bank:
            mission = (networkle_settings.agent_memory_recall_mission or "").strip()
            if networkle_settings.agent_memory_disposition is not None:
                disposition_json = json.dumps(
                    networkle_settings.agent_memory_disposition.model_dump(mode="json"),
                    ensure_ascii=False,
                )

        variables: JsonObject = {
            **_networkle_llm_interface_language_vars(),
            "evidence_json": json.dumps(layers, ensure_ascii=False),
            "mission": mission,
            "disposition_json": disposition_json,
        }
        data = await self._call_networkle_a2a_skill_blocking(
            content=request.query,
            branch_id="reflect",
            variables=variables,
            timeout_seconds=get_networkle_settings().reflect_a2a_timeout_seconds,
        )

        supplied_ids = {
            entity_id
            for bucket in layers.values() if isinstance(bucket, list)
            for row in bucket if isinstance(row, dict) and isinstance(entity_id := row.get("entity_id"), str)
        }
        retrieved_by_id = {
            entity.entity_id: entity for entity in ranked
            if entity.entity_id in supplied_ids
        }
        citations: list[NamespacesReflectCitation] = []
        dropped_citations = 0
        raw_citations = data.get("citations")
        if isinstance(raw_citations, list):
            for raw in raw_citations:
                if not isinstance(raw, dict):
                    dropped_citations += 1
                    continue
                entity_id = raw.get("entity_id")
                quote = raw.get("quote")
                entity = retrieved_by_id.get(entity_id) if isinstance(entity_id, str) else None
                if entity is None or not isinstance(quote, str) or quote.strip() == "":
                    dropped_citations += 1
                    continue
                fragment = " ".join(quote.casefold().split())
                if not any(
                    fragment in " ".join(text.casefold().split())
                    for text in ((entity.content,) if entity.file_evidence else (entity.name, entity.content))
                ):
                    dropped_citations += 1
                    continue
                citations.append(
                    NamespacesReflectCitation(
                        entity_id=entity.entity_id,
                        entity_name=entity.name,
                        entity_type=entity.entity_type,
                        quote=quote.strip(),
                        file_evidence=entity.file_evidence,
                    )
                )
        if dropped_citations > 0:
            logger.info(
                "networkle.reflect.citations_dropped",
                namespace=namespace.name,
                dropped=dropped_citations,
            )

        answer = data.get("answer")
        confidence = data.get("confidence")
        insufficient = data.get("insufficient_evidence")
        return NamespacesReflectResponse(
            namespace=namespace.name,
            answer=answer if isinstance(answer, str) and answer.strip() else "",
            citations=citations,
            confidence=confidence if isinstance(confidence, (int, float)) else 0.0,
            insufficient_evidence=insufficient is True,
            layers_used=layers_used,
            retrieved_count=len(ranked),
            evidence_token_budget_spent=tokens_spent,
        )

    async def _retrieve_memory_items(
        self,
        request: MemoryRecallRequest | NetworkleMemoryReflectArgs,
        namespace_name: str,
        *,
        is_memory_bank: bool,
    ) -> tuple[list[str], list[MemoryRecallItem]]:
        """One scoped retrieval and source verification path for recall and reflection."""
        width, depth = self._MEMORY_BUDGET_SHAPE[request.budget]
        # Zero-trust: измерения — только из platform context, не из payload (scopes.mdc)
        platform_ctx = get_context()
        if platform_ctx is None:
            raise ValueError("Memory retrieval requires user context")
        if is_memory_bank:
            namespaces = await self._memory_namespaces(
                namespace_name, request.read_scope, initiator_from_context(platform_ctx)
            )
            type_filter: frozenset[str] | None = self._MEMORY_ENTITY_TYPES
        else:
            namespaces = [namespace_name]
            type_filter = None

        scope_ctx = scope_context_from_context(platform_ctx, company_id=self._get_company_id())

        def scope_visible_entity(entity: NetworkleEntity) -> bool:
            return EntityService.entity_scope_visible(entity, scope_ctx)

        fts_ranked: list[tuple[NetworkleEntity, float]] = []
        semantic_ranked: list[tuple[NetworkleEntity, float]] = []
        populated = (
            await NetworkleEntity.namespaces_with_entity_types(namespaces, type_filter)
            if type_filter and len(namespaces) > 1 else set(namespaces)
        )
        active = [name for name in namespaces if name in populated]
        for ns in active:
            fts_ranked.extend(await self.text_search(request.query, namespace=ns, limit=width))
            semantic_ranked.extend(
                await self.search_entities(request.query, namespace=ns, limit=width)
            )

        def _sorted(rows: list[tuple[NetworkleEntity, float]]) -> list[tuple[NetworkleEntity, float]]:
            if type_filter is not None:
                rows = [pair for pair in rows if pair[0].entity_type in type_filter]
            rows = [pair for pair in rows if scope_visible_entity(pair[0])]
            rows.sort(key=lambda pair: pair[1], reverse=True)
            return rows

        fts_ranked = _sorted(fts_ranked)[:width]
        semantic_ranked = _sorted(
            [(e, score) for e, score in semantic_ranked if score >= self._HYBRID_SEMANTIC_MIN_SCORE]
        )[:width]

        graph_ranked = await self._memory_recall_graph_arm(
            fts_ranked, semantic_ranked, depth=depth, width=width, type_filter=type_filter,
            scope_filter=scope_visible_entity,
        )
        timed = (
            await self._memory_recall_time_arm(request, active, width, scope_filter=scope_visible_entity)
            if isinstance(request, MemoryRecallRequest) else []
        )
        merged = self._memory_recall_rrf_merge(
            {"text": fts_ranked, "semantic": semantic_ranked, "graph": graph_ranked, "time": timed}
        )
        reranked = await self._memory_recall_rerank(merged, request.query, width * 2)
        ranked = await self._memory_recall_drop_superseded_observations(reranked)
        items = await self._memory_recall_build_items(ranked, request, set(namespaces), scope_visible_entity)
        return namespaces, items

    @staticmethod
    def _reflect_build_evidence_layers(
        ranked: list[MemoryRecallItem],
        max_tokens: int,
    ) -> tuple[JsonObject, list[str], int]:
        """Слои evidence по приоритету обобщённости с обрезкой по токен-бюджету.

        mental_models важнее всего, other — хвост. Элемент либо входит целиком,
        либо слой обрезается по элементам — половинчатых сущностей нет.
        """
        counter = SimpleTokenCounter()
        type_to_layer = {
            "mental_model": "mental_models",
            "observation": "observations",
            "fact": "facts",
        }
        layer_order = ["mental_models", "observations", "facts", "other"]
        buckets: dict[str, list[JsonObject]] = {key: [] for key in layer_order}
        for entity in ranked:
            layer = type_to_layer.get(entity.entity_type, "other")
            row: JsonObject = {
                "entity_id": entity.entity_id,
                "entity_type": entity.entity_type,
                "name": entity.name,
                "description": entity.content if entity.content != entity.name else "",
                "layer": layer,
            }
            if entity.occurred_start is not None:
                row["occurred_start"] = format_instant(entity.occurred_start)
            if entity.occurred_end is not None:
                row["occurred_end"] = format_instant(entity.occurred_end)
            buckets[layer].append(row)

        layers: JsonObject = {key: [] for key in layer_order}
        layers_used: list[str] = []
        used = 0
        for layer in layer_order:
            fitted: list[JsonObject] = []
            for row in buckets[layer]:
                row_name = row["name"] if isinstance(row["name"], str) else ""
                row_description = row["description"] if isinstance(row["description"], str) else ""
                cost = counter.count_text(row_name) + counter.count_text(row_description) + 24
                if used + cost > max_tokens:
                    continue
                used += cost
                fitted.append(row)
            layers[layer] = fitted
            if len(fitted) > 0:
                layers_used.append(layer)
        return layers, layers_used, used

    async def _call_networkle_a2a_skill_blocking(
        self,
        *,
        content: str,
        branch_id: str,
        variables: JsonObject,
        timeout_seconds: float,
    ) -> JsonObject:
        """Синхронный вызов NetWorkle-ветки flows: blocking SendMessage — дефолт A2A 1.0.

        Для read-only операций (reflect): результат приходит в HTTP-ответе,
        durability не нужна — потеря означает лишь повтор вопроса. Pending+webhook
        контур `_call_networkle_a2a_skill` остаётся для durable write-операций TaskIQ.
        """
        settings = get_settings()
        flows_base_url = settings.server.get_flows_service_url().rstrip("/")
        metadata: JsonObject = {"variables": variables, "branch": branch_id}
        result = await self._a2a_client.send_message(
            f"{flows_base_url}/flows/api/v1/networkle",
            parts=[{"text": content}],
            context_id=str(uuid.uuid4()),
            task_id=str(uuid.uuid4()),
            metadata=metadata,
            timeout=timeout_seconds,
            return_immediately=False,
        )
        return self._extract_data_from_a2a_task(result.task)

    async def aggregate_facets(
        self,
        namespace: str | None = None,
    ) -> JsonObject:
        """Фасетная агрегация: по entity_type, status, месяц создания."""
        return await NetworkleEntity.counts_by_type_status_and_month_asc(namespace=namespace)

    async def search_mentions(
        self,
        text: str,
        namespace: str | None = None,
        limit: int = 20,
    ) -> list[NetworkleEntity]:
        """
        Real-time поиск упоминаний entities в тексте для подсветки.
        Семантический поиск + фильтр по совпадению имени.
        """
        if not text or len(text) < 3:
            return []

        words = text.lower().split()
        search_phrases: list[str] = []

        for i in range(len(words)):
            if i + 1 < len(words):
                search_phrases.append(f"{words[i]} {words[i + 1]}")
            search_phrases.append(words[i])

        unique_phrases = list(set(search_phrases))[:5]

        combined_query = " ".join(unique_phrases)

        scored = await self.search_similar(
            query=combined_query,
            namespace=namespace,
            limit=limit,
        )
        entities = [entity for entity, _ in scored]

        user_id = self._get_user_id()
        company_id = self._get_company_id()
        entities = await self._entity_access.batch_filter_readable(
            entities, user_id, company_id, query_namespace=namespace
        )

        matched = [
            entity
            for entity in entities
            if any(phrase in entity.name.lower() for phrase in unique_phrases)
        ]
        return matched if matched else entities[:10]

    @staticmethod
    def _normalize_name_for_relationship_key(name: str) -> str:
        s = name.strip().lower()
        for q in "\u00ab\u00bb\"\"''`":
            s = s.replace(q, "")
        while "  " in s:
            s = s.replace("  ", " ")
        return s.strip()

    def _assign_draft_ids_to_note_and_entities(self, state: _AnalyzePipelineState) -> None:
        if state.note is not None:
            state.note = state.note.model_copy(update={"draft_entity_id": str(uuid.uuid4())})
        state.entities = [
            e.model_copy(update={"draft_entity_id": str(uuid.uuid4())}) for e in state.entities
        ]

    def _draft_entity_key_to_id_index(
        self,
        note: AIExtractedEntity | None,
        entities: list[AIExtractedEntity],
    ) -> dict[tuple[str, str], str]:
        buckets: dict[tuple[str, str], list[str]] = {}

        def put_row(entity: AIExtractedEntity) -> None:
            did = entity.draft_entity_id
            if not did:
                raise ValueError("Internal error: draft entity has no draft_entity_id")
            norm_name = self._normalize_name_for_relationship_key(entity.name)
            type_lower = entity.entity_type.lower().strip()
            keys: list[tuple[str, str]] = [(type_lower, norm_name)]
            sub = entity.entity_subtype
            if isinstance(sub, str) and sub.strip():
                sub_lower = sub.lower().strip()
                if sub_lower != type_lower:
                    keys.append((sub_lower, norm_name))
            for key in keys:
                buckets.setdefault(key, []).append(did)

        if note is not None:
            put_row(note)
        for ent in entities:
            put_row(ent)

        out: dict[tuple[str, str], str] = {}
        for key, ids in buckets.items():
            if len(ids) > 1:
                logger.warning(
                    "networkle.analyze.duplicate_draft_key",
                    key=key,
                    draft_entity_ids=ids,
                )
            out[key] = ids[0]
        return out

    def _build_relationship_drafts_from_extracted(
        self,
        state: _AnalyzePipelineState,
    ) -> list[AIAnalysisRelationshipDraft]:
        key_index = self._draft_entity_key_to_id_index(state.note, state.entities)
        out: list[AIAnalysisRelationshipDraft] = []
        for ext in state.relationships_extracted:
            st = ext.source_type.strip()
            sn = ext.source_name
            tt = ext.target_type.strip()
            tn = ext.target_name
            sk = (st.lower(), self._normalize_name_for_relationship_key(sn))
            tk = (tt.lower(), self._normalize_name_for_relationship_key(tn))
            if sk not in key_index:
                logger.warning("networkle.analyze.llm.source.type.r", type_value=st, name=sn)
                continue
            if tk not in key_index:
                logger.warning("networkle.analyze.llm.target.type.r", type_value=tt, name=tn)
                continue
            out.append(
                AIAnalysisRelationshipDraft(
                    draft_relationship_id=str(uuid.uuid4()),
                    source_draft_entity_id=key_index[sk],
                    target_draft_entity_id=key_index[tk],
                    relationship_type=ext.relationship_type,
                    weight=ext.weight,
                    confidence=ext.confidence,
                    attributes=ext.attributes,
                )
            )
        return out

    async def _persist_analysis_draft_to_note(
        self,
        note_id: str,
        snapshot: AIAnalyzeResponse,
    ) -> None:
        note = await NetworkleEntity.get(note_id)
        if not note:
            raise ValueError(f"Note not found: {note_id}")
        if note.entity_type != NOTE_ROOT_ENTITY_TYPE_ID:
            raise ValueError(
                f"Saving an analyze draft is allowed only for note, got: {note.entity_type}"
            )
        attrs = dict(note.attributes or {})
        _ = attrs.pop("ai_analysis_last_error", None)
        _ = attrs.pop("ai_analysis_last_error_at", None)
        prev = attrs.get("ai_analysis_draft")
        next_ver = 1
        prev_obj = _as_json_object(prev)
        if prev_obj is not None:
            draft_version = prev_obj.get("draft_version")
            if isinstance(draft_version, int):
                next_ver = draft_version + 1
        stored = AIAnalysisDraftStored(
            draft_version=next_ver,
            updated_at=utcnow_iso(),
            note=snapshot.note,
            entities=list(snapshot.entities),
            relationships=list(snapshot.relationships),
            known_entity_id_map=dict(snapshot.known_entity_id_map),
        )
        attrs["ai_analysis_draft"] = stored.model_dump(mode="json")

        # Если LLM вернул описание заметки — сохраняем его как ai_summary
        # чтобы пользователь видел резюме сразу, не дожидаясь ежечасовой daily summary задачи
        note_field = snapshot.note
        note_description = note_field.description if note_field is not None else None
        if isinstance(note_description, str):
            summary_text = note_description.strip()
            if summary_text:
                attrs["ai_summary"] = summary_text
                attrs["ai_summary_generated_at"] = utcnow_iso()
                entity_names = [e.name for e in (snapshot.entities or []) if e.name.strip()]
                if entity_names:
                    attrs["ai_summary_entities"] = entity_names[:8]

        if snapshot.attachment_summaries:
            attrs["attachment_summaries"] = snapshot.attachment_summaries

        note = await self._persist_note_analysis_attributes(note, attrs)
        note_date_iso = note.note_date.isoformat() if note.note_date is not None else None
        await broadcast_networkle_note_event(
            company_id=note.company_id,
            namespace=note.namespace,
            note_id=note.entity_id,
            note_date_iso=note_date_iso,
            action="updated",
            note=note,
            authz=self._authz,
        )

    async def record_note_analysis_failure(
        self,
        note_id: str,
        error_message: str,
        *,
        apply_failures: list[dict[str, str]] | None = None,
    ) -> None:
        note = await NetworkleEntity.get(note_id)
        if note is None:
            return
        if note.entity_type != NOTE_ROOT_ENTITY_TYPE_ID:
            return
        msg = error_message.strip()
        if not msg:
            msg = "Неизвестная ошибка"
        if len(msg) > _AI_NOTE_ANALYSIS_ERROR_MAX_LEN:
            msg = msg[:_AI_NOTE_ANALYSIS_ERROR_MAX_LEN] + "…"
        attrs = dict(note.attributes or {})
        attrs["ai_analysis_last_error"] = msg
        attrs["ai_analysis_last_error_at"] = utcnow_iso()
        if apply_failures:
            cleaned: list[dict[str, str]] = []
            for row in apply_failures:
                cleaned.append(
                    {
                        "draft_entity_id": str(row.get("draft_entity_id", "")),
                        "entity_name": str(row.get("entity_name", "")),
                        "entity_type": str(row.get("entity_type", "")),
                        "message": str(row.get("message", "")),
                    }
                )
            attrs["ai_analysis_apply_failures"] = cleaned
        else:
            _ = attrs.pop("ai_analysis_apply_failures", None)
        _ = await self._persist_note_analysis_attributes(note, attrs)

    async def clear_note_analysis_error(self, note_id: str) -> None:
        note = await NetworkleEntity.get(note_id)
        if note is None:
            return
        attrs = dict(note.attributes or {})
        error_keys = (
            "ai_analysis_last_error",
            "ai_analysis_last_error_at",
            "ai_analysis_apply_failures",
        )
        if not any(k in attrs for k in error_keys):
            return
        for k in error_keys:
            _ = attrs.pop(k, None)
        _ = await self._persist_note_analysis_attributes(note, attrs)

    async def _persist_note_analysis_attributes(
        self, note: NetworkleEntity, attrs: JsonObject
    ) -> NetworkleEntity:
        """Пишет только JSONB attributes. Полный merge строки затирал бы description
        (markdown) и вызывал resync note_voice через update_entity."""
        stored = await NetworkleEntity.update_attributes(
            note.entity_id,
            require_json_object(attrs, "note.attributes"),
        )
        await index_networkle_entity(self._rag, stored, replace=True)
        return stored

    async def _validate_draft_repair_patch_list(
        self,
        draft: AIAnalysisDraftStored,
        patches: list[DraftEntityPatch],
        *,
        namespace_for_types: str,
    ) -> None:
        by_id: dict[str, AIExtractedEntity] = {
            e.draft_entity_id: e for e in draft.entities if e.draft_entity_id
        }
        if draft.note is not None and draft.note.draft_entity_id:
            n_id = draft.note.draft_entity_id
            by_id[n_id] = draft.note
        seen_ids: set[str] = set()
        for p in patches:
            did = p.draft_entity_id
            if did in seen_ids:
                raise ValueError(
                    f"draft_repair: duplicate draft_entity_id in patch_entities: {did!r}"
                )
            seen_ids.add(did)
            ent = by_id.get(did)
            if ent is None:
                raise ValueError(f"draft_repair: unknown draft_entity_id: {did!r}")

            et_after = ent.entity_type
            if p.entity_type is not None:
                s = str(p.entity_type).strip()
                if not s:
                    raise ValueError(f"draft_repair: empty entity_type (draft_entity_id={did!r})")
                et_after = s

            sub_after = ent.entity_subtype
            if p.entity_subtype is not None:
                st = str(p.entity_subtype).strip()
                sub_after = st if st else None

            merged_attrs = dict(ent.attributes or {})
            if p.attributes is not None:
                merged_attrs.update(p.attributes)

            await self._validate_entity_attributes(
                et_after,
                merged_attrs,
                namespace_for_types,
                entity_subtype=sub_after,
            )

    async def repair_analysis_draft_via_flow(self, note_id: str) -> AIAnalysisDraftStored:
        """Вызывает NetWorkle flow (ветка draft_repair) и патчит ai_analysis_draft."""
        note, draft = await self._load_analysis_draft_from_note(note_id)
        attrs = note.attributes or {}
        summary_raw = attrs.get("ai_analysis_last_error")
        summary = summary_raw.strip() if isinstance(summary_raw, str) else ""
        failures_raw = attrs.get("ai_analysis_apply_failures")
        failures_list = failures_raw if isinstance(failures_raw, list) else []
        has_failures_list = len(failures_list) > 0
        if not summary and not has_failures_list:
            raise ValueError("No stored draft-apply error — on-demand repair is not performed")

        ns_for_types = self._resolve_namespace_for_write(note.namespace)

        entity_rows = await EntityType.catalog_by_is_system_desc_and_type_id_asc(
            namespace=ns_for_types
        )
        rel_rows = await RelationshipType.list_by_type_id_asc(
            self._get_company_id(),
            include_system=True,
        )
        parent_map = {row.type_id: row.parent_type_id for row in entity_rows}

        cleaned_failures: list[dict[str, str]] = []
        if isinstance(failures_raw, list):
            for raw_row in failures_raw:
                row = _as_json_object(raw_row)
                if row is None:
                    continue
                cleaned_failures.append(
                    {
                        "draft_entity_id": str(row.get("draft_entity_id", "")),
                        "entity_name": str(row.get("entity_name", "")),
                        "entity_type": str(row.get("entity_type", "")),
                        "message": str(row.get("message", "")),
                    }
                )

        catalog_et = [
            {
                "type_id": et.type_id,
                "namespace": et.namespace,
                "parent_type_id": et.parent_type_id,
                "name": et.name,
                "extractable": et.extractable,
                "required_fields": et.required_fields or {},
                "optional_fields": et.optional_fields or {},
            }
            for et in entity_rows
        ]
        catalog_rt = [
            {
                "type_id": rt.type_id,
                "name": rt.name,
                "description": rt.description,
                "prompt": rt.prompt,
                "is_directed": rt.is_directed,
                "inverse_type_id": rt.inverse_type_id,
            }
            for rt in rel_rows
        ]

        repair_context: JsonObject = {
            "draft": draft.model_dump(mode="json"),
            "apply_failure_summary": summary,
            "apply_failures": cleaned_failures,
            "entity_types_catalog": catalog_et,
            "relationship_types_catalog": catalog_rt,
            "parent_type_map": parent_map,
            "type_constraints_for_llm": EntityService._draft_repair_field_type_rules_doc(),
        }
        repair_context_json = json.dumps(repair_context, ensure_ascii=False)
        variables: JsonObject = {
            **_networkle_llm_interface_language_vars(),
            "repair_context_json": repair_context_json,
        }

        result_data = await self._call_networkle_a2a_skill(
            call_id=f"draft_repair:{note_id}",
            content="NetWorkle: починка черновика AI-анализа заметки",
            branch_id="draft_repair",
            variables=variables,
            deadline_seconds=float(get_networkle_settings().analysis_draft_repair_a2a_timeout_seconds),
        )
        if not result_data or "patch_entities" not in result_data:
            raise ValueError("flow draft_repair response has no patch_entities")

        try:
            flow_result = AIAnalysisDraftRepairFlowResult.model_validate(result_data)
        except ValidationError as exc:
            raise ValueError(f"Invalid flow draft_repair response: {exc}") from exc

        if not flow_result.patch_entities:
            notes = (
                flow_result.repair_notes.strip()
                if isinstance(flow_result.repair_notes, str)
                else ""
            )
            if notes:
                raise ValueError(notes)
            raise ValueError("Model did not return patch_entities for draft repair")

        await self._validate_draft_repair_patch_list(
            draft,
            flow_result.patch_entities,
            namespace_for_types=ns_for_types,
        )

        patch_body = AIAnalysisDraftPatchRequest(
            expected_version=draft.draft_version,
            patch_entities=list(flow_result.patch_entities),
        )
        updated = await self.patch_analysis_draft(note_id, patch_body)
        await self.clear_note_analysis_error(note_id)
        return updated

    async def discard_note_analysis_draft(self, note_id: str) -> None:
        note = await NetworkleEntity.get(note_id)
        if note is None:
            raise ValueError("Note not found")
        if note.entity_type != NOTE_ROOT_ENTITY_TYPE_ID:
            raise ValueError("Expected a note (entity_type=note)")
        attrs = dict(note.attributes or {})
        keys = (
            "ai_analysis_draft",
            "ai_analysis_last_error",
            "ai_analysis_last_error_at",
            "ai_analysis_apply_failures",
        )
        if not any(k in attrs for k in keys):
            return
        for k in keys:
            _ = attrs.pop(k, None)
        note = await self._persist_note_analysis_attributes(note, attrs)
        note_date_iso = note.note_date.isoformat() if note.note_date is not None else None
        await broadcast_networkle_note_event(
            company_id=note.company_id,
            namespace=note.namespace,
            note_id=note.entity_id,
            note_date_iso=note_date_iso,
            action="updated",
            note=note,
            authz=self._authz,
        )

    async def _load_analysis_draft_from_note(
        self,
        note_id: str,
    ) -> tuple[NetworkleEntity, AIAnalysisDraftStored]:
        note = await NetworkleEntity.get(note_id)
        if not note:
            raise ValueError(f"Entity not found: {note_id}")
        if note.entity_type != NOTE_ROOT_ENTITY_TYPE_ID:
            raise ValueError("Expected a note (entity_type=note)")
        raw = (note.attributes or {}).get("ai_analysis_draft")
        raw_obj = _as_json_object(raw)
        if raw_obj is None:
            raise ValueError("Note has no ai_analysis_draft")
        if not isinstance(raw_obj.get("draft_version"), int):
            raise ValueError(
                "Invalid ai_analysis_draft format: draft_version is missing or invalid"
            )
        draft = AIAnalysisDraftStored.model_validate(raw_obj)
        for ent in draft.entities:
            if not ent.draft_entity_id:
                raise ValueError("Each draft entity must have draft_entity_id")
        for rel in draft.relationships:
            if (
                not rel.draft_relationship_id
                or not rel.source_draft_entity_id
                or not rel.target_draft_entity_id
            ):
                raise ValueError(
                    "Each draft relationship must have draft_relationship_id, "
                    + "source_draft_entity_id and target_draft_entity_id"
                )
        return note, draft

    async def patch_analysis_draft(
        self,
        note_id: str,
        body: AIAnalysisDraftPatchRequest,
    ) -> AIAnalysisDraftStored:
        note, draft = await self._load_analysis_draft_from_note(note_id)
        if body.expected_version != draft.draft_version:
            raise PlatformConflictError(
                f"Draft version mismatch: expected {body.expected_version}, "
                + f"in DB {draft.draft_version}",
                error_code="conflict",
            )

        remove_e: set[str] = set(body.remove_entity_draft_ids)
        remove_r: set[str] = set(body.remove_relationship_draft_ids)

        entities = [e for e in draft.entities if e.draft_entity_id not in remove_e]
        rels = [r for r in draft.relationships if r.draft_relationship_id not in remove_r]

        remaining_draft_ids = {e.draft_entity_id for e in entities if e.draft_entity_id}
        if draft.note is not None and draft.note.draft_entity_id:
            remaining_draft_ids.add(draft.note.draft_entity_id)
        rels = [
            r
            for r in rels
            if r.source_draft_entity_id in remaining_draft_ids
            and r.target_draft_entity_id in remaining_draft_ids
        ]

        ns_for_types = self._resolve_namespace_for_write(note.namespace)

        existing_entity_ids: set[str] = {e.draft_entity_id for e in entities if e.draft_entity_id}
        if draft.note is not None and draft.note.draft_entity_id:
            existing_entity_ids.add(draft.note.draft_entity_id)
        existing_entity_ids.update(draft.known_entity_id_map.keys())

        seen_new_ent: set[str] = set()
        appended_entities: list[AIExtractedEntity] = []
        for ent in body.add_entities:
            did = ent.draft_entity_id
            if not did:
                raise ValueError("add_entities: missing draft_entity_id")
            if did in existing_entity_ids or did in seen_new_ent:
                raise ValueError(
                    f"add_entities: draft_entity_id is already taken or duplicated: {did!r}"
                )
            seen_new_ent.add(did)
            _ = await self._resolve_storage_type_for_note_family(
                ent.entity_type,
                ent.entity_subtype,
                ns_for_types,
            )
            appended_entities.append(ent)

        entities = [*entities, *appended_entities]
        existing_entity_ids.update(seen_new_ent)

        note_row = draft.note
        by_draft_entity = {e.draft_entity_id: i for i, e in enumerate(entities)}
        seen_entity_patch: set[str] = set()
        for p in body.patch_entities:
            if p.draft_entity_id in seen_entity_patch:
                raise ValueError(
                    f"Duplicate draft_entity_id in patch_entities: {p.draft_entity_id}"
                )
            seen_entity_patch.add(p.draft_entity_id)
            idx = by_draft_entity.get(p.draft_entity_id)
            if idx is None:
                if (
                    note_row is not None
                    and note_row.draft_entity_id
                    and p.draft_entity_id == note_row.draft_entity_id
                ):
                    ent = note_row
                    note_updates: JsonObject = {}
                    if p.entity_type is not None:
                        et = str(p.entity_type).strip()
                        if not et:
                            raise ValueError(
                                "patch_entities: empty entity_type is not allowed "
                                + f"(draft_entity_id={p.draft_entity_id})"
                            )
                        note_updates["entity_type"] = et
                    if p.name is not None:
                        note_updates["name"] = p.name
                    if p.description is not None:
                        note_updates["description"] = p.description
                    if p.entity_subtype is not None:
                        st = str(p.entity_subtype).strip()
                        note_updates["entity_subtype"] = st if st else None
                    if p.note_date is not None:
                        note_updates["note_date"] = p.note_date
                    if p.due_date is not None:
                        note_updates["due_date"] = p.due_date
                    if p.priority is not None:
                        note_updates["priority"] = p.priority
                    if p.assignees is not None:
                        note_updates["assignees"] = p.assignees
                    if p.attributes is not None:
                        merged: JsonObject = dict(ent.attributes or {})
                        merged.update(p.attributes)
                        note_updates["attributes"] = merged
                    if note_updates:
                        note_row = ent.model_copy(update=note_updates)
                    continue
                raise ValueError(f"No entity with draft_entity_id={p.draft_entity_id}")
            ent = entities[idx]
            entity_updates: JsonObject = {}
            if p.entity_type is not None:
                et = str(p.entity_type).strip()
                if not et:
                    raise ValueError(
                        "patch_entities: empty entity_type is not allowed "
                        + f"(draft_entity_id={p.draft_entity_id})"
                    )
                entity_updates["entity_type"] = et
            if p.name is not None:
                entity_updates["name"] = p.name
            if p.description is not None:
                entity_updates["description"] = p.description
            if p.entity_subtype is not None:
                st = str(p.entity_subtype).strip()
                entity_updates["entity_subtype"] = st if st else None
            if p.note_date is not None:
                entity_updates["note_date"] = p.note_date
            if p.due_date is not None:
                entity_updates["due_date"] = p.due_date
            if p.priority is not None:
                entity_updates["priority"] = p.priority
            if p.assignees is not None:
                entity_updates["assignees"] = p.assignees
            if p.attributes is not None:
                merged = dict(ent.attributes or {})
                merged.update(p.attributes)
                entity_updates["attributes"] = merged
            if entity_updates:
                entities[idx] = ent.model_copy(update=entity_updates)

        by_rel = {r.draft_relationship_id: i for i, r in enumerate(rels)}
        seen_rel_patch: set[str] = set()
        for p in body.patch_relationships:
            if p.draft_relationship_id in seen_rel_patch:
                raise ValueError(
                    "Duplicate draft_relationship_id in patch_relationships: "
                    + f"{p.draft_relationship_id}"
                )
            seen_rel_patch.add(p.draft_relationship_id)
            idx = by_rel.get(p.draft_relationship_id)
            if idx is None:
                raise ValueError(
                    f"No relationship with draft_relationship_id={p.draft_relationship_id}"
                )
            rel = rels[idx]
            relationship_updates: JsonObject = {}
            if p.weight is not None:
                relationship_updates["weight"] = p.weight
            if p.confidence is not None:
                relationship_updates["confidence"] = p.confidence
            if p.attributes is not None:
                rmerged: JsonObject = dict(rel.attributes or {})
                rmerged.update(p.attributes)
                relationship_updates["attributes"] = rmerged
            if relationship_updates:
                rels[idx] = rel.model_copy(update=relationship_updates)

        rel_tuple_seen: set[tuple[str, str, str]] = {
            (r.source_draft_entity_id, r.target_draft_entity_id, r.relationship_type) for r in rels
        }
        existing_rel_ids: set[str] = {r.draft_relationship_id for r in rels}

        valid_rel_type_ids = {
            t.type_id
            for t in await RelationshipType.list_by_type_id_asc(
                self._get_company_id(),
                include_system=True,
            )
        }

        seen_new_rel: set[str] = set()
        appended_rels: list[AIAnalysisRelationshipDraft] = []
        for rel in body.add_relationships:
            rid = rel.draft_relationship_id
            if not rid:
                raise ValueError("add_relationships: missing draft_relationship_id")
            if rid in existing_rel_ids or rid in seen_new_rel:
                raise ValueError(
                    f"add_relationships: draft_relationship_id is already taken or duplicated: {rid!r}"
                )
            seen_new_rel.add(rid)
            tup = (
                rel.source_draft_entity_id,
                rel.target_draft_entity_id,
                rel.relationship_type,
            )
            if tup in rel_tuple_seen:
                raise ValueError(
                    f"add_relationships: duplicate relationship source={tup[0]!r} "
                    + f"target={tup[1]!r} type={tup[2]!r}"
                )
            if rel.relationship_type not in valid_rel_type_ids:
                raise ValueError(
                    f"add_relationships: unknown relationship type: {rel.relationship_type}"
                )
            if rel.source_draft_entity_id not in existing_entity_ids:
                raise ValueError(
                    "add_relationships: unknown source_draft_entity_id: "
                    + f"{rel.source_draft_entity_id}"
                )
            if rel.target_draft_entity_id not in existing_entity_ids:
                raise ValueError(
                    "add_relationships: unknown target_draft_entity_id: "
                    + f"{rel.target_draft_entity_id}"
                )
            rel_tuple_seen.add(tup)
            existing_rel_ids.add(rid)
            appended_rels.append(rel)

        rels = [*rels, *appended_rels]

        next_draft = AIAnalysisDraftStored(
            draft_version=draft.draft_version + 1,
            updated_at=utcnow_iso(),
            note=note_row,
            entities=entities,
            relationships=rels,
            known_entity_id_map=dict(draft.known_entity_id_map),
        )

        attrs = dict(note.attributes or {})
        attrs["ai_analysis_draft"] = next_draft.model_dump(mode="json")
        note = await self._persist_note_analysis_attributes(note, attrs)
        note_date_iso = note.note_date.isoformat() if note.note_date is not None else None
        await broadcast_networkle_note_event(
            company_id=note.company_id,
            namespace=note.namespace,
            note_id=note.entity_id,
            note_date_iso=note_date_iso,
            action="updated",
            note=note,
            authz=self._authz,
        )
        return next_draft

    async def _persist_analysis_draft_entity_row(
        self,
        ent: AIExtractedEntity,
        namespace: str,
        merge_target_locks: dict[str, asyncio.Lock],
        source_entity_id: str | None = None,
    ) -> tuple[str, str, Literal["created", "updated"]]:
        """Одна строка черновика: create или merge в БД и RAG (без ретраев)."""
        did = ent.draft_entity_id
        if not did:
            raise ValueError("Entity without draft_entity_id in the stored draft")

        def _lock_for_merge_target(entity_id: str) -> asyncio.Lock:
            if entity_id not in merge_target_locks:
                merge_target_locks[entity_id] = asyncio.Lock()
            return merge_target_locks[entity_id]

        if ent.dedup_action == "merge":
            existing_id = ent.dedup_existing_id
            if not existing_id:
                raise ValueError(
                    f"dedup_action=merge requires dedup_existing_id (draft_entity_id={did})"
                )
            async with _lock_for_merge_target(existing_id):
                existing_row = await NetworkleEntity.get(existing_id)
                if not existing_row:
                    raise ValueError(f"dedup_existing_id not found in DB: {existing_id}")
                merged_attrs = _strip_draft_only_entity_attrs(
                    {**(existing_row.attributes or {}), **(ent.attributes or {})}
                )
                raw = ent.model_dump()
                _ = await self.update_entity(
                    existing_id,
                    {
                        "name": ent.name,
                        "description": ent.description,
                        "entity_subtype": ent.entity_subtype,
                        "attributes": merged_attrs,
                        "priority": raw.get("priority"),
                        "assignees": raw.get("assignees") or [],
                        "note_date": self._parse_optional_date_iso(raw.get("note_date")),
                        "due_date": self._parse_optional_date_iso(raw.get("due_date")),
                    },
                )
            return (did, existing_id, "updated")
        if ent.dedup_action in (None, "create"):
            created = await self._create_entity_from_draft_row(ent, namespace, source_entity_id)
            return (did, created.entity_id, "created")
        raise ValueError(f"Unknown dedup_action={ent.dedup_action!r} (draft_entity_id={did})")

    async def _memory_bank_exact_name_merge_targets(
        self,
        entities: list[AIExtractedEntity],
        namespace: str,
    ) -> dict[str, str]:
        """Точные совпадения (нормализованное имя+тип) с существующими сущностями банка памяти.

        Ключ результата — draft_entity_id строки черновика, значение — entity_id существующей.
        Пустой dict вне банков памяти: инвариант «одноимённые = одна сущность» продуктово
        истинен только для памяти агента — в NetWorkle людей два «Иван Петров» легитимны.
        Нормализация та же, что в recall-dedupe: case/whitespace-вариации сливаются.
        """
        namespace_obj = await self._namespace_service.get(namespace)
        memory_settings = namespace_obj.networkle_settings if namespace_obj else None
        if memory_settings is None or memory_settings.agent_memory_bank is not True:
            return {}
        create_rows = [
            e for e in entities if e.dedup_action in (None, "create") and e.draft_entity_id
        ]
        if len(create_rows) == 0:
            return {}
        company_id = self._get_company_id()
        existing_keys: dict[tuple[str, str], str] = {}
        for entity_type in sorted({e.entity_type for e in create_rows}):
            rows = await NetworkleEntity.list_by_namespace_and_entity_type(
                company_id=company_id,
                namespace=namespace,
                entity_type=entity_type,
            )
            for row in rows:
                key = (" ".join(row.name.strip().lower().split()), row.entity_type)
                _ = existing_keys.setdefault(key, row.entity_id)
        targets: dict[str, str] = {}
        for ent in create_rows:
            normalized = " ".join(ent.name.strip().lower().split())
            if normalized == "":
                continue
            hit = existing_keys.get((normalized, ent.entity_type))
            if hit is not None and ent.draft_entity_id is not None:
                targets[ent.draft_entity_id] = hit
        return targets

    async def _apply_analysis_draft_entity_rows_with_retries(
        self,
        entities: list[AIExtractedEntity],
        namespace: str,
        source_entity_id: str | None = None,
    ) -> tuple[dict[str, str], list[str], list[str]]:
        """
        Параллельный проход по списку; неуспешные строки повторяются до ANALYSIS_DRAFT_APPLY_MAX_ROUNDS.
        Возвращает id_map по draft_entity_id, списки created/updated в порядке следования в entities.
        """
        # Детерминированный exact-match guard банков памяти: одноимённые (нормализованное
        # имя+тип) = одна сущность. Стоит перед вероятностными слоями (known_entities injection,
        # semantic dedupe) — дешевле и надёжнее их для точных совпадений; выставляет тот же
        # dedup_action="merge", что и semantic-путь, поэтому merge-механика едина.
        exact_targets = await self._memory_bank_exact_name_merge_targets(entities, namespace)
        for ent in entities:
            did = ent.draft_entity_id
            if did is not None and did in exact_targets and ent.dedup_action in (None, "create"):
                ent.dedup_action = "merge"
                ent.dedup_existing_id = exact_targets[did]

        merge_target_locks: dict[str, asyncio.Lock] = {}
        pending = list(entities)
        last_error_by_draft: dict[str, Exception] = {}
        id_fragment: dict[str, str] = {}
        kind_by_draft: dict[str, Literal["created", "updated"]] = {}

        for _ in range(ANALYSIS_DRAFT_APPLY_MAX_ROUNDS):
            if not pending:
                break
            results = await asyncio.gather(
                *[
                    self._persist_analysis_draft_entity_row(
                        ent, namespace, merge_target_locks, source_entity_id
                    )
                    for ent in pending
                ],
                return_exceptions=True,
            )
            next_pending: list[AIExtractedEntity] = []
            for ent, res in zip(pending, results):
                did = ent.draft_entity_id
                if not did:
                    raise ValueError("Entity without draft_entity_id in the stored draft")
                if isinstance(res, Exception):
                    last_error_by_draft[did] = res
                    next_pending.append(ent)
                    continue
                if isinstance(res, BaseException):
                    raise res
                out_did, real_id, kind = res
                id_fragment[out_did] = real_id
                kind_by_draft[out_did] = kind
            pending = next_pending

        if pending:
            created_real_ids = [
                id_fragment[did] for did in id_fragment if kind_by_draft.get(did) == "created"
            ]
            for eid in reversed(created_real_ids):
                ok = await self.delete_entity(eid)
                if not ok:
                    raise RuntimeError(
                        f"Compensation for partial draft apply: entity {eid} was not deleted"
                    )
            if created_real_ids:
                logger.warning("networkle.apply", created_real_ids_count=len(created_real_ids))
            failures: list[tuple[str, str | None, str | None, str]] = []
            for ent in pending:
                did = ent.draft_entity_id or ""
                exc = last_error_by_draft.get(did)
                msg = str(exc) if exc else "unknown error"
                failures.append((did, ent.name, ent.entity_type, msg))
            raise ApplyAnalysisDraftEntityFailuresError(failures)

        created_entity_ids: list[str] = []
        updated_entity_ids: list[str] = []
        for ent in entities:
            did = ent.draft_entity_id
            if not did or did not in id_fragment:
                continue
            if kind_by_draft.get(did) == "created":
                created_entity_ids.append(id_fragment[did])
            elif kind_by_draft.get(did) == "updated":
                updated_entity_ids.append(id_fragment[did])

        return (id_fragment, created_entity_ids, updated_entity_ids)

    async def apply_analysis_draft(self, note_id: str) -> AIAnalysisDraftApplyResult:
        note, draft = await self._load_analysis_draft_from_note(note_id)
        namespace = self._resolve_namespace_for_write(note.namespace)

        all_types = await RelationshipType.list_by_type_id_asc(
            self._get_company_id(),
            include_system=True,
        )
        valid_type_ids = {t.type_id for t in all_types}

        draft_entity_ids = {e.draft_entity_id for e in draft.entities if e.draft_entity_id}
        if draft.note is not None and draft.note.draft_entity_id:
            draft_entity_ids.add(draft.note.draft_entity_id)
        # known entities не в draft.entities, но их draft_entity_id валидны
        draft_entity_ids.update(draft.known_entity_id_map.keys())

        rel_tuples: set[tuple[str, str, str]] = set()
        for rel in draft.relationships:
            t = (
                rel.source_draft_entity_id,
                rel.target_draft_entity_id,
                rel.relationship_type,
            )
            if t in rel_tuples:
                raise ValueError(
                    f"Draft has a duplicate relationship source_draft={t[0]!r} "
                    + f"target_draft={t[1]!r} type={t[2]!r}"
                )
            rel_tuples.add(t)
            if rel.relationship_type not in valid_type_ids:
                raise ValueError(f"Unknown relationship type: {rel.relationship_type}")
            if rel.source_draft_entity_id not in draft_entity_ids:
                raise ValueError(
                    "Relationship references unknown source_draft_entity_id: "
                    + f"{rel.source_draft_entity_id}"
                )
            if rel.target_draft_entity_id not in draft_entity_ids:
                raise ValueError(
                    "Relationship references unknown target_draft_entity_id: "
                    + f"{rel.target_draft_entity_id}"
                )

        id_map: dict[str, str] = {}
        if draft.note is not None and draft.note.draft_entity_id:
            id_map[draft.note.draft_entity_id] = note_id
        # known entities (member, company) разрешаются напрямую без update_entity
        id_map.update(draft.known_entity_id_map)

        (
            id_fragment,
            created_entity_ids,
            updated_entity_ids,
        ) = await self._apply_analysis_draft_entity_rows_with_retries(
            draft.entities,
            namespace,
            source_entity_id=note_id,
        )
        id_map.update(id_fragment)

        seen_resolved_edges: set[tuple[str, str, str]] = set()
        unique_draft_rels: list[AIAnalysisRelationshipDraft] = []
        for rel in draft.relationships:
            src = id_map[rel.source_draft_entity_id]
            tgt = id_map[rel.target_draft_entity_id]
            key = (src, tgt, rel.relationship_type)
            if key in seen_resolved_edges:
                continue
            seen_resolved_edges.add(key)
            unique_draft_rels.append(rel)

        async def create_one_relationship(rel: AIAnalysisRelationshipDraft) -> str | None:
            src = id_map[rel.source_draft_entity_id]
            tgt = id_map[rel.target_draft_entity_id]
            row = Relationship(
                relationship_id=str(uuid.uuid4()),
                source_entity_id=src,
                target_entity_id=tgt,
                relationship_type=rel.relationship_type,
                namespace=namespace,
                weight=rel.weight,
                confidence=rel.confidence,
                attributes=dict(rel.attributes or {}),
                company_id=self._get_company_id(),
                created_at=utcnow(),
                updated_at=utcnow(),
            )
            saved = await Relationship.ensure_edge(row)
            if saved.relationship_id == row.relationship_id:
                return saved.relationship_id
            return None

        rel_results = await asyncio.gather(
            *[create_one_relationship(rel) for rel in unique_draft_rels]
        )
        created_relationship_ids = [rid for rid in rel_results if rid is not None]

        attrs = dict(note.attributes or {})
        _ = attrs.pop("ai_analysis_last_error", None)
        _ = attrs.pop("ai_analysis_last_error_at", None)
        note_draft = draft.note
        if note_draft is not None and isinstance(note_draft.description, str):
            summary_text = note_draft.description.strip()
            if summary_text:
                attrs["ai_summary"] = summary_text
                attrs["ai_summary_generated_at"] = utcnow_iso()
                entity_names = [e.name for e in (draft.entities or []) if e.name.strip()]
                if entity_names:
                    attrs["ai_summary_entities"] = entity_names[:8]
        if "ai_analysis_draft" in attrs:
            del attrs["ai_analysis_draft"]
        attrs["ai_analysis_applied_at"] = utcnow_iso()
        note = await self._persist_note_analysis_attributes(note, attrs)
        if note.note_date is not None:
            _ = await self.enqueue_daily_summary_rebuild(
                date_str=note.note_date.isoformat(),
                namespace=note.namespace,
            )
        note_date_iso = note.note_date.isoformat() if note.note_date is not None else None
        await broadcast_networkle_note_event(
            company_id=note.company_id,
            namespace=note.namespace,
            note_id=note.entity_id,
            note_date_iso=note_date_iso,
            action="updated",
            note=note,
            authz=self._authz,
        )

        return AIAnalysisDraftApplyResult(
            created_entity_ids=created_entity_ids,
            updated_entity_ids=updated_entity_ids,
            created_relationship_ids=created_relationship_ids,
        )

    async def _resolve_storage_type_for_note_family(
        self,
        leaf_type_id: str,
        initial_subtype: str | None,
        namespace: str,
    ) -> tuple[str, str | None]:
        """
        Типы из ветки note в справочнике entity_types (meeting, call, …) в БД храним как
        entity_type=note и entity_subtype=<type_id>, чтобы строки попадали в /networkle/notes и
        общую логику заметок (edges, summary, WS).
        """
        if leaf_type_id == NOTE_ROOT_ENTITY_TYPE_ID:
            return (NOTE_ROOT_ENTITY_TYPE_ID, initial_subtype)

        seen: set[str] = set()
        cur: str | None = leaf_type_id
        while cur and cur not in seen:
            seen.add(cur)
            row = await EntityType.by_company_namespace_and_type_id(
                company_id=self._get_company_id(),
                namespace=namespace,
                type_id=cur,
            )
            if row is None:
                raise ValueError(f"Entity type not found: {leaf_type_id}")
            if row.type_id == NOTE_ROOT_ENTITY_TYPE_ID:
                return (NOTE_ROOT_ENTITY_TYPE_ID, leaf_type_id)
            cur = row.parent_type_id

        return (leaf_type_id, initial_subtype)

    def _list_by_cursor_note_family_type(
        self,
        entity_type: str | None,
        entity_subtype: str | None,
        namespace: str | None = None,
    ) -> str | None:
        """Для ленты заметок используем канон: entity_type=note, subtype хранится отдельно."""
        if entity_type != NOTE_ROOT_ENTITY_TYPE_ID or entity_subtype is not None:
            return entity_type
        ns = self._normalize_namespace(namespace)
        if ns is None:
            return NOTE_ROOT_ENTITY_TYPE_ID
        return NOTE_ROOT_ENTITY_TYPE_ID

    async def _collect_note_family_type_ids(
        self,
        namespace: str,
        *,
        entity_types: list[EntityType] | None = None,
    ) -> set[str]:
        """Возвращает множество type_id, принадлежащих ветке note (включая note и дочерние типы)."""
        all_types = entity_types
        if all_types is None:
            all_types = await EntityType.catalog_by_is_system_desc_and_type_id_asc(
                namespace=namespace
            )
        children_by_parent: dict[str | None, list[str]] = {}
        for et in all_types:
            children_by_parent.setdefault(et.parent_type_id, []).append(et.type_id)

        result: set[str] = {NOTE_ROOT_ENTITY_TYPE_ID}
        queue = [NOTE_ROOT_ENTITY_TYPE_ID]
        while queue:
            parent = queue.pop()
            for child in children_by_parent.get(parent, []):
                if child not in result:
                    result.add(child)
                    queue.append(child)
        return result

    async def _create_entity_from_draft_row(
        self,
        ent: AIExtractedEntity,
        namespace: str,
        source_entity_id: str | None = None,
    ) -> NetworkleEntity:
        raw = ent.model_dump()
        storage_type, storage_subtype = await self._resolve_storage_type_for_note_family(
            ent.entity_type,
            ent.entity_subtype,
            namespace,
        )
        note_date = self._parse_optional_date_iso(raw.get("note_date"))
        if storage_type == NOTE_ROOT_ENTITY_TYPE_ID and note_date is None:
            note_date = utcnow().date()

        return await self.create_entity(
            entity_type=storage_type,
            name=ent.name,
            description=ent.description,
            entity_subtype=storage_subtype,
            namespace=namespace,
            attributes=_strip_draft_only_entity_attrs(raw.get("attributes")),
            tags=raw.get("tags") or [],
            note_date=note_date,
            due_date=self._parse_optional_date_iso(raw.get("due_date")),
            priority=ent.priority,
            assignees=ent.assignees if ent.assignees is not None else [],
            source_entity_id=source_entity_id,
        )

    @staticmethod
    def _parse_optional_date_iso(value: str | None) -> date | None:
        if value is None or value == "":
            return None
        return parse_calendar_day(value)

    async def analyze_text_with_ai(
        self,
        request: AIAnalyzeRequest,
        check_duplicates: bool = True,
        note_id: str | None = None,
        progress_cb: Callable[[str, int, str], Awaitable[None]] | None = None,
    ) -> AIAnalyzeResponse:
        """
        AI анализ текста с составными промптами.

        Строит промпт из:
        1. EntityType.prompt для базовых типов (note, task)
        2. EntityType.prompt для подтипов (meeting, call)
        3. RelationshipType.prompt для связей (mentions, works_for)

        Аргументы:
            request: Запрос на анализ
            check_duplicates: Проверять ли дубликаты (по умолчанию True)
            note_id: ID заметки для сохранения черновика
            progress_cb: Колбэк прогресса (stage, pct, message)
        """
        namespace = self._resolve_namespace_for_write(request.namespace)
        await self._ensure_namespace_exists(namespace)
        entity_types = await EntityType.catalog_by_is_system_desc_and_type_id_asc(
            namespace=namespace
        )
        relationship_types = await RelationshipType.list_unordered_with_prompt(
            self._get_company_id(),
        )

        prompt = self._build_composite_prompt(
            entity_types,
            relationship_types,
            request.extract_entity_types,
            request.extract_relationship_types,
        )
        ctx = get_context()
        known_entities: list[JsonObject] = []
        _known_entity_rows: list[NetworkleEntity] = []
        if ctx and ctx.user:
            company_id = self._get_company_id()
            member_entity_id = await self._user_person_service.get_or_create_person_entity_id(
                ctx.user.user_id,
                company_id,
            )
            member_entity = await NetworkleEntity.get(member_entity_id)
            if member_entity:
                known_entities.append(
                    {
                        "entity_id": member_entity.entity_id,
                        "name": member_entity.name,
                        "type": "member",
                        "description": self._effective_description_for_analyze_inject(
                            member_entity
                        ),
                    }
                )
                _known_entity_rows.append(member_entity)

            company_entities = await NetworkleEntity.list_by_entity_type_and_attribute(
                entity_type=COMPANY_ENTITY_TYPE,
                attribute_key=PLATFORM_COMPANY_ID_ATTR,
                attribute_value=company_id,
                company_id=company_id,
            )
            if company_entities:
                ce = company_entities[0]
                known_entities.append(
                    {
                        "entity_id": ce.entity_id,
                        "name": ce.name,
                        "type": "company",
                        "description": self._effective_description_for_analyze_inject(ce),
                    }
                )
                _known_entity_rows.append(ce)

        resolved_for_note: list[str] = []
        if note_id:
            resolved_for_note = await self.resolved_entity_ids_for_note(note_id)
            for eid in resolved_for_note:
                if any(ke.get("entity_id") == eid for ke in known_entities):
                    continue
                row = await NetworkleEntity.get(eid)
                if row is None:
                    continue
                known_entities.append(
                    {
                        "entity_id": row.entity_id,
                        "name": row.name,
                        "type": row.entity_type,
                        "description": self._effective_description_for_analyze_inject(row),
                    }
                )
                _known_entity_rows.append(row)

        # Консолидация памяти агента: в банке памяти инжектируем существующие наблюдения
        # и факты как known_entities — extraction строит supports/supersedes к ним
        # каноническим механизмом, без второго контура.
        memory_observation_mission: str | None = None
        memory_namespace_obj = await self._namespace_service.get(namespace)
        memory_settings = memory_namespace_obj.networkle_settings if memory_namespace_obj else None
        if memory_settings is not None and memory_settings.agent_memory_bank is True:
            memory_observation_mission = memory_settings.agent_memory_observation_mission
            await self._ensure_memory_relationship_types()
            recall = await self.recall_memory(
                MemoryRecallRequest(
                    namespace=namespace,
                    query=request.text[:2000],
                    budget="narrow",
                )
            )
            for item in recall.items:
                if any(ke.get("entity_id") == item.entity_id for ke in known_entities):
                    continue
                memory_row = await NetworkleEntity.get(item.entity_id)
                if memory_row is None:
                    continue
                known_entities.append(
                    {
                        "entity_id": memory_row.entity_id,
                        "name": memory_row.name,
                        "type": memory_row.entity_type,
                        "description": self._effective_description_for_analyze_inject(memory_row),
                    }
                )
                _known_entity_rows.append(memory_row)

        prefix_parts: list[str] = []
        anchor_types = [et for et in entity_types if et.is_context_anchor]
        if anchor_types:
            anchor_lines = "\n".join(f"- {et.name} ({et.type_id})" for et in anchor_types)
            prefix_parts.append(
                "ТИПЫ-ЯКОРЯ КОНТЕКСТА (привязка заметок к сделке, лиду и т.д.):\n" + anchor_lines
            )
        if memory_observation_mission:
            prefix_parts.append(
                "МИССИЯ НАБЛЮДЕНИЙ (политика формирования observation в этом пространстве):\n"
                + memory_observation_mission
            )
        if prefix_parts:
            prompt = "\n\n".join(prefix_parts) + "\n\n" + prompt

        self._assert_analyze_text_fits_llm_budget(
            text=request.text,
            entity_types=entity_types,
            relationship_types=relationship_types,
            extract_entity_types=request.extract_entity_types,
            extract_relationship_types=request.extract_relationship_types,
            known_entities=known_entities if known_entities else None,
        )

        if progress_cb:
            await progress_cb("analyzing", 57, "Извлечение данных")
        t_analyze = time.perf_counter()
        state = await self._call_ai_agent(
            text=request.text,
            prompt=prompt,
            entity_types=entity_types,
            relationship_types=relationship_types,
            known_entities=known_entities if known_entities else None,
            namespace=namespace,
        )
        logger.info("networkle.analyze.flow_llm_ms", flow_llm_ms=(time.perf_counter() - t_analyze) * 1000)

        if progress_cb:
            await progress_cb("processing_results", 70, "Обработка результатов")
        mentioned_only = (
            list(request.mentioned_entity_ids) if request.mentioned_entity_ids else None
        )

        await self._inject_mentioned_entities_into_analyze_state(
            state,
            mentioned_only,
            namespace,
        )

        # LLM-output — untrusted: строки типов, которых нет в каталоге namespace,
        # неприменимы по построению (промпт их не объявляет). Отбраковываем их
        # и зависящие связи до dedup/черновика — иначе одна отравленная строка
        # валит весь apply с "Entity type not found".
        catalog_type_ids = {et.type_id for et in entity_types}
        dropped_rows = [e for e in state.entities if e.entity_type not in catalog_type_ids]
        if dropped_rows:
            dropped_keys = {(e.entity_type, e.name) for e in dropped_rows}
            state.entities = [e for e in state.entities if e.entity_type in catalog_type_ids]
            state.relationships_extracted = [
                r
                for r in state.relationships_extracted
                if (r.source_type, r.source_name) not in dropped_keys
                and (r.target_type, r.target_name) not in dropped_keys
            ]
            logger.warning(
                "networkle.analyze.unknown_entity_types_dropped",
                count=len(dropped_rows),
                types=sorted({e.entity_type for e in dropped_rows}),
                namespace=namespace,
            )

        if check_duplicates and state.entities:
            if progress_cb:
                await progress_cb("deduplicating", 76, "Проверка дубликатов")
            t_dedup = time.perf_counter()
            dedup_results = await self._deduplicate_entities(
                extracted_entities=state.entities,
                namespace=namespace,
            )
            logger.info(
                "networkle.analyze.dedup_phase_ms",
                dedup_phase_ms=(time.perf_counter() - t_dedup) * 1000,
                entities=len(state.entities),
            )

            for i, entity in enumerate(state.entities):
                if i < len(dedup_results):
                    result = dedup_results[i]
                    entity.dedup_action = result.action
                    entity.dedup_confidence = result.confidence
                    if result.is_duplicate:
                        entity.dedup_existing_id = result.existing_entity_id
                        entity.dedup_existing_name = result.existing_entity_name

        injected_known: list[AIExtractedEntity] = []
        if _known_entity_rows:
            injected_known = self._inject_known_entities_into_analyze_state(
                state, _known_entity_rows
            )

        # Сохраняем dedup_existing_id до model_copy в _assign_draft_ids_to_note_and_entities
        injected_known_existing_ids: set[str] = {
            e.dedup_existing_id for e in injected_known if e.dedup_existing_id
        }

        if progress_cb:
            await progress_cb("building_draft", 83, "Формирование черновика")
        self._assign_draft_ids_to_note_and_entities(state)
        draft_relationships = self._build_relationship_drafts_from_extracted(state)

        # Собираем маппинг draft_entity_id → real entity_id для known entities
        # и удаляем их из state.entities — они не должны отображаться в UI анализа.
        # Фильтруем по dedup_existing_id, а не по id() — _assign_draft_ids создаёт
        # новые объекты через model_copy, поэтому id() сравнение не работает.
        known_entity_id_map: dict[str, str] = {}
        if injected_known_existing_ids:
            for e in state.entities:
                if e.dedup_existing_id in injected_known_existing_ids and e.draft_entity_id:
                    known_entity_id_map[e.draft_entity_id] = e.dedup_existing_id
            state.entities = [
                e for e in state.entities if e.dedup_existing_id not in injected_known_existing_ids
            ]

        ai_result = AIAnalyzeResponse(
            note=state.note,
            entities=state.entities,
            relationships=draft_relationships,
            attachment_summaries=state.attachment_summaries,
            known_entity_id_map=known_entity_id_map,
        )
        if note_id:
            await self._persist_analysis_draft_to_note(note_id, ai_result)

        return ai_result

    async def _load_all_entity_types_for_namespace(self, namespace: str) -> list[EntityType]:
        return await EntityType.catalog_by_is_system_desc_and_type_id_asc(namespace=namespace)

    def _build_composite_prompt(
        self,
        entity_types: list[EntityType],
        relationship_types: list[RelationshipType],
        extract_entity_types: list[str] | None,
        extract_relationship_types: list[str] | None,
    ) -> str:
        """Строит составной промпт из типов"""
        prompt_parts = [
            "Проанализируй текст и извлеки следующие сущности и связи:",
            "",
            "ТИПЫ СУЩНОСТЕЙ:",
        ]

        for et in entity_types:
            if not et.extractable:
                continue
            if extract_entity_types and et.type_id not in extract_entity_types:
                continue

            if et.prompt:
                prompt_parts.append(f"\n{et.name} ({et.type_id}):")
                prompt_parts.append(et.prompt)
                fields = _extract_entity_type_fields(et)
                if fields:
                    prompt_parts.append("  Поля attributes:")
                    for field in fields:
                        req_mark = " [обязательное]" if field["required"] else ""
                        field_description = field.get("description")
                        desc_part = f": {field_description}" if field_description else ""
                        field_values = field.get("values")
                        values_part = (
                            f" Допустимые значения: {field_values}" if field_values else ""
                        )
                        prompt_parts.append(
                            f"  - `{field['name']}` ({field['label']}){req_mark}{desc_part}{values_part}"
                        )

        prompt_parts.append("\nТИПЫ СВЯЗЕЙ:")

        for rt in relationship_types:
            if extract_relationship_types and rt.type_id not in extract_relationship_types:
                continue

            if rt.prompt:
                prompt_parts.append(f"\n{rt.name} ({rt.type_id}):")
                prompt_parts.append(rt.prompt)

        return "\n".join(prompt_parts)

    def _build_analyze_system_catalog_text(
        self,
        entity_types: list[EntityType],
        relationship_types: list[RelationshipType],
        extract_entity_types: list[str] | None,
        extract_relationship_types: list[str] | None,
        known_entities: list[JsonObject] | None,
    ) -> str:
        parts = [_ANALYZE_PROMPT_STATIC_PREFIX]
        extractable = [
            entity_type
            for entity_type in entity_types
            if entity_type.prompt and entity_type.extractable
        ]
        if extract_entity_types:
            allowed_types = set(extract_entity_types)
            extractable = [
                entity_type for entity_type in extractable if entity_type.type_id in allowed_types
            ]

        for entity_type in extractable:
            parts.append(f"- `{entity_type.type_id}`")

        for entity_type in extractable:
            parts.append(f"- **`{entity_type.type_id}`**: {entity_type.prompt}")
            fields = _extract_entity_type_fields(entity_type)
            if fields:
                parts.append("  Поля `attributes` для этого типа:")
                for field in fields:
                    req_mark = " [обязательное]" if field["required"] else ""
                    field_description = field.get("description")
                    desc_part = f": {field_description}" if field_description else ""
                    field_values = field.get("values")
                    values_part = f" Допустимые значения: {field_values}" if field_values else ""
                    field_type = field.get("type")
                    type_part = f" [{field_type}]" if field_type else ""
                    parts.append(
                        f"  - `{field['name']}` ({field['label']}){req_mark}{type_part}"
                        + f"{desc_part}{values_part}"
                    )

        for relationship_type in relationship_types:
            if (
                extract_relationship_types
                and relationship_type.type_id not in extract_relationship_types
            ):
                continue
            if relationship_type.prompt:
                parts.append(f"- `{relationship_type.type_id}`")

        for relationship_type in relationship_types:
            if (
                extract_relationship_types
                and relationship_type.type_id not in extract_relationship_types
            ):
                continue
            if relationship_type.prompt:
                parts.append(f"- **`{relationship_type.type_id}`**: {relationship_type.prompt}")

        if known_entities:
            parts.append("## KNOWN ENTITIES (существующие сущности)")
            for known_entity in known_entities:
                entity_type = known_entity.get("type")
                name = known_entity.get("name")
                entity_id = known_entity.get("entity_id")
                if (
                    not isinstance(entity_type, str)
                    or not isinstance(name, str)
                    or not isinstance(entity_id, str)
                ):
                    raise ValueError(
                        "known_entities entry must include string type, name, entity_id"
                    )
                line = f"- **{entity_type}**: `{name}` (entity_id: `{entity_id}`)"
                description = known_entity.get("description")
                if isinstance(description, str) and description.strip():
                    line = f"{line} — {description.strip()}"
                parts.append(line)

        return "\n".join(parts)

    def _assert_analyze_text_fits_llm_budget(
        self,
        *,
        text: str,
        entity_types: list[EntityType],
        relationship_types: list[RelationshipType],
        extract_entity_types: list[str] | None,
        extract_relationship_types: list[str] | None,
        known_entities: list[JsonObject] | None,
    ) -> None:
        stripped = text.strip()
        if not stripped:
            raise ValueError("Text for AI analysis must not be empty")

        system_catalog = self._build_analyze_system_catalog_text(
            entity_types,
            relationship_types,
            extract_entity_types,
            extract_relationship_types,
            known_entities,
        )
        messages: list[JsonObject] = [
            {"role": "system", "content": system_catalog},
            {"role": "user", "content": stripped},
        ]
        policy = resolve_llm_context_policy(node=_ANALYZE_LLM_CONTEXT_NODE)
        compiler = LLMContextCompiler()
        try:
            _ = compiler.compile(
                LLMContextCompileRequest(
                    messages=messages,
                    candidate_blocks=[],
                    policy=policy,
                    tools_schema_tokens=0,
                    model_context_length=None,
                )
            )
        except LLMContextBudgetError as exc:
            raise ValueError(_ANALYZE_BUDGET_USER_MESSAGE) from exc

    async def _inject_mentioned_entities_into_analyze_state(
        self,
        state: _AnalyzePipelineState,
        mentioned_entity_ids: list[str] | None,
        namespace: str,
    ) -> None:
        """
        Связи в ответе LLM ссылаются на (type, name) строк черновика.
        Упомянутые через @ сущности из БД подмешиваются как строки, чтобы резолв концов связи не падал.
        """
        if not mentioned_entity_ids:
            return
        company_id = self._get_company_id()

        def row_key(entity: AIExtractedEntity) -> tuple[str, str]:
            return (
                entity.entity_type.lower().strip(),
                self._normalize_name_for_relationship_key(entity.name),
            )

        occupied: set[tuple[str, str]] = set()
        if state.note is not None:
            occupied.add(row_key(state.note))
        for ent in state.entities:
            occupied.add(row_key(ent))

        for mid in mentioned_entity_ids:
            row = await NetworkleEntity.get(mid)
            if not row:
                raise ValueError(f"Mentioned entity not found: {mid}")
            if row.company_id != company_id:
                raise ValueError(f"Mentioned entity {mid} belongs to another company")
            if row.namespace != namespace:
                raise ValueError(
                    f"Mentioned entity {mid} in namespace {row.namespace!r}, "
                    + f"expected {namespace!r}"
                )
            k = (
                row.entity_type.lower().strip(),
                self._normalize_name_for_relationship_key(row.name),
            )
            if k in occupied:
                continue
            occupied.add(k)
            desc = self._effective_description_for_analyze_inject(row)
            payload: JsonObject = {
                "entity_type": row.entity_type,
                "name": row.name,
                "description": desc,
                "attributes": dict(row.attributes or {}),
                "entity_subtype": row.entity_subtype,
            }
            state.entities.append(
                AIExtractedEntity.model_validate(self._normalize_entity_payload(payload))
            )

    def _inject_known_entities_into_analyze_state(
        self,
        state: _AnalyzePipelineState,
        entity_rows: list[NetworkleEntity],
    ) -> list[AIExtractedEntity]:
        """
        Добавляет known entities (member, company) в state.entities как синтетические
        черновые записи с dedup_action="merge". Это позволяет резолверу связей
        _build_relationship_drafts_from_extracted найти их в key_index и не дропать
        AI-созданные связи к автору/компании. Вызывается после dedup, до assign_draft_ids.

        Возвращает список добавленных синтетических записей — caller должен удалить их
        из state.entities после резолва связей, чтобы они не попали в черновик и UI.
        """
        occupied: set[tuple[str, str]] = set()
        if state.note is not None:
            occupied.add(
                (
                    state.note.entity_type.lower().strip(),
                    self._normalize_name_for_relationship_key(state.note.name),
                )
            )
        for ent in state.entities:
            occupied.add(
                (
                    ent.entity_type.lower().strip(),
                    self._normalize_name_for_relationship_key(ent.name),
                )
            )

        injected: list[AIExtractedEntity] = []
        for row in entity_rows:
            k = (
                row.entity_type.lower().strip(),
                self._normalize_name_for_relationship_key(row.name),
            )
            if k in occupied:
                continue
            occupied.add(k)
            payload: JsonObject = {
                "entity_type": row.entity_type,
                "name": row.name,
                "description": self._effective_description_for_analyze_inject(row),
                "attributes": dict(row.attributes or {}),
                "entity_subtype": row.entity_subtype,
            }
            synthetic = AIExtractedEntity.model_validate(self._normalize_entity_payload(payload))
            synthetic.dedup_action = "merge"
            synthetic.dedup_existing_id = row.entity_id
            state.entities.append(synthetic)
            injected.append(synthetic)
        return injected

    async def _call_ai_agent(
        self,
        text: str,
        prompt: str,
        entity_types: list[EntityType],
        relationship_types: list[RelationshipType],
        known_entities: list[JsonObject] | None = None,
        *,
        namespace: str,
    ) -> _AnalyzePipelineState:
        """Вызывает AI agent через A2A API для анализа"""
        extractable_entity_types = [et for et in entity_types if et.prompt and et.extractable]
        variables = require_json_object(
            {
                **_networkle_llm_interface_language_vars(),
                "text": text,
                "prompt": prompt,
                "entity_types": [
                    {
                        "type": et.type_id,
                        "prompt": et.prompt or "",
                        "fields": _extract_entity_type_fields(et),
                    }
                    for et in extractable_entity_types
                ],
                "relationship_types": [
                    {"type": rt.type_id, "prompt": rt.prompt or ""}
                    for rt in relationship_types
                    if rt.prompt
                ],
            },
            "networkle.analyze.variables",
        )

        if known_entities:
            variables["known_entities"] = known_entities

        result_data = await self._call_networkle_a2a_skill(
            call_id="analyze",
            content=text,
            branch_id="analyze",
            variables=variables,
            deadline_seconds=float(get_networkle_settings().analysis_a2a_timeout_seconds),
        )
        if NOTE_ROOT_ENTITY_TYPE_ID not in result_data and "entities" not in result_data:
            raise ValueError("NetWorkle analyze A2A did not return a structured payload (note/entities)")
        normalized_result = self._normalize_analyze_result(result_data)
        self._validate_analyze_entity_descriptions(normalized_result)

        note_obj: AIExtractedEntity | None = None
        note_data = normalized_result.get(NOTE_ROOT_ENTITY_TYPE_ID)
        note_payload = _as_json_object(note_data)
        if note_payload is not None:
            note_obj = AIExtractedEntity.model_validate(
                self._normalize_entity_payload(note_payload)
            )

        entities_data = normalized_result.get("entities")
        if not isinstance(entities_data, list):
            entities_data = []
        entity_list: list[AIExtractedEntity] = []
        note_family_type_ids = await self._collect_note_family_type_ids(
            namespace,
            entity_types=entity_types,
        )
        note_family_lc = {str(t).lower() for t in note_family_type_ids}
        for i, raw_ent in enumerate(entities_data):
            ent_payload = _as_json_object(raw_ent)
            if ent_payload is None:
                raise ValueError(f"entities[{i}] must be an object")
            parsed = AIExtractedEntity.model_validate(self._normalize_entity_payload(ent_payload))
            if parsed.entity_type.lower() in note_family_lc:
                logger.warning(
                    "networkle.analyze.note_family_entity_skipped",
                    entity_type=parsed.entity_type,
                    name=parsed.name,
                )
                continue
            entity_list.append(parsed)

        rels_data = normalized_result.get("relationships")
        if not isinstance(rels_data, list):
            rels_data = []
        rel_extracted: list[AIAnalyzeRelationshipExtracted] = []
        for i, raw_rel in enumerate(rels_data):
            rel_payload = _as_json_object(raw_rel)
            if rel_payload is None:
                raise ValueError(f"relationships[{i}] must be an object")
            rel_extracted.append(AIAnalyzeRelationshipExtracted.model_validate(rel_payload))

        attachment_summaries: list[JsonObject] = []
        summaries_data = normalized_result.get("attachment_summaries")
        if isinstance(summaries_data, list):
            for raw_item in summaries_data:
                item = _as_json_object(raw_item)
                if item is None:
                    continue
                filename = item.get("filename")
                summary = item.get("summary")
                if filename and summary:
                    attachment_summaries.append(
                        {
                            "filename": str(filename),
                            "summary": str(summary),
                        }
                    )

        return _AnalyzePipelineState(
            note=note_obj,
            entities=entity_list,
            relationships_extracted=rel_extracted,
            attachment_summaries=attachment_summaries,
        )

    def _normalize_entity_payload(self, payload: JsonObject) -> JsonObject:
        """Приводит entity payload к ожидаемому контракту NetWorkle."""
        normalized = dict(payload)
        if "entity_type" not in normalized and "type" in normalized:
            normalized["entity_type"] = normalized["type"]
        return normalized

    def _normalize_analyze_result(self, result_data: JsonObject) -> JsonObject:
        """Нормализует ответ analyze от flows перед Pydantic-валидацией."""
        normalized = dict(result_data)

        nested = normalized.get("structured_output")
        nested_obj = _as_json_object(nested)
        if nested_obj is not None:
            for key in (
                NOTE_ROOT_ENTITY_TYPE_ID,
                "entities",
                "relationships",
                "metadata",
                "attachment_summaries",
            ):
                if key in nested_obj:
                    normalized[key] = nested_obj[key]

        note_data = normalized.get(NOTE_ROOT_ENTITY_TYPE_ID)
        note_obj = _as_json_object(note_data)
        if note_obj is not None:
            normalized[NOTE_ROOT_ENTITY_TYPE_ID] = self._normalize_entity_payload(note_obj)

        entities_data = normalized.get("entities")
        if isinstance(entities_data, list):
            normalized_entities: list[JsonValue] = []
            for entity in entities_data:
                entity_obj = _as_json_object(entity)
                normalized_entities.append(
                    self._normalize_entity_payload(entity_obj)
                    if entity_obj is not None
                    else require_json_value(entity, "analysis.entities[]")
                )
            normalized["entities"] = normalized_entities

        return normalized

    def _validate_analyze_entity_descriptions(self, normalized: JsonObject) -> None:
        """Ответ analyze должен содержать непустые описания для note (если не null) и каждой entity."""
        min_len = _ANALYZE_ENTITY_DESCRIPTION_MIN_LEN
        note_data = normalized.get(NOTE_ROOT_ENTITY_TYPE_ID)
        note_obj = _as_json_object(note_data)
        if note_obj is not None:
            desc = note_obj.get("description")
            if not isinstance(desc, str) or len(desc.strip()) < min_len:
                raise ValueError(
                    f"Field {NOTE_ROOT_ENTITY_TYPE_ID}.description is required and must contain at least {min_len} non-whitespace characters"
                )
        entities_data = normalized.get("entities")
        if not isinstance(entities_data, list):
            return
        for i, raw_ent in enumerate(entities_data):
            ent = _as_json_object(raw_ent)
            if ent is None:
                raise ValueError(f"entities[{i}] must be an object")
            desc = ent.get("description")
            if not isinstance(desc, str) or len(desc.strip()) < min_len:
                raise ValueError(
                    f"Field entities[{i}].description is required and must contain at least {min_len} non-whitespace characters"
                )

    @staticmethod
    def _looks_like_structured_a2a_payload(payload: JsonObject) -> bool:
        return any(key in payload for key in _A2A_STRUCTURED_DATA_KEYS)

    @staticmethod
    def _is_flow_runtime_telemetry_payload(payload: JsonObject) -> bool:
        event = payload.get("event")
        if not isinstance(event, str) or not event.strip():
            return False
        if EntityService._looks_like_structured_a2a_payload(payload):
            return False
        return event.startswith("node_") or event.startswith("edge_")

    def _payloads_from_a2a_data_part(self, data: JsonObject) -> list[JsonObject]:
        payloads: list[JsonObject] = []
        if "res" in data:
            raw_res = data["res"]
            raw_res_obj = _as_json_object(raw_res)
            if raw_res_obj is not None:
                payloads.append(raw_res_obj)
            elif isinstance(raw_res, str) and raw_res.strip():
                extracted = self._extract_json_from_text(raw_res)
                if extracted:
                    payloads.append(extracted)
        if self._looks_like_structured_a2a_payload(data):
            payloads.append(data)
        content = data.get("content")
        if isinstance(content, str) and content.strip():
            extracted = self._extract_json_from_text(content)
            if extracted:
                payloads.append(extracted)
        else:
            content_obj = _as_json_object(content)
            if content_obj is not None:
                payloads.append(content_obj)
        return payloads

    def _extract_data_from_a2a_task(self, task: JsonObject) -> JsonObject:
        """Результат текущего хода из Task, общий для SendMessage и continuation."""
        parts = list(iter_artifact_parts_from_task_json(task))
        status = _as_json_object(task.get("status"))
        if status is not None:
            message = _as_json_object(status.get("message"))
            if message is not None:
                parts.extend(iter_json_parts(message.get("parts")))
        history = task.get("history")
        if isinstance(history, list):
            for message in reversed(history):
                if isinstance(message, dict) and message.get("role") == "ROLE_AGENT":
                    parts.extend(iter_json_parts(message.get("parts")))
                    break

        found: list[JsonObject] = []
        for part in parts:
            if part_json_has_data(part):
                data = _as_json_object(part.get("data"))
                if data is not None:
                    found.extend(self._payloads_from_a2a_data_part(data))
            elif part_json_has_text(part):
                text = part.get("text")
                if isinstance(text, str) and text.strip():
                    extracted = self._extract_json_from_text(text)
                    if extracted:
                        found.append(extracted)
        payloads = [
            payload for payload in found
            if payload and not self._is_flow_runtime_telemetry_payload(payload)
        ]
        for payload in payloads:
            if self._looks_like_structured_a2a_payload(payload):
                return payload
        return payloads[0] if payloads else {}

    async def _call_networkle_a2a_skill(
        self,
        *,
        call_id: str,
        content: str,
        branch_id: str,
        variables: JsonObject,
        deadline_seconds: float,
        extra_metadata: JsonObject | None = None,
    ) -> JsonObject:
        """Structured result_data NetWorkle-ветки flows без синхронного ожидания.

        Resolved payload обслуживается из pending-ряда по ``dedup_key`` (re-run
        задачи после webhook-resume); нет активной строки — ``submit_a2a_call``
        регистрирует pending + SendMessage с push config и поднимает
        ``A2ACallPending``. Ожидания/опроса нет никогда.
        """
        nonce = a2a_resume_nonce() or "run"
        dedup_key = f"networkle:{call_id}:{nonce}"
        row = await PlatformA2APendingCall.latest_by_dedup_key_created_at_desc("networkle", dedup_key)
        if row is not None:
            if row.result_payload is not None:
                return self._a2a_result_data_from_payload(row.result_payload)
            if row.status is PendingCallStatus.pending:
                raise A2ACallPending(row.a2a_task_id)
            raise A2AClientError(
                f"NetWorkle A2A call {call_id!r} ended without result (status={row.status})"
            )
        settings = get_settings()
        flows_base_url = settings.server.get_flows_service_url().rstrip("/")
        metadata: JsonObject = {"variables": variables}
        if extra_metadata:
            metadata.update(extra_metadata)
        row = await submit_a2a_call(
            a2a_client=self._a2a_client,
            service="networkle",
            company_id=self._get_company_id(),
            user_id=self._get_user_id(),
            base_url=f"{flows_base_url}/flows/api/v1/networkle",
            content=content,
            branch_id=branch_id,
            continuation=TASK_A2A_CALL_FINISHED,
            continuation_kwargs={},
            deadline_seconds=deadline_seconds,
            metadata=metadata,
            dedup_key=dedup_key,
        )
        raise A2ACallPending(row.a2a_task_id)

    def _a2a_result_data_from_payload(self, payload: JsonObject) -> JsonObject:
        status = payload.get("status")
        if status != "completed":
            error = payload.get("error")
            detail = error if isinstance(error, str) and error else "unknown"
            raise A2AClientError(f"NetWorkle A2A task ended with status {status!r}: {detail}")
        task = require_json_object(payload.get("task"), "a2a.payload.task")
        return self._extract_data_from_a2a_task(task)

    def _extract_json_from_text(self, text: str) -> JsonObject:
        """Извлекает JSON-объект из текста: markdown-блок, весь текст, срез между скобками."""
        json_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
        if json_match:
            parsed_block = _json_object_from_fragment(json_match.group(1).strip())
            if parsed_block is not None:
                return parsed_block

        stripped = text.strip()
        if stripped.startswith("{") or stripped.startswith("["):
            parsed_full = _json_object_from_fragment(stripped)
            if parsed_full is not None:
                return parsed_full

        if "{" in stripped:
            start = stripped.find("{")
            end = stripped.rfind("}")
            if start != -1 and end > start:
                parsed_slice = _json_object_from_fragment(stripped[start : end + 1])
                if parsed_slice is not None:
                    return parsed_slice

        return {}

    def _extract_summary_from_payload(self, payload: JsonValue) -> str | None:
        """Извлекает summary из вложенного payload A2A ответа."""
        payload_obj = _as_json_object(payload)
        if payload_obj is not None:
            summary_value = payload_obj.get("summary")
            if isinstance(summary_value, str) and summary_value.strip():
                return summary_value

            if "structured_output" in payload_obj:
                nested_summary = self._extract_summary_from_payload(
                    payload_obj["structured_output"]
                )
                if nested_summary is not None:
                    return nested_summary

            for nested_value in payload_obj.values():
                nested_summary = self._extract_summary_from_payload(nested_value)
                if nested_summary is not None:
                    return nested_summary
            return None

        if isinstance(payload, list):
            for item in payload:
                nested_summary = self._extract_summary_from_payload(item)
                if nested_summary is not None:
                    return nested_summary
            return None

        return None

    def _extract_string_list_from_payload(self, payload: JsonValue, key: str) -> list[str]:
        """Извлекает список строк по ключу из вложенного payload."""
        payload_obj = _as_json_object(payload)
        if payload_obj is not None:
            raw_value = payload_obj.get(key)
            if isinstance(raw_value, list):
                collected: list[str] = []
                for item in raw_value:
                    if isinstance(item, str):
                        normalized = item.strip()
                        if normalized:
                            collected.append(normalized)
                if collected:
                    return collected
            if "structured_output" in payload_obj:
                nested = self._extract_string_list_from_payload(
                    payload_obj["structured_output"], key
                )
                if nested:
                    return nested
            for nested_value in payload_obj.values():
                nested = self._extract_string_list_from_payload(nested_value, key)
                if nested:
                    return nested
            return []

        if isinstance(payload, list):
            for item in payload:
                nested = self._extract_string_list_from_payload(item, key)
                if nested:
                    return nested
            return []

        return []

    @staticmethod
    def _normalize_entity_name(entity_name: str) -> str | None:
        normalized = entity_name.strip()
        if not normalized:
            return None
        if normalized.startswith("@"):
            normalized = normalized[1:]
        normalized = normalized.strip(".,;:!?()[]{}\"'")
        if not normalized:
            return None
        return normalized

    def _extract_entities_from_text_mentions(self, text: str) -> list[str]:
        if not text:
            return []
        link_re: re.Pattern[str] = re.compile(r"\[(@?[^\]]+)\]\(entity:[^)]+\)", re.IGNORECASE)
        link_matches = link_re.findall(text)
        text_without_links = link_re.sub(" ", text)
        mention_re: re.Pattern[str] = re.compile(r"@([^\s,.;:!?(){}\[\]]+)")
        mention_matches = mention_re.findall(text_without_links)
        entities: list[str] = []
        seen: set[str] = set()
        mentions: list[str] = [*link_matches, *mention_matches]
        for mention in mentions:
            normalized = self._normalize_entity_name(mention)
            if normalized is None:
                continue
            key = normalized.lower()
            if key in seen:
                continue
            seen.add(key)
            entities.append(normalized)
        return entities

    _SUMMARY_ENTITY_TOKEN_SPLIT_RE: ClassVar[re.Pattern[str]] = re.compile(
        r"(\[@[^\]]+\]\(entity:[^)]+\))",
        re.IGNORECASE,
    )

    @staticmethod
    def _summary_link_entry_from_entity(entity: NetworkleEntity) -> JsonObject | None:
        entity_id = entity.entity_id.strip()
        name = entity.name.strip()
        if not entity_id or not name:
            return None
        entity_type = entity.entity_type
        if entity_type == NOTE_ROOT_ENTITY_TYPE_ID:
            return None
        entry: JsonObject = {
            "entity_id": entity_id,
            "name": name,
        }
        entry["entity_type"] = entity.entity_type
        if entity.entity_subtype:
            entry["entity_subtype"] = entity.entity_subtype
        entry["namespace"] = entity.namespace

        attrs = entity.attributes or {}
        aliases: list[str] = []
        raw_aliases = attrs.get("aliases")
        if isinstance(raw_aliases, list):
            for alias in raw_aliases:
                if isinstance(alias, str) and alias.strip() and alias.strip() != name:
                    aliases.append(alias.strip())
        if entity_type == "member":
            for key in ("first_name", "last_name"):
                value = attrs.get(key)
                if isinstance(value, str) and value.strip() and value.strip() != name:
                    aliases.append(value.strip())
        if aliases:
            entry["aliases"] = sorted(set(aliases), key=aliases.index)
        return entry

    @staticmethod
    def _summary_entity_links_payload(link_entries: list[JsonObject]) -> list[JsonObject]:
        out: list[JsonObject] = []
        seen: set[str] = set()
        for entry in link_entries:
            entity_id = entry.get("entity_id")
            name = entry.get("name")
            if not isinstance(entity_id, str) or not entity_id.strip():
                continue
            if not isinstance(name, str) or not name.strip():
                continue
            normalized_id = entity_id.strip()
            if normalized_id in seen:
                continue
            seen.add(normalized_id)
            payload: JsonObject = {
                "entity_id": normalized_id,
                "name": name.strip(),
            }
            for key in ("entity_type", "entity_subtype", "namespace"):
                value = entry.get(key)
                if isinstance(value, str) and value.strip():
                    payload[key] = value.strip()
            out.append(payload)
            if len(out) >= 32:
                break
        return out

    @staticmethod
    def _normalize_summary_entity_links(raw_links: JsonValue) -> list[JsonObject]:
        if not isinstance(raw_links, list):
            return []
        normalized: list[JsonObject] = []
        for raw_item in raw_links:
            item = _as_json_object(raw_item)
            if item is None:
                continue
            entity_id = item.get("entity_id")
            name = item.get("name")
            if not isinstance(entity_id, str) or not entity_id.strip():
                continue
            if not isinstance(name, str) or not name.strip():
                continue
            entry: JsonObject = {
                "entity_id": entity_id.strip(),
                "name": name.strip(),
            }
            for key in ("entity_type", "entity_subtype", "namespace"):
                value = item.get(key)
                if isinstance(value, str) and value.strip():
                    entry[key] = value.strip()
            normalized.append(entry)
        return EntityService._summary_entity_links_payload(normalized)

    async def _summary_link_entries_for_notes(self, notes: list[NetworkleEntity]) -> list[JsonObject]:
        note_ids = [note.entity_id for note in notes if note.entity_id.strip()]
        if not note_ids:
            return []

        entity_ids: list[str] = []
        seen_ids: set[str] = set()

        def append_entity_id(raw_id: str) -> None:
            entity_id = raw_id.strip()
            if not entity_id or entity_id in seen_ids or entity_id in note_ids:
                return
            seen_ids.add(entity_id)
            entity_ids.append(entity_id)

        relationships_by_note = await Relationship.incident_edges_by_entity_id(
            note_ids,
            relationship_types=list(_RESOLVED_NOTE_NEIGHBOR_REL_TYPES),
        )
        for note_id in note_ids:
            rels = relationships_by_note.get(note_id)
            if rels is None:
                continue
            for rel in rels:
                source_id = rel.source_entity_id
                target_id = rel.target_entity_id
                append_entity_id(target_id if source_id == note_id else source_id)

        for note in notes:
            desc = note.description
            if isinstance(desc, str):
                for entity_id in self.extract_linked_entity_ids_from_description(desc):
                    append_entity_id(entity_id)

        if not entity_ids:
            return []
        rows = await NetworkleEntity.list_by_ids_in_order(
            entity_ids,
            company_id=self._get_company_id(),
        )
        entries: list[JsonObject] = []
        for row in rows:
            entry = self._summary_link_entry_from_entity(row)
            if entry is not None:
                entries.append(entry)
        return entries

    def _enrich_summary_text_with_entity_links(
        self,
        summary_text: str,
        link_entries: list[JsonObject],
    ) -> str:
        if not summary_text:
            return summary_text
        entries: list[tuple[str, str, str]] = []
        seen: set[tuple[str, str]] = set()
        for entry in link_entries:
            entity_id = entry.get("entity_id")
            canonical_name = entry.get("name")
            if not isinstance(entity_id, str) or not entity_id.strip():
                continue
            if not isinstance(canonical_name, str) or not canonical_name.strip():
                continue
            canonical = canonical_name.strip()
            if any(ch in canonical for ch in "[]()"):
                continue
            raw_aliases = entry.get("aliases")
            aliases: list[JsonValue] = raw_aliases if isinstance(raw_aliases, list) else []
            names = [canonical, *aliases]
            for raw_name in names:
                if not isinstance(raw_name, str) or not raw_name.strip():
                    continue
                match_name = raw_name.strip()
                if match_name.startswith("@"):
                    match_name = match_name[1:].strip()
                if not match_name or any(ch in match_name for ch in "[]()"):
                    continue
                key = (entity_id.strip(), match_name.lower())
                if key in seen:
                    continue
                seen.add(key)
                entries.append((match_name, canonical, entity_id.strip()))

        entries.sort(key=lambda item: len(item[0]), reverse=True)
        text = summary_text
        for match_name, canonical_name, entity_id in entries:
            replacement = f"[@{canonical_name}](entity:{entity_id})"
            pattern = re.compile(
                rf"(?<!\w)@?{re.escape(match_name)}(?!\w)",
                re.IGNORECASE,
            )
            segments = self._SUMMARY_ENTITY_TOKEN_SPLIT_RE.split(text)
            for idx in range(0, len(segments), 2):
                segments[idx] = pattern.sub(replacement, segments[idx])
            text = "".join(segments)
        return text

    # Соответствует формату [@Name](entity:UUID) в description заметки
    _MENTION_TOKEN_RE: ClassVar[re.Pattern[str]] = re.compile(
        r"\[@[^\]]+\]\(entity:([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\)",
        re.IGNORECASE,
    )
    _EXISTING_TOKEN_SPLIT_RE: ClassVar[re.Pattern[str]] = re.compile(
        r"(\[@[^\]]+\]\(entity:[0-9a-f\-]+\))",
        re.IGNORECASE,
    )

    def extract_linked_entity_ids_from_description(self, text: str) -> list[str]:
        """Возвращает список entity_id из [@Name](entity:UUID) токенов в тексте."""
        if not text:
            return []
        seen: set[str] = set()
        result: list[str] = []
        for match in self._MENTION_TOKEN_RE.finditer(text):
            entity_id = match.group(1)
            if entity_id not in seen:
                seen.add(entity_id)
                result.append(entity_id)
        return result

    def _enrich_description_with_entity_mentions(
        self, description: str, entities: list[JsonObject]
    ) -> str:
        """
        Вставляет [@Name](entity:id) токены в plain-текст description.

        Работает только с exact match (регистронезависимо). Уже токенизированные
        упоминания не трогаются. Падежные формы не обрабатываются.
        Сортировка по убыванию длины имени предотвращает частичные замены
        (например «Ольга» не испортит «Ольга Ким»).

        Каждый entity может содержать поле aliases: list[str] — дополнительные строки
        для поиска; все они заменяются токеном с канонического именем entity.
        """
        # Строим плоский список (match_name, canonical_name, entity_id)
        entries: list[tuple[str, str, str]] = []
        for entity in entities:
            entity_id = entity.get("entity_id") or entity.get("id")
            name = entity.get("name")
            if not isinstance(entity_id, str) or not isinstance(name, str):
                continue
            name_stripped = name.strip()
            if not name_stripped:
                continue
            entries.append((name_stripped, name_stripped, entity_id))
            raw_aliases = entity.get("aliases")
            aliases: list[JsonValue] = raw_aliases if isinstance(raw_aliases, list) else []
            for alias in aliases:
                alias_stripped = alias.strip() if isinstance(alias, str) else ""
                if alias_stripped:
                    entries.append((alias_stripped, name_stripped, entity_id))

        # Длинные совпадения обрабатываем первыми
        entries.sort(key=lambda e: len(e[0]), reverse=True)

        text = description
        for match_name, canonical_name, entity_id in entries:
            replacement = f"[@{canonical_name}](entity:{entity_id})"
            name_re = re.compile(re.escape(match_name), re.IGNORECASE)
            # Разбиваем по уже существующим токенам: чётные индексы — обычный текст
            segments = self._EXISTING_TOKEN_SPLIT_RE.split(text)
            for i in range(0, len(segments), 2):
                segments[i] = name_re.sub(replacement, segments[i])
            text = "".join(segments)
        return text

    async def _sync_note_mention_links(
        self, note_id: str, entity_ids: list[str], namespace: str
    ) -> None:
        """Создаёт linked-связи для сущностей, упомянутых в тексте заметки через @-токены."""
        if not entity_ids:
            return
        company_id = self._get_company_id()
        now = utcnow()
        for entity_id in entity_ids:
            row = Relationship(
                relationship_id=str(uuid.uuid4()),
                source_entity_id=note_id,
                target_entity_id=entity_id,
                relationship_type="linked",
                namespace=namespace,
                weight=1.0,
                confidence=1.0,
                attributes={},
                company_id=company_id,
                created_at=now,
                updated_at=now,
            )
            _ = await Relationship.ensure_edge(row)

    async def sync_note_mentions_from_applied_entities(
        self, note_id: str, entity_ids: list[str]
    ) -> None:
        """
        После apply AI-анализа: создаёт mentions-связи от заметки ко всем найденным сущностям.
        AI не всегда включает эти связи в черновик — создаём принудительно для всех извлечённых.
        Сущность активной платформенной компании (platform_company_id) пропускается — не создаём шумную связь.
        """
        if not entity_ids:
            return
        note = await NetworkleEntity.get(note_id)
        if note is None:
            raise ValueError(f"Note not found: {note_id}")
        namespace = self._resolve_namespace_for_write(note.namespace)
        company_id = self._get_company_id()
        platform_company_entity_ids = await self._platform_company_entity_ids()
        now = utcnow()
        for entity_id in entity_ids:
            if entity_id == note_id:
                continue
            if entity_id in platform_company_entity_ids:
                continue
            row = Relationship(
                relationship_id=str(uuid.uuid4()),
                source_entity_id=note_id,
                target_entity_id=entity_id,
                relationship_type="mentions",
                namespace=namespace,
                weight=1.0,
                confidence=1.0,
                attributes={},
                company_id=company_id,
                created_at=now,
                updated_at=now,
            )
            _ = await Relationship.ensure_edge(row)

    async def enrich_note_description_with_mention_tokens(self, note_id: str) -> None:
        """
        После apply AI-анализа: вставляет [@Name](entity:id) токены в description
        для сущностей, связанных с заметкой через linked/mentions связи.
        """
        note = await NetworkleEntity.get(note_id)
        if note is None:
            raise ValueError(f"Note not found: {note_id}")
        if not note.description:
            return
        relationships = await Relationship.list_touching_in_company_unordered(
            note_id,
            note.company_id,
        )
        linked_target_ids = [
            r.target_entity_id
            for r in relationships
            if r.source_entity_id == note_id
            and r.relationship_type in ("linked", "mentions", NOTE_VOICE_RELATIONSHIP_TYPE)
        ]
        if not linked_target_ids:
            return
        entities: list[JsonObject] = []
        for entity_id in linked_target_ids:
            entity = await NetworkleEntity.get(entity_id)
            if not entity or not entity.name:
                continue
            entry: JsonObject = {"entity_id": entity_id, "name": entity.name}
            attrs = entity.attributes or {}
            aliases: list[str] = []

            # Псевдонимы, вручную заданные пользователем в атрибуте aliases
            raw_aliases = attrs.get("aliases")
            if isinstance(raw_aliases, list):
                for a in raw_aliases:
                    a_str = (a or "").strip() if isinstance(a, str) else ""
                    if a_str and a_str != entity.name:
                        aliases.append(a_str)

            # Для участников платформы дополнительно пробуем first_name и last_name
            if entity.entity_type == "member":
                raw_first = attrs.get("first_name")
                raw_last = attrs.get("last_name")
                first = raw_first.strip() if isinstance(raw_first, str) else ""
                last = raw_last.strip() if isinstance(raw_last, str) else ""
                if first and first != entity.name and first not in aliases:
                    aliases.append(first)
                if last and last != entity.name and last not in aliases:
                    aliases.append(last)

            if aliases:
                entry["aliases"] = aliases
            entities.append(entry)
        if not entities:
            return
        enriched = self._enrich_description_with_entity_mentions(note.description, entities)
        if enriched == note.description:
            return
        _ = await self.update_entity(note_id, {"description": enriched})

    def _extract_entities_from_notes(self, notes: list[NetworkleEntity]) -> list[str]:
        entities: list[str] = []
        seen: set[str] = set()

        def append_entity(raw_name: str) -> None:
            normalized = self._normalize_entity_name(raw_name)
            if normalized is None:
                return
            key = normalized.lower()
            if key in seen:
                return
            seen.add(key)
            entities.append(normalized)

        for note in notes:
            for tag in note.tags:
                append_entity(tag)

            for entity_name in self._extract_entities_from_text_mentions(note.name):
                append_entity(entity_name)

            if note.description is not None:
                for entity_name in self._extract_entities_from_text_mentions(note.description):
                    append_entity(entity_name)

            mentioned_entities = (note.attributes or {}).get("mentioned_entities")
            if isinstance(mentioned_entities, list):
                for entity_name in mentioned_entities:
                    if isinstance(entity_name, str):
                        append_entity(entity_name)

        return entities

    @staticmethod
    def _note_has_applied_ai_analysis(note: NetworkleEntity) -> bool:
        attrs = note.attributes or {}
        v = attrs.get("ai_analysis_applied_at")
        return isinstance(v, str) and bool(v.strip())

    def _note_to_summary_card(self, note: NetworkleEntity) -> JsonObject:
        attrs = note.attributes or {}
        snippet: str
        custom = attrs.get("ai_summary_snippet")
        if isinstance(custom, str) and custom.strip():
            snippet = custom.strip()
            if len(snippet) > _DAILY_SUMMARY_CARD_SNIPPET_MAX:
                snippet = snippet[:_DAILY_SUMMARY_CARD_SNIPPET_MAX]
        else:
            desc = note.description or ""
            snippet = desc[:_DAILY_SUMMARY_CARD_SNIPPET_MAX] if desc else ""

        return {
            "entity_id": note.entity_id,
            "name": note.name or "",
            "entity_subtype": note.entity_subtype or "",
            "snippet": snippet,
        }

    async def _call_summarize_chunk_skill(
        self,
        cards: list[JsonObject],
        date_str: str,
        namespace: str | None,
    ) -> JsonObject:
        company_id = self._get_company_id()
        variables: JsonObject = {
            **_networkle_llm_interface_language_vars(),
            "notes_json": json.dumps(cards, ensure_ascii=False),
            "date": date_str,
            "namespace": self._normalize_namespace(namespace),
        }
        return await self._call_networkle_a2a_skill(
            call_id=(f"summarize_chunk:{date_str}:" + _a2a_call_id_fragment(cards)),
            content="Daily summary: chunk",
            branch_id="summarize_chunk",
            variables=variables,
            deadline_seconds=float(get_networkle_settings().analysis_a2a_timeout_seconds),
            extra_metadata={"company_id": company_id},
        )

    async def _call_summarize_merge_skill(
        self,
        partial_payloads: list[JsonObject],
        date_str: str,
        namespace: str | None,
    ) -> JsonObject:
        company_id = self._get_company_id()
        variables: JsonObject = {
            **_networkle_llm_interface_language_vars(),
            "partials_json": json.dumps(partial_payloads, ensure_ascii=False),
            "date": date_str,
            "namespace": self._normalize_namespace(namespace),
        }
        return await self._call_networkle_a2a_skill(
            call_id=(f"summarize_merge:{date_str}:" + _a2a_call_id_fragment(partial_payloads)),
            content="Daily summary: merge partials",
            branch_id="summarize_merge",
            variables=variables,
            deadline_seconds=float(get_networkle_settings().analysis_a2a_timeout_seconds),
            extra_metadata={"company_id": company_id},
        )

    async def _call_period_summarize_merge_skill(
        self,
        partial_payloads: list[JsonObject],
        date_from: str,
        date_to: str,
        namespace: str | None,
    ) -> JsonObject:
        company_id = self._get_company_id()
        variables: JsonObject = {
            **_networkle_llm_interface_language_vars(),
            "partials_json": json.dumps(partial_payloads, ensure_ascii=False),
            "date_from": date_from,
            "date_to": date_to,
            "namespace": self._normalize_namespace(namespace),
        }
        return await self._call_networkle_a2a_skill(
            call_id=(
                f"period_summarize_merge:{date_from}:{date_to}:"
                + _a2a_call_id_fragment(partial_payloads)
            ),
            content="Period summary: merge daily summaries",
            branch_id="period_summarize_merge",
            variables=variables,
            deadline_seconds=float(get_networkle_settings().analysis_a2a_timeout_seconds),
            extra_metadata={"company_id": company_id},
        )

    async def call_summarize_attachment(self, text: str, filename: str) -> str:
        """Суммаризировать текст вложения до компактного резюме через NetWorkle flows skill.

        Длинный текст режется на чанки в пределах контекстного окна локального LLM (~32k токенов),
        каждый чанк суммарируется отдельно; при необходимости выполняется финальное слияние резюме.
        """
        safe_text = truncate_attachment_text_for_note(text)
        chunks = split_text_into_summarize_chunks(safe_text, ATTACHMENT_SUMMARIZE_CHUNK_MAX_CHARS)
        if not chunks:
            return ""

        partials: list[str] = []
        total = len(chunks)
        for i, chunk in enumerate(chunks):
            chunk_label = filename if total == 1 else f"{filename} (фрагмент {i + 1}/{total})"
            partials.append(await self._summarize_attachment_fragment(chunk, chunk_label))

        merged = "\n\n---\n\n".join(s.strip() for s in partials if s.strip())
        merged = merged.strip()
        if not merged:
            raise ValueError("Attachment summarization returned no text for any chunk")
        if len(merged) <= ATTACHMENT_SUMMARIZE_MERGE_PASS_THRESHOLD_CHARS:
            return merged
        return await self._summarize_attachment_fragment(
            merged,
            f"{filename} (объединённое резюме фрагментов)",
        )

    async def _summarize_attachment_fragment(self, text: str, filename: str) -> str:
        company_id = self._get_company_id()
        variables: JsonObject = {
            **_networkle_llm_interface_language_vars(),
            "text": text,
            "filename": filename,
        }
        data = await self._call_networkle_a2a_skill(
            call_id=(f"summarize_attachment:{filename}:" + _a2a_call_id_fragment(text)),
            content="Summarize attachment",
            branch_id="summarize_attachment",
            variables=variables,
            deadline_seconds=float(get_networkle_settings().analysis_a2a_timeout_seconds),
            extra_metadata={"company_id": company_id},
        )
        summary = data.get("summary", "")
        if not isinstance(summary, str):
            raise ValueError(
                f"summarize_attachment returned an invalid summary type: {type(summary)}"
            )
        return summary

    async def _persist_daily_summary_state(
        self,
        *,
        company_id: str,
        date_str: str,
        namespace: str | None,
        state: JsonObject,
    ) -> None:
        await self._daily_summary_cache_service.set_state(
            company_id=company_id,
            namespace=namespace,
            date_str=date_str,
            state=state,
        )
        await self._daily_summary_artifact_service.put_daily_payload(
            company_id=company_id,
            namespace=namespace,
            date_str=date_str,
            payload=state,
        )
        await broadcast_networkle_daily_summary_updated(
            company_id=company_id,
            namespace=namespace,
            date_str=date_str,
            state=state,
            authz=self._authz,
        )

    async def _materialize_empty_daily_summary(
        self,
        date_str: str,
        namespace: str | None,
        *,
        company_id: str,
    ) -> JsonObject:
        summary_core = await self.compute_daily_summary(date_str=date_str, namespace=namespace)
        state: JsonObject = {
            **summary_core,
            "revalidating": False,
            "stale": False,
            "generated_at": utcnow_iso(),
        }
        await self._daily_summary_cache_service.clear_revalidating(
            company_id=company_id,
            namespace=namespace,
            date_str=date_str,
        )
        await self._persist_daily_summary_state(
            company_id=company_id,
            date_str=date_str,
            namespace=namespace,
            state=state,
        )
        return state

    async def _try_hydrate_daily_from_s3(
        self,
        *,
        company_id: str,
        date_str: str,
        namespace: str | None,
        current_version: JsonObject,
    ) -> JsonObject | None:
        payload = await self._daily_summary_artifact_service.get_daily_payload(
            company_id=company_id,
            namespace=namespace,
            date_str=date_str,
        )
        if payload is None:
            return None
        cached_v = payload.get("source_version")
        if _canonical_json(cached_v) != _canonical_json(current_version):
            return None
        await self._daily_summary_cache_service.set_state(
            company_id=company_id,
            namespace=namespace,
            date_str=date_str,
            state=payload,
        )
        return payload

    async def _collect_period_days_bundle(
        self,
        date_from: str,
        date_to: str,
        namespace: str | None,
    ) -> JsonObject:
        days = _iter_iso_dates_inclusive(date_from, date_to)
        day_entries: list[JsonObject] = []
        for d in days:
            _, ver = await self._collect_notes_and_source_version(
                date_str=d,
                namespace=namespace,
            )
            day_entries.append({"date": d, "source_version": ver})
        return {"days": day_entries}

    async def compute_daily_summary(
        self,
        date_str: str,
        namespace: str | None = None,
    ) -> JsonObject:
        """Синхронно вычисляет summary для даты и namespace (map-reduce по чанкам заметок с AI)."""
        _ = parse_calendar_day(date_str)

        notes, source_version = await self._collect_notes_and_source_version(
            date_str=date_str,
            namespace=namespace,
        )

        if not notes:
            return {
                "date": date_str,
                "namespace": self._normalize_namespace(namespace),
                "summary": f"За {date_str} заметок не найдено.",
                "entities": [],
                "entity_links": [],
                "entities_count": 0,
                "source_version": source_version,
            }

        analyzed_notes = [n for n in notes if self._note_has_applied_ai_analysis(n)]
        if not analyzed_notes:
            return {
                "date": date_str,
                "namespace": self._normalize_namespace(namespace),
                "summary": (
                    f"За {date_str} нет заметок с применённым AI-анализом "
                    f"(ожидается поле ai_analysis_applied_at после подтверждения черновика)."
                ),
                "entities": [],
                "entity_links": [],
                "entities_count": len(notes),
                "source_version": source_version,
            }

        networkle_settings = get_networkle_settings()
        chunk_sz = networkle_settings.daily_summary_chunk_size
        max_conc = networkle_settings.daily_summary_map_reduce_max_concurrent
        cards = [self._note_to_summary_card(n) for n in analyzed_notes]
        input_entities = self._extract_entities_from_notes(analyzed_notes)
        summary_link_entries = await self._summary_link_entries_for_notes(analyzed_notes)

        async def map_batch(batch: list[JsonObject]) -> JsonObject:
            return await self._call_summarize_chunk_skill(batch, date_str, namespace)

        async def merge_batch(partials: list[JsonObject]) -> JsonObject:
            return await self._call_summarize_merge_skill(partials, date_str, namespace)

        structured = await map_reduce_tree(
            cards,
            chunk_size=chunk_sz,
            map_batch=map_batch,
            merge_batch=merge_batch,
            max_concurrent=max_conc,
        )

        summary_text = self._extract_summary_from_payload(structured)
        if summary_text is None:
            s = structured.get("summary")
            summary_text = s if isinstance(s, str) else None
        if summary_text is None or not summary_text.strip():
            raise ValueError("daily summary skill returned empty summary")
        summary_text = self._enrich_summary_text_with_entity_links(
            summary_text,
            summary_link_entries,
        )
        summary_entities = self._extract_string_list_from_payload(structured, "entities")
        if not summary_entities:
            summary_entities = self._extract_string_list_from_payload(structured, "entities")
        if not summary_entities:
            summary_entities = self._extract_entities_from_text_mentions(summary_text)
        if not summary_entities:
            summary_entities = input_entities

        return {
            "date": date_str,
            "namespace": self._normalize_namespace(namespace),
            "summary": summary_text,
            "entities": summary_entities[:8],
            "entity_links": self._summary_entity_links_payload(summary_link_entries),
            "entities_count": len(notes),
            "source_version": source_version,
        }

    async def rebuild_daily_summary(
        self,
        date_str: str,
        namespace: str | None = None,
    ) -> JsonObject:
        """Пересчитывает и сохраняет daily summary в Redis state."""
        company_id = self._get_company_id()
        lock_acquired = await self._daily_summary_cache_service.acquire_rebuild_lock(
            company_id=company_id,
            namespace=namespace,
            date_str=date_str,
        )
        if not lock_acquired:
            state = await self._daily_summary_cache_service.get_state(
                company_id=company_id,
                namespace=namespace,
                date_str=date_str,
            )
            if state is None:
                return {
                    "date": date_str,
                    "namespace": self._normalize_namespace(namespace),
                    "summary": "",
                    "entities": [],
                    "entities_count": 0,
                    "revalidating": True,
                    "generated_at": None,
                    "source_version": {
                        "notes_count": 0,
                        "max_updated_at": None,
                    },
                    "stale": True,
                }
            if not isinstance(state.get("entities"), list):
                state["entities"] = []
            state["revalidating"] = True
            state["stale"] = True
            return state
        try:
            summary = await self.compute_daily_summary(date_str=date_str, namespace=namespace)
            state = {
                **summary,
                "revalidating": False,
                "stale": False,
                "generated_at": utcnow_iso(),
            }
            await self._persist_daily_summary_state(
                company_id=company_id,
                date_str=date_str,
                namespace=namespace,
                state=state,
            )
            await self._daily_summary_cache_service.clear_revalidating(
                company_id=company_id,
                namespace=namespace,
                date_str=date_str,
            )
            return state
        except Exception:
            await self._daily_summary_cache_service.clear_revalidating(
                company_id=company_id,
                namespace=namespace,
                date_str=date_str,
            )
            raise
        finally:
            await self._daily_summary_cache_service.release_rebuild_lock(
                company_id=company_id,
                namespace=namespace,
                date_str=date_str,
            )

    async def enqueue_daily_summary_rebuild(
        self,
        date_str: str,
        namespace: str | None = None,
    ) -> bool:
        """Ставит задачу пересчета summary, если она ещё не в процессе."""
        company_id = self._get_company_id()
        notes_empty_check, _ = await self._collect_notes_and_source_version(
            date_str=date_str,
            namespace=namespace,
        )
        if len(notes_empty_check) == 0:
            _ = await self._materialize_empty_daily_summary(
                date_str=date_str,
                namespace=namespace,
                company_id=company_id,
            )
            return True

        became_revalidating = await self._daily_summary_cache_service.set_revalidating(
            company_id=company_id,
            namespace=namespace,
            date_str=date_str,
        )
        if not became_revalidating:
            return False

        context = get_context()
        if not context:
            raise ValueError("No context to enqueue rebuild_daily_summary")

        user_id = self._get_user_id()
        normalized_namespace = self._normalize_namespace(namespace)
        task_namespace = normalized_namespace or SUMMARY_ALL_NAMESPACES_TASK_KEY
        task_row = NetworkleTask(
            task_id=str(uuid.uuid4()),
            task_type="daily_summary",
            status="running",
            stage="summarizing_day",
            progress_pct=10,
            company_id=company_id,
            namespace=task_namespace,
            user_id=user_id,
            started_at=utcnow(),
            payload={"date_str": date_str, "reason": "event"},
        )
        created_task = await NetworkleTask.create(task_row)
        task_id = created_task.task_id

        _ = await enqueue(
            NETWORKLE_REBUILD_DAILY_SUMMARY,
            company_id=company_id,
            date_str=date_str,
            namespace=normalized_namespace,
            reason="event",
            auth_token=context.auth_token,
            user_id=user_id,
            task_id=task_id,
            background_kind="networkle_summary",
            extra_labels=mock_llm_side_effect_enqueue_labels(MOCK_LLM_SIDE_EFFECT_NETWORKLE_SUMMARY),
        )
        return True

    @staticmethod
    def _normalize_summary_entity_list(cached_entities: JsonValue) -> list[str]:
        normalized_entities: list[str] = []
        if isinstance(cached_entities, list):
            for entity_name in cached_entities:
                if isinstance(entity_name, str):
                    normalized = entity_name.strip()
                    if normalized:
                        normalized_entities.append(normalized)
        return normalized_entities

    async def get_daily_summary_cached(
        self,
        date_str: str,
        namespace: str | None = None,
        force_rebuild: bool = False,
    ) -> JsonObject:
        """Возвращает summary по SWR: stale-while-revalidate."""
        company_id = self._get_company_id()
        _ = parse_calendar_day(date_str)

        notes, current_version = await self._collect_notes_and_source_version(
            date_str=date_str,
            namespace=namespace,
        )

        if len(notes) == 0:
            cached_state = await self._daily_summary_cache_service.get_state(
                company_id=company_id,
                namespace=namespace,
                date_str=date_str,
            )
            if (
                not force_rebuild
                and cached_state is not None
                and "entity_links" in cached_state
                and _canonical_json(cached_state.get("source_version"))
                == _canonical_json(current_version)
            ):
                normalized_entities = self._normalize_summary_entity_list(
                    cached_state.get("entities")
                )
                normalized_links = self._normalize_summary_entity_links(
                    cached_state.get("entity_links")
                )
                return {
                    **cached_state,
                    "entities": normalized_entities,
                    "entity_links": normalized_links,
                    "source_version": current_version,
                    "revalidating": False,
                    "stale": False,
                }
            fresh = await self._materialize_empty_daily_summary(
                date_str=date_str,
                namespace=namespace,
                company_id=company_id,
            )
            normalized_entities = self._normalize_summary_entity_list(fresh.get("entities"))
            normalized_links = self._normalize_summary_entity_links(fresh.get("entity_links"))
            return {
                **fresh,
                "entities": normalized_entities,
                "entity_links": normalized_links,
                "source_version": current_version,
                "revalidating": False,
                "stale": False,
            }

        cached_state = await self._daily_summary_cache_service.get_state(
            company_id=company_id,
            namespace=namespace,
            date_str=date_str,
        )
        if cached_state is None:
            hydrated = await self._try_hydrate_daily_from_s3(
                company_id=company_id,
                date_str=date_str,
                namespace=namespace,
                current_version=current_version,
            )
            if hydrated is not None:
                cached_state = hydrated

        is_revalidating = await self._daily_summary_cache_service.is_revalidating(
            company_id=company_id,
            namespace=namespace,
            date_str=date_str,
        )

        if force_rebuild and not is_revalidating:
            _ = await self.enqueue_daily_summary_rebuild(date_str=date_str, namespace=namespace)
            is_revalidating = True

        if cached_state is None:
            if not is_revalidating:
                _ = await self.enqueue_daily_summary_rebuild(date_str=date_str, namespace=namespace)
            return {
                "date": date_str,
                "namespace": self._normalize_namespace(namespace),
                "summary": "",
                "entities": [],
                "entity_links": [],
                "entities_count": 0,
                "generated_at": None,
                "source_version": current_version,
                "revalidating": True,
                "stale": True,
            }

        cached_version = cached_state.get("source_version")
        cached_stale = cached_state.get("stale") is True
        cached_schema_stale = "entity_links" not in cached_state
        is_stale = (
            _canonical_json(cached_version) != _canonical_json(current_version)
            or cached_schema_stale
        )
        normalized_entities = self._normalize_summary_entity_list(cached_state.get("entities"))
        normalized_links = self._normalize_summary_entity_links(cached_state.get("entity_links"))

        if is_stale and not is_revalidating:
            _ = await self.enqueue_daily_summary_rebuild(date_str=date_str, namespace=namespace)
            is_revalidating = True

        return {
            **cached_state,
            "entities": normalized_entities,
            "entity_links": normalized_links,
            "source_version": current_version if is_stale else cached_version,
            "revalidating": is_revalidating,
            "stale": is_stale or force_rebuild or cached_stale or is_revalidating,
        }

    async def _ensure_daily_payload_for_period(
        self,
        date_str: str,
        namespace: str | None,
        *,
        company_id: str,
    ) -> JsonObject:
        """Дневная сводка для merge периода: Redis/S3 или пересчёт."""
        notes, ver = await self._collect_notes_and_source_version(
            date_str=date_str,
            namespace=namespace,
        )
        if len(notes) == 0:
            empty_core = await self.compute_daily_summary(date_str=date_str, namespace=namespace)
            return {**empty_core, "generated_at": None}

        cached = await self._daily_summary_cache_service.get_state(
            company_id=company_id,
            namespace=namespace,
            date_str=date_str,
        )
        if (
            cached is not None
            and "entity_links" in cached
            and _canonical_json(cached.get("source_version")) == _canonical_json(ver)
        ):
            return cached

        hydrated = await self._try_hydrate_daily_from_s3(
            company_id=company_id,
            date_str=date_str,
            namespace=namespace,
            current_version=ver,
        )
        if hydrated is not None and "entity_links" in hydrated:
            return hydrated

        summary_core = await self.compute_daily_summary(date_str=date_str, namespace=namespace)
        state: JsonObject = {
            **summary_core,
            "revalidating": False,
            "stale": False,
            "generated_at": utcnow_iso(),
        }
        await self._persist_daily_summary_state(
            company_id=company_id,
            date_str=date_str,
            namespace=namespace,
            state=state,
        )
        return state

    async def compute_period_summary(
        self,
        date_from: str,
        date_to: str,
        namespace: str | None = None,
    ) -> JsonObject:
        """Сводка за диапазон: merge готовых дневных сводок (при необходимости досчитывает день)."""
        _ = parse_calendar_day(date_from)
        _ = parse_calendar_day(date_to)
        max_days = get_networkle_settings().period_summary_max_days
        date_from, date_to, _ = _clamp_period_dates_for_summary(date_from, date_to, max_days)
        days = _iter_iso_dates_inclusive(date_from, date_to)

        company_id = self._get_company_id()
        period_bundle = await self._collect_period_days_bundle(date_from, date_to, namespace)
        partials: list[JsonObject] = []
        period_link_entries: list[JsonObject] = []
        for d in days:
            day_payload = await self._ensure_daily_payload_for_period(
                d,
                namespace,
                company_id=company_id,
            )
            day_links = self._normalize_summary_entity_links(day_payload.get("entity_links"))
            period_link_entries.extend(day_links)
            partials.append(
                {
                    "date": d,
                    "summary": day_payload.get("summary", ""),
                    "entities": day_payload.get("entities", []),
                    "entity_links": day_links,
                }
            )

        structured = await self._call_period_summarize_merge_skill(
            partials,
            date_from,
            date_to,
            namespace,
        )
        summary_text = self._extract_summary_from_payload(structured)
        if summary_text is None:
            s = structured.get("summary")
            summary_text = s if isinstance(s, str) else None
        if summary_text is None or not summary_text.strip():
            raise ValueError("period summary skill returned empty summary")
        summary_text = self._enrich_summary_text_with_entity_links(
            summary_text,
            period_link_entries,
        )
        summary_entities = self._extract_string_list_from_payload(structured, "entities")
        if not summary_entities:
            summary_entities = self._extract_entities_from_text_mentions(summary_text)
        if not summary_entities:
            merged: list[str] = []
            for p in partials:
                raw_entities = p.get("entities")
                if not isinstance(raw_entities, list):
                    continue
                for name in raw_entities:
                    if isinstance(name, str) and name.strip() and name.strip() not in merged:
                        merged.append(name.strip())
            summary_entities = merged[:12]

        return {
            "date_from": date_from,
            "date_to": date_to,
            "namespace": self._normalize_namespace(namespace),
            "summary": summary_text,
            "entities": summary_entities[:12],
            "entity_links": self._summary_entity_links_payload(period_link_entries),
            "source_version": period_bundle,
            "generated_at": utcnow_iso(),
        }

    async def rebuild_period_summary(
        self,
        date_from: str,
        date_to: str,
        namespace: str | None = None,
    ) -> JsonObject:
        company_id = self._get_company_id()
        lock_ok = await self._daily_summary_cache_service.acquire_period_rebuild_lock(
            company_id=company_id,
            namespace=namespace,
            date_from=date_from,
            date_to=date_to,
        )
        if not lock_ok:
            existing = await self._daily_summary_cache_service.get_period_state(
                company_id=company_id,
                namespace=namespace,
                date_from=date_from,
                date_to=date_to,
            )
            if existing is None:
                return {
                    "date_from": date_from,
                    "date_to": date_to,
                    "namespace": self._normalize_namespace(namespace),
                    "summary": "",
                    "entities": [],
                    "revalidating": True,
                    "stale": True,
                    "source_version": await self._collect_period_days_bundle(
                        date_from, date_to, namespace
                    ),
                }
            existing["revalidating"] = True
            existing["stale"] = True
            return existing
        try:
            summary = await self.compute_period_summary(
                date_from=date_from,
                date_to=date_to,
                namespace=namespace,
            )
            state = {
                **summary,
                "revalidating": False,
                "stale": False,
            }
            await self._daily_summary_cache_service.set_period_state(
                company_id=company_id,
                namespace=namespace,
                date_from=date_from,
                date_to=date_to,
                state=state,
            )
            await self._daily_summary_artifact_service.put_period_payload(
                company_id=company_id,
                namespace=namespace,
                date_from=date_from,
                date_to=date_to,
                payload=state,
            )
            await self._daily_summary_cache_service.clear_period_revalidating(
                company_id=company_id,
                namespace=namespace,
                date_from=date_from,
                date_to=date_to,
            )
            await broadcast_networkle_period_summary_updated(
                company_id=company_id,
                namespace=namespace,
                date_from=date_from,
                date_to=date_to,
                state=state,
                authz=self._authz,
            )
            return state
        except Exception:
            await self._daily_summary_cache_service.clear_period_revalidating(
                company_id=company_id,
                namespace=namespace,
                date_from=date_from,
                date_to=date_to,
            )
            raise
        finally:
            await self._daily_summary_cache_service.release_period_rebuild_lock(
                company_id=company_id,
                namespace=namespace,
                date_from=date_from,
                date_to=date_to,
            )

    async def enqueue_period_summary_rebuild(
        self,
        date_from: str,
        date_to: str,
        namespace: str | None = None,
    ) -> bool:
        company_id = self._get_company_id()
        became = await self._daily_summary_cache_service.set_period_revalidating(
            company_id=company_id,
            namespace=namespace,
            date_from=date_from,
            date_to=date_to,
        )
        if not became:
            return False
        context = get_context()
        if not context:
            raise ValueError("No context to enqueue rebuild_period_summary")

        user_id = self._get_user_id()
        normalized_namespace = self._normalize_namespace(namespace)
        task_namespace = normalized_namespace or SUMMARY_ALL_NAMESPACES_TASK_KEY
        task_row = NetworkleTask(
            task_id=str(uuid.uuid4()),
            task_type="period_summary",
            status="running",
            stage="summarizing_day",
            progress_pct=10,
            company_id=company_id,
            namespace=task_namespace,
            user_id=user_id,
            started_at=utcnow(),
            payload={
                "date_from": date_from,
                "date_to": date_to,
                "reason": "event",
            },
        )
        created_task = await NetworkleTask.create(task_row)
        task_id = created_task.task_id

        _ = await enqueue(
            NETWORKLE_REBUILD_PERIOD_SUMMARY,
            company_id=company_id,
            date_from=date_from,
            date_to=date_to,
            namespace=normalized_namespace,
            reason="event",
            auth_token=context.auth_token,
            user_id=user_id,
            task_id=task_id,
            background_kind="networkle_summary",
            extra_labels=mock_llm_side_effect_enqueue_labels(MOCK_LLM_SIDE_EFFECT_NETWORKLE_SUMMARY),
        )
        return True

    async def _try_hydrate_period_from_s3(
        self,
        *,
        company_id: str,
        date_from: str,
        date_to: str,
        namespace: str | None,
        current_bundle: JsonObject,
    ) -> JsonObject | None:
        payload = await self._daily_summary_artifact_service.get_period_payload(
            company_id=company_id,
            namespace=namespace,
            date_from=date_from,
            date_to=date_to,
        )
        if payload is None:
            return None
        if _canonical_json(payload.get("source_version")) != _canonical_json(current_bundle):
            return None
        await self._daily_summary_cache_service.set_period_state(
            company_id=company_id,
            namespace=namespace,
            date_from=date_from,
            date_to=date_to,
            state=payload,
        )
        return payload

    async def get_period_summary_cached(
        self,
        date_from: str,
        date_to: str,
        namespace: str | None = None,
        force_rebuild: bool = False,
    ) -> JsonObject:
        requested_date_from = date_from
        requested_date_to = date_to
        _ = parse_calendar_day(requested_date_from)
        _ = parse_calendar_day(requested_date_to)
        max_days = get_networkle_settings().period_summary_max_days
        date_from, date_to, period_was_truncated = _clamp_period_dates_for_summary(
            requested_date_from, requested_date_to, max_days
        )
        requested_period_days = len(
            _iter_iso_dates_inclusive(requested_date_from, requested_date_to)
        )

        def _period_truncation_fields() -> JsonObject:
            fields: JsonObject = {"period_truncated": period_was_truncated}
            if period_was_truncated:
                fields["requested_date_from"] = requested_date_from
                fields["requested_date_to"] = requested_date_to
                fields["period_summary_max_days"] = max_days
                fields["requested_period_days"] = requested_period_days
            return fields

        company_id = self._get_company_id()
        current_bundle = await self._collect_period_days_bundle(date_from, date_to, namespace)

        cached_state = await self._daily_summary_cache_service.get_period_state(
            company_id=company_id,
            namespace=namespace,
            date_from=date_from,
            date_to=date_to,
        )
        if cached_state is None:
            hydrated = await self._try_hydrate_period_from_s3(
                company_id=company_id,
                date_from=date_from,
                date_to=date_to,
                namespace=namespace,
                current_bundle=current_bundle,
            )
            if hydrated is not None:
                cached_state = hydrated

        is_revalidating = await self._daily_summary_cache_service.is_period_revalidating(
            company_id=company_id,
            namespace=namespace,
            date_from=date_from,
            date_to=date_to,
        )

        if force_rebuild and not is_revalidating:
            _ = await self.enqueue_period_summary_rebuild(
                date_from=date_from,
                date_to=date_to,
                namespace=namespace,
            )
            is_revalidating = True

        if cached_state is None:
            if not is_revalidating:
                _ = await self.enqueue_period_summary_rebuild(
                    date_from=date_from,
                    date_to=date_to,
                    namespace=namespace,
                )
            return {
                "date_from": date_from,
                "date_to": date_to,
                "namespace": self._normalize_namespace(namespace),
                "summary": "",
                "entities": [],
                "entity_links": [],
                "generated_at": None,
                "source_version": current_bundle,
                "revalidating": True,
                "stale": True,
                **_period_truncation_fields(),
            }

        cached_version = cached_state.get("source_version")
        cached_stale = cached_state.get("stale") is True
        cached_schema_stale = "entity_links" not in cached_state
        is_stale = (
            _canonical_json(cached_version) != _canonical_json(current_bundle)
            or cached_schema_stale
        )
        normalized_entities = self._normalize_summary_entity_list(cached_state.get("entities"))
        normalized_links = self._normalize_summary_entity_links(cached_state.get("entity_links"))

        if is_stale and not is_revalidating:
            _ = await self.enqueue_period_summary_rebuild(
                date_from=date_from,
                date_to=date_to,
                namespace=namespace,
            )
            is_revalidating = True

        return {
            **cached_state,
            "entities": normalized_entities,
            "entity_links": normalized_links,
            "source_version": current_bundle if is_stale else cached_version,
            "revalidating": is_revalidating,
            "stale": is_stale or force_rebuild or cached_stale or is_revalidating,
            **_period_truncation_fields(),
        }

    async def get_entity_card(
        self,
        entity_id: str,
    ) -> JsonObject:
        """
        Получает полную карточку entity с контекстом:
        - Данные entity
        - Все relationships
        - Связанные entities
        - Attachments

        Аргументы:
            entity_id: ID entity
            company_id: ID компании

        Возвращает:
            Словарь с полной информацией о entity
        """

        entity = await NetworkleEntity.get(entity_id)
        if not entity:
            raise ValueError(f"Entity not found: {entity_id}")

        relationships = await Relationship.list_touching_in_company_unordered(
            entity_id,
            self._get_company_id(),
        )

        related_entity_ids: set[str] = set()
        for rel in relationships:
            if rel.source_entity_id == entity_id:
                related_entity_ids.add(rel.target_entity_id)
            else:
                related_entity_ids.add(rel.source_entity_id)

        related_entities = await NetworkleEntity.list_across_companies_by_ids(list(related_entity_ids))
        related_entities_payload = await self._related_entities_as_api_dicts(related_entities)

        attachments = await self._attachment_service.get_attachments(entity_id)

        entity_payload = await self._entity_as_api_dict(entity)

        return {
            "entity": entity_payload,
            "relationships": [
                {
                    "relationship_id": rel.relationship_id,
                    "company_id": rel.company_id,
                    "namespace": rel.namespace,
                    "source_entity_id": rel.source_entity_id,
                    "target_entity_id": rel.target_entity_id,
                    "relationship_type": rel.relationship_type,
                    "weight": rel.weight,
                    "confidence": rel.confidence,
                    "attributes": rel.attributes,
                    "created_at": format_instant(rel.created_at) if rel.created_at else None,
                    "updated_at": format_instant(rel.updated_at) if rel.updated_at else None,
                }
                for rel in relationships
            ],
            "related_entities": related_entities_payload,
            "attachments": attachments,
        }

    async def get_bulk_entity_cards(
        self,
        entity_ids: list[str],
    ) -> dict[str, JsonObject]:
        """
        Пакетная загрузка карточек для списка entity_id.

        Вместо N запросов делает:
          - 1 запрос за всеми сущностями
          - 1 запрос за всеми relationships
          - 1 запрос за всеми связанными сущностями
          - N параллельных запросов за attachments (по одному на entity)

        Возвращает:
            Словарь {entity_id: card_dict}; отсутствующие entity_id не включаются в результат.
        """
        if not entity_ids:
            return {}

        entities = await NetworkleEntity.list_across_companies_by_ids(entity_ids)
        entities_by_id = {e.entity_id: e for e in entities}

        relationships_by_entity = await Relationship.incident_edges_by_entity_id(entity_ids)

        all_related_ids: set[str] = set()
        for eid, rels in relationships_by_entity.items():
            for rel in rels:
                neighbor = (
                    rel.target_entity_id if rel.source_entity_id == eid else rel.source_entity_id
                )
                all_related_ids.add(neighbor)
        all_related_ids -= set(entity_ids)

        related_entities = (
            await NetworkleEntity.list_across_companies_by_ids(list(all_related_ids))
            if all_related_ids
            else []
        )
        related_payload_by_id: dict[str, JsonObject] = {}
        if related_entities:
            enriched_related = await self._related_entities_as_api_dicts(related_entities)
            for rd in enriched_related:
                eid = rd.get("entity_id")
                if isinstance(eid, str) and eid:
                    related_payload_by_id[eid] = rd

        attachments_list = await asyncio.gather(
            *[
                self._attachment_service.get_attachments(eid)
                for eid in entity_ids
                if eid in entities_by_id
            ]
        )
        existing_ids = [eid for eid in entity_ids if eid in entities_by_id]
        attachments_by_entity = dict(zip(existing_ids, attachments_list))

        center_entities = [entities_by_id[eid] for eid in entity_ids if eid in entities_by_id]
        center_payload_by_id: dict[str, JsonObject] = {}
        if center_entities:
            enriched_centers = await build_entity_responses_with_semantic_index(
                self._rag,
                center_entities,
                networkle_work_item_service=self._networkle_work_item_service,
            )
            for resp in enriched_centers:
                center_payload_by_id[resp.entity_id] = model_json_object(resp)

        result: dict[str, JsonObject] = {}
        for eid in entity_ids:
            entity = entities_by_id.get(eid)
            if not entity:
                continue
            rels = relationships_by_entity.get(eid, [])
            rel_neighbor_ids: set[str] = set()
            for rel in rels:
                neighbor = (
                    rel.target_entity_id if rel.source_entity_id == eid else rel.source_entity_id
                )
                rel_neighbor_ids.add(neighbor)
            result[eid] = {
                "entity": center_payload_by_id[eid],
                "relationships": [
                    {
                        "relationship_id": rel.relationship_id,
                        "company_id": rel.company_id,
                        "namespace": rel.namespace,
                        "source_entity_id": rel.source_entity_id,
                        "target_entity_id": rel.target_entity_id,
                        "relationship_type": rel.relationship_type,
                        "weight": rel.weight,
                        "confidence": rel.confidence,
                        "attributes": rel.attributes,
                        "created_at": format_instant(rel.created_at) if rel.created_at else None,
                        "updated_at": format_instant(rel.updated_at) if rel.updated_at else None,
                    }
                    for rel in rels
                ],
                "related_entities": [
                    related_payload_by_id[nid]
                    for nid in rel_neighbor_ids
                    if nid in related_payload_by_id
                ],
                "attachments": attachments_by_entity.get(eid, []),
            }
        return result

    async def _entity_as_api_dict(self, entity: NetworkleEntity) -> JsonObject:
        enriched = await build_entity_responses_with_semantic_index(
            self._rag,
            [entity],
            networkle_work_item_service=self._networkle_work_item_service,
        )
        if len(enriched) != 1:
            raise ValueError("_entity_as_api_dict: expected a single enriched entity")
        return model_json_object(enriched[0])

    async def _related_entities_as_api_dicts(self, entities: list[NetworkleEntity]) -> list[JsonObject]:
        if not entities:
            return []
        enriched = await build_entity_responses_with_semantic_index(
            self._rag,
            entities,
            networkle_work_item_service=self._networkle_work_item_service,
        )
        return [model_json_object(resp) for resp in enriched]

    @staticmethod
    def _entity_to_dict(entity: NetworkleEntity) -> JsonObject:
        """Конвертирует SQLAlchemy NetworkleEntity в dict."""
        return {
            "entity_id": entity.entity_id,
            "company_id": entity.company_id,
            "namespace": entity.namespace,
            "entity_type": entity.entity_type,
            "entity_subtype": entity.entity_subtype,
            "name": entity.name,
            "description": entity.description,
            "status": entity.status,
            "tags": entity.tags or [],
            "attributes": entity.attributes or {},
            "note_date": entity.note_date.isoformat() if entity.note_date else None,
            "attachment_ids": entity.attachment_ids or [],
            "user_id": entity.user_id,
            "source_entity_id": entity.source_entity_id,
            "source_company_id": entity.source_company_id,
            "relevance": entity.relevance,
            "created_at": format_instant(entity.created_at) if entity.created_at else None,
            "updated_at": format_instant(entity.updated_at) if entity.updated_at else None,
        }

    async def _deduplicate_entities(
        self,
        extracted_entities: list[AIExtractedEntity],
        namespace: str,
    ) -> list[DeduplicateResult]:
        """
        Проверяет каждую entity на дубликат.

        Логика:
        1. Семантический поиск по name + description (RAG-запросы параллельно)
        2. similarity > 0.95 -> точный дубликат, merge сразу
        3. similarity 0.7-0.95 -> вызов LLM для уточнения (батч deduplicate_batch при >=2 пар)
        4. similarity < 0.7 -> новая entity
        """
        if not extracted_entities:
            return []

        networkle_settings = get_networkle_settings()
        t_rag = time.perf_counter()
        rag_sem = asyncio.Semaphore(networkle_settings.dedup_rag_max_concurrent_searches)

        async def search_one(entity: AIExtractedEntity) -> list[tuple[NetworkleEntity, float]]:
            search_query = f"{entity.name} {entity.description or ''}"
            async with rag_sem:
                return await self.search_similar(
                    query=search_query,
                    entity_type=entity.entity_type,
                    namespace=namespace,
                    limit=networkle_settings.dedup_rag_search_limit,
                )

        scored_per_entity = await asyncio.gather(*[search_one(e) for e in extracted_entities])
        logger.info(
            "networkle.dedup.rag_ms",
            rag_ms=(time.perf_counter() - t_rag) * 1000,
            entities=len(extracted_entities),
        )

        results: list[DeduplicateResult | None] = [None] * len(extracted_entities)
        need_llm: list[tuple[int, AIExtractedEntity, NetworkleEntity, float]] = []

        for i, entity in enumerate(extracted_entities):
            scored_candidates = scored_per_entity[i]
            if not scored_candidates:
                results[i] = DeduplicateResult(
                    is_duplicate=False,
                    confidence=0.0,
                    reason="No candidates found",
                    action="create",
                )
                continue

            top_candidate, similarity = scored_candidates[0]

            if similarity > 0.95:
                merged_attrs = {**(top_candidate.attributes or {}), **(entity.attributes or {})}
                results[i] = DeduplicateResult(
                    is_duplicate=True,
                    confidence=similarity,
                    reason="High similarity match",
                    action="merge",
                    existing_entity_id=top_candidate.entity_id,
                    existing_entity_name=top_candidate.name,
                    merged_attributes=merged_attrs,
                    merged_description=self._merge_descriptions(
                        top_candidate.description, entity.description
                    ),
                )
            elif similarity >= 0.7:
                need_llm.append((i, entity, top_candidate, similarity))
            else:
                results[i] = DeduplicateResult(
                    is_duplicate=False,
                    confidence=similarity,
                    reason="Low similarity",
                    action="create",
                )

        t_llm = time.perf_counter()
        if need_llm:
            llm_by_index = await self._run_llm_deduplicate_round(need_llm)
            for list_idx, dedup_result in llm_by_index.items():
                results[list_idx] = dedup_result
        logger.info(
            "networkle.dedup.llm_ms", llm_ms=(time.perf_counter() - t_llm) * 1000, pairs=len(need_llm)
        )

        finalized: list[DeduplicateResult] = []
        for i, r in enumerate(results):
            if r is None:
                raise RuntimeError(f"dedup: missing result for entity index {i}")
            finalized.append(r)
        return finalized

    async def _run_llm_deduplicate_round(
        self,
        need_llm: list[tuple[int, AIExtractedEntity, NetworkleEntity, float]],
    ) -> dict[int, DeduplicateResult]:
        """Несколько пар: чанки по dedup_batch_max_pairs (не больше 5); run_chunked_map из core."""
        networkle_settings = get_networkle_settings()
        max_pairs = min(5, networkle_settings.dedup_batch_max_pairs_per_request)
        max_concurrent = networkle_settings.dedup_llm_max_concurrent_batch_requests

        async def run_chunk(
            chunk: list[tuple[int, AIExtractedEntity, NetworkleEntity, float]],
        ) -> dict[int, DeduplicateResult]:
            if len(chunk) == 1:
                list_idx, extracted, candidate, _sim = chunk[0]
                dr = await self._call_deduplicate_agent(extracted, candidate)
                return {list_idx: dr}
            return await self._call_deduplicate_batch_agent(chunk)

        chunk_results = await run_chunked_map(
            need_llm,
            max_pairs,
            run_chunk,
            max_concurrent=max_concurrent,
        )
        merged: dict[int, DeduplicateResult] = {}
        for part in chunk_results:
            merged.update(part)
        if len(merged) != len(need_llm):
            raise ValueError(f"dedup LLM: expected {len(need_llm)} decisions, got {len(merged)}")
        return merged

    def _merge_descriptions(self, existing: str | None, incoming: str | None) -> str:
        """Объединяет описания"""
        if not existing:
            return incoming or ""
        if not incoming:
            return existing
        if incoming.lower() in existing.lower():
            return existing
        return f"{existing}\n\n{incoming}"

    async def _call_deduplicate_agent(
        self, extracted: AIExtractedEntity, candidate: NetworkleEntity
    ) -> DeduplicateResult:
        """Вызывает агента со skill deduplicate для сравнения сущностей"""
        variables: JsonObject = {
            **_networkle_llm_interface_language_vars(),
            "extracted_entity": {
                "type": extracted.entity_type,
                "entity_subtype": extracted.entity_subtype,
                "name": extracted.name,
                "description": extracted.description,
                "attributes": extracted.attributes,
            },
            "candidate_entity": {
                "type": candidate.entity_type,
                "entity_subtype": candidate.entity_subtype,
                "name": candidate.name,
                "description": candidate.description,
                "attributes": candidate.attributes,
            },
        }

        result_data = await self._call_networkle_a2a_skill(
            call_id=(f"deduplicate:{extracted.name}:{candidate.entity_id}"),
            content=f"Compare: {extracted.name} vs {candidate.name}",
            branch_id="deduplicate",
            variables=variables,
            deadline_seconds=float(get_networkle_settings().analysis_a2a_timeout_seconds),
        )
        for _ in range(8):
            if "is_duplicate" in result_data or result_data.get("action"):
                break
            nested = result_data.get("structured_output")
            nested_obj = _as_json_object(nested)
            if nested_obj is not None:
                result_data = nested_obj
                continue
            break

        is_duplicate_raw = result_data.get("is_duplicate", False)
        is_duplicate = is_duplicate_raw if isinstance(is_duplicate_raw, bool) else False
        confidence_raw = result_data.get("confidence", 0.0)
        confidence = (
            float(confidence_raw)
            if isinstance(confidence_raw, (int, float)) and not isinstance(confidence_raw, bool)
            else 0.0
        )
        reason_raw = result_data.get("reason", "")
        reason = reason_raw if isinstance(reason_raw, str) else ""
        action_raw = result_data.get("action", "create")
        if action_raw not in ("merge", "create"):
            raise ValueError(f"deduplicate: action must be merge or create, got {action_raw!r}")
        merged_attributes = _as_json_object(result_data.get("merged_attributes"))
        merged_description_raw = result_data.get("merged_description")
        merged_description = (
            merged_description_raw if isinstance(merged_description_raw, str) else None
        )

        return DeduplicateResult(
            is_duplicate=is_duplicate,
            confidence=confidence,
            reason=reason,
            action=action_raw,
            existing_entity_id=candidate.entity_id if is_duplicate else None,
            existing_entity_name=candidate.name if is_duplicate else None,
            merged_attributes=merged_attributes,
            merged_description=merged_description,
        )

    @staticmethod
    def _normalize_deduplicate_batch_dict(result_data: JsonObject) -> JsonObject:
        """
        Приводит ответ skill deduplicate_batch к виду с ключом decisions: list у корня.

        Structured output и A2A могут дать вложенные structured_output или JSON-строку в decisions.
        """
        cur = result_data
        for _ in range(8):
            if "decisions" in cur:
                break
            nested = cur.get("structured_output")
            nested_obj = _as_json_object(nested)
            if nested_obj is not None:
                cur = nested_obj
                continue
            break

        if "decisions" not in cur:
            raise ValueError(
                "deduplicate_batch: missing decisions (check structured_output and A2A artifacts)"
            )

        decisions = cur["decisions"]
        if isinstance(decisions, str) and decisions.strip():
            try:
                parsed_decisions = parse_json_value(decisions, "decisions")
            except ValueError as e:
                raise ValueError("deduplicate_batch: decisions is an invalid JSON string") from e
            parsed_obj = _as_json_object(parsed_decisions)
            if parsed_obj is not None and "pair_index" in parsed_obj:
                parsed_decisions = [parsed_obj]
            elif not isinstance(parsed_decisions, list):
                raise ValueError("deduplicate_batch: after JSON parse, decisions must be an array")
            out = dict(cur)
            out["decisions"] = parsed_decisions
            cur = out

        decisions = cur["decisions"]
        decisions_obj = _as_json_object(decisions)
        if decisions_obj is not None and "pair_index" in decisions_obj:
            cur = {**cur, "decisions": [decisions_obj]}

        return cur

    async def _call_deduplicate_batch_agent(
        self,
        chunk: list[tuple[int, AIExtractedEntity, NetworkleEntity, float]],
    ) -> dict[int, DeduplicateResult]:
        """Один LLM-вызов для нескольких пар (извлечённая vs кандидат из RAG)."""
        pairs_for_prompt: list[JsonObject] = []
        for pair_index, (list_idx, extracted, candidate, similarity) in enumerate(chunk):
            pairs_for_prompt.append(
                {
                    "pair_index": pair_index,
                    "list_index": list_idx,
                    "vector_similarity": similarity,
                    "extracted_entity": {
                        "type": extracted.entity_type,
                        "entity_subtype": extracted.entity_subtype,
                        "name": extracted.name,
                        "description": extracted.description,
                        "attributes": extracted.attributes,
                    },
                    "candidate_entity": {
                        "type": candidate.entity_type,
                        "entity_subtype": candidate.entity_subtype,
                        "name": candidate.name,
                        "description": candidate.description,
                        "attributes": candidate.attributes,
                    },
                }
            )

        variables: JsonObject = {
            **_networkle_llm_interface_language_vars(),
            "pairs_json": json.dumps(pairs_for_prompt, ensure_ascii=False),
        }

        raw = await self._call_networkle_a2a_skill(
            call_id=("deduplicate_batch:" + _a2a_call_id_fragment(pairs_for_prompt)),
            content="Batch deduplicate entity pairs",
            branch_id="deduplicate_batch",
            variables=variables,
            deadline_seconds=float(get_networkle_settings().analysis_a2a_timeout_seconds),
        )
        result_data = self._normalize_deduplicate_batch_dict(raw)
        decisions_raw = result_data["decisions"]
        if not isinstance(decisions_raw, list):
            raise ValueError("deduplicate_batch: decisions must be an array")
        decisions = decisions_raw
        if len(decisions) != len(chunk):
            raise ValueError(
                f"deduplicate_batch: expected {len(chunk)} decisions items, got {len(decisions)}"
            )

        by_pair_index: dict[int, JsonObject] = {}
        for raw_dec in decisions:
            dec = _as_json_object(raw_dec)
            if dec is None:
                raise ValueError("deduplicate_batch: each decisions item must be an object")
            pi = dec.get("pair_index")
            if not isinstance(pi, int):
                raise ValueError("deduplicate_batch: pair_index is required and must be an integer")
            by_pair_index[pi] = dec

        out: dict[int, DeduplicateResult] = {}
        for pair_index in range(len(chunk)):
            dec = by_pair_index.get(pair_index)
            if dec is None:
                raise ValueError(f"deduplicate_batch: no decision for pair_index={pair_index}")
            list_idx, extracted, candidate, _sim = chunk[pair_index]
            is_dup_raw = dec.get("is_duplicate", False)
            is_dup = is_dup_raw if isinstance(is_dup_raw, bool) else False
            action_raw = dec.get("action", "create")
            if action_raw not in ("merge", "create"):
                raise ValueError(
                    f"deduplicate_batch: action must be merge or create, got {action_raw!r}"
                )
            confidence_raw = dec.get("confidence", 0.0)
            confidence = (
                float(confidence_raw)
                if isinstance(confidence_raw, (int, float)) and not isinstance(confidence_raw, bool)
                else 0.0
            )
            reason_raw = dec.get("reason", "")
            reason = reason_raw if isinstance(reason_raw, str) else ""
            merged_description_raw = dec.get("merged_description")
            merged_description = (
                merged_description_raw if isinstance(merged_description_raw, str) else None
            )
            out[list_idx] = DeduplicateResult(
                is_duplicate=is_dup,
                confidence=confidence,
                reason=reason,
                action=action_raw,
                existing_entity_id=candidate.entity_id if is_dup else None,
                existing_entity_name=candidate.name if is_dup else None,
                merged_attributes=_as_json_object(dec.get("merged_attributes")),
                merged_description=merged_description,
            )
        return out
