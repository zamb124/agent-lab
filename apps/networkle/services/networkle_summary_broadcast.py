"""Рассылка UI-событий о пересчёте сводок NetWorkle на шину `platform:events`.

Одно событие на факт: ``publish_event_to_company`` (networkle_namespace.can_view
включает company#member — ``list_users`` разворачивает весь roster).
"""

from __future__ import annotations

from apps.networkle.events import (
    NETWORKLE_DAILY_SUMMARY_UPDATED,
    NETWORKLE_PERIOD_SUMMARY_UPDATED,
)
from apps.networkle.services.namespace_notification_recipients import (
    normalize_namespace_for_broadcast,
)
from core.authz.service import AuthzService
from core.events import publish_event_to_company
from core.logging import get_logger
from core.types import JsonObject

logger = get_logger(__name__)


async def broadcast_networkle_daily_summary_updated(
    *,
    company_id: str,
    namespace: str | None,
    date_str: str,
    state: JsonObject,
    authz: AuthzService,
) -> None:
    _ = authz
    normalized_namespace = normalize_namespace_for_broadcast(namespace)
    payload: JsonObject = {
        "company_id": company_id,
        "namespace": normalized_namespace,
        "date": date_str,
        "state": state,
    }
    await publish_event_to_company(
        company_id,
        NETWORKLE_DAILY_SUMMARY_UPDATED,
        payload,
    )
    logger.debug("networkle.daily.summary.platform.event", date=date_str, namespace=normalized_namespace)


async def broadcast_networkle_period_summary_updated(
    *,
    company_id: str,
    namespace: str | None,
    date_from: str,
    date_to: str,
    state: JsonObject,
    authz: AuthzService,
) -> None:
    _ = authz
    normalized_namespace = normalize_namespace_for_broadcast(namespace)
    payload: JsonObject = {
        "company_id": company_id,
        "namespace": normalized_namespace,
        "date_from": date_from,
        "date_to": date_to,
        "state": state,
    }
    await publish_event_to_company(
        company_id,
        NETWORKLE_PERIOD_SUMMARY_UPDATED,
        payload,
    )
    logger.debug(
        "networkle.period.summary.platform.event",
        range=date_from,
        date_to=date_to,
        namespace=normalized_namespace,
    )
