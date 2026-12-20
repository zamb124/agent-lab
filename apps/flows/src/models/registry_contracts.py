"""Контракты каталога LLM-провайдеров и моделей редактора flows."""

from __future__ import annotations

from typing import Literal

from core.models.base import StrictBaseModel
from core.types import JsonObject


class RegistryProviderOption(StrictBaseModel):
    value: str
    label: str
    kind: Literal["custom", "virtual"]
    custom_id: str | None = None


class RegistryCatalogPayload(StrictBaseModel):
    capability: str | None = None
    provider: str | None = None


class RegistryProvidersPayload(RegistryCatalogPayload):
    include_models: bool = False


class RegistryProviderGroup(StrictBaseModel):
    provider: str | RegistryProviderOption
    models: list[str | JsonObject]
