"""Тип сущности NetWorkle и поколение его каталога."""

from __future__ import annotations

import threading
from collections.abc import Sequence
from datetime import datetime
from typing import ClassVar, Self, TypedDict

from oxyde import Field as DbField
from oxyde import Index, atomic
from oxyde.exceptions import UniqueViolationError
from oxyde.queries.select import Query
from pydantic import model_validator

from apps.networkle.models.catalog_revision import EntityTypeCatalogRevision
from core.context import require_active_company
from core.models.platform_model import PlatformModel, instant_field
from core.pagination import OffsetPage
from core.types import JsonObject
from core.utils.time import utcnow

CATALOG_MAX_ROWS = 50_000


def _default_public_fields() -> list[str]:
    return ["name", "entity_type", "tags"]


class EntityTypeFieldUpdate(TypedDict, total=False):
    parent_type_id: str | None
    name: str
    description: str | None
    prompt: str | None
    required_fields: JsonObject
    optional_fields: JsonObject
    icon: str | None
    color: str | None
    is_system: bool
    is_event: bool
    check_duplicates: bool
    weight_coefficient: float
    public_fields: list[str]
    is_context_anchor: bool
    is_voice_target: bool
    extractable: bool
    auto_resolve_suggests: bool


class EntityType(PlatformModel):
    """Строка ``entity_types``.

    Ключ строки — ``entity_type_row_id`` из ``company_id``, ``namespace`` и ``type_id``.
    Один ``type_id`` живёт в каждом пространстве компании отдельно.
    """

    __database_alias__: ClassVar[str | None] = "networkle"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "entity_types"
        unique_together: list[tuple[str, str, str]] = [("company_id", "namespace", "type_id")]
        indexes: list[Index] = [
            Index(["parent_type_id"]),
            Index(["is_system"]),
            Index(["company_id", "namespace"]),
        ]

    entity_type_row_id: str = DbField(default="", db_pk=True, db_type="TEXT")
    company_id: str = DbField(max_length=100)
    namespace: str = DbField(max_length=100)
    type_id: str = DbField(max_length=100, db_index=True)
    name: str = DbField(max_length=200)
    created_at: datetime = instant_field(default_factory=utcnow)
    parent_type_id: str | None = DbField(default=None, max_length=100)
    description: str | None = DbField(default=None, db_type="TEXT")
    prompt: str | None = DbField(default=None, db_type="TEXT")
    required_fields: JsonObject = DbField(default_factory=dict, db_type="JSONB")
    optional_fields: JsonObject = DbField(default_factory=dict, db_type="JSONB")
    public_fields: list[str] = DbField(default_factory=_default_public_fields, db_type="JSONB")
    icon: str | None = DbField(default=None, max_length=50)
    color: str | None = DbField(default=None, max_length=20)
    is_system: bool = DbField(default=False)
    is_event: bool = DbField(default=False)
    check_duplicates: bool = DbField(default=True)
    weight_coefficient: float = DbField(default=1.0)
    is_context_anchor: bool = DbField(default=False)
    extractable: bool = DbField(default=True)
    is_voice_target: bool = DbField(default=False)
    auto_resolve_suggests: bool = DbField(default=False)

    @classmethod
    def row_id_by_company_namespace_and_type(cls, company_id: str, namespace: str, type_id: str) -> str:
        """Ключ из company_id, namespace и type_id. Пустой company_id, namespace или type_id — ValueError."""
        if company_id == "" or namespace == "" or type_id == "":
            raise ValueError("entity type row requires company_id, namespace and type_id")
        return f"{len(company_id)}:{company_id}:{len(namespace)}:{namespace}:{type_id}"

    @model_validator(mode="after")
    def bind_row_id(self) -> Self:
        expected = type(self).row_id_by_company_namespace_and_type(self.company_id, self.namespace, self.type_id)
        if self.entity_type_row_id == "":
            self.entity_type_row_id = expected
        elif self.entity_type_row_id != expected:
            raise ValueError("entity_type_row_id does not match company_id, namespace and type_id")
        return self

    @classmethod
    def _in_company_namespace(
        cls,
        company_id: str,
        *,
        namespace: str | None = None,
        include_system: bool = True,
    ) -> Query[Self]:
        rows = cls.objects.filter(company_id=company_id)
        if namespace is not None:
            rows = rows.filter(namespace=namespace)
        if not include_system:
            return rows.filter(is_system=False)
        return rows

    @classmethod
    def _one(
        cls,
        *,
        company_id: str,
        namespace: str,
        type_id: str,
    ) -> Query[Self]:
        return cls.objects.filter(
            company_id=company_id,
            namespace=namespace,
            type_id=type_id,
        )

    @classmethod
    async def by_company_namespace_and_type_id(
        cls,
        *,
        company_id: str,
        namespace: str,
        type_id: str,
    ) -> Self | None:
        """Тип компании в namespace. Нет строки — None."""
        return await cls._one(
            company_id=company_id, namespace=namespace, type_id=type_id
        ).get_or_none()

    @classmethod
    async def page_by_is_system_desc_and_type_id_asc(
        cls,
        company_id: str,
        *,
        namespace: str | None,
        limit: int,
        offset: int,
    ) -> OffsetPage[EntityType]:
        """Страница типов компании, ORDER BY is_system DESC, type_id ASC."""
        if limit < 1:
            raise ValueError("limit must be positive")
        if offset < 0:
            raise ValueError("offset must be >= 0")
        rows = cls._in_company_namespace(company_id, namespace=namespace)
        total = await rows.count()
        fetched = await (
            rows.order_by("-is_system", "type_id").limit(limit).offset(offset).all()
        )
        items = [EntityType.model_validate(row) for row in fetched]
        return OffsetPage[EntityType](
            items=items, total=total, limit=limit, offset=offset
        )

    @classmethod
    async def list_by_type_ids_unordered(
        cls,
        company_id: str,
        *,
        namespace: str,
        type_ids: list[str],
    ) -> list[Self]:
        """Типы namespace из списка type_id. Порядка нет."""
        if len(type_ids) == 0:
            raise ValueError("type_ids are required")
        return await (
            cls._in_company_namespace(company_id, namespace=namespace)
            .filter(type_id__in=type_ids)
            .all()
        )

    @classmethod
    async def catalog_by_is_system_desc_and_type_id_asc(
        cls,
        *,
        namespace: str | None = None,
        company_id: str | None = None,
    ) -> list[EntityType]:
        """Каталог типов компании, ORDER BY is_system DESC, type_id ASC. Больше CATALOG_MAX_ROWS — RuntimeError. namespace None не фильтрует."""
        resolved_company_id = resolve_entity_type_company(company_id)
        revision_before = await EntityTypeCatalogRevision.catalog_revision(resolved_company_id)
        cached = get_entry(resolved_company_id, namespace)
        if cached is not None and cached[0] == revision_before:
            return list(cached[1])
        items = await (
            cls._in_company_namespace(resolved_company_id, namespace=namespace)
            .order_by("-is_system", "type_id")
            .limit(CATALOG_MAX_ROWS + 1)
            .all()
        )
        if len(items) > CATALOG_MAX_ROWS:
            raise RuntimeError(
                f"EntityType catalog for company {resolved_company_id!r} exceeds {CATALOG_MAX_ROWS} rows"
            )
        revision_after = await EntityTypeCatalogRevision.catalog_revision(resolved_company_id)
        if revision_before == revision_after:
            put_entry(
                resolved_company_id,
                namespace,
                revision_after,
                items,
            )
        return list(items)

    @classmethod
    async def create(cls, row: Self) -> Self:
        async with atomic(using="networkle"):
            created = await cls.objects.create(instance=row)
            await EntityTypeCatalogRevision.bump_catalog_revision(row.company_id)
        invalidate_company(row.company_id)
        return created

    @classmethod
    def copy_into_namespace(cls, source: Self, target_namespace: str) -> Self:
        """Несохранённая копия типа в другой namespace той же компании."""
        return cls(
            company_id=source.company_id,
            namespace=target_namespace,
            type_id=source.type_id,
            parent_type_id=source.parent_type_id,
            name=source.name,
            description=source.description,
            prompt=source.prompt,
            required_fields=dict(source.required_fields),
            optional_fields=dict(source.optional_fields),
            icon=source.icon,
            color=source.color,
            is_system=source.is_system,
            is_event=source.is_event,
            check_duplicates=source.check_duplicates,
            weight_coefficient=source.weight_coefficient,
            public_fields=list(source.public_fields),
            is_context_anchor=source.is_context_anchor,
            extractable=source.extractable,
            is_voice_target=source.is_voice_target,
            auto_resolve_suggests=source.auto_resolve_suggests,
            created_at=utcnow(),
        )

    @classmethod
    async def create_many(cls, rows: list[Self]) -> None:
        """Вставляет строки одной компании одним bump ревизии каталога. Пустой список — ValueError."""
        if len(rows) == 0:
            raise ValueError("entity type rows are required")
        company_id = rows[0].company_id
        if any(row.company_id != company_id for row in rows):
            raise ValueError("entity type batch must belong to one company")
        async with atomic(using="networkle"):
            for row in rows:
                _ = await cls.objects.create(instance=row)
            await EntityTypeCatalogRevision.bump_catalog_revision(company_id)
        invalidate_company(company_id)

    @classmethod
    async def update_field_patch(
        cls,
        type_id: str,
        *,
        namespace: str,
        company_id: str | None = None,
        patch: EntityTypeFieldUpdate,
    ) -> None:
        """Пишет непустой патч одной строки и поднимает ревизию каталога. Пустой патч или не одна строка — ValueError."""
        if len(patch) == 0:
            raise ValueError("entity type update requires fields")
        resolved_company_id = resolve_entity_type_company(company_id)
        async with atomic(using="networkle"):
            updated = await cls._one(
                company_id=resolved_company_id,
                namespace=namespace,
                type_id=type_id,
            ).update(using="networkle", **patch)
            if updated != 1:
                raise ValueError(
                    f"EntityType {type_id!r} not found for company {resolved_company_id!r} namespace {namespace!r}"
                )
            await EntityTypeCatalogRevision.bump_catalog_revision(resolved_company_id)
        invalidate_company(resolved_company_id)

    @classmethod
    async def merge_optional_fields(
        cls,
        type_id: str,
        *,
        namespace: str,
        company_id: str,
        extra: JsonObject,
    ) -> None:
        if len(extra) == 0:
            return
        async with atomic(using="networkle"):
            entity_type = await cls._one(
                company_id=company_id,
                namespace=namespace,
                type_id=type_id,
            ).get_or_none()
            if entity_type is None:
                raise ValueError(
                    f"EntityType {type_id!r} not found for company {company_id!r} namespace {namespace!r}"
                )
            current = dict(entity_type.optional_fields)
            changed = False
            for key, value in extra.items():
                if key not in current:
                    current[key] = value
                    changed = True
            if not changed:
                return
            updated = await cls._one(
                company_id=company_id,
                namespace=namespace,
                type_id=type_id,
            ).update(using="networkle", optional_fields=current)
            if updated != 1:
                raise ValueError(
                    f"EntityType {type_id!r} not found for company {company_id!r} namespace {namespace!r}"
                )
            await EntityTypeCatalogRevision.bump_catalog_revision(company_id)
        invalidate_company(company_id)

    @classmethod
    async def ensure_in_namespace(
        cls,
        type_id: str,
        *,
        source_namespace: str,
        target_namespace: str,
        company_id: str | None = None,
    ) -> Self:
        resolved_company_id = resolve_entity_type_company(company_id)
        source = await cls._one(
            company_id=resolved_company_id,
            namespace=source_namespace,
            type_id=type_id,
        ).get_or_none()
        if source is None:
            raise ValueError(f"EntityType {type_id!r} not found in namespace {source_namespace!r}")
        existing = await cls._one(
            company_id=resolved_company_id,
            namespace=target_namespace,
            type_id=type_id,
        ).get_or_none()
        if existing is not None:
            return existing
        clone = cls.copy_into_namespace(source, target_namespace)
        return await cls.create_if_missing(clone)

    @classmethod
    async def create_if_missing(cls, row: Self) -> Self:
        """При конкурирующей вставке возвращает уже созданный тип без перезаписи."""
        try:
            return await cls.create(row)
        except UniqueViolationError:
            raced = await cls._one(
                company_id=row.company_id,
                namespace=row.namespace,
                type_id=row.type_id,
            ).get_or_none()
            if raced is None:
                raise
            return raced

    @classmethod
    async def delete_by_company_namespace_and_type_id(
        cls,
        type_id: str,
        *,
        namespace: str,
        company_id: str | None = None,
    ) -> bool:
        resolved_company_id = resolve_entity_type_company(company_id)
        async with atomic(using="networkle"):
            deleted = await cls._one(
                company_id=resolved_company_id,
                namespace=namespace,
                type_id=type_id,
            ).delete()
            if deleted > 0:
                await EntityTypeCatalogRevision.bump_catalog_revision(resolved_company_id)
        if deleted > 0:
            invalidate_company(resolved_company_id)
        return deleted > 0


def resolve_entity_type_company(company_id: str | None) -> str:
    if company_id is None:
        return require_active_company().company_id
    if company_id == "":
        raise ValueError("company_id is required")
    return company_id


_CatalogKey = tuple[str, str | None]

_lock = threading.Lock()
_store: dict[_CatalogKey, tuple[int, tuple[EntityType, ...]]] = {}


def get_entry(
    company_id: str, namespace: str | None
) -> tuple[int, tuple[EntityType, ...]] | None:
    with _lock:
        entry = _store.get((company_id, namespace))
        if entry is None:
            return None
        revision, items = entry
        return (revision, items)


def put_entry(
    company_id: str,
    namespace: str | None,
    revision: int,
    items: Sequence[EntityType],
) -> None:
    with _lock:
        _store[(company_id, namespace)] = (revision, tuple(items))


def invalidate_company(company_id: str) -> None:
    with _lock:
        for key in [cached_key for cached_key in _store if cached_key[0] == company_id]:
            del _store[key]


def clear_catalog_cache() -> None:
    with _lock:
        _store.clear()


