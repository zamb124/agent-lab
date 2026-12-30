"""Проверка прав для ручного разбора истории, общая для выдачи и команды."""

from apps.sync.services.channel_scope import ChannelScope
from core.authz.models import AuthzCheckItem, AuthzObject, AuthzSubject
from core.authz.service import AuthzService
from core.authz.types import AuthzRelation
from core.identity.flow_employee import is_flow_employee_user_id
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.worktracker.models import WorkQueue


async def is_support_operator(authz: AuthzService, actor_id: str) -> bool:
    return not is_flow_employee_user_id(actor_id) and await authz.check(
        AuthzSubject.user(actor_id), AuthzRelation.OPERATOR, AuthzObject.work_queue(WorkQueue.SUPPORT_ID),
    )


async def eligible_support_authors(
    authz: AuthzService, scope: ChannelScope, actor_id: str, author_ids: set[str],
) -> set[str]:
    authors = sorted(uid for uid in author_ids if uid != actor_id and not is_flow_employee_user_id(uid))
    if (
        not authors or scope.channel.channel_type != "support" or scope.tenant_company_id == SYSTEM_COMPANY_ID
        or not await is_support_operator(authz, actor_id)
    ):
        return set()
    allowed: set[str] = set()
    for start in range(0, len(authors), 100):
        batch = authors[start:start + 100]
        checks = [
            AuthzCheckItem(
                subject=AuthzSubject.user(uid), relation=AuthzRelation.MEMBER,
                obj=AuthzObject.company(scope.tenant_company_id), correlation_id=uid,
            )
            for uid in batch
        ]
        allowed.update(uid for uid, ok in zip(batch, await authz.batch_check(checks), strict=True) if ok)
    return allowed
