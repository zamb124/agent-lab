"""Контракты каталога LLM-провайдеров и моделей редактора flows."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import StringConstraints

from core.models.base import StrictBaseModel
from core.types import JsonObject


class RegistryProviderOption(StrictBaseModel):
    value: str
    label: str
    kind: Literal["custom", "virtual", "platform"]
    unavailable_reason: Literal["not_connected", "no_models", "unavailable"] | None = None
    custom_id: str | None = None


ProviderId = Annotated[str, StringConstraints(strip_whitespace=False, pattern=r"^\S+$")]


class RegistryCatalogPayload(StrictBaseModel):
    capability: str | None = None
    provider: ProviderId


class RegistryProvidersPayload(StrictBaseModel):
    capability: str | None = None
    include_models: bool = False


class RegistryProviderGroup(StrictBaseModel):
    provider: RegistryProviderOption
    models: list[str | JsonObject]
