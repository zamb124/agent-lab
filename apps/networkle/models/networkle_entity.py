"""Сущность NetWorkle. Ответ списка и карточки — ``EntityResponse``: туда добавляются поля поиска и доступа."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from collections.abc import Set as AbstractSet
from datetime import date, datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index, execute_raw
from pydantic import PrivateAttr, computed_field

from core.context import require_active_company
from core.errors.boundary import PlatformConflictError
from core.files.checksum import compute_content_checksum_sha256
from core.i18n.service import t
from core.logging import get_logger
from core.models.platform_model import PlatformModel, instant_field
from core.pagination import CursorPage, decode_cursor, encode_cursor
from core.rag import BaseRAGProvider
from core.rag.models import RAGMetadata
from core.scopes.models import ScopeDimension
from core.scopes.stamping import artifact_scope_from_attributes, scope_stamp_attributes
from core.types import (
    JsonObject,
    JsonValue,
    parse_json_object,
    require_json_array,
    require_json_object,
)
from core.utils.time import parse_calendar_day, parse_instant, parse_utc_input, utcnow

logger = get_logger(__name__)

MEMORY_PASSAGE_HASH = "memory_passage_sha256"
MEMORY_FILE_EVIDENCE = "memory_file_evidence"

MEMORY_SOURCE_ATTRIBUTES = frozenset({MEMORY_FILE_EVIDENCE, MEMORY_PASSAGE_HASH})


RETAIN_KEY = "memory_retain_idempotency_key"
RETAIN_TASK = "memory_retain_task_id"
RETAIN_DIGEST = "memory_retain_digest"
RETAIN_ATTRIBUTES = frozenset({RETAIN_KEY, RETAIN_TASK, RETAIN_DIGEST})
_PRIVATE_ATTRIBUTES = MEMORY_SOURCE_ATTRIBUTES | RETAIN_ATTRIBUTES


def client_attributes(attributes: JsonObject) -> JsonObject:
    """Keep internal ingestion receipts and Documents references out of public records."""
    if _PRIVATE_ATTRIBUTES.isdisjoint(attributes):
        return attributes
    return {key: value for key, value in attributes.items() if key not in _PRIVATE_ATTRIBUTES}


_SKIP_SEARCH_ATTRIBUTE_KEYS = frozenset(
    {
        *_PRIVATE_ATTRIBUTES,
        "ai_analysis_draft",
        "ai_analysis_last_error",
        "ai_analysis_last_error_at",
        "ai_analysis_skipped_attachments",
    }
)


# Функциональные слова без содержательной нагрузки: в OR-запросе совпадение
# только по ним — ложное попадание («рецепт борща для лодки» ≠ «отчётность для инвесторов»).
_FTS_STOPWORDS: frozenset[str] = frozenset(
    {
        # русские предлоги, союзы, частицы
        "в", "на", "с", "по", "за", "из", "у", "о", "об", "от", "до", "для", "и", "а", "но", "или",
        "не", "ни", "же", "бы", "ли", "то", "это", "как", "что", "кто", "когда", "где", "куда",
        "во", "со", "к", "при", "про", "над", "под", "между", "через", "перед", "без", "ради",
        "мы", "вы", "они", "он", "она", "оно", "я", "ты", "его", "её", "их", "нас", "вас", "мне", "тебе",
        "the", "a", "an", "and", "or", "but", "in", "on", "at", "to", "for", "of", "with", "by",
        "is", "are", "was", "were", "be", "been", "it", "its", "this", "that", "these", "those",
    }
)


class NetworkleEntity(PlatformModel):
    """Строка ``networkle_entities``, алиас ``networkle``, ``__global_model__``.

    ``search_vector`` — generated ``tsvector`` и полем модели не является.
    """

    __database_alias__: ClassVar[str | None] = "networkle"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "networkle_entities"
        indexes: list[Index] = [
            Index(["company_id", "entity_type"]),
            Index(["company_id", "namespace", "entity_type"]),
            Index(["company_id", "status"]),
            Index(["company_id", "user_id"]),
            Index(["company_id", "namespace"]),
            Index(["tags"], method="gin"),
            Index(["note_date"]),
            Index(["company_id", "namespace", "entity_type", "occurred_start"], name="networkle_entities_memory_occurred_idx"),
        ]

    entity_id: str = DbField(db_pk=True, max_length=100)
    company_id: str = DbField(max_length=100)
    namespace: str = DbField(default="default", max_length=100)
    entity_type: str = DbField(max_length=100)
    name: str = DbField(max_length=500)
    user_id: str = DbField(max_length=100)
    created_at: datetime = instant_field(default_factory=utcnow)
    updated_at: datetime = instant_field(default_factory=utcnow)
    entity_subtype: str | None = DbField(default=None, max_length=100)
    description: str | None = DbField(default=None, db_type="TEXT")
    status: str = DbField(default="active", max_length=50)
    tags: list[str] = DbField(default_factory=list)
    attributes: JsonObject = DbField(default_factory=dict, db_type="JSONB")
    note_date: date | None = DbField(default=None)
    occurred_start: datetime | None = instant_field(default=None)
    occurred_end: datetime | None = instant_field(default=None)
    attachment_ids: list[str] = DbField(default_factory=list)
    attachment_import: JsonObject = DbField(default_factory=dict, db_type="JSONB", db_default="'{}'::jsonb")
    source_entity_id: str | None = DbField(default=None, max_length=100)
    source_company_id: str | None = DbField(default=None, max_length=100)
    relevance: float = DbField(
        default=1.0,
        description="Значение в БД; на ранжирование результатов поиска не влияет.",
    )
    _access_level: str = PrivateAttr(default="owner")

    @property
    def access_level(self) -> str:
        return self._access_level

    @access_level.setter
    def access_level(self, value: str) -> None:
        self._access_level = value

    @property
    def is_note(self) -> bool:
        return self.entity_type == "note"

    @computed_field
    @property
    def full_type(self) -> str:
        if self.entity_subtype is not None and self.entity_subtype != "":
            return f"{self.entity_type}:{self.entity_subtype}"
        return self.entity_type

    @classmethod
    async def memory_storage_bytes(cls, company_id: str, banks: list[str]) -> int:
        """Live bank text and attributes, excluding NetWorkle receipts, embeddings and indexes."""
        if not banks:
            return 0
        rows = await execute_raw(
            """
            SELECT COALESCE(SUM(
                octet_length(name) + octet_length(COALESCE(description,''))
                + octet_length((attributes - ARRAY(SELECT jsonb_array_elements_text($3::jsonb)))::text)
            ), 0)::bigint AS used
            FROM networkle_entities
            WHERE company_id = $1 AND namespace IN (SELECT jsonb_array_elements_text($2::jsonb))
            """,
            [company_id, json.dumps(banks), json.dumps(sorted(RETAIN_ATTRIBUTES))], using="networkle",
        )
        used = require_json_object(rows[0], "memory storage")["used"]
        if not isinstance(used, int):
            raise ValueError("Invalid memory storage result")
        return used

    @classmethod
    async def list_note_company_ids_since_by_company_id_asc(cls, since_date: date) -> list[str]:
        """company_id заметок с note_date не раньше since_date, по возрастанию company_id. Пустой company_id в строке — ValueError."""
        rows = await execute_raw(
            "SELECT DISTINCT company_id FROM networkle_entities WHERE entity_type = 'note' AND note_date IS NOT NULL AND note_date >= $1::date ORDER BY company_id",
            [since_date],
            using="networkle",
        )
        company_ids: list[str] = []
        for row in rows:
            parsed = require_json_object(row, "company_id")
            company_id = parsed.get("company_id")
            if not isinstance(company_id, str) or company_id == "":
                raise ValueError("company_id is required")
            company_ids.append(company_id)
        return company_ids

    @classmethod
    async def list_note_company_namespace_dates_since(
        cls,
        since_date: date,
        company_id: str,
    ) -> list[tuple[str, str, date]]:
        """Различные тройки (company_id, namespace, note_date) заметок компании с note_date не раньше since_date. Порядка нет."""
        rows = await execute_raw(
            "SELECT DISTINCT company_id, namespace, note_date FROM networkle_entities WHERE entity_type = 'note' AND note_date IS NOT NULL AND note_date >= $1::date AND company_id = $2",
            [since_date, company_id],
            using="networkle",
        )
        scopes: list[tuple[str, str, date]] = []
        for row in rows:
            parsed = require_json_object(row, "note_date")
            row_company_id = parsed.get("company_id")
            namespace = parsed.get("namespace")
            note_date = parse_calendar_day(parsed.get("note_date"))
            if not isinstance(row_company_id, str) or row_company_id == "":
                raise ValueError("company_id is required")
            if not isinstance(namespace, str) or namespace == "":
                raise ValueError("namespace is required")
            scopes.append((row_company_id, namespace, note_date))
        return scopes

    @classmethod
    async def ordered_by_created_at_asc(cls) -> list[Self]:
        """Все строки таблицы по возрастанию created_at, без limit и без фильтра компании."""
        return await cls.objects.order_by("created_at").all()

    @classmethod
    async def by_entity_id(
        cls,
        company_id: str,
        entity_id: str,
    ) -> Self | None:
        """Строка компании по entity_id. Нет строки — None. Пустые company_id и entity_id — ValueError."""
        if company_id == "":
            raise ValueError("company_id cannot be empty.")
        if entity_id == "":
            raise ValueError("entity_id cannot be empty.")
        return await cls.objects.filter(
            entity_id=entity_id,
            company_id=company_id,
        ).get_or_none()

    @classmethod
    async def create(cls, entity: Self) -> Self:
        created = await cls.objects.create(instance=entity)
        logger.info("networkle.entity.created", entity_id=created.entity_id, entity_type=created.full_type)
        return created

    @classmethod
    async def update_loaded(cls, entity: Self) -> Self:
        """Сохраняет уже изменённую строку и пишет лог networkle.entity.updated."""
        saved = await entity.save(using="networkle")
        logger.info("networkle.entity.updated", entity_id=saved.entity_id, entity_type=saved.full_type)
        return saved

    @classmethod
    async def delete_returning(cls, entity_id: str) -> Self | None:
        """Удаляет строку по entity_id и возвращает прочитанную. Нет строки или удаление задело 0 строк — None."""
        row = await cls.get(entity_id)
        if row is None:
            return None
        deleted = await cls.objects.filter(entity_id=entity_id).delete()
        if deleted == 0:
            return None
        logger.info("networkle.entity.deleted", entity_id=entity_id)
        return row

    def mark_import(self, description: str, versions: dict[str, str | None]) -> None:
        """Only server-generated text with known file versions may replace an analysis source."""
        self.attachment_import = {
            "description": compute_content_checksum_sha256(description.encode()),
            "files": dict(versions),
        } if versions and all(versions.values()) else {}

    def imported_versions(self) -> dict[str, str]:
        files = self.attachment_import.get("files")
        if not isinstance(files, dict) or not files:
            return {}
        digest = compute_content_checksum_sha256((self.description or "").encode())
        if self.attachment_import.get("description") != digest:
            return {}
        if any(key not in self.attachment_ids or not value or not isinstance(value, str) for key, value in files.items()):
            return {}
        return {key: str(value) for key, value in files.items()}

    def analysis_revision(self, files: dict[str, tuple[str, str | None, int]] | None = None) -> str:
        """Stable across progress/error updates, invalidated by edits and newer drafts."""
        draft = (self.attributes or {}).get("ai_analysis_draft")
        version = draft.get("draft_version") if isinstance(draft, dict) else None
        source = [self.company_id, self.namespace, self.entity_id, self.description, self.attachment_ids, version]
        if files:
            source.append(files)
        if self.attachment_import:
            source.append(self.attachment_import)
        return hashlib.sha256(json.dumps(source, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    @classmethod
    async def update_attributes(
        cls,
        entity_id: str,
        attributes: JsonObject,
        *,
        expected_updated_at: datetime | None = None,
    ) -> NetworkleEntity:
        query = cls.objects.filter(entity_id=entity_id, company_id=require_active_company().company_id)
        if expected_updated_at is not None:
            query = query.filter(updated_at=expected_updated_at)
        rows = await query.update(returning=True, using="networkle", attributes=attributes, updated_at=utcnow())
        if not rows and expected_updated_at is not None:
            raise PlatformConflictError(t("networkle.note_view.analysis_source_changed"))
        if len(rows) != 1:
            raise ValueError(f"Entity not found: {entity_id}")
        row = rows[0]
        logger.info(
            "networkle.entity.attributes_updated",
            entity_id=row.entity_id,
            entity_type=row.full_type,
        )
        return row

    @classmethod
    async def update_attachments_if_current(
        cls, entity: Self, *, imported_text: str | None = None,
    ) -> Self | None:
        """A file operation must never save a stale snapshot of the editor's fields."""
        query = cls.objects.filter(
            entity_id=entity.entity_id,
            company_id=require_active_company().company_id,
            updated_at=entity.updated_at,
        )
        if imported_text and not (entity.description or "").strip():
            rows = await query.update(
                returning=True, using="networkle", attachment_ids=entity.attachment_ids,
                description=imported_text, attachment_import=entity.attachment_import, updated_at=utcnow(),
            )
        else:
            rows = await query.update(
                returning=True, using="networkle", attachment_ids=entity.attachment_ids,
                attachment_import=entity.attachment_import, updated_at=utcnow(),
            )
        return rows[0] if rows else None

    @classmethod
    async def update_description_if_current(
        cls,
        entity_id: str,
        *,
        expected_description: str,
        description: str,
        imported_from: NetworkleEntity | None = None,
    ) -> NetworkleEntity | None:
        company_id = require_active_company().company_id
        query = cls.objects.filter(
            entity_id=entity_id,
            company_id=company_id,
            description=expected_description,
        )
        provenance: JsonObject = {}
        if imported_from and imported_from.imported_versions():
            if imported_from.entity_id != entity_id or imported_from.description != expected_description:
                raise ValueError("Mismatched import source")
            query = query.filter(updated_at=imported_from.updated_at)
            provenance = {
                **imported_from.attachment_import,
                "description": compute_content_checksum_sha256(description.encode()),
            }
        rows = await query.update(
            attachment_import=provenance,
            returning=True,
            using="networkle",
            description=description,
            updated_at=utcnow(),
        )
        if len(rows) != 1:
            return None
        row = rows[0]
        logger.info(
            "networkle.entity.description_updated",
            entity_id=row.entity_id,
            entity_type=row.full_type,
        )
        return row

    @classmethod
    async def list_by_entity_type_and_attribute(
        cls,
        entity_type: str,
        attribute_key: str,
        attribute_value: str,
        company_id: str | None = None,
    ) -> list[NetworkleEntity]:
        """Строки компании с этим entity_type и текстовым значением attributes. Порядка и limit нет. company_id None или пустая строка — активная компания."""
        table = cls.get_table_name()
        fetched = await execute_raw(
            f"SELECT row_to_json({table}) AS item FROM {table} WHERE company_id = $1 AND entity_type = $2 AND jsonb_extract_path_text(attributes, $3) = $4",
            [resolve_networkle_company_id(company_id), entity_type, attribute_key, attribute_value],
            using="networkle",
        )
        return [networkle_entity_from_row(row) for row in fetched]

    @classmethod
    async def list_by_namespace_entity_type_and_external_ref(
        cls,
        *,
        company_id: str,
        namespace: str,
        entity_type: str,
        source_id: str,
        record_id: str,
    ) -> list[NetworkleEntity]:
        """Строки namespace с этим entity_type и external_refs[source_id].record_id. Порядка и limit нет. Пустые source_id или record_id — []."""
        table = cls.get_table_name()
        rid = record_id.strip()
        sid = source_id.strip()
        if rid == "" or sid == "":
            return []
        fetched = await execute_raw(
            f"SELECT row_to_json({table}) AS item FROM {table} WHERE company_id = $1 AND namespace = $2 AND entity_type = $3 AND jsonb_extract_path_text(attributes, 'external_refs', $4, 'record_id') = $5",
            [company_id, namespace, entity_type, sid, rid],
            using="networkle",
        )
        return [networkle_entity_from_row(row) for row in fetched]

    @classmethod
    async def list_by_namespace_and_entity_type(
        cls,
        *,
        company_id: str,
        namespace: str,
        entity_type: str,
    ) -> list[NetworkleEntity]:
        """Все строки namespace с этим entity_type. Порядка и limit нет — банки памяти малы; точное совпадение имён вычисляет вызывающий."""
        table = cls.get_table_name()
        fetched = await execute_raw(
            f"SELECT row_to_json({table}) AS item FROM {table} WHERE company_id = $1 AND namespace = $2 AND entity_type = $3",
            [company_id, namespace, entity_type],
            using="networkle",
        )
        return [networkle_entity_from_row(row) for row in fetched]

    @classmethod
    async def list_by_name_asc(
        cls,
        company_id: str,
        query: str,
        *,
        limit: int,
    ) -> list[Self]:
        rows = cls.objects.filter(company_id=company_id)
        if query != "":
            rows = rows.filter(name__icontains=query)
        return await rows.order_by("name").limit(limit).all()


    @classmethod
    async def list_by_ids_in_order(
        cls,
        entity_ids: list[str],
        *,
        company_id: str | None = None,
    ) -> list[Self]:
        normalized = [entity_id.strip() for entity_id in entity_ids if entity_id.strip() != ""]
        if len(normalized) == 0:
            return []
        rows = await cls.objects.filter(
            company_id=resolve_networkle_company_id(company_id),
            entity_id__in=normalized,
        ).all()
        by_id = {row.entity_id: row for row in rows}
        return [by_id[entity_id] for entity_id in normalized if entity_id in by_id]

    @classmethod
    async def list_across_companies_by_ids(
        cls,
        entity_ids: list[str],
    ) -> list[Self]:
        """Строки любых компаний по entity_id. Пустые id отбрасываются. Пустой список — []. Порядка и limit нет."""
        normalized = [entity_id.strip() for entity_id in entity_ids if entity_id.strip() != ""]
        if len(normalized) == 0:
            return []
        return await cls.objects.filter(entity_id__in=normalized).all()

    @classmethod
    async def update_source_entity_id(
        cls,
        company_id: str,
        from_entity_id: str,
        to_entity_id: str,
    ) -> int:
        """Пишет source_entity_id у строк компании, где он равен from_entity_id. Возвращает число строк. Одинаковые id — ValueError."""
        if from_entity_id == to_entity_id:
            raise ValueError("from_entity_id and to_entity_id must differ")
        updated = await cls.objects.filter(
            company_id=company_id,
            source_entity_id=from_entity_id,
        ).update(using="networkle", source_entity_id=to_entity_id)
        return updated

    @classmethod
    async def list_scope_stamped_batch_by_entity_id_asc(
        cls,
        *,
        after_entity_id: str | None = None,
        limit: int = 500,
    ) -> list[NetworkleEntity]:
        """Пакет сущностей, несущих scope-штамп, keyset-пагинацией по entity_id.

        Backfill retrieval-штампов обходит индексируемое население без OFFSET:
        индексные метаданные переписываются из текущих attributes, поэтому выборка
        обязана быть полной и дешёвой — фильтр по наличию ключа `scope` в jsonb.
        """
        table = cls.get_table_name()
        if limit < 1:
            raise ValueError("limit is required")
        if after_entity_id is None:
            fetched = await execute_raw(
                f"SELECT row_to_json({table}) AS item FROM {table} WHERE attributes ? 'scope' ORDER BY entity_id LIMIT $1",
                [limit],
                using="networkle",
            )
        else:
            fetched = await execute_raw(
                f"SELECT row_to_json({table}) AS item FROM {table} WHERE attributes ? 'scope' AND entity_id > $1 ORDER BY entity_id LIMIT $2",
                [after_entity_id, limit],
                using="networkle",
            )
        return [networkle_entity_from_row(row) for row in fetched]

    @classmethod
    async def list_protected_scope_copies_by_entity_id_asc(cls) -> list[NetworkleEntity]:
        """Копии (source_entity_id не null), несущие user/session scope-штамп.

        Такие строки — zombie-наследие эпохи до guard'а access request: защищённый
        штамп ссылается на subject/session исходной компании, которых в компании
        копии не существует, поэтому строка невидима всем её членам навсегда.
        Единственное корректное обращение с ними — удаление backfill'ом; читатели
        домена их не обслуживают.
        """
        table = cls.get_table_name()
        fetched = await execute_raw(
            f"SELECT row_to_json({table}) AS item FROM {table} WHERE source_entity_id IS NOT NULL AND attributes->>'scope' IN ($1, $2) ORDER BY entity_id",
            [ScopeDimension.USER.value, ScopeDimension.SESSION.value],
            using="networkle",
        )
        return [networkle_entity_from_row(row) for row in fetched]

    @classmethod
    async def cursor_page_by_created_at_and_entity_id_desc(
        cls,
        entity_type: str | None = None,
        entity_subtype: str | None = None,
        namespace: str | None = None,
        filters: JsonObject | None = None,
        filter_field_types: dict[str, str] | None = None,
        limit: int = 100,
        company_id: str | None = None,
        cursor: str | None = None,
    ) -> CursorPage[NetworkleEntity]:
        sql = EntityFilterSql()
        where = entity_filter_where(
            sql,
            company_id=resolve_networkle_company_id(company_id),
            entity_type=entity_type,
            entity_subtype=entity_subtype,
            namespace=namespace,
            filters=filters,
            filter_field_types=filter_field_types,
        )
        if cursor is not None:
            cursor_ts, cursor_id = decode_cursor(cursor)
            ts_param = sql.add(cursor_ts)
            id_param = sql.add(cursor_id)
            where.append(
                f"(created_at, entity_id) < ({ts_param}::timestamptz, {id_param})"
            )
        limit_param = sql.add(limit + 1)
        fetched = await execute_raw(
            "SELECT row_to_json(networkle_entities) AS item FROM networkle_entities WHERE "
            + " AND ".join(where)
            + f" ORDER BY created_at DESC, entity_id DESC LIMIT {limit_param}",
            sql.params,
            using="networkle",
        )
        parsed = [networkle_entity_from_row(row) for row in fetched]
        has_more = len(parsed) > limit
        page = parsed[:limit]
        next_cursor = None
        if has_more and len(page) > 0:
            last = page[-1]
            next_cursor = encode_cursor(last.created_at, last.entity_id)
        return CursorPage[NetworkleEntity](items=page, next_cursor=next_cursor, has_more=has_more)

    @classmethod
    async def count_for_filter(
        cls,
        entity_type: str | None = None,
        entity_subtype: str | None = None,
        namespace: str | None = None,
        filters: JsonObject | None = None,
        filter_field_types: dict[str, str] | None = None,
        company_id: str | None = None,
    ) -> int:
        sql = EntityFilterSql()
        where = entity_filter_where(
            sql,
            company_id=resolve_networkle_company_id(company_id),
            entity_type=entity_type,
            entity_subtype=entity_subtype,
            namespace=namespace,
            filters=filters,
            filter_field_types=filter_field_types,
        )
        fetched = await execute_raw(
            "SELECT COUNT(entity_id) AS total FROM networkle_entities WHERE " + " AND ".join(where),
            sql.params,
            using="networkle",
        )
        return _int_cell(fetched, "total", "Entity count query returned empty value")

    @classmethod
    async def count_notes_with_analysis_draft_not_applied(
        cls,
        namespace: str,
        *,
        company_id: str | None = None,
    ) -> int:
        table = cls.get_table_name()
        sql = EntityFilterSql()
        company = sql.add(resolve_networkle_company_id(company_id))
        ns = sql.add(namespace)
        fetched = await execute_raw(
            f"SELECT COUNT(entity_id) AS total FROM {table} WHERE company_id = {company} AND namespace = {ns} AND entity_type = 'note' AND (attributes -> 'ai_analysis_draft') IS NOT NULL AND (attributes -> 'ai_analysis_applied_at') IS NULL",
            sql.params,
            using="networkle",
        )
        return _int_cell(fetched, "total", "Notes draft analysis count returned empty value")

    @classmethod
    async def list_notes_with_analysis_draft_not_applied_by_updated_at_and_entity_id_desc(
        cls,
        namespace: str,
        *,
        limit: int,
        company_id: str | None = None,
    ) -> list[NetworkleEntity]:
        table = cls.get_table_name()
        sql = EntityFilterSql()
        company = sql.add(resolve_networkle_company_id(company_id))
        ns = sql.add(namespace)
        limit_param = sql.add(limit)
        fetched = await execute_raw(
            f"SELECT row_to_json({table}) AS item FROM {table} WHERE company_id = {company} AND namespace = {ns} AND entity_type = 'note' AND (attributes -> 'ai_analysis_draft') IS NOT NULL AND (attributes -> 'ai_analysis_applied_at') IS NULL ORDER BY updated_at DESC, entity_id DESC LIMIT {limit_param}",
            sql.params,
            using="networkle",
        )
        return [networkle_entity_from_row(row) for row in fetched]

    @classmethod
    async def created_at_bounds_and_count(
        cls,
        entity_type: str | None = None,
        entity_subtype: str | None = None,
        namespace: str | None = None,
        company_id: str | None = None,
    ) -> tuple[datetime | None, datetime | None, int]:
        """Минимум и максимум created_at и число строк фильтра. Нет строк — (None, None, 0). company_id None или пустая строка — активная компания."""
        sql = EntityFilterSql()
        where = entity_filter_where(
            sql,
            company_id=resolve_networkle_company_id(company_id),
            entity_type=entity_type,
            entity_subtype=entity_subtype,
            namespace=namespace,
            filters=None,
            filter_field_types=None,
        )
        fetched = await execute_raw(
            "SELECT MIN(created_at) AS min_created_at, MAX(created_at) AS max_created_at, COUNT(entity_id) AS total FROM "
            + cls.get_table_name()
            + " WHERE "
            + " AND ".join(where),
            sql.params,
            using="networkle",
        )
        if len(fetched) != 1:
            raise ValueError("created_at bounds query returned empty value")
        row = require_json_object(fetched[0], "created_at bounds")
        min_created_at = _optional_datetime(row.get("min_created_at"), "min(created_at)")
        max_created_at = _optional_datetime(row.get("max_created_at"), "max(created_at)")
        total = row.get("total")
        if isinstance(total, bool) or not isinstance(total, int):
            raise ValueError("count(entity_id) returned invalid value")
        return min_created_at, max_created_at, total


    @classmethod
    async def count_for_namespace(
        cls,
        namespace: str,
        company_id: str | None = None,
        exclude_entity_types: AbstractSet[str] | None = None,
    ) -> int:
        if namespace == "":
            raise ValueError("Namespace is required")
        rows = cls.objects.filter(company_id=resolve_networkle_company_id(company_id), namespace=namespace)
        if exclude_entity_types is not None and len(exclude_entity_types) > 0:
            rows = rows.exclude(entity_type__in=list(exclude_entity_types))
        return await rows.count()


    @classmethod
    async def list_entity_type_ids_for_namespace(
        cls,
        namespace: str,
        company_id: str | None = None,
        exclude_entity_types: AbstractSet[str] | None = None,
    ) -> list[str]:
        """Отсортированные entity_type namespace. Пустой namespace — ValueError. Пустые значения типа пропускаются. company_id None или пустая строка — активная компания."""
        if namespace == "":
            raise ValueError("Namespace is required")
        sql = EntityFilterSql()
        company = sql.add(resolve_networkle_company_id(company_id))
        ns = sql.add(namespace)
        clause = f"company_id = {company} AND namespace = {ns}"
        if exclude_entity_types is not None and len(exclude_entity_types) > 0:
            placeholders = ", ".join(sql.add(item) for item in sorted(exclude_entity_types))
            clause = f"{clause} AND entity_type NOT IN ({placeholders})"
        table = cls.get_table_name()
        fetched = await execute_raw(
            f"SELECT DISTINCT entity_type FROM {table} WHERE {clause}",
            sql.params,
            using="networkle",
        )
        type_ids: list[str] = []
        for row in fetched:
            parsed = require_json_object(row, "entity_type")
            raw = parsed.get("entity_type")
            if not isinstance(raw, str) or raw.strip() == "":
                continue
            type_ids.append(raw)
        return sorted(type_ids)

    @classmethod
    async def namespaces_with_entity_types(
        cls, namespaces: list[str], entity_types: AbstractSet[str],
    ) -> set[str]:
        """Skip empty search partitions without changing the requested scope or its order."""
        if not namespaces or not entity_types:
            return set()
        sql = EntityFilterSql()
        company = sql.add(resolve_networkle_company_id(None))
        names = ", ".join(sql.add(name) for name in namespaces)
        kinds = ", ".join(sql.add(kind) for kind in sorted(entity_types))
        rows = await execute_raw(
            f"SELECT DISTINCT namespace FROM {cls.get_table_name()} WHERE company_id = {company} "
            + f"AND namespace IN ({names}) AND entity_type IN ({kinds})",
            sql.params, using="networkle",
        )
        return {
            name for row in rows
            if isinstance(name := require_json_object(row, "memory namespace").get("namespace"), str)
        }

    @classmethod
    async def list_fts_ranked_pairs_by_fts_rank_desc(
        cls,
        query: str,
        entity_type: str | None = None,
        entity_subtype: str | None = None,
        namespace: str | None = None,
        filters: JsonObject | None = None,
        filter_field_types: dict[str, str] | None = None,
        limit: int = 30,
        company_id: str | None = None,
    ) -> list[tuple[NetworkleEntity, float]]:
        """Пары (строка, ts_rank) по search_vector. Ранг по убыванию, не больше limit. company_id None или пустая строка — активная компания."""
        sql = EntityFilterSql()
        where = entity_filter_where(
            sql,
            company_id=resolve_networkle_company_id(company_id),
            entity_type=entity_type,
            entity_subtype=entity_subtype,
            namespace=namespace,
            filters=filters,
            filter_field_types=filter_field_types,
        )
        # OR-семантика живого вопроса: пользователь спрашивает прозой, и документ
        # обязан найтись по совпадению хотя бы одного содержательного слова —
        # plainto_tsquery с AND требовал все слова сразу и молчал почти всегда.
        # ts_rank сам поднимает документы с большим числом совпавших лексем.
        tokens = [
            re.sub(r"[^\w]+", "", piece, flags=re.UNICODE)
            for piece in re.split(r"\s+", query.strip())
        ]
        lexemes = [piece for piece in tokens if piece]
        meaningful = [piece for piece in lexemes if piece.lower() not in _FTS_STOPWORDS]
        # запрос из одних стоп-слов ищем как есть (точная фраза редка, но честна);
        # в смешанном запросе функциональные слова не участвуют в OR
        if len(meaningful) > 0:
            lexemes = meaningful
        if len(lexemes) == 0:
            return []
        tsquery_text = " | ".join("'" + piece.replace("'", "''") + "'" for piece in lexemes)
        ts_param = sql.add(tsquery_text)
        where.append(f"search_vector @@ to_tsquery('simple', {ts_param})")
        limit_param = sql.add(limit)
        fetched = await execute_raw(
            (
                f"SELECT row_to_json(networkle_entities) AS item, ts_rank(search_vector, to_tsquery('simple', {ts_param}))::float8 AS fts_rank FROM networkle_entities WHERE "
                + " AND ".join(where)
                + f" ORDER BY fts_rank DESC LIMIT {limit_param}"
            ),
            sql.params,
            using="networkle",
        )
        ranked: list[tuple[NetworkleEntity, float]] = []
        for row in fetched:
            parsed = require_json_object(row, "fts row")
            ranked.append((networkle_entity_from_row(row), _rank_to_float(parsed.get("fts_rank"))))
        return ranked

    @classmethod
    async def list_by_entity_ids_unordered(
        cls, entity_ids: list[str], company_id: str | None = None
    ) -> list[Self]:
        """Строки компании по набору entity_id без порядка. Пустой список — []."""
        if len(entity_ids) == 0:
            return []
        return await cls.objects.filter(
            entity_id__in=entity_ids,
            company_id=resolve_networkle_company_id(company_id),
        ).all()

    @classmethod
    async def list_window_overlap_by_occurred_start_desc(
        cls,
        *,
        namespace: str,
        entity_types: list[str],
        occurred_start: datetime | None,
        occurred_end: datetime | None,
        limit: int,
        company_id: str | None = None,
    ) -> list[NetworkleEntity]:
        """Строки пространства с occurred-пересечением окна запроса. Точка occurred_start без end считается мгновением."""
        table = cls.get_table_name()
        params: list[str | datetime | int] = [resolve_networkle_company_id(company_id), namespace]
        placeholders: list[str] = []
        for entity_type in entity_types:
            params.append(entity_type)
            placeholders.append(f"${len(params)}")
        clauses = [
            "company_id = $1",
            "namespace = $2",
            "entity_type IN (" + ",".join(placeholders) + ")",
            "occurred_start IS NOT NULL",
        ]
        if occurred_end is not None:
            params.append(occurred_end)
            clauses.append(f"occurred_start <= ${len(params)}")
        if occurred_start is not None:
            params.append(occurred_start)
            clauses.append(f"COALESCE(occurred_end, occurred_start) >= ${len(params)}")
        params.append(limit)
        fetched = await execute_raw(
            f"SELECT row_to_json({table}) AS item FROM {table} WHERE "
            + " AND ".join(clauses)
            + f" ORDER BY occurred_start DESC LIMIT ${len(params)}",
            params,
            using="networkle",
        )
        return [networkle_entity_from_row(row) for row in fetched]

    @classmethod
    async def counts_by_type_status_and_month_asc(
        cls,
        namespace: str | None = None,
        company_id: str | None = None,
    ) -> JsonObject:
        """Счётчики by_type, by_status и by_month. namespace None или пустая строка не сужает namespace. company_id None или пустая строка — активная компания. Месяцы по возрастанию. Порядок type и status не задан."""
        table = cls.get_table_name()
        sql = EntityFilterSql()
        company = sql.add(resolve_networkle_company_id(company_id))
        clause = f"company_id = {company}"
        if namespace is not None and namespace != "":
            ns = sql.add(namespace)
            clause = f"{clause} AND namespace = {ns}"
        by_type = await execute_raw(
            f"SELECT entity_type, COUNT(*) AS cnt FROM {table} WHERE {clause} GROUP BY entity_type",
            sql.params,
            using="networkle",
        )
        by_status = await execute_raw(
            f"SELECT status, COUNT(*) AS cnt FROM {table} WHERE {clause} GROUP BY status",
            sql.params,
            using="networkle",
        )
        by_month = await execute_raw(
            f"SELECT to_char(created_at, 'YYYY-MM') AS month, COUNT(*) AS cnt FROM {table} WHERE {clause} GROUP BY month ORDER BY month",
            sql.params,
            using="networkle",
        )
        return {
            "by_type": _facet_map(by_type, "entity_type"),
            "by_status": _facet_map(by_status, "status"),
            "by_month": _facet_map(by_month, "month"),
        }


    @classmethod
    async def list_by_ids_and_filters(
        cls,
        *,
        company_id: str,
        entity_ids: list[str],
        entity_type: str | None,
        entity_subtype: str | None,
        namespace: str | None,
        filters: JsonObject | None,
        filter_field_types: dict[str, str] | None,
    ) -> Sequence[NetworkleEntity]:
        """Строки компании из entity_ids. Пустой список — []. Пустые entity_type, entity_subtype и namespace не фильтруют. filters is None — без фильтра attributes. Порядка и limit нет."""
        if len(entity_ids) == 0:
            return []
        if filters is None:
            rows = cls.objects.filter(company_id=company_id, entity_id__in=entity_ids)
            if entity_type is not None and entity_type != "":
                rows = rows.filter(entity_type=entity_type)
            if entity_subtype is not None and entity_subtype != "":
                rows = rows.filter(entity_subtype=entity_subtype)
            if namespace is not None and namespace != "":
                rows = rows.filter(namespace=namespace)
            return await rows.all()
        sql = EntityFilterSql()
        where = entity_filter_where(
            sql,
            company_id=company_id,
            entity_type=entity_type,
            entity_subtype=entity_subtype,
            namespace=namespace,
            filters=filters,
            filter_field_types=filter_field_types,
        )
        placeholders = ", ".join(sql.add(entity_id) for entity_id in entity_ids)
        where.append(f"entity_id IN ({placeholders})")
        fetched = await execute_raw(
            "SELECT row_to_json(networkle_entities) AS item FROM networkle_entities WHERE " + " AND ".join(where),
            sql.params,
            using="networkle",
        )
        return [networkle_entity_from_row(row) for row in fetched]


def entity_namespace(entity: NetworkleEntity) -> str:
    ns = entity.namespace.strip()
    if ns == "":
        raise ValueError(
            f"NetworkleEntity.namespace is empty for entity_id={entity.entity_id!r} company_id={entity.company_id!r}"
        )
    return ns


def resolve_networkle_company_id(company_id: str | None) -> str:
    if company_id is None or company_id == "":
        return require_active_company().company_id
    return company_id


def _index_text(entity: NetworkleEntity) -> str:
    parts = [entity.name]
    if entity.description is not None and entity.description != "":
        parts.append(entity.description)
    for key, value in entity.attributes.items():
        if value is None or value == "" or value == [] or value == {}:
            continue
        if key in _SKIP_SEARCH_ATTRIBUTE_KEYS:
            continue
        if key == "attachment_summaries" and isinstance(value, list):
            for item in value:
                if not isinstance(item, dict):
                    continue
                item_object = require_json_object(item, "attachment_summaries")
                raw_filename = item_object.get("filename", "")
                raw_summary = item_object.get("summary", "")
                filename = raw_filename if isinstance(raw_filename, str) else ""
                summary = raw_summary if isinstance(raw_summary, str) else ""
                if summary != "":
                    label = f"Вложение {filename}: " if filename != "" else ""
                    parts.append(f"{label}{summary}")
            continue
        parts.append(f"{key}: {value}")
    if len(entity.tags) > 0:
        parts.append(f"Теги: {', '.join(entity.tags)}")
    if entity.entity_type == "note" and entity.entity_subtype is not None and entity.entity_subtype != "":
        parts.append(f"Тип: {entity.entity_subtype}")
    return "\n".join(parts)


def _rag_metadata(entity: NetworkleEntity) -> RAGMetadata:
    """Metadata chunk'ов сущности в vector index — включая scope-штампы.

    Штампы сущности проецируются в metadata плоско теми же ключами, что в attributes
    (`scope`/`subject_user_id`/`session_id`/`flow_id`): retrieval-граница строит по ним
    visibility-фильтр (`rag_visibility_filter`), и chunk-текст приватного факта не покидает
    index для чужого исполнения. Сущность без штампа — доменный контент: ключи отсутствуют,
    ветка `$exists: false` фильтра пропускает её по контейнерным правилам.
    """
    metadata: RAGMetadata = {
        "document_id": entity.entity_id,
        "company_id": entity.company_id,
        "entity_type": entity.entity_type,
        "ttl_seconds": 0,
    }
    stamp = artifact_scope_from_attributes(entity.attributes or {})
    if stamp is not None:
        metadata.update(scope_stamp_attributes(stamp))
    return metadata


async def index_networkle_entity(rag: BaseRAGProvider, entity: NetworkleEntity, *, replace: bool) -> None:
    rag_namespace = entity_namespace(entity)
    if replace:
        _ = await rag.delete_document(rag_namespace, entity.entity_id)
    _ = await rag.upload_document_from_text(
        namespace_id=rag_namespace,
        text=_index_text(entity),
        document_name=entity.entity_id,
        metadata=_rag_metadata(entity),
    )


def networkle_entity_from_row(row: JsonValue) -> NetworkleEntity:
    parsed = require_json_object(row, "networkle entity")
    raw_item = parsed["item"] if "item" in parsed else parsed
    if isinstance(raw_item, str):
        payload = parse_json_object(raw_item, "networkle entity")
    else:
        payload = require_json_object(raw_item, "networkle entity")
    raw_attributes = payload.get("attributes")
    if isinstance(raw_attributes, str):
        payload["attributes"] = parse_json_object(raw_attributes, "networkle entity.attributes")
    _ = payload.pop("search_vector", None)
    return NetworkleEntity.model_validate(payload)

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_COLUMNS = frozenset(
    {
        "entity_type",
        "entity_subtype",
        "namespace",
        "status",
        "user_id",
        "name",
        "description",
        "note_date",
        "created_at",
        "tags",
    }
)
type _FilterScalar = str | int | float | bool | date | datetime | None
type _Param = str | int | float | bool | date | datetime | None


class EntityFilterSql:
    def __init__(self) -> None:
        self.params: list[_Param] = []

    def add(self, value: _Param) -> str:
        self.params.append(value)
        return f"${len(self.params)}"


def _ident(name: str) -> str:
    if _IDENT.fullmatch(name) is None:
        raise ValueError(f"Unsupported filter field: {name}")
    return name


def entity_filter_where(
    sql: EntityFilterSql,
    *,
    company_id: str,
    entity_type: str | None,
    entity_subtype: str | None,
    namespace: str | None,
    filters: JsonObject | None,
    filter_field_types: dict[str, str] | None,
) -> list[str]:
    where = [f"company_id = {sql.add(company_id)}"]
    if entity_type is not None and entity_type != "":
        where.append(f"entity_type = {sql.add(entity_type)}")
    if entity_subtype is not None and entity_subtype != "":
        where.append(f"entity_subtype = {sql.add(entity_subtype)}")
    if namespace is not None and namespace != "":
        where.append(f"namespace = {sql.add(namespace)}")
    if filters is not None:
        where.append(_filter_sql(sql, filters, filter_field_types))
    return where


def _filter_sql(
    sql: EntityFilterSql,
    node: JsonObject,
    field_types: dict[str, str] | None,
) -> str:
    if field_types is None or len(field_types) == 0:
        raise ValueError("field_types are required when filters are provided")
    if "$and" in node:
        parts = [_filter_sql(sql, item, field_types) for item in _filter_nodes(node["$and"], "$and")]
        return "(" + " AND ".join(parts) + ")"
    if "$or" in node:
        parts = [_filter_sql(sql, item, field_types) for item in _filter_nodes(node["$or"], "$or")]
        return "(" + " OR ".join(parts) + ")"
    field_name = _required_string(node, "field")
    operator = _required_string(node, "op")
    if "value" not in node:
        raise ValueError("Filter leaf requires value")
    if field_name not in field_types:
        raise ValueError(f"Unknown filter field: {field_name}")
    return _leaf_sql(sql, field_name, field_types[field_name], operator, node["value"])


def _leaf_sql(
    sql: EntityFilterSql,
    field_name: str,
    field_type: str,
    operator: str,
    value: JsonValue,
) -> str:
    column = _field_sql(sql, field_name, field_type)
    if operator == "$contains":
        if field_name == "tags" or field_type == "array":
            if not isinstance(value, str):
                raise ValueError("contains filter value must be string")
            param = sql.add(value)
            if field_name.startswith("attributes."):
                return f"{column} @> to_jsonb(ARRAY[{param}]::text[])"
            return f"{column}::text[] @> ARRAY[{param}]::text[]"
        if not isinstance(value, str):
            raise ValueError("contains filter value must be string")
        return f"{column} ILIKE {sql.add('%' + value + '%')}"
    if operator in {"$in", "$nin"}:
        values = require_json_array(value, operator)
        if len(values) == 0:
            raise ValueError(f"{operator} requires non-empty list value")
        placeholders = ", ".join(
            _typed_param(sql.add(_coerce_scalar(field_type, item)), field_type)
            for item in values
        )
        expression = f"{column} IN ({placeholders})"
        if operator == "$nin":
            return f"NOT ({expression})"
        return expression
    coerced = _coerce_scalar(field_type, value)
    param = _typed_param(sql.add(coerced), field_type)
    if operator == "$eq":
        return f"{column} = {param}"
    if operator == "$ne":
        return f"{column} <> {param}"
    if operator == "$gt":
        return f"{column} > {param}"
    if operator == "$gte":
        return f"{column} >= {param}"
    if operator == "$lt":
        return f"{column} < {param}"
    if operator == "$lte":
        return f"{column} <= {param}"
    raise ValueError(f"Unsupported filter operator: {operator}")


def _field_sql(sql: EntityFilterSql, field_name: str, field_type: str) -> str:
    if field_name.startswith("attributes."):
        attr_name = field_name.split(".", 1)[1]
        key = sql.add(attr_name)
        text_expr = f"jsonb_extract_path_text(attributes, {key})"
        if field_type == "integer":
            return f"({text_expr})::bigint"
        if field_type == "number":
            return f"({text_expr})::double precision"
        if field_type == "boolean":
            return f"({text_expr})::boolean"
        if field_type == "date":
            return f"({text_expr})::date"
        if field_type == "datetime":
            return f"({text_expr})::timestamptz"
        if field_type == "array":
            return f"jsonb_extract_path(attributes, {key})"
        return text_expr
    if field_name not in _COLUMNS:
        raise ValueError(f"Unsupported filter field: {field_name}")
    return _ident(field_name)


def _typed_param(param: str, field_type: str) -> str:
    if field_type == "date":
        return f"{param}::date"
    if field_type == "datetime":
        return f"{param}::timestamptz"
    return param


def _filter_nodes(value: JsonValue, operator: str) -> list[JsonObject]:
    items = require_json_array(value, operator)
    if len(items) == 0:
        raise ValueError(f"{operator} requires non-empty list")
    return [require_json_object(item, operator) for item in items]


def _required_string(node: JsonObject, key: str) -> str:
    raw_value = node.get(key)
    if not isinstance(raw_value, str) or raw_value.strip() == "":
        raise ValueError(f"Filter field {key!r} must be a non-empty string")
    return raw_value


def _coerce_scalar(field_type: str, value: JsonValue | date | datetime) -> _FilterScalar:
    if field_type == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            if isinstance(value, str) and value.strip() != "":
                return int(value)
            raise ValueError("Integer filter value must be int or numeric string")
        return value
    if field_type == "number":
        if isinstance(value, bool):
            raise ValueError("Number filter value must not be bool")
        if isinstance(value, int | float):
            return float(value)
        if isinstance(value, str) and value.strip() != "":
            return float(value)
        raise ValueError("Number filter value must be number or numeric string")
    if field_type == "boolean":
        if isinstance(value, bool):
            return value
        raise ValueError("Boolean filter value must be bool")
    if field_type == "date":
        return parse_calendar_day(value)
    if field_type == "datetime":
        if not isinstance(value, datetime | str):
            raise ValueError("Expected a timestamp with a timezone")
        return parse_utc_input(value)
    if value is None or isinstance(value, str | int | float | bool):
        return value
    raise ValueError("Scalar filter value must be string, number, boolean, or null")


def _int_cell(rows: Sequence[JsonValue], key: str, message: str) -> int:
    if len(rows) != 1:
        raise ValueError(message)
    parsed = require_json_object(rows[0], key)
    value = parsed.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(message)
    return value


def _optional_datetime(value: JsonValue | datetime, label: str) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, str | datetime):
        return parse_instant(value)
    raise ValueError(f"{label} returned invalid value")


def _rank_to_float(value: JsonValue) -> float:
    if isinstance(value, bool):
        raise ValueError("FTS rank returned invalid value")
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError as exc:
            raise ValueError("FTS rank returned invalid value") from exc
    raise ValueError("FTS rank returned invalid value")


def _facet_map(rows: Sequence[JsonValue], key: str) -> dict[str, int]:
    result: dict[str, int] = {}
    for row in rows:
        parsed = require_json_object(row, key)
        label = parsed.get(key)
        count = parsed.get("cnt")
        if not isinstance(label, str):
            raise ValueError(f"{key} facet label must be string")
        if isinstance(count, bool) or not isinstance(count, int):
            raise ValueError(f"{key} facet count must be int")
        result[label] = count
    return result
