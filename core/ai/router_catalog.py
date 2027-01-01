"""One projection of approved models for project offers, key catalogs and admission."""

from collections.abc import Iterable
from typing import Self

from core.ai.models.model_record import AIModelRecord, CatalogEntry, model_is_blocked
from core.ai.providers import ROUTER_CATALOG_METHODS
from core.ai.router_control import image_parameters
from core.ai.router_routes import RouterTarget
from core.models.router_key import ROUTER_METHOD_CAPABILITIES, RouterMethod
from core.types import JsonObject

IMAGE_METHODS = {"images/generations": "image_parameters", "images/edits": "image_edit_parameters"}


class RouterModelCatalog:
    def __init__(self, entries: dict[str, CatalogEntry]) -> None:
        self._entries: dict[str, CatalogEntry] = entries

    @classmethod
    async def load(cls, targets: Iterable[RouterTarget]) -> Self:
        basic: set[str] = set()
        detailed: set[str] = set()
        for target in targets:
            if key := target.catalog_id:
                if target.provider == "openai" or (
                    target.provider == "openrouter" and any(method in IMAGE_METHODS for method in target.methods)
                ):
                    detailed.add(key)
                else:
                    basic.add(key)
        basic.difference_update(detailed)
        catalog = await AIModelRecord.catalog_entries_by_id_unordered(basic) if basic else {}
        if detailed:
            catalog.update(await AIModelRecord.catalog_entries_by_id_unordered(detailed, include_payload=True))
        return cls(catalog)

    def entry(self, target: RouterTarget) -> CatalogEntry | None:
        return self._entries.get(key) if (key := target.catalog_id) else None

    def supports(self, target: RouterTarget, method: str) -> bool:
        key = target.catalog_id
        if key is None:
            # Company capabilities are checked against the connection in resolve_connection.
            return True
        entry = self._entries.get(key)
        if target.binding is not None and (
            entry is None
            or (target.binding.profile == "function_chat_v1" and not entry.supports_tools)
            or (target.binding.profile == "vision_chat_v1" and "image" not in entry.input_modalities)
        ):
            return False
        supported = ROUTER_CATALOG_METHODS.get(target.provider)
        if supported is not None and method not in supported:
            return False
        if entry is None:
            return supported is None and method not in IMAGE_METHODS
        if target.provider == "openai":
            # Responses and Chat Completions share an application permission,
            # but a model may implement just one of these wire protocols.
            endpoints = entry.payload.get("endpoints")
            if not isinstance(endpoints, list) or method not in endpoints:
                return False
            if method == "responses":
                return not model_is_blocked(entry.availability_status)
        if method in IMAGE_METHODS and target.provider == "openrouter" and self.image_parameters(target, method) is None:
            return False
        return entry.usable_for(ROUTER_METHOD_CAPABILITIES[method])

    def context_length(self, target: RouterTarget, method: RouterMethod) -> int | None:
        if ROUTER_METHOD_CAPABILITIES[method] != "llm_chat" or not (key := target.catalog_id):
            return None
        entry = self._entries.get(key)
        size = entry.context_length if entry else None
        return size if size is not None and size > 0 else None

    def image_parameters(self, target: RouterTarget, method: str) -> JsonObject | None:
        if method in IMAGE_METHODS and target.provider == "openrouter" and (key := target.catalog_id):
            entry = self._entries.get(key)
            if entry is not None:
                return image_parameters(entry.payload, editing=method == "images/edits")
        return None
