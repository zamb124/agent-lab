"""Параллельный initialize_company не валит UniqueViolation на company_mapping."""

from __future__ import annotations

import asyncio

import pytest

from apps.networkle.di import NetworkleDi
from apps.networkle.models.catalog_revision import EntityTypeCatalogRevision
from apps.networkle.models.company_mapping import CompanyMapping
from apps.networkle.models.entity_type import EntityType
from apps.networkle.models.networkle_entity import NetworkleEntity
from apps.networkle.system_templates import (
    COMMON_NAMESPACE_ANCHOR_TYPES,
    SYSTEM_ENTITY_TYPE_TEMPLATES,
)
from core.authz.service import AuthzService
from core.context import clear_context, set_context
from core.identity.company_membership import set_company_member_roles
from core.models.context_models import Context
from core.models.identity_models import Company, Namespace, User
from core.namespace.service import personal_namespace_name

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.timeout(60, func_only=True),
]

_PARALLEL_WORKERS = 8


async def test_initialize_company_parallel_workers_share_one_mapping(
    authz_service: AuthzService,
    networkle_di: NetworkleDi,
    unique_id: str,
) -> None:
    """N воркеров как NETWORKLE granian: один mapping, без IntegrityError в lifespan."""
    company_id = f"co-init-{unique_id}"
    owner_id = f"owner-{unique_id}"
    company = Company(
        company_id=company_id,
        name="NETWORKLE Init Parallel",
        subdomain=f"init-{unique_id}",
        owner_user_id=owner_id,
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
    _ = set_context(
        Context(
            user=owner,
            active_company=company,
            channel="api",
        )
    )

    async def initialize() -> dict[str, int | bool]:
        result = await networkle_di.company_init_service.initialize_company(company_id)
        personal = await Namespace.by_name(personal_namespace_name(owner_id))
        assert personal is not None and personal.owner_user_id == owner_id
        return result

    try:
        results = await asyncio.gather(*(initialize() for _ in range(_PARALLEL_WORKERS)))
    finally:
        clear_context()

    assert sum(not result["already_initialized"] for result in results) == 1
    assert sum(result["personal_namespaces"] for result in results) == 1
    mapping: CompanyMapping | None = await CompanyMapping.get(company_id)
    assert mapping is not None
    organizations = (
        await NetworkleEntity.cursor_page_by_created_at_and_entity_id_desc(
            entity_type="organization",
            namespace="default",
            company_id=company_id,
            limit=10,
        )
    ).items
    assert len(organizations) == 1
    assert mapping.entity_id == organizations[0].entity_id


async def test_system_types_publish_once_and_preserve_existing(networkle_di: NetworkleDi, unique_id: str) -> None:
    company_id = f"catalog-{unique_id}"
    templates = (*SYSTEM_ENTITY_TYPE_TEMPLATES, *COMMON_NAMESPACE_ANCHOR_TYPES)
    custom = await EntityType.create(EntityType(
        company_id=company_id, namespace="default", type_id=templates[0]["type_id"], name="Custom",
    ))
    revision = await EntityTypeCatalogRevision.catalog_revision(company_id)
    service = networkle_di.company_init_service
    created = await asyncio.gather(*(service._init_entity_types(company_id, reseed=False) for _ in range(2)))
    assert sorted(created) == [0, len(templates) - 1]
    assert await EntityTypeCatalogRevision.catalog_revision(company_id) == revision + 1
    rows = await EntityType.catalog_by_is_system_desc_and_type_id_asc(company_id=company_id, namespace="default")
    expected = {template["type_id"]: template["name"] for template in templates}
    expected[custom.type_id] = "Custom"
    assert {row.type_id: row.name for row in rows} == expected
