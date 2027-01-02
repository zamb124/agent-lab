"""Shared document invalidations for Office and file-backed tables."""

from typing import Literal

from pydantic import BaseModel

from core.authz.models import AuthzObject
from core.authz.service import AuthzService
from core.events import publish_event_to_users, register_platform_event
from core.events.readers import publish_to_readers
from core.request_scope import NamespaceScope
from core.types import JsonObject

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
    content_readers: AuthzService | None = None, affected_users: tuple[str, ...] = (),
) -> None:
    """Content edits reach current readers. Membership changes reach the actor and affected users, including former members."""
    payload: JsonObject = {
        "company_id": scope.company_id, "namespace": scope.namespace, "kind": kind, "entry_id": entry_id,
        "counts_changed": counts_changed,
    }
    if content_readers is not None and kind == "document":
        await publish_to_readers(
            scope, content_readers, AuthzObject.document_file(entry_id), OFFICE_ENTRY_CHANGED, payload,
        )
    else:
        await publish_event_to_users(
            sorted({scope.user_id, *affected_users}), OFFICE_ENTRY_CHANGED, payload, company_id=scope.company_id,
        )
