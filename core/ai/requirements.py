from __future__ import annotations

from typing import Literal, Self

from pydantic import BaseModel, Field

from core.ai.llm_config import LLMIdentifier, ModelChoice, model_choice
from core.ai.model_limits import WINDOW_REQUIRED, positive_tokens
from core.ai.models import AIModelRecord
from core.ai.providers import AICapability, split_provider_prefixed_model
from core.models import StrictBaseModel

AILatencyPreference = Literal["lowest", "balanced", "quality"]
AIQualityPreference = Literal["lowest", "balanced", "highest"]


class AIRequestRequirements(BaseModel):
    tools_required: bool = False
    vision_required: bool = False
    image_output_required: bool = False
    min_context: int | None = None
    json_mode: bool = False
    structured_output: bool = False
    embedding_dimension: int | None = None
    free_only: bool = False
    latency_preference: AILatencyPreference = "balanced"
    quality_preference: AIQualityPreference = "balanced"
    required_input_modalities: tuple[str, ...] = Field(default_factory=tuple)
    required_output_modalities: tuple[str, ...] = Field(default_factory=tuple)
    required_supported_parameters: tuple[str, ...] = Field(default_factory=tuple)


class LLMSelection(StrictBaseModel):
    """Модель, выбранная пользователем в чате: ``metadata.llm_selection`` A2A-сообщения."""

    provider: LLMIdentifier
    model: LLMIdentifier

    @property
    def model_choice(self) -> ModelChoice:
        return model_choice(self.provider, self.model)


class AISelection(LLMSelection):
    """Absent selection inherits. An explicit selection always names the entire route."""

    @classmethod
    def from_fields(cls, provider: str | None, model: str | None) -> Self | None:
        provider, model = split_provider_prefixed_model(provider, model)
        if provider is None and model is None:
            return None
        return cls.model_validate({"provider": provider, "model": model})


def requirement_rejection_reasons(
    record: AIModelRecord,
    capability: AICapability,
    requirements: AIRequestRequirements,
) -> tuple[str, ...]:
    reasons: list[str] = []
    if capability not in record.capabilities:
        reasons.append("capability")
    if requirements.free_only and record.is_free is not True:
        reasons.append("free_only")
    if requirements.tools_required and not record.supports_tools:
        reasons.append("tools")
    if (requirements.json_mode or requirements.structured_output) and not record.supports_json_schema:
        reasons.append("structured_output")
    if requirements.vision_required and not record.supports_vision:
        reasons.append("vision")
    if requirements.image_output_required and not record.supports_image_output:
        reasons.append("image_output")
    free_chat = requirements.free_only and capability == AICapability.LLM_CHAT
    if requirements.min_context is not None or capability in WINDOW_REQUIRED or free_chat:
        size = positive_tokens(record.context_length)
        if size is None or size < (requirements.min_context or 1):
            reasons.append("context_length")
    if requirements.embedding_dimension is not None:
        if record.storage_dimension != requirements.embedding_dimension:
            reasons.append("embedding_dimension")
    for modality in requirements.required_input_modalities:
        if modality not in record.input_modalities:
            reasons.append(f"input_modality:{modality}")
    for modality in requirements.required_output_modalities:
        if modality not in record.output_modalities:
            reasons.append(f"output_modality:{modality}")
    for parameter in requirements.required_supported_parameters:
        if parameter not in record.supported_parameters:
            reasons.append(f"parameter:{parameter}")
    return tuple(reasons)


def model_satisfies_requirements(
    record: AIModelRecord,
    capability: AICapability,
    requirements: AIRequestRequirements,
) -> bool:
    return not requirement_rejection_reasons(record, capability, requirements)

