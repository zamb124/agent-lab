"""Каталог событий Office на шине `platform:events`."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from core.events import publish_event_to_user, register_platform_event
from core.request_scope import NamespaceScope
from core.utils.time import UTCInput

OFFICE_DOCUMENT_SAVED = "office/document/saved"


class OfficeDocumentSavedPayload(BaseModel):
    file_id: str
    company_id: str
    updated_at: UTCInput
    title: str | None = None


register_platform_event(
    OFFICE_DOCUMENT_SAVED,
    OfficeDocumentSavedPayload,
    description="Документ Office сохранён (OnlyOffice callback).",
)


OFFICE_ENTRY_CHANGED = "office/entry/changed"
EntryKind = Literal["catalog", "document"]


class OfficeEntryChangedPayload(BaseModel):
    company_id: str
    namespace: str
    kind: EntryKind
    entry_id: str
    counts_changed: bool = False


register_platform_event(
    OFFICE_ENTRY_CHANGED,
    OfficeEntryChangedPayload,
    description="Перечитать содержимое открытого каталога после изменения файла или папки.",
)


async def publish_entry_changed(
    scope: NamespaceScope, kind: EntryKind, entry_id: str, *, counts_changed: bool = False,
) -> None:
    """Invalidate the actor's views. Never deliver names, file contents or permissions over this event."""
    await publish_event_to_user(
        scope.user_id,
        OFFICE_ENTRY_CHANGED,
        {
            "company_id": scope.company_id, "namespace": scope.namespace, "kind": kind, "entry_id": entry_id,
            "counts_changed": counts_changed,
        },
        company_id=scope.company_id,
    )
