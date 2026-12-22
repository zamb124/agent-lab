"""Хелперы фильтрации кандидатов для fallback-маршрутизации LLM."""

from __future__ import annotations

import hashlib

from core.ai.free_pool import PLATFORM_FREE_MODEL_SOURCE, PLATFORM_PAID_FALLBACK_SOURCE
from core.ai.llm_config import LLMCallConfig
from core.types import JsonObject


def candidate_key(candidate: LLMCallConfig) -> str:
    key_hash = (
        hashlib.sha256(candidate.api_key.encode()).hexdigest()[:12]
        if candidate.api_key
        else "nokey"
    )
    return f"{candidate.provider}:{candidate.base_url}:{candidate.model}:{key_hash}"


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
    # platform_paid_fallback без modalities — конфиг text-safe fallback; на image/file
    # его нельзя подставлять (иначе OpenRouter 404 "No endpoints found that support image input").
    strict_metadata = candidate_capability_metadata_is_strict(candidate)
    if has_files:
        if candidate.input_modalities:
            if (
                "image" not in candidate.input_modalities
                and "file" not in candidate.input_modalities
            ):
                return False
        elif candidate.source == PLATFORM_PAID_FALLBACK_SOURCE:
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
            or candidate.source == PLATFORM_PAID_FALLBACK_SOURCE
            or strict_metadata
        ):
            return False
    return True


__all__ = [
    "candidate_key",
    "candidate_supports_request",
    "request_requires_image_output",
]
