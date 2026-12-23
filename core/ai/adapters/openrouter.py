from __future__ import annotations

from typing import override

from core.ai.adapters.openai_compatible import OpenAICompatibleModelCatalogAdapter
from core.ai.models import AIModelRecord, ArtificialAnalysisIndices
from core.ai.platform_config import AiPlatformConfig
from core.ai.providers import AICapability
from core.ai.scoring import normalize_aa_model_slug
from core.types import JsonObject, JsonValue, require_json_object


def _aa_optional_index(value: JsonValue | None, *, field_name: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field_name} must be numeric")
    return float(value)


def parse_artificial_analysis_payload(payload: JsonValue) -> dict[str, ArtificialAnalysisIndices]:
    payload_object = require_json_object(payload, "openrouter.benchmarks.artificial_analysis")
    data = payload_object.get("data")
    if not isinstance(data, list):
        raise ValueError("openrouter benchmarks response: data must be an array")
    indices: dict[str, ArtificialAnalysisIndices] = {}
    for idx, raw_item in enumerate(data):
        item = require_json_object(raw_item, f"openrouter.benchmarks.data[{idx}]")
        slug_raw = item.get("model_permaslug")
        if not isinstance(slug_raw, str) or not slug_raw.strip():
            raise ValueError(f"openrouter.benchmarks.data[{idx}].model_permaslug is required")
        intelligence = item.get("intelligence_index")
        if intelligence is None:
            continue
        if isinstance(intelligence, bool) or not isinstance(intelligence, (int, float)):
            raise ValueError(
                f"openrouter.benchmarks.data[{idx}].intelligence_index must be numeric"
            )
        slug = normalize_aa_model_slug(slug_raw)
        parsed = ArtificialAnalysisIndices(
            intelligence_index=float(intelligence),
            coding_index=_aa_optional_index(
                item.get("coding_index"),
                field_name=f"openrouter.benchmarks.data[{idx}].coding_index",
            ),
            agentic_index=_aa_optional_index(
                item.get("agentic_index"),
                field_name=f"openrouter.benchmarks.data[{idx}].agentic_index",
            ),
            model_permaslug=slug_raw.strip(),
        )
        existing = indices.get(slug)
        if existing is not None and existing.intelligence_index != parsed.intelligence_index:
            raise ValueError(
                f"openrouter.benchmarks: duplicate model_permaslug {slug!r} with different intelligence_index"
            )
        indices[slug] = parsed
    return indices


class OpenRouterModelCatalogAdapter(OpenAICompatibleModelCatalogAdapter):
    def __init__(self, settings: AiPlatformConfig) -> None:
        super().__init__("openrouter", settings)

    def _interactive_records(self, payload: JsonValue, images: JsonValue) -> list[AIModelRecord]:
        """Join the general catalog to the live Images contract, preserving model prices."""
        data = require_json_object(images, "openrouter.images.models").get("data")
        if not isinstance(data, list):
            raise ValueError("openrouter images: data must be an array")
        image_parameters: dict[str, JsonObject] = {}
        for raw in data:
            item = require_json_object(raw, "openrouter.images.model")
            model_id = self._json_str(item.get("id"))
            if not model_id or model_id in image_parameters:
                raise ValueError("openrouter images: expected unique model id")
            image_parameters[model_id] = require_json_object(
                item.get("supported_parameters"), "openrouter.images.supported_parameters",
            )

        records = self._extract_provider_model_records(payload)
        for model in records:
            paths = self._json_string_tuple(model.payload.get("endpoints"))
            if paths and set(paths) == {"/api/v1/batches"}:
                model.capabilities = ()
                continue
            if "image" not in model.output_modalities:
                continue
            params = image_parameters.get(model.model_id)
            if params is not None:
                model.payload["image_parameters"] = params
            else:
                # An image-capable Chat model need not support the Images API.
                model.capabilities = tuple(
                    cap for cap in model.capabilities if cap not in (AICapability.IMAGE_GEN, AICapability.IMAGE_EDIT)
                )
                continue
            refs = params.get("input_references")
            if refs is not None:
                limits = require_json_object(refs, "openrouter.images.input_references")
                minimum, maximum = limits.get("min"), limits.get("max")
                if (type(minimum) is not int or type(maximum) is not int
                        or minimum < 0 or maximum < minimum):
                    raise ValueError("openrouter images: invalid reference bounds")
                if minimum > 0:
                    model.capabilities = tuple(cap for cap in model.capabilities if cap != AICapability.IMAGE_GEN)
                if maximum == 0:
                    model.capabilities = tuple(cap for cap in model.capabilities if cap != AICapability.IMAGE_EDIT)
        return records

    def _extract_embedding_model_records(self, payload: JsonValue) -> list[AIModelRecord]:
        payload_object = require_json_object(payload, "openrouter.embedding_models.response")
        data = payload_object.get("data")
        if not isinstance(data, list):
            raise ValueError("openrouter embedding models response: data must be an array")
        return self._records_from_array(
            data,
            provider="openrouter",
            forced_capabilities=(AICapability.EMBEDDING,),
            forced_input_modalities=("text",),
            forced_output_modalities=("embeddings",),
        )

    def _extract_rerank_model_records(self, payload: JsonValue) -> list[AIModelRecord]:
        payload_object = require_json_object(payload, "openrouter.rerank_models.response")
        data = payload_object.get("data")
        if not isinstance(data, list):
            raise ValueError("openrouter rerank models response: data must be an array")
        return self._records_from_array(
            data,
            provider="openrouter",
            forced_capabilities=(AICapability.RERANK,),
            forced_input_modalities=("text",),
            forced_output_modalities=("scores",),
        )

    @override
    async def list_models(self, *, probe_embeddings: bool = True) -> list[AIModelRecord]:
        if not self.is_configured():
            raise ValueError('openrouter model provider is not configured')
        records: list[AIModelRecord] = []
        payload = await self._fetch_provider_catalog_payload(
            response_label="openrouter.models.response",
        )
        images = await self._fetch_provider_catalog_payload(
            section="images",
            response_label="openrouter.images.models.response",
        )
        records.extend(self._interactive_records(payload, images))

        embedding_payload = await self._fetch_provider_catalog_payload(
            section="embeddings",
            response_label="openrouter.embedding_models.response",
        )
        records.extend(self._extract_embedding_model_records(embedding_payload))

        rerank_payload = await self._fetch_provider_catalog_payload(
            section="rerank",
            response_label="openrouter.rerank_models.response",
        )
        records.extend(self._extract_rerank_model_records(rerank_payload))

        merged_records = self._merge_model_records(records)
        if probe_embeddings:
            merged_records = await self._probe_embedding_dimensions(merged_records)
        return merged_records

    async def list_artificial_analysis(self) -> dict[str, ArtificialAnalysisIndices]:
        if not self.is_configured():
            raise ValueError('openrouter model provider is not configured')
        payload = await self._fetch_provider_catalog_payload(
            section="benchmarks",
            response_label="openrouter.benchmarks.artificial_analysis",
        )
        return parse_artificial_analysis_payload(payload)


__all__ = ["OpenRouterModelCatalogAdapter", "parse_artificial_analysis_payload"]
