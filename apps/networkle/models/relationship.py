"""Ребро графа NetWorkle. Ответ API — эта же строка."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index, Q, atomic, execute_raw
from oxyde.exceptions import UniqueViolationError

from core.context import require_active_company
from core.logging import get_logger
from core.models.platform_model import PlatformModel, instant_field
from core.pagination import CursorPage, decode_cursor, encode_cursor
from core.types import JsonObject, JsonValue, parse_json_object, require_json_object
from core.utils.time import utcnow

logger = get_logger(__name__)


class Relationship(PlatformModel):
    """Строка ``relationships``, алиас ``networkle``, ``__global_model__``."""

    __database_alias__: ClassVar[str | None] = "networkle"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "relationships"
        unique_together: list[tuple[str, str, str, str, str]] = [
            (
                "company_id",
                "namespace",
                "source_entity_id",
                "target_entity_id",
                "relationship_type",
            )
        ]
        indexes: list[Index] = [
            Index(["source_entity_id"]),
            Index(["target_entity_id"]),
            Index(["source_entity_id", "target_entity_id"]),
            Index(["company_id", "namespace"]),
        ]

    relationship_id: str = DbField(db_pk=True, max_length=100)
    company_id: str = DbField(max_length=100)
    source_entity_id: str = DbField(max_length=100)
    target_entity_id: str = DbField(max_length=100)
    relationship_type: str = DbField(max_length=100)
    created_at: datetime = instant_field(default_factory=utcnow)
    updated_at: datetime = instant_field(default_factory=utcnow)
    namespace: str = DbField(default="default", max_length=100)
    weight: float = DbField(
        default=1.0,
        description="Сила или стоимость связи; в кратчайшем пути по графу накапливается как расстояние.",
    )
    confidence: float = DbField(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="Достоверность связи; на длину пути и на поиск сущностей не влияет.",
    )
    attributes: JsonObject = DbField(default_factory=dict, db_type="JSONB")

    @classmethod
    async def create(cls, row: Self) -> Self:
        return await cls.objects.create(instance=row)

    @classmethod
    async def any_target_entity_id_by_source_and_type(
        cls,
        company_id: str,
        source_entity_id: str,
        relationship_type: str,
    ) -> str | None:
        """Один target_entity_id ребра компании с этим source и типом. Нет ребра — None. Если ребер несколько, какое взято, не задано."""
        row = await cls.objects.filter(
            company_id=company_id,
            source_entity_id=source_entity_id,
            relationship_type=relationship_type,
        ).first()
        if row is None:
            return None
        return row.target_entity_id

    @classmethod
    async def delete_by_source_and_types(
        cls,
        company_id: str,
        source_entity_id: str,
        relationship_types: list[str],
    ) -> int:
        return await cls.objects.filter(
            company_id=company_id,
            source_entity_id=source_entity_id,
            relationship_type__in=relationship_types,
        ).delete()

    @classmethod
    async def delete_by_company_and_relationship_id(
        cls,
        company_id: str,
        relationship_id: str,
    ) -> int:
        return await cls.objects.filter(
            company_id=company_id,
            relationship_id=relationship_id,
        ).delete()

    @classmethod
    async def by_namespace_source_target_and_type(
        cls,
        *,
        company_id: str,
        source_entity_id: str,
        target_entity_id: str,
        relationship_type: str,
        namespace: str,
    ) -> Self | None:
        return await cls.objects.filter(
            company_id=company_id,
            source_entity_id=source_entity_id,
            target_entity_id=target_entity_id,
            relationship_type=relationship_type,
            namespace=namespace,
        ).get_or_none()

    @classmethod
    async def list_touching_unordered(
        cls, entity_id: str, *, namespace: str | None = None
    ) -> list[Self]:
        """Рёбра, где сущность — source или target. Компания не фильтруется. Порядка нет."""
        rows = cls.objects.filter(
            Q(source_entity_id=entity_id) | Q(target_entity_id=entity_id)
        )
        if namespace is not None:
            rows = rows.filter(namespace=namespace)
        return await rows.all()

    @classmethod
    async def list_touching_in_company_unordered(
        cls, entity_id: str, company_id: str
    ) -> list[Self]:
        """Рёбра сущности в компании. Порядка нет."""
        return await (
            cls.objects.filter(
                Q(source_entity_id=entity_id) | Q(target_entity_id=entity_id)
            )
            .filter(company_id=company_id)
            .all()
        )

    @classmethod
    async def delete_touching_in_company(cls, entity_id: str, company_id: str) -> int:
        """Удаляет рёбра сущности в компании и возвращает число удалённых строк."""
        return await (
            cls.objects.filter(
                Q(source_entity_id=entity_id) | Q(target_entity_id=entity_id)
            )
            .filter(company_id=company_id)
            .delete()
        )

    @classmethod
    async def ensure_edge(cls, row: Self) -> Self:
        company_id = require_active_company().company_id
        existing = await cls.by_namespace_source_target_and_type(
            company_id=company_id,
            source_entity_id=row.source_entity_id,
            target_entity_id=row.target_entity_id,
            relationship_type=row.relationship_type,
            namespace=row.namespace,
        )
        if existing is not None:
            return existing
        try:
            return await cls.objects.create(instance=row)
        except UniqueViolationError:
            raced = await cls.by_namespace_source_target_and_type(
                company_id=company_id,
                source_entity_id=row.source_entity_id,
                target_entity_id=row.target_entity_id,
                relationship_type=row.relationship_type,
                namespace=row.namespace,
            )
            if raced is None:
                raise
            return raced

    @classmethod
    async def incident_edges_by_entity_id(
        cls,
        entity_ids: list[str],
        relationship_types: list[str] | None = None,
        cross_company: bool = False,
        relationship_namespace: str | None = None,
    ) -> dict[str, list[Relationship]]:
        """Рёбра, инцидентные каждому entity_id. Ключ есть и без рёбер. Ребро с обоими концами в наборе попадает в оба списка. Пустой список id — {}."""
        if len(entity_ids) == 0:
            return {}
        rows = cls.objects.filter(
            Q(source_entity_id__in=entity_ids) | Q(target_entity_id__in=entity_ids)
        )
        if not cross_company:
            rows = rows.filter(company_id=require_active_company().company_id)
        if relationship_types is not None and len(relationship_types) > 0:
            rows = rows.filter(relationship_type__in=relationship_types)
        if relationship_namespace is not None and relationship_namespace.strip() != "":
            rows = rows.filter(namespace=relationship_namespace)
        found = await rows.all()
        neighbors: dict[str, list[Relationship]] = {entity_id: [] for entity_id in entity_ids}
        wanted = set(entity_ids)
        for relationship in found:
            if relationship.source_entity_id in wanted:
                neighbors[relationship.source_entity_id].append(relationship)
            if relationship.target_entity_id in wanted:
                neighbors[relationship.target_entity_id].append(relationship)
        logger.debug(
            "networkle.relationship.neighbors_loaded",
            entity_count=len(entity_ids),
            relationship_count=len(found),
        )
        return neighbors

    @classmethod
    async def graph_page_by_created_at_and_relationship_id_asc(
        cls,
        *,
        limit: int,
        cursor: str | None,
    ) -> CursorPage[Relationship]:
        """Страница рёбер компании, ORDER BY created_at ASC, relationship_id ASC. Курсор продолжает страницу после последней строки."""
        table_name = cls.get_table_name()
        company_id = require_active_company().company_id
        clauses = ["company_id = $1"]
        params: list[str | datetime | int] = [company_id]
        if cursor is not None:
            cursor_ts, raw_id = decode_cursor(cursor)
            params.append(cursor_ts)
            ts_placeholder = f"${len(params)}"
            params.append(raw_id)
            id_placeholder = f"${len(params)}"
            clauses.append(
                "(created_at, relationship_id) > ("
                + f"{ts_placeholder}::timestamptz, {id_placeholder})"
            )
        params.append(limit + 1)
        limit_placeholder = f"${len(params)}"
        fetched = await execute_raw(
            f"SELECT row_to_json({table_name}) AS item FROM {table_name} WHERE "
            + " AND ".join(clauses)
            + " ORDER BY created_at, relationship_id LIMIT "
            + limit_placeholder,
            params,
            using="networkle",
        )
        parsed = [_relationship_from_row(row) for row in fetched]
        has_more = len(parsed) > limit
        page = parsed[:limit]
        next_cursor: str | None = None
        if has_more and len(page) > 0:
            last = page[-1]
            next_cursor = encode_cursor(last.created_at, last.relationship_id)
        logger.debug("networkle.relationship.graph_loaded", count=len(page), limit=limit)
        return CursorPage[Relationship](items=page, next_cursor=next_cursor, has_more=has_more)

    @classmethod
    async def merge_endpoints_in_serialization_order(
        cls,
        company_id: str,
        from_entity_id: str,
        to_entity_id: str,
    ) -> int:
        """Переносит рёбра при слиянии и возвращает число перенесённых связей.

        Проверка уникальности срабатывает на каждом UPDATE. Сначала сравниваем
        конечные ключи и оставляем минимальный relationship_id в каждой группе.
        """
        if from_entity_id == to_entity_id:
            raise ValueError("from_entity_id and to_entity_id must differ")
        endpoints = [from_entity_id, to_entity_id]
        async with atomic(using="networkle"):
            edges = await (
                cls.objects.filter(Q(source_entity_id__in=endpoints) | Q(target_entity_id__in=endpoints))
                .filter(company_id=company_id)
                .order_by("relationship_id")
                .for_update()
                .all(using="networkle")
            )
            seen: set[tuple[str, str, str, str]] = set()
            redundant: list[str] = []
            for edge in edges:
                source = to_entity_id if edge.source_entity_id == from_entity_id else edge.source_entity_id
                target = to_entity_id if edge.target_entity_id == from_entity_id else edge.target_entity_id
                key = (edge.namespace, source, target, edge.relationship_type)
                if source == target or key in seen:
                    redundant.append(edge.relationship_id)
                else:
                    seen.add(key)
            if redundant:
                _ = await cls.objects.filter(
                    company_id=company_id, relationship_id__in=redundant,
                ).delete(using="networkle")
            sources = await cls.objects.filter(
                company_id=company_id, source_entity_id=from_entity_id,
            ).update(using="networkle", source_entity_id=to_entity_id)
            targets = await cls.objects.filter(
                company_id=company_id, target_entity_id=from_entity_id,
            ).update(using="networkle", target_entity_id=to_entity_id)
        logger.info(
            "networkle.relationships.merged", from_entity_id=from_entity_id, to_entity_id=to_entity_id,
            moved=sources + targets, removed=len(redundant),
        )
        return sources + targets


def _relationship_from_row(row: JsonValue) -> Relationship:
    parsed = require_json_object(row, "relationship")
    raw_item = parsed["item"]
    if isinstance(raw_item, str):
        payload = parse_json_object(raw_item, "relationship")
    else:
        payload = require_json_object(raw_item, "relationship")
    raw_attributes = payload.get("attributes")
    if isinstance(raw_attributes, str):
        payload["attributes"] = parse_json_object(raw_attributes, "relationship.attributes")
    return Relationship.model_validate(payload)
