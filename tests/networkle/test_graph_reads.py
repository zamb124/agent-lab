"""Чтение графа NETWORKLE: рёбра сущности, типы связи и страница подсказок."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from apps.networkle.models.relationship import Relationship
from apps.networkle.models.relationship_type import RelationshipType
from apps.networkle.models.suggest import NetworkleSuggest


def _edge(
    *,
    relationship_id: str,
    company_id: str,
    source_entity_id: str,
    target_entity_id: str,
    namespace: str,
) -> Relationship:
    now = datetime.now(UTC)
    return Relationship(
        relationship_id=relationship_id,
        company_id=company_id,
        source_entity_id=source_entity_id,
        target_entity_id=target_entity_id,
        relationship_type="mentions",
        namespace=namespace,
        created_at=now,
        updated_at=now,
        attributes={},
    )


async def test_touching_edges_keep_company_and_namespace(unique_id: str) -> None:
    """Рёбра сущности видны с обеих сторон. Чужая компания и другой namespace отсекаются."""
    company_id = f"co-{unique_id}"
    entity_id = f"ent-{unique_id}"
    other = f"other-{unique_id}"
    outgoing = _edge(
        relationship_id=f"out-{unique_id}",
        company_id=company_id,
        source_entity_id=entity_id,
        target_entity_id=f"dst-{unique_id}",
        namespace="sales",
    )
    incoming = _edge(
        relationship_id=f"in-{unique_id}",
        company_id=company_id,
        source_entity_id=f"src-{unique_id}",
        target_entity_id=entity_id,
        namespace="support",
    )
    foreign = _edge(
        relationship_id=f"foreign-{unique_id}",
        company_id=other,
        source_entity_id=entity_id,
        target_entity_id=f"dst2-{unique_id}",
        namespace="sales",
    )
    rows = [outgoing, incoming, foreign]
    try:
        for row in rows:
            _ = await Relationship.create(row)
        touched = await Relationship.list_touching_unordered(entity_id)
        assert {row.relationship_id for row in touched} == {
            outgoing.relationship_id,
            incoming.relationship_id,
            foreign.relationship_id,
        }
        own = await Relationship.list_touching_in_company_unordered(entity_id, company_id)
        assert {row.relationship_id for row in own} == {
            outgoing.relationship_id,
            incoming.relationship_id,
        }
        sales = await Relationship.list_touching_unordered(entity_id, namespace="sales")
        assert {row.relationship_id for row in sales} == {
            outgoing.relationship_id,
            foreign.relationship_id,
        }
        assert await Relationship.list_touching_unordered(f"missing-{unique_id}") == []
        deleted = await Relationship.delete_touching_in_company(entity_id, company_id)
        assert deleted == 2
        assert await Relationship.list_touching_in_company_unordered(entity_id, company_id) == []
        left = await Relationship.list_touching_unordered(entity_id)
        assert [row.relationship_id for row in left] == [foreign.relationship_id]
    finally:
        for row in rows:
            _ = await Relationship.objects.filter(relationship_id=row.relationship_id).delete()


async def test_relationship_types_exclude_custom_when_system_only_is_off(
    unique_id: str,
) -> None:
    """Без системных типов остаётся только свой. С системными порядок type_id возрастающий."""
    company_id = f"reltype-{unique_id}"
    now = datetime.now(UTC)
    custom = RelationshipType(
        company_id=company_id,
        type_id=f"zeta-{unique_id}",
        name="Zeta",
        is_system=False,
        created_at=now,
    )
    system = RelationshipType(
        company_id=company_id,
        type_id=f"alpha-{unique_id}",
        name="Alpha",
        is_system=True,
        created_at=now,
    )
    rows = [custom, system]
    try:
        for row in rows:
            _ = await RelationshipType.objects.create(instance=row)
        custom_only = await RelationshipType.list_unordered(
            company_id, include_system=False
        )
        assert [row.type_id for row in custom_only] == [custom.type_id]
        ordered = await RelationshipType.list_by_type_id_asc(
            company_id, include_system=True
        )
        assert [row.type_id for row in ordered] == [system.type_id, custom.type_id]
    finally:
        for row in rows:
            _ = await RelationshipType.objects.filter(
                relationship_type_row_id=row.relationship_type_row_id
            ).delete()


def _suggest(
    *,
    suggest_id: str,
    company_id: str,
    namespace: str,
    status: str,
    created_at: datetime,
    targets: list[str],
) -> NetworkleSuggest:
    return NetworkleSuggest(
        suggest_id=suggest_id,
        company_id=company_id,
        namespace=namespace,
        suggest_type="duplicate",
        status=status,
        created_at=created_at,
        updated_at=created_at,
        target_entity_ids=targets,
        payload={},
    )


async def test_suggest_page_filters_status_and_latest_target_wins(unique_id: str) -> None:
    """Pending не включает approved. Последняя подсказка тех же целей новее."""
    company_id = f"sug-{unique_id}"
    namespace = f"ns-{unique_id}"
    targets = [f"a-{unique_id}", f"b-{unique_id}"]
    now = datetime.now(UTC)
    older = _suggest(
        suggest_id=f"old-{unique_id}",
        company_id=company_id,
        namespace=namespace,
        status="pending",
        created_at=now - timedelta(hours=2),
        targets=targets,
    )
    newer = _suggest(
        suggest_id=f"new-{unique_id}",
        company_id=company_id,
        namespace=namespace,
        status="approved",
        created_at=now - timedelta(hours=1),
        targets=targets,
    )
    other_namespace = _suggest(
        suggest_id=f"out-{unique_id}",
        company_id=company_id,
        namespace=f"other-{unique_id}",
        status="pending",
        created_at=now,
        targets=targets,
    )
    rows = [older, newer, other_namespace]
    try:
        for row in rows:
            _ = await NetworkleSuggest.create(row)
        pending = await NetworkleSuggest.page_by_status_created_at_desc(
            company_id, namespace, "pending", limit=10, offset=0
        )
        assert pending.total == 1
        assert [item.suggest_id for item in pending.items] == [older.suggest_id]
        both = await NetworkleSuggest.page_by_status_created_at_desc(
            company_id, namespace, "", limit=10, offset=0
        )
        assert both.total == 2
        assert [item.suggest_id for item in both.items] == [
            newer.suggest_id,
            older.suggest_id,
        ]
        found = await NetworkleSuggest.by_suggest_id(company_id, namespace, older.suggest_id)
        assert found is not None
        assert found.status == "pending"
        assert (
            await NetworkleSuggest.by_suggest_id(company_id, namespace, other_namespace.suggest_id)
            is None
        )
        latest = await NetworkleSuggest.latest_for_targets_by_created_at_desc(
            company_id=company_id,
            namespace=namespace,
            suggest_type="duplicate",
            target_entity_ids=targets,
            statuses=["pending", "approved"],
        )
        assert latest is not None
        assert latest.suggest_id == newer.suggest_id
        batch = await NetworkleSuggest.list_for_target_batches_by_created_at_desc(
            company_id=company_id,
            namespace=namespace,
            suggest_type="duplicate",
            target_entity_ids_batches=[targets],
            statuses=["pending"],
        )
        assert [item.suggest_id for item in batch] == [older.suggest_id]
        with pytest.raises(ValueError, match="statuses are required"):
            _ = await NetworkleSuggest.latest_for_targets_by_created_at_desc(
                company_id=company_id,
                namespace=namespace,
                suggest_type="duplicate",
                target_entity_ids=targets,
                statuses=[],
            )
    finally:
        for row in rows:
            _ = await NetworkleSuggest.objects.filter(suggest_id=row.suggest_id).delete()
