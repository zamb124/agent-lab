"""Список сущностей после прав: CursorPage, страница и курсор на живой базе."""

from __future__ import annotations

import pytest

from apps.networkle.models.networkle_entity import NetworkleEntity
from apps.networkle.models.entity_type import EntityType
from core.authz.service import AuthzService
from core.context import reset_context, set_context
from core.identity.company_membership import set_company_member_roles
from core.models.context_models import Context
from core.models.identity_models import Company, Namespace, NamespaceKind, User
from core.pagination import CursorPage, encode_cursor

pytestmark = pytest.mark.asyncio


async def test_list_entities_page_returns_readable_entities_in_cursor_pages(
    authz_service: AuthzService,
    networkle_di,
    unique_id: str,
) -> None:
    """Две свои сущности: первая страница из одной, вторая добирает оставшуюся."""
    company_id = f"co-list-{unique_id}"
    owner_id = f"owner-list-{unique_id}"
    namespace = f"ns-list-{unique_id}"
    company = Company(
        company_id=company_id,
        name="NETWORKLE List",
        subdomain=f"list-{unique_id}",
        members={},
    )
    owner = User(user_id=owner_id, name="Owner", companies={})
    _ = await Company.set(company)
    _ = await User.set(owner)
    _ = await set_company_member_roles(
        authz=authz_service,
        company=company,
        user=owner,
        roles=["owner"],
    )
    token = set_context(
        Context(
            user=owner,
            active_company=company,
            channel="api",
            active_namespace=namespace,
        )
    )
    created: list[str] = []
    try:
        _ = await networkle_di.namespace_service.save(
            Namespace(
                name=namespace,
                company_id=company_id,
                kind=NamespaceKind.COMPANY_WORKSPACE,
            )
        )
        _ = await networkle_di.namespace_service.ensure_exists(namespace)
        _ = await EntityType.create(
            EntityType(
                company_id=company_id,
                namespace=namespace,
                type_id="widget",
                name="Widget",
                is_system=False,
            )
        )
        for label in ("alpha", "beta"):
            entity = await networkle_di.entity_service.create_entity(
                "widget",
                f"{label} {unique_id}",
                namespace=namespace,
                user_id=owner_id,
            )
            created.append(entity.entity_id)
        first = await networkle_di.entity_service.list_entities(
            entity_type="widget",
            namespace=namespace,
            limit=1,
        )
        assert isinstance(first, CursorPage)
        assert len(first.items) == 1
        assert first.has_more is True
        assert first.next_cursor == encode_cursor(
            first.items[0].created_at, first.items[0].entity_id
        )
        second = await networkle_di.entity_service.list_entities(
            entity_type="widget",
            namespace=namespace,
            limit=1,
            cursor=first.next_cursor,
        )
        assert len(second.items) == 1
        assert second.has_more is False
        assert second.next_cursor is None
        assert {row.entity_id for row in [*first.items, *second.items]} == set(created)
    finally:
        reset_context(token)
        for entity_id in created:
            _ = await NetworkleEntity.delete_returning(entity_id)
