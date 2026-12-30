"""Проекция персональных notify/* из platform:events на подписанные устройства."""

import time

from apps.realtime.models.platform_event_log import PlatformEventLog
from core.authz.models import AuthzCheckItem, AuthzSubject
from core.authz.service import AuthzService
from core.authz.types import AuthzConsistency, AuthzSubjectKind
from core.clients.redis_client import RedisClient
from core.errors.boundary import PlatformAccessDeniedError, PlatformUnavailableError
from core.events.contract import PlatformEvent
from core.identity.legal_access import current_workspace
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.push.delivery import deliver_push
from core.push.message import PUSH_LIFETIME_SECONDS, PushMessage
from core.types import require_json_object
from core.websocket.publisher import Notification


def personal_notification(event: PlatformEvent) -> Notification | None:
    if not event.type.startswith("notify/") or event.delivery is None or not event.delivery.user_ids:
        return None
    payload = require_json_object(event.payload, "notify payload")
    return Notification.model_validate({**payload, "type": payload["kind"]})


async def delivery_audience(event: PlatformEvent, authz: AuthzService) -> set[str] | None:
    """None keeps the original channel. An empty set suppresses delivery, including on replay."""
    delivery = event.delivery
    if delivery is None or (delivery.company_id and delivery.company_id != event.company_id):
        return set()
    recipients = set(delivery.user_ids) if delivery.user_ids else None
    if event.company_id != SYSTEM_COMPANY_ID:
        if delivery.broadcast:
            return set()
        try:
            company = await current_workspace(event.company_id, delegated_at=event.meta.occurred_at)
        except (PlatformAccessDeniedError, PlatformUnavailableError):
            return set()
        # Граница межкорпоративного объекта определяется его правами, включая внешних участников.
        if recipients is not None and not delivery.requirements and "agreement_id" in company.metadata:
            recipients.intersection_update(uid for uid, roles in company.members.items() if roles)
    if delivery.requirements and recipients:
        consistency = AuthzConsistency.HIGHER_CONSISTENCY
        if len(recipients) == 1:
            actor = AuthzSubject.user(next(iter(recipients)))
            checks = [
                AuthzCheckItem(actor, grant.relation, grant.obj, str(index))
                for index, grant in enumerate(delivery.requirements)
            ]
            if not all(await authz.batch_check(checks, consistency=consistency)):
                return set()
        else:
            for grant in delivery.requirements:
                subjects = await authz.list_users(grant.obj, grant.relation, consistency=consistency)
                recipients.intersection_update(s.value for s in subjects if s.kind is AuthzSubjectKind.USER)
    notice = personal_notification(event)
    if recipients and notice and notice.presentation and notice.presentation.timer_id:
        recipients.intersection_update(await PlatformEventLog.timer_recipients_by_revision_desc(
            event_id=event.event_id, company_id=event.company_id,
            service=notice.service, timer_id=notice.presentation.timer_id,
        ))
    return recipients


class PushConsumer:
    def __init__(self, redis: RedisClient, authz: AuthzService) -> None:
        self._redis: RedisClient = redis
        self._authz: AuthzService = authz

    async def handle_event(self, event: PlatformEvent) -> None:
        if time.time() * 1000 - event.meta.ts >= PUSH_LIFETIME_SECONDS * 1000:
            return
        notification = personal_notification(event)
        if notification is None:
            return
        failed = 0
        for user_id in await delivery_audience(event, self._authz) or ():
            message = PushMessage.from_notification(
                event.event_id, notification, company_id=event.company_id, recipient_id=user_id,
            )
            report = await deliver_push(user_id, message, redis=self._redis)
            failed += report.failed
        if failed:
            # Группа повторит событие. Успешные подписки уже имеют квитанции.
            raise RuntimeError(f"Push delivery incomplete for {failed} subscriptions")
