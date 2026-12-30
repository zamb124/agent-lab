"""``GET .../interface`` Flow UI: design-time документ, права поверхности, look embed и identity flow.

Runtime state и артефакты сюда не входят — они идут только через A2A Task.
"""

from __future__ import annotations

from operator import is_none
from typing import Literal

from pydantic import Field

from core.models.base import StrictBaseModel
from core.models.embed_models import EmbedInterfaceLook
from core.ui_document.document import FlowUIDocument


class FlowInterfaceViewer(StrictBaseModel):
    """Права поверхности для текущего зрителя."""

    can_edit_flow: bool
    can_interact: bool
    can_share: bool
    auth_mode: Literal["platform", "embed", "share"]


class FlowInterfaceCapabilities(StrictBaseModel):
    cancel: bool
    files: bool
    voice: bool
    model_selection: bool = False


class FlowInterfaceIdentity(StrictBaseModel):
    title: str
    image_url: str | None = None


class FlowInterfaceMemoryBank(StrictBaseModel):
    """Банк памяти, который flow показывает в чате: имя пространства NetWorkle и человеческое имя."""

    namespace: str
    name: str


class FlowSkillActions(StrictBaseModel):
    name: str
    actions: list[str]
    restricted: int
    unresolved: int


class FlowSkillCatalog(StrictBaseModel):
    skills: list[FlowSkillActions]
    missing: int
    desktop_online: bool


class FlowInterfaceResponse(StrictBaseModel):
    flow_id: str
    branch_id: str
    document: FlowUIDocument
    viewer: FlowInterfaceViewer
    look: EmbedInterfaceLook | None = None
    capabilities: FlowInterfaceCapabilities
    flow_identity: FlowInterfaceIdentity
    memory_banks: list[FlowInterfaceMemoryBank] = []
    # Branch overrides only. An omitted provider inherits the active company profile.
    voice_providers: dict[Literal["stt", "tts", "vad"], str] | None = Field(default=None, exclude_if=is_none)
    skill_catalog: FlowSkillCatalog | None = Field(default=None, exclude_if=is_none)


__all__ = [
    "FlowInterfaceCapabilities",
    "FlowInterfaceIdentity",
    "FlowInterfaceMemoryBank",
    "FlowInterfaceResponse",
    "FlowInterfaceViewer",
    "FlowSkillActions",
    "FlowSkillCatalog",
]
