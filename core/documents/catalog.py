"""Дерево каталогов Документов. Живёт в platform_shared рядом с FileRecord."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index as OxydeIndex
from oxyde import atomic, execute_raw

from core.documents.names import title_key, validate_segment
from core.errors.boundary import PlatformNotFoundError
from core.files.create_spec import FileSourceKind
from core.files.models import FileRecord
from core.models.platform_model import PlatformModel, instant_field
from core.types import JsonObject
from core.utils.time import utcnow

_MAX_DEPTH = 32


def _ancestor_catalog_id(raw: JsonObject) -> str:
    value = raw.get("catalog_id")
    if isinstance(value, str) and value != "":
        return value
    raise RuntimeError("ancestor query returned a non-string catalog_id")


class DocumentCatalog(PlatformModel):
    """Каталог. Глобальная таблица: сверка прав идёт без компании запроса."""

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    catalog_id: str = DbField(db_pk=True, max_length=64)
    company_id: str = DbField(max_length=100, db_index=True)
    namespace: str = DbField(max_length=64)
    parent_catalog_id: str | None = DbField(default=None, max_length=64, db_index=True)
    title: str = DbField(max_length=255)
    title_key: str = DbField(max_length=255)
    managed: bool = DbField(default=False)
    source_object: str | None = DbField(default=None, max_length=255)
    company_visible: bool = DbField(default=False)
    owner_user_id: str = DbField(max_length=100)
    authz_synced_at: datetime | None = instant_field(default=None)
    rag_index_enabled: bool = DbField(default=False)
    rag_index_include_subcatalogs: bool = DbField(default=False)
    rag_index_search_options: JsonObject | None = DbField(default=None, db_type="JSONB")
    rag_index_updated_at: datetime | None = instant_field(default=None)
    created_at: datetime = instant_field()
    updated_at: datetime = instant_field()

    class Meta:
        is_table: bool = True
        table_name: str = "document_catalogs"
        indexes: list[OxydeIndex] = [
            OxydeIndex(["company_id", "namespace", "parent_catalog_id"]),
            OxydeIndex(
                ["parent_catalog_id", "title_key"],
                unique=True,
                where="parent_catalog_id IS NOT NULL",
            ),
            OxydeIndex(
                ["company_id", "namespace", "title_key"],
                unique=True,
                where="parent_catalog_id IS NULL",
            ),
            OxydeIndex(
                ["company_id", "namespace", "source_object"],
                unique=True,
                where="source_object IS NOT NULL",
            ),
        ]

    @classmethod
    async def catalog_in_namespace(
        cls,
        catalog_id: str,
        company_id: str,
        namespace: str,
    ) -> Self | None:
        return await cls.objects.filter(
            catalog_id=catalog_id,
            company_id=company_id,
            namespace=namespace,
        ).get_or_none()

    @classmethod
    async def child_by_title_key(
        cls,
        *,
        company_id: str,
        namespace: str,
        parent_catalog_id: str | None,
        key: str,
    ) -> Self | None:
        return await cls.objects.filter(
            company_id=company_id,
            namespace=namespace,
            parent_catalog_id=parent_catalog_id,
            title_key=key,
        ).get_or_none()

    @classmethod
    async def by_source_object(
        cls,
        *,
        company_id: str,
        namespace: str,
        source_object: str,
    ) -> Self | None:
        return await cls.objects.filter(
            company_id=company_id,
            namespace=namespace,
            source_object=source_object,
        ).get_or_none()

    @classmethod
    async def list_children_by_title_key_asc(
        cls,
        *,
        company_id: str,
        namespace: str,
        parent_catalog_id: str | None,
    ) -> list[Self]:
        """Дочерние каталоги, ORDER BY title_key ASC. Предела нет. parent_catalog_id None — корни."""
        return await (
            cls.objects.filter(
                company_id=company_id,
                namespace=namespace,
                parent_catalog_id=parent_catalog_id,
            )
            .order_by("title_key")
            .all()
        )

    @classmethod
    async def list_by_title_asc(cls, company_id: str, query: str, limit: int) -> list[Self]:
        """Каталоги компании, ORDER BY title ASC, не больше limit. Пустой query не фильтрует заголовок."""
        rows = cls.objects.filter(company_id=company_id)
        if query != "":
            rows = rows.filter(title__icontains=query)
        return await rows.order_by("title").limit(limit).all()

    @classmethod
    async def list_by_title_key_in_namespace_asc(cls, company_id: str, namespace: str) -> list[Self]:
        """Каталоги компании в namespace, ORDER BY title_key ASC. Предела нет."""
        return await (
            cls.objects.filter(company_id=company_id, namespace=namespace).order_by("title_key").all()
        )

    @classmethod
    async def count_children(cls, parent_catalog_id: str) -> int:
        return await cls.objects.filter(parent_catalog_id=parent_catalog_id).count()

    @classmethod
    async def list_pending_authz_by_created_at_asc(cls, *, limit: int) -> list[Self]:
        """Каталоги с пустым authz_synced_at, ORDER BY created_at ASC, не больше limit."""
        return await (
            cls.objects.filter(authz_synced_at__isnull=True).order_by("created_at").limit(limit).all()
        )

    @classmethod
    async def list_all_by_created_at_asc(cls, *, limit: int | None) -> list[Self]:
        """Все каталоги, ORDER BY created_at ASC. limit is None не ограничивает. limit < 1 — ValueError."""
        query = cls.objects.order_by("created_at")
        if limit is not None:
            if limit < 1:
                raise ValueError("limit must be >= 1")
            query = query.limit(limit)
        return await query.all()

    @classmethod
    async def mark_authz_synced(cls, catalog_id: str, synced_at: datetime) -> None:
        _ = await cls.objects.filter(catalog_id=catalog_id).update(authz_synced_at=synced_at)

    @classmethod
    async def ensure_child(
        cls,
        *,
        company_id: str,
        namespace: str,
        parent_catalog_id: str | None,
        title: str,
        owner_user_id: str,
        managed: bool = False,
        source_object: str | None = None,
        company_visible: bool = False,
    ) -> tuple[Self, bool]:
        segment = validate_segment(title)
        key = title_key(segment)
        existing = await cls.child_by_title_key(
            company_id=company_id,
            namespace=namespace,
            parent_catalog_id=parent_catalog_id,
            key=key,
        )
        if existing is not None:
            return existing, False
        if owner_user_id.strip() == "":
            raise ValueError("owner_user_id is required")
        catalog_id = uuid.uuid4().hex
        now = utcnow()
        async with atomic(using="shared"):
            if parent_catalog_id is None:
                inserted = await execute_raw(
                    """
                    INSERT INTO document_catalogs (
                        catalog_id, company_id, namespace, parent_catalog_id, title, title_key,
                        managed, source_object, company_visible, owner_user_id, authz_synced_at,
                        rag_index_enabled, rag_index_include_subcatalogs, rag_index_search_options,
                        rag_index_updated_at, created_at, updated_at
                    ) VALUES (
                        $1, $2, $3, NULL, $4, $5, $6, $7, $8, $9, NULL,
                        FALSE, FALSE, NULL, NULL, $10, $10
                    )
                    ON CONFLICT (company_id, namespace, title_key) WHERE parent_catalog_id IS NULL
                    DO NOTHING
                    RETURNING catalog_id
                    """,
                    [
                        catalog_id,
                        company_id,
                        namespace,
                        segment,
                        key,
                        managed,
                        source_object,
                        company_visible,
                        owner_user_id,
                        now,
                    ],
                    using="shared",
                )
            else:
                inserted = await execute_raw(
                    """
                    INSERT INTO document_catalogs (
                        catalog_id, company_id, namespace, parent_catalog_id, title, title_key,
                        managed, source_object, company_visible, owner_user_id, authz_synced_at,
                        rag_index_enabled, rag_index_include_subcatalogs, rag_index_search_options,
                        rag_index_updated_at, created_at, updated_at
                    ) VALUES (
                        $1, $2, $3, $4, $5, $6, $7, $8, $9, $10, NULL,
                        FALSE, FALSE, NULL, NULL, $11, $11
                    )
                    ON CONFLICT (parent_catalog_id, title_key) WHERE parent_catalog_id IS NOT NULL
                    DO NOTHING
                    RETURNING catalog_id
                    """,
                    [
                        catalog_id,
                        company_id,
                        namespace,
                        parent_catalog_id,
                        segment,
                        key,
                        managed,
                        source_object,
                        company_visible,
                        owner_user_id,
                        now,
                    ],
                    using="shared",
                )
            row = await cls.child_by_title_key(
                company_id=company_id,
                namespace=namespace,
                parent_catalog_id=parent_catalog_id,
                key=key,
            )
        if row is None:
            raise RuntimeError("catalog ensure did not return a row")
        return row, bool(inserted)

    @classmethod
    async def ancestors_by_depth_desc(cls, catalog_id: str) -> list[Self]:
        """Предки каталога от корня к узлу, ORDER BY depth DESC. Глубина не больше _MAX_DEPTH."""
        rows = await execute_raw(
            """
            WITH RECURSIVE chain AS (
                SELECT catalog_id, parent_catalog_id, 0 AS depth
                FROM document_catalogs WHERE catalog_id = $1
                UNION ALL
                SELECT parent.catalog_id, parent.parent_catalog_id, chain.depth + 1
                FROM document_catalogs AS parent
                JOIN chain ON parent.catalog_id = chain.parent_catalog_id
                WHERE chain.depth < $2
            )
            SELECT catalog_id FROM chain ORDER BY depth DESC
            """,
            [catalog_id, _MAX_DEPTH],
            using="shared",
        )
        ordered: list[Self] = []
        for raw in rows:
            catalog_key = _ancestor_catalog_id(raw)
            catalog = await cls.get(catalog_key)
            if catalog is None:
                raise RuntimeError(f"ancestor catalog missing: {catalog_key}")
            ordered.append(catalog)
        return ordered

    @classmethod
    async def delete_in_namespace(cls, catalog_id: str, company_id: str, namespace: str) -> int:
        return await cls.objects.filter(
            catalog_id=catalog_id,
            company_id=company_id,
            namespace=namespace,
        ).delete(using="shared")

    @classmethod
    async def set_title(cls, catalog: Self, title: str) -> Self:
        segment = validate_segment(title)
        catalog.title = segment
        catalog.title_key = title_key(segment)
        catalog.updated_at = utcnow()
        _ = await catalog.save()
        return catalog

    @classmethod
    async def set_parent(cls, catalog: Self, parent_catalog_id: str | None) -> Self:
        catalog.parent_catalog_id = parent_catalog_id
        catalog.updated_at = utcnow()
        _ = await catalog.save()
        return catalog

    @classmethod
    async def assign_file(
        cls,
        record: FileRecord,
        *,
        company_id: str,
        namespace: str,
        catalog_id: str,
        original_name: str,
        conflict: str,
        dedupe_identical: bool,
    ) -> FileRecord:
        """Serialize name allocation and the write only in the destination folder."""
        async with atomic(using="shared"):
            target = await cls.objects.filter(
                catalog_id=catalog_id, company_id=company_id, namespace=namespace,
            ).for_update().get_or_none()
            if target is None:
                raise PlatformNotFoundError(f"catalog not found: {catalog_id}")
            return await FileRecord.claim_catalog_name(
                record,
                company_id=company_id,
                catalog_id=catalog_id,
                original_name=original_name,
                conflict=conflict,
                dedupe_identical=dedupe_identical,
            )

    @classmethod
    async def place_record(
        cls,
        record: FileRecord,
        *,
        company_id: str,
        namespace: str,
        user_id: str,
        segments: list[str],
        managed: bool,
        conflict: str,
        dedupe_identical: bool,
        start_catalog_id: str | None,
        source_kind: FileSourceKind,
        anchor_index: int | None,
        anchor_source_object: str | None,
        anchor_company_visible: bool,
    ) -> tuple[FileRecord, list[DocumentCatalog]]:
        """Создаёт цепочку каталогов и занимает имя файла в одной транзакции."""
        original_name = record.original_name
        created: list[DocumentCatalog] = []
        async with atomic(using="shared"):
            parent_id = start_catalog_id
            if parent_id is not None and segments:
                parent = await cls.catalog_in_namespace(parent_id, company_id, namespace)
                if parent is None:
                    raise PlatformNotFoundError(f"catalog not found: {parent_id}")
            for index, segment in enumerate(segments):
                source_object = None
                company_visible = False
                if anchor_index is not None and index == anchor_index:
                    source_object = anchor_source_object
                    company_visible = anchor_company_visible
                catalog, was_created = await cls.ensure_child(
                    company_id=company_id,
                    namespace=namespace,
                    parent_catalog_id=parent_id,
                    title=segment,
                    owner_user_id=user_id,
                    managed=managed,
                    source_object=source_object,
                    company_visible=company_visible,
                )
                if was_created:
                    created.append(catalog)
                parent_id = catalog.catalog_id
            if parent_id is None:
                raise ValueError("document requires a catalog")
            chosen = await cls.assign_file(
                record.model_copy(update={"source_kind": source_kind.value}),
                company_id=company_id,
                namespace=namespace,
                catalog_id=parent_id,
                original_name=original_name,
                conflict=conflict,
                dedupe_identical=dedupe_identical,
            )
        return chosen, created
