"""Publish object invalidations to readers and recheck access on delivery and replay."""

from core.authz.models import AuthzObject
from core.authz.service import AuthzService
from core.authz.types import AuthzRelation, AuthzSubjectKind
from core.events.contract import DeliveryRequirement
from core.events.publisher import publish_event_to_users
from core.request_scope import CompanyScope
from core.types import JsonValue


async def publish_to_readers(
    scope: CompanyScope, authz: AuthzService, obj: AuthzObject, event_type: str, payload: JsonValue,
    *, relation: AuthzRelation = AuthzRelation.CAN_VIEW,
) -> None:
    subjects = await authz.list_users(obj, relation)
    recipients = {s.value for s in subjects if s.kind is AuthzSubjectKind.USER}
    recipients.add(scope.user_id)
    await publish_event_to_users(
        sorted(recipients), event_type, payload, company_id=scope.company_id,
        requirements=(DeliveryRequirement(obj=obj, relation=relation),),
    )
