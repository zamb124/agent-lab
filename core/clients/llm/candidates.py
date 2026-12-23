"""Хелперы фильтрации кандидатов для fallback-маршрутизации LLM."""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from core.ai.free_pool import PLATFORM_FREE_MODEL_SOURCE
from core.ai.llm_config import LLMCallConfig
from core.types import JsonObject


class FreeCandidate(LLMCallConfig):
    """Internal reference to a configured connection, never an upstream credential."""

    source: str = Field(default=PLATFORM_FREE_MODEL_SOURCE, exclude=True)

    @model_validator(mode="after")
    def _validate_connection(self) -> Self:
        if self.source != PLATFORM_FREE_MODEL_SOURCE:
            raise ValueError("Free candidates require a platform connection reference without credentials or headers")
        return self


def candidate_key(candidate: LLMCallConfig) -> str:
    if not candidate.connection_id:
        raise ValueError("A candidate requires a resolved connection")
    return f"{candidate.provider}:{candidate.base_url}:{candidate.model}:{candidate.connection_id}"


def candidate_capability_metadata_is_strict(candidate: LLMCallConfig) -> bool:
    return (
        candidate.capability_metadata_verified
        or candidate.source == PLATFORM_FREE_MODEL_SOURCE
    )


def request_requires_image_output(extra_body: JsonObject | None) -> bool:
    """True, когда вызов просит картинку через extra_body.modalities."""
    if extra_body is None or "modalities" not in extra_body:
        return False
    modalities = extra_body["modalities"]
    if not isinstance(modalities, list):
        raise ValueError("llm extra_body.modalities must be a list")
    for item in modalities:
        if not isinstance(item, str):
            raise ValueError("llm extra_body.modalities items must be strings")
    return "image" in modalities


def candidate_supports_request(
    candidate: LLMCallConfig,
    *,
    has_files: bool,
    has_tools: bool,
    response_format: JsonObject | None,
    requires_image_output: bool,
) -> bool:
    # Пустые metadata означают "unknown" для explicit-моделей. Verified free-pool
    # записи являются результатом provider discovery, поэтому отсутствие capability
    # там трактуется как отсутствие поддержки request-shaping возможностей.
    strict_metadata = candidate_capability_metadata_is_strict(candidate)
    if has_files and (strict_metadata or candidate.input_modalities):
        if not candidate.input_modalities.intersection({"image", "file"}):
            return False
    parameters = candidate.supported_parameters
    if strict_metadata or parameters:
        if has_tools and "tools" not in parameters:
            return False
        if response_format and response_format.get("type") != "text":
            structured = "structured_outputs" in parameters or "json_schema" in parameters
            json_mode = response_format.get("type") == "json_object" and "response_format" in parameters
            if not (structured or json_mode):
                return False
    if requires_image_output:
        if "image" not in candidate.output_modalities and (
            candidate.output_modalities
            or strict_metadata
        ):
            return False
    return True


__all__ = [
    "FreeCandidate",
    "candidate_key",
    "candidate_supports_request",
    "request_requires_image_output",
]
