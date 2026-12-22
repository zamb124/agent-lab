"""NETWORKLE grants / public projection — только OpenFGA."""


from __future__ import annotations

from tests.fixtures.billing import make_test_billing_service
import pytest

from apps.networkle.models.networkle_entity import NetworkleEntity, index_networkle_entity
from apps.networkle.services.access_grant_service import AccessGrantService
from apps.networkle.services.networkle_entity_access_service import NetworkleEntityAccessService
from apps.networkle.services.namespace_notification_recipients import (
    resolve_user_ids_for_namespace_broadcast,
)
from core.authz import AuthzRelation, AuthzService, AuthzSubject
from core.authz.errors import AuthzDenied
from core.authz.models import AuthzObject
from core.identity.company_membership import set_company_member_roles
from core.models.identity_models import Company, User
from core.rag.constants import RAG_IN_PROCESS_PROVIDER_ID
from core.rag.factory import get_rag_provider
from tests.fixtures.auth import set_test_company_member_roles  # noqa: F401


async def _seed_company_users(
    networkle_di,
    authz_service: AuthzService,
    *,
    company_id: str,
    owner_id: str,
    member_id: str,
) -> Company:
    company = Company(
        company_id=company_id,
        name="NETWORKLE Grants",
        subdomain=f"grants-{company_id}",
        members={},
    )
    owner = User(user_id=owner_id, name="Owner", companies={})
    member = User(user_id=member_id, name="Member", companies={})
    _ = await Company.set(company)
    _ = await User.set(owner)
    _ = await User.set(member)
    _ = await set_company_member_roles(
        authz=authz_service,
        company=company,
        user=owner,
        roles=["owner"],
    )
    company = await Company.get(company_id)
    assert company is not None
    _ = await set_company_member_roles(
        authz=authz_service,
        company=company,
        user=member,
        roles=["member"],
    )
    company = await Company.get(company_id)
    assert company is not None
    return company


@pytest.mark.asyncio
async def test_share_requires_can_share(
    authz_service: AuthzService,
    networkle_di,
    unique_id: str,
) -> None:
    company_id = f"co-share-{unique_id}"
    owner_id = f"owner-{unique_id}"
    member_id = f"member-{unique_id}"
    stranger_id = f"stranger-{unique_id}"
    namespace = f"ns-{unique_id}"
    entity_id = f"ent-{unique_id}"

    _ = await _seed_company_users(
        networkle_di,
        authz_service,
        company_id=company_id,
        owner_id=owner_id,
        member_id=member_id,
    )
    entity = NetworkleEntity(
        entity_id=entity_id,
        company_id=company_id,
        namespace=namespace,
        entity_type="note",
        name="Shared",
        user_id=owner_id,
    )
    entity = await NetworkleEntity.create(entity)
    await index_networkle_entity(
        get_rag_provider(RAG_IN_PROCESS_PROVIDER_ID, billing_service=make_test_billing_service()), entity, replace=False,
    )
    access = NetworkleEntityAccessService(authz=authz_service)
    await access.sync_entity_created(entity)

    grants = AccessGrantService(
        authz=authz_service,
    )
    with pytest.raises(AuthzDenied):
        await grants.grant_entity_to_user(
            entity_id=entity_id,
            target_user_id=stranger_id,
            role="viewer",
            created_by=stranger_id,
        )

    response = await grants.grant_entity_to_user(
        entity_id=entity_id,
        target_user_id=stranger_id,
        role="viewer",
        created_by=owner_id,
    )
    assert response.grant_type == "user"
    assert response.target_user_id == stranger_id
    listed = await grants.list_grants("entity", entity_id)
    assert any(item.target_user_id == stranger_id for item in listed)


@pytest.mark.asyncio
async def test_public_projection_via_fga_list_users(
    authz_service: AuthzService,
    networkle_di,
    unique_id: str,
) -> None:
    company_id = f"co-pub-{unique_id}"
    owner_id = f"owner-{unique_id}"
    member_id = f"member-{unique_id}"
    namespace = f"ns-{unique_id}"
    entity_id = f"ent-{unique_id}"

    _ = await _seed_company_users(
        networkle_di,
        authz_service,
        company_id=company_id,
        owner_id=owner_id,
        member_id=member_id,
    )
    entity = NetworkleEntity(
        entity_id=entity_id,
        company_id=company_id,
        namespace=namespace,
        entity_type="note",
        name="Public note",
        description="secret body",
        user_id=owner_id,
    )
    entity = await NetworkleEntity.create(entity)
    await index_networkle_entity(
        get_rag_provider(RAG_IN_PROCESS_PROVIDER_ID, billing_service=make_test_billing_service()), entity, replace=False,
    )
    access = NetworkleEntityAccessService(authz=authz_service)
    await access.sync_entity_created(entity)
    grants = AccessGrantService(
        authz=authz_service,
    )
    _ = await grants.grant_entity_public(entity_id, created_by=owner_id)

    filtered = await access.filter_fields(entity, user_id=None, company_id=None)
    assert isinstance(filtered, dict)
    assert filtered.get("entity_id") == entity_id

    full = await access.filter_fields(entity, user_id=member_id, company_id=company_id)
    assert isinstance(full, NetworkleEntity)


@pytest.mark.asyncio
async def test_namespace_recipients_via_list_users(
    authz_service: AuthzService,
    networkle_di,
    unique_id: str,
) -> None:
    company_id = f"co-rec-{unique_id}"
    owner_id = f"owner-{unique_id}"
    member_id = f"member-{unique_id}"
    namespace = f"ns-{unique_id}"

    _ = await _seed_company_users(
        networkle_di,
        authz_service,
        company_id=company_id,
        owner_id=owner_id,
        member_id=member_id,
    )
    from apps.networkle.authz.tuples import (
        networkle_namespace_company_editor_tuple,
        networkle_namespace_company_link,
        networkle_namespace_company_viewer_tuple,
    )

    await authz_service.write(
        [
            networkle_namespace_company_link(company_id, namespace),
            networkle_namespace_company_viewer_tuple(company_id, namespace),
            networkle_namespace_company_editor_tuple(company_id, namespace),
        ]
    )

    recipients = await resolve_user_ids_for_namespace_broadcast(
        company_id=company_id,
        namespace=namespace,
        authz=authz_service,
    )
    assert owner_id in recipients
    assert member_id in recipients
    assert await authz_service.check(
        AuthzSubject.user(member_id),
        AuthzRelation.CAN_VIEW,
        AuthzObject.networkle_namespace(company_id, namespace),
    )
