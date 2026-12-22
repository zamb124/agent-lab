"""Рассылка realtime-событий NetWorkle note на шину `platform:events`.

Публикует **два** типа на один факт (разная семантика):

1. ``notify/networkle/networkle_note_updated_received`` через ``notify_company`` — toast /
   notification-center (company delivery; offline push не фанится на roster).
2. ``networkle/note/updated`` — доменное push-событие с ``delivery.company_id``
   для slice ``networkle/notes_list`` (snapshot ``note`` при create/update;
   при delete — только ``note_id`` + ``action``).

``networkle_namespace.can_view`` включает ``company#member`` — ``list_users``
разворачивает весь roster компании и под xdist/долгоживущим store даёт
``deadline_exceeded``. Канон доставки — ``publish_event_to_company`` (как wiki).
"""

from __future__ import annotations

from typing import Literal, TypedDict

from apps.networkle.events import NETWORKLE_NOTE_UPDATED
from apps.networkle.models.api import EntityResponse
from apps.networkle.models.networkle_entity import NetworkleEntity
from apps.networkle.services.namespace_notification_recipients import (
    normalize_namespace_for_broadcast,
)
from core.authz.service import AuthzService
from core.events import publish_event_to_company
from core.logging import get_logger
from core.types import JsonObject, require_json_object
from core.websocket.publisher import Notification, NotificationType, notify_company

logger = get_logger(__name__)

NetworkleNoteAction = Literal["created", "updated", "deleted"]


class MarkdownFormatProgressPayload(TypedDict):
    """Дополнение payload ``networkle/note/updated`` при format_markdown."""

    phase: Literal["started", "partial", "complete"]
    chunks_done: int
    chunks_total: int


class DraftRepairProgressPayload(TypedDict):
    """Дополнение payload при AI-починке черновика анализа."""

    phase: Literal["started", "failed", "complete"]


def _note_snapshot(note: NetworkleEntity) -> JsonObject:
    return EntityResponse.model_validate(note).model_dump(mode="json")


async def broadcast_networkle_note_event(
    company_id: str,
    namespace: str,
    note_id: str,
    note_date_iso: str | None,
    action: NetworkleNoteAction,
    *,
    authz: AuthzService,
    note: NetworkleEntity | None = None,
    skip_notification_center: bool = False,
    markdown_format: MarkdownFormatProgressPayload | None = None,
    draft_repair: DraftRepairProgressPayload | None = None,
) -> None:
    _ = authz
    if action == "deleted":
        if note is not None:
            raise ValueError("broadcast_networkle_note_event: note must be None when action=deleted")
    elif note is None:
        raise ValueError(f"broadcast_networkle_note_event: note required when action={action}")
    elif note.entity_id != note_id:
        raise ValueError(
            f"broadcast_networkle_note_event: note.entity_id={note.entity_id} != note_id={note_id}"
        )

    normalized_namespace = normalize_namespace_for_broadcast(namespace)
    notification_data: JsonObject = {
        "event": "networkle/note/updated",
        "company_id": company_id,
        "namespace": normalized_namespace,
        "note_id": note_id,
        "note_date": note_date_iso,
        "action": action,
    }
    if action == "created":
        title = "Новая заметка"
        message = "В пространстве появилась заметка"
    elif action == "updated":
        title = "Заметка обновлена"
        message = "Заметка изменена"
    else:
        title = "Заметка удалена"
        message = "Заметка удалена"
    domain_event_payload: JsonObject = {
        "company_id": company_id,
        "namespace": normalized_namespace,
        "note_id": note_id,
        "note_date": note_date_iso,
        "action": action,
    }
    if note is not None:
        domain_event_payload["note"] = _note_snapshot(note)
    if markdown_format is not None:
        domain_event_payload["markdown_format"] = require_json_object(
            markdown_format,
            "networkle_note_broadcast.markdown_format",
        )
    if draft_repair is not None:
        domain_event_payload["draft_repair"] = require_json_object(
            draft_repair,
            "networkle_note_broadcast.draft_repair",
        )
    if not skip_notification_center:
        await notify_company(
            company_id=company_id,
            notification=Notification(
                type=NotificationType.NETWORKLE_NOTE_UPDATED,
                title=title,
                message=message,
                service="networkle",
                data=notification_data,
            ),
        )
    await publish_event_to_company(
        company_id,
        NETWORKLE_NOTE_UPDATED,
        domain_event_payload,
    )
    logger.debug(
        "networkle.note.broadcast.action.note_id",
        action=action,
        note_id=note_id,
        namespace=normalized_namespace,
    )
