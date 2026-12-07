"""Разрешение platform user-инициатора для machine-trigger запусков."""

from core.authz.models import AuthzObject
from core.authz.service import AuthzService
from core.authz.types import AuthzRelation, AuthzSubjectKind
from core.models.identity_models import User


async def flow_owner_user(
    authz_service: AuthzService,
    *,
    company_id: str,
    flow_id: str,
) -> User:
    """Владелец flow из OpenFGA — identity machine-trigger запуска без внешнего актора."""
    subjects = await authz_service.list_users(
        AuthzObject.flow(flow_id, company_id=company_id),
        AuthzRelation.OWNER,
    )
    owner_ids = sorted(
        subject.value
        for subject in subjects
        if subject.kind is AuthzSubjectKind.USER and subject.value
    )
    if not owner_ids:
        raise ValueError(f"trigger dispatch: flow {flow_id} has no owner")
    owner = await User.get(owner_ids[0])
    if owner is None:
        raise ValueError(f"trigger dispatch: flow owner {owner_ids[0]} not found")
    return owner


__all__ = ["flow_owner_user"]
