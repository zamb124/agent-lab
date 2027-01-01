from __future__ import annotations

import asyncio
import math
import re
from abc import ABC
from decimal import Decimal, InvalidOperation
from typing import Literal, override

from httpx2 import HTTPError

from core.ai.adapters.base import AIProviderAdapter
from core.ai.inference import invoke, router_root
from core.ai.inference_contracts import dimension_probe
from core.ai.model_limits import ModelTokenLimits, deployment_window, lower_limit
from core.ai.models import AIModelRecord
from core.ai.platform_config import AiPlatformConfig
from core.ai.provider_error import router_error_code
from core.ai.providers import (
    PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS,
    PROVIDER_INFERENCE,
    PUBLIC_MODEL_CATALOGS,
    ROUTER_CATALOG_METHODS,
    AICapability,
    provider_supports_capability,
)
from core.config.llm_openai_compat import (
    ConfiguredLLMProvider,
    collect_provider_api_keys,
    llm_provider_block,
    provider_is_configured_for_free_pool,
)
from core.config.models import YandexLLMProviderConfig
from core.logging import get_logger
from core.models.router_key import ROUTER_METHOD_CAPABILITIES
from core.types import JsonArray, JsonObject, JsonValue, parse_json_value, require_json_object

logger = get_logger(__name__)


_DIMENSION_RE = re.compile(
    r"(?:vector\s+dimension|embedding\s+dimension|dimension|dimensions)\D{0,16}(\d{2,5})",
    re.IGNORECASE,
)
_EMBEDDING_MODEL_ID_MARKERS = (
    "embedding",
    "embed",
    "bge-m3",
    "e5-",
    "gte-",
    "gte_",
    "gte/",
)
_RERANK_MODEL_ID_MARKERS = ("rerank", "reranker")
_MAX_EMBEDDING_PROBES_PER_PROVIDER = 5
_EMBEDDING_PROBE_TIMEOUT_SECONDS = 8.0


class AIProviderAdapterError(RuntimeError):
    """Provider catalog discovery failed before records could be normalized.

    HTTP-ответ провайдера тоже приходит сюда: транспортная деталь не должна
    утекать в сервисы, поэтому статус ответа сохраняется полем, а не типом
    исключения httpx2.
    """

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code: int | None = status_code


def catalog_error_fields(error: BaseException) -> dict[str, str | int]:
    """Diagnostics shared by discovery and benchmark sync, without URLs or response bodies."""
    fields: dict[str, str | int] = {"error_type": type(error).__name__}
    if isinstance(error, AIProviderAdapterError) and error.status_code is not None:
        fields["status_code"] = error.status_code
    if error.__cause__ is not None:
        fields["cause_type"] = type(error.__cause__).__name__
    return fields


class BaseModelCatalogAdapter(AIProviderAdapter, ABC):
    def __init__(self, settings: AiPlatformConfig) -> None:
        self._settings: AiPlatformConfig = settings

    @staticmethod
    def _json_str(value: JsonValue) -> str | None:
        if not isinstance(value, str):
            return None
        stripped = value.strip()
        if not stripped:
            return None
        return stripped

    @staticmethod
    def _json_int(value: JsonValue | None) -> int | None:
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        if isinstance(value, str) and value.strip().isdigit():
            return int(value.strip())
        return None

    @staticmethod
    def _json_string_tuple(value: JsonValue | None) -> tuple[str, ...]:
        if not isinstance(value, list):
            return ()
        values: list[str] = []
        for item in value:
            if isinstance(item, str):
                cleaned = item.strip()
                if cleaned:
                    values.append(cleaned)
        return tuple(sorted(set(values)))

    @staticmethod
    def _merge_string_tuples(left: tuple[str, ...], right: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(sorted({*left, *right}))

    @staticmethod
    def _merge_capability_tuples(
        left: tuple[AICapability, ...],
        right: tuple[AICapability, ...],
    ) -> tuple[AICapability, ...]:
        values = {*left, *right}
        return tuple(cap for cap in AICapability if cap in values)

    @staticmethod
    def _json_object(value: JsonValue | None) -> JsonObject:
        if isinstance(value, dict):
            return require_json_object(value, "provider.model.object")
        return {}

    @staticmethod
    def _pricing_is_free(item: JsonObject) -> bool | None:
        pricing = item.get("pricing")
        if pricing is None:
            return None
        if not isinstance(pricing, dict) or not pricing:
            return False
        # Zero text rates alone say nothing about image output, cached input,
        # audio or tiered pricing. Only a flat, entirely zero tariff is free.
        for value in pricing.values():
            if isinstance(value, bool) or not isinstance(value, (int, float, str)):
                return False
            try:
                if not Decimal(str(value)).is_zero():
                    return False
            except InvalidOperation:
                return False
        # A model name or one side of a chat tariff cannot prove a zero total.
        return {"prompt", "completion"} <= pricing.keys() or {"input", "output"} <= pricing.keys()

    @classmethod
    def _dimension_from_item(cls, item: JsonObject) -> int | None:
        for key in (
            "native_dimension",
            "embedding_dimension",
            "embedding_dimensions",
            "dimension",
            "dimensions",
            "storage_dimension",
        ):
            value = cls._json_int(item.get(key))
            if value is not None:
                return value
        description = cls._json_str(item.get("description"))
        if description is None:
            return None
        match = _DIMENSION_RE.search(description)
        if match is None:
            return None
        return int(match.group(1))

    def _storage_dimension_for_embedding(self, native_dimension: int | None) -> int | None:
        if native_dimension is None:
            return None
        storage_dimension = self._settings.rag.embedding.api.dimension
        if native_dimension == storage_dimension:
            return storage_dimension
        return None

    @staticmethod
    def _chat_capabilities(*, vision: bool) -> set[AICapability]:
        roles = {
            AICapability.LLM_CHAT, AICapability.LLM_SUMMARIZE,
            AICapability.LLM_FORMAT_MARKDOWN, AICapability.LLM_CODEGEN,
        }
        if vision:
            roles.add(AICapability.LLM_VISION)
        return roles

    @classmethod
    def _capabilities_from_model_item(
        cls,
        *,
        model_id: str,
        input_modalities: tuple[str, ...],
        output_modalities: tuple[str, ...],
        supported_generation_methods: tuple[str, ...],
    ) -> tuple[AICapability, ...]:
        model_id_lower = model_id.lower()
        input_set = {value.lower() for value in input_modalities}
        output_set = {value.lower() for value in output_modalities}
        method_set = {value.lower() for value in supported_generation_methods}

        capabilities: set[AICapability] = set()
        if (
            "embedding" in output_set
            or "embeddings" in output_set
            or "vector" in output_set
            or "vectors" in output_set
            or "embedcontent" in method_set
            or any(marker in model_id_lower for marker in _EMBEDDING_MODEL_ID_MARKERS)
        ):
            capabilities.add(AICapability.EMBEDDING)

        if (
            "scores" in output_set
            or "rerank" in output_set
            or any(marker in model_id_lower for marker in _RERANK_MODEL_ID_MARKERS)
        ):
            capabilities.add(AICapability.RERANK)

        if "image" in output_set:
            if "text" in input_set:
                capabilities.add(AICapability.IMAGE_GEN)
            if "image" in input_set:
                capabilities.add(AICapability.IMAGE_EDIT)

        can_generate_text = (
            "text" in output_set
            or "generatecontent" in method_set
            or (not output_set and not capabilities)
        )
        if can_generate_text and not capabilities.intersection({AICapability.EMBEDDING, AICapability.RERANK}):
            capabilities.update(cls._chat_capabilities(vision="image" in input_set))

        return tuple(cap for cap in AICapability if cap in capabilities)

    def _record_from_model_item(
        self,
        item: JsonObject,
        *,
        provider: str,
        forced_capabilities: tuple[AICapability, ...] = (),
        forced_input_modalities: tuple[str, ...] = (),
        forced_output_modalities: tuple[str, ...] = (),
    ) -> AIModelRecord | None:
        model_id = self._json_str(item.get("id"))
        if model_id is None:
            return None
        if provider == "google":
            model_id = model_id.removeprefix("models/")
        architecture = self._json_object(item.get("architecture"))
        input_modalities = self._json_string_tuple(architecture.get("input_modalities"))
        output_modalities = self._json_string_tuple(architecture.get("output_modalities"))
        if forced_input_modalities:
            input_modalities = self._merge_string_tuples(input_modalities, forced_input_modalities)
        if forced_output_modalities:
            output_modalities = self._merge_string_tuples(output_modalities, forced_output_modalities)
        supported_parameters = self._json_string_tuple(item.get("supported_parameters"))
        supported_generation_methods = self._json_string_tuple(item.get("supportedGenerationMethods"))
        if not supported_generation_methods:
            supported_generation_methods = self._json_string_tuple(item.get("supported_generation_methods"))

        explicit_capabilities: list[AICapability] = []
        for raw_capability in self._json_string_tuple(item.get("capabilities")):
            try:
                explicit_capabilities.append(AICapability(raw_capability))
            except ValueError:
                continue
        if forced_capabilities:
            capabilities = forced_capabilities
        elif provider in ROUTER_CATALOG_METHODS:
            # Never guess from names or missing modalities for a typed Router catalog.
            endpoints = self._json_string_tuple(item.get("endpoints"))
            # Responses-only models can be published to SDK clients, but they
            # cannot run tasks that use a Chat Completions request.
            roles = {
                AICapability(ROUTER_METHOD_CAPABILITIES[method])
                for method in endpoints if method in ROUTER_CATALOG_METHODS[provider] and method != "responses"
            }
            if AICapability.LLM_CHAT in roles:
                roles.update(self._chat_capabilities(vision="image" in input_modalities))
            capabilities = tuple(cap for cap in AICapability if cap in roles)
        elif explicit_capabilities:
            capabilities = tuple(explicit_capabilities)
        else:
            capabilities = self._capabilities_from_model_item(
                model_id=model_id,
                input_modalities=input_modalities,
                output_modalities=output_modalities,
                supported_generation_methods=supported_generation_methods,
            )
        native_dimension = self._dimension_from_item(item) if AICapability.EMBEDDING in capabilities else None
        storage_dimension = self._storage_dimension_for_embedding(native_dimension)
        mrl_output_dimension = self._json_int(item.get("mrl_output_dimension"))
        storage = self._settings.rag.embedding.api.dimension
        if (provider in ROUTER_CATALOG_METHODS and item.get("supports_mrl") is True
                and native_dimension is not None and 0 < storage < native_dimension):
            # The existing embedding client normalizes the prefix before storing it.
            mrl_output_dimension = storage
        if mrl_output_dimension is not None and storage_dimension is None:
            storage_dimension = storage

        supports_tools = "tools" in supported_parameters or "tool_choice" in supported_parameters
        supports_structured_output = (
            "structured_outputs" in supported_parameters
            or "json_schema" in supported_parameters
        )
        public = provider in PUBLIC_MODEL_CATALOGS
        is_free = None if public else self._pricing_is_free(item)
        raw = require_json_object(item, f"{provider}.model.{model_id}")
        pricing: JsonObject | None = None
        if public:
            # Structured RUB reference tariffs belong in the dedicated column.
            # Only traditional flat per-token price maps participate in Free discovery.
            raw = raw.copy()
            pricing = self._json_object(raw.pop("pricing", None)) or None
        return AIModelRecord(
            model_id=model_id,
            provider=provider,
            capabilities=capabilities,
            input_modalities=input_modalities,
            output_modalities=output_modalities,
            supported_parameters=supported_parameters,
            context_length=ModelTokenLimits.from_catalog(
                item, provider=provider, window=deployment_window(self._settings.llm, provider, model_id),
            ).window,
            created=self._json_int(item.get("created")),
            native_dimension=native_dimension,
            storage_dimension=storage_dimension,
            mrl_output_dimension=mrl_output_dimension,
            supports_tools=supports_tools,
            supports_structured_output=supports_structured_output,
            is_free=is_free,
            pricing=pricing,
            free_reason="zero_price_catalog" if is_free else None,
            metadata_status="verified" if native_dimension is not None else "discovered",
            payload=raw,
        )

    def _records_from_array(
        self,
        items: JsonArray,
        *,
        provider: str,
        forced_capabilities: tuple[AICapability, ...] = (),
        forced_input_modalities: tuple[str, ...] = (),
        forced_output_modalities: tuple[str, ...] = (),
    ) -> list[AIModelRecord]:
        records: list[AIModelRecord] = []
        for idx, raw_item in enumerate(items):
            item = require_json_object(raw_item, f"{provider}.models[{idx}]")
            record = self._record_from_model_item(
                item,
                provider=provider,
                forced_capabilities=forced_capabilities,
                forced_input_modalities=forced_input_modalities,
                forced_output_modalities=forced_output_modalities,
            )
            if record is not None:
                records.append(record)
        return records

    def _extract_provider_model_records(self, payload: JsonValue) -> list[AIModelRecord]:
        data = require_json_object(payload, f"{self.provider}.models.response").get("data")
        if not isinstance(data, list):
            raise ValueError(f"{self.provider} models response: data must be an array")
        return self._records_from_array(data, provider=self.provider)

    def _with_image_model_seed_records(
        self,
        records: list[AIModelRecord],
        image_models: list[str],
    ) -> list[AIModelRecord]:
        """Дописывает заранее собранные image-сиды к записям каталога.

        Адаптер передаёт список моделей, чей live `/models` не помечает image
        output. Seed получает image modalities, merge добавляет IMAGE_GEN и
        IMAGE_EDIT к совпавшей записи.
        """
        if not image_models:
            return records
        seeds = self._records_from_array(
            [{"id": model_id} for model_id in image_models],
            provider=self.provider,
            forced_input_modalities=("text", "image"),
            forced_output_modalities=("text", "image"),
        )
        if not seeds:
            return records
        return self._merge_model_records([*records, *seeds])

    def _merge_model_records(self, records: list[AIModelRecord]) -> list[AIModelRecord]:
        merged: dict[str, AIModelRecord] = {}
        for record in records:
            existing = merged.get(record.model_id)
            if existing is None:
                merged[record.model_id] = record
                continue
            # Paid evidence from any endpoint takes precedence, independent of import order.
            is_free = existing.is_free if record.is_free is None else record.is_free
            if existing.is_free is False:
                is_free = False
            catalog_payload: JsonObject
            if existing.payload == record.payload:
                catalog_payload = existing.payload
            else:
                catalog_payload = {"sources": [existing.payload, record.payload]}
            merged[record.model_id] = existing.model_copy(
                update={
                    "capabilities": self._merge_capability_tuples(existing.capabilities, record.capabilities),
                    "input_modalities": self._merge_string_tuples(existing.input_modalities, record.input_modalities),
                    "output_modalities": self._merge_string_tuples(existing.output_modalities, record.output_modalities),
                    "supported_parameters": self._merge_string_tuples(
                        existing.supported_parameters,
                        record.supported_parameters,
                    ),
                    "context_length": lower_limit(record.context_length, existing.context_length),
                    "created": existing.created or record.created,
                    "native_dimension": record.native_dimension or existing.native_dimension,
                    "storage_dimension": record.storage_dimension or existing.storage_dimension,
                    "mrl_output_dimension": record.mrl_output_dimension or existing.mrl_output_dimension,
                    "supports_tools": existing.supports_tools or record.supports_tools,
                    "supports_structured_output": (
                        existing.supports_structured_output or record.supports_structured_output
                    ),
                    "is_free": is_free,
                    "free_reason": (existing.free_reason or record.free_reason) if is_free else None,
                    "artificial_analysis": record.artificial_analysis or existing.artificial_analysis,
                    "metadata_status": (
                        "verified"
                        if existing.metadata_status == "verified" or record.metadata_status == "verified"
                        else "discovered"
                    ),
                    "payload": catalog_payload,
                }
            )
        return list(merged.values())

    async def _fetch_provider_catalog_payload(
        self, *, section: Literal["catalog", "pricing", "images", "embeddings", "rerank", "benchmarks", "feature-extraction"] = "catalog",
        response_label: str,
    ) -> JsonValue:
        try:
            response = await invoke(
                "models", {"model": section}, provider=self.provider, purpose="discovery", timeout=105,
            )
        except (HTTPError, OSError) as exc:
            raise AIProviderAdapterError(f"{self.provider} catalog unavailable through Router") from exc
        if response.status_code != 200:
            reason = " (upstream timeout)" if router_error_code(response) == "upstream_timeout" else ""
            raise AIProviderAdapterError(
                f"{self.provider} models response: HTTP {response.status_code}{reason}", status_code=response.status_code,
            )
        return parse_json_value(response.content, response_label)

    def _configured_llm_provider(self) -> ConfiguredLLMProvider | None:
        return llm_provider_block(self._settings.llm, self.provider)

    @override
    def is_configured(self) -> bool:
        if self.provider == PROVIDER_INFERENCE:
            try:
                _ = router_root()
            except (AttributeError, ValueError):
                return False
            return True
        if self.provider in PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS:
            return provider_is_configured_for_free_pool(self._settings.llm, self.provider)
        cfg = self._configured_llm_provider()
        if cfg is None or not collect_provider_api_keys(cfg):
            return False
        if isinstance(cfg, YandexLLMProviderConfig):
            folder_id = cfg.folder_id
            return isinstance(folder_id, str) and bool(folder_id.strip())
        return True

    def embedding_probe_timeout_seconds(self) -> float:
        return _EMBEDDING_PROBE_TIMEOUT_SECONDS

    @staticmethod
    def _dimension_from_embedding_payload(value: JsonValue) -> int | None:
        while isinstance(value, list) and len(value) == 1 and isinstance(value[0], list):
            value = value[0]
        if not isinstance(value, list) or not value:
            return None
        if not all(isinstance(item, (int, float)) and not isinstance(item, bool) and math.isfinite(item) for item in value):
            return None
        return len(value)

    @override
    async def probe_embedding_dimension(self, model_id: str) -> int | None:
        if not provider_supports_capability(self.provider, AICapability.EMBEDDING):
            return None
        try:
            response = await invoke(
                "embeddings", dimension_probe(model_id), provider=self.provider,
                timeout=self.embedding_probe_timeout_seconds(), purpose="probe",
            )
            if response.status_code != 200:
                logger.info("model_catalog.embedding_probe_rejected", provider=self.provider,
                            model_id=model_id, status_code=response.status_code)
                return None
            payload = parse_json_value(response.content, "embedding_probe.response")
            if self.provider == "huggingface":
                return self._dimension_from_embedding_payload(payload)
            data = require_json_object(payload, "embedding_probe.response").get("data")
            if not isinstance(data, list) or len(data) != 1:
                return None
            first = require_json_object(data[0], "embedding_probe.data[0]")
            if first.get("index", 0) != 0:
                return None
            return self._dimension_from_embedding_payload(first.get("embedding"))
        except (HTTPError, OSError, ValueError, TypeError, OverflowError) as exc:
            logger.info("model_catalog.embedding_probe_failed", provider=self.provider,
                        model_id=model_id, error=type(exc).__name__)
            return None

    async def _probe_embedding_dimensions(
        self,
        records: list[AIModelRecord],
    ) -> list[AIModelRecord]:
        updated = list(records)
        probe_indexes: list[int] = []
        for index, record in enumerate(records):
            if AICapability.EMBEDDING not in record.capabilities or record.native_dimension is not None:
                continue
            if len(probe_indexes) >= _MAX_EMBEDDING_PROBES_PER_PROVIDER:
                break
            probe_indexes.append(index)
        if not probe_indexes:
            return updated

        dimensions = await asyncio.gather(
            *(self.probe_embedding_dimension(records[index].model_id) for index in probe_indexes)
        )
        for index, dimension in zip(probe_indexes, dimensions, strict=True):
            if dimension is None:
                continue
            updated[index] = records[index].model_copy(
                update={
                    "native_dimension": dimension,
                    "storage_dimension": self._storage_dimension_for_embedding(dimension),
                    "metadata_status": "verified",
                }
            )
        return updated


__all__ = [
    "AIProviderAdapterError",
    "BaseModelCatalogAdapter",
    "catalog_error_fields",
]
