"""Invalidate public link controls without distributing bearer URLs."""

from typing import Literal

from pydantic import BaseModel

from core.authz.models import AuthzObject
from core.authz.service import AuthzService
from core.authz.types import AuthzObjectType, AuthzRelation
from core.events import register_platform_event
from core.events.readers import publish_to_readers
from core.request_scope import NamespaceScope


class PublicLinkChanged(BaseModel):
    resource_kind: Literal["wiki_page", "document_catalog", "document_file"]
    resource_id: str
    source_panel: str | None


for event_type in ("wiki/public_link/changed", "office/public_link/changed"):
    register_platform_event(
        event_type, PublicLinkChanged, description="Обновить настройки публичной ссылки в открытых панелях доступа.",
    )


async def publish_link_changed(
    scope: NamespaceScope, authz: AuthzService, obj: AuthzObject, source_panel: str | None,
) -> None:
    event = "wiki/public_link/changed" if obj.object_type == AuthzObjectType.WIKI_PAGE else "office/public_link/changed"
    payload = PublicLinkChanged.model_validate({
        "resource_kind": obj.object_type.value, "resource_id": obj.object_key, "source_panel": source_panel,
    })
    await publish_to_readers(
        scope, authz, obj, event, payload.model_dump(mode="json"), relation=AuthzRelation.CAN_SHARE,
    )
