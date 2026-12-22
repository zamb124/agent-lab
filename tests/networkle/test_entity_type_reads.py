"""Чтение типов сущностей: одна строка, страница и список по type_id."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from apps.networkle.models.entity_type import EntityType


def _type(
    *,
    company_id: str,
    namespace: str,
    type_id: str,
    is_system: bool,
) -> EntityType:
    return EntityType(
        company_id=company_id,
        namespace=namespace,
        type_id=type_id,
        name=type_id,
        is_system=is_system,
        created_at=datetime.now(UTC),
    )


async def test_entity_type_page_puts_system_first_and_skips_other_namespace(
    unique_id: str,
) -> None:
    """Системный тип раньше своего. Чужой namespace и чужая компания в страницу не входят."""
    company_id = f"et-{unique_id}"
    namespace = f"ns-{unique_id}"
    custom = _type(
        company_id=company_id,
        namespace=namespace,
        type_id=f"alpha-{unique_id}",
        is_system=False,
    )
    system = _type(
        company_id=company_id,
        namespace=namespace,
        type_id=f"zeta-{unique_id}",
        is_system=True,
    )
    other_namespace = _type(
        company_id=company_id,
        namespace=f"other-{unique_id}",
        type_id=f"alpha-{unique_id}",
        is_system=True,
    )
    rows = [custom, system, other_namespace]
    try:
        for row in rows:
            _ = await EntityType.objects.create(instance=row)
        found = await EntityType.by_company_namespace_and_type_id(
            company_id=company_id,
            namespace=namespace,
            type_id=custom.type_id,
        )
        assert found is not None
        assert found.is_system is False
        assert (
            await EntityType.by_company_namespace_and_type_id(
                company_id=f"missing-{unique_id}",
                namespace=namespace,
                type_id=custom.type_id,
            )
            is None
        )
        page = await EntityType.page_by_is_system_desc_and_type_id_asc(
            company_id, namespace=namespace, limit=10, offset=0
        )
        assert page.total == 2
        assert [item.type_id for item in page.items] == [system.type_id, custom.type_id]
        second = await EntityType.page_by_is_system_desc_and_type_id_asc(
            company_id, namespace=namespace, limit=1, offset=1
        )
        assert second.total == 2
        assert [item.type_id for item in second.items] == [custom.type_id]
        listed = await EntityType.list_by_type_ids_unordered(
            company_id, namespace=namespace, type_ids=[custom.type_id]
        )
        assert [item.type_id for item in listed] == [custom.type_id]
        with pytest.raises(ValueError, match="type_ids are required"):
            _ = await EntityType.list_by_type_ids_unordered(
                company_id, namespace=namespace, type_ids=[]
            )
        with pytest.raises(ValueError, match="limit must be positive"):
            _ = await EntityType.page_by_is_system_desc_and_type_id_asc(
                company_id, namespace=namespace, limit=0, offset=0
            )
    finally:
        for row in rows:
            _ = await EntityType.objects.filter(
                entity_type_row_id=row.entity_type_row_id
            ).delete()
