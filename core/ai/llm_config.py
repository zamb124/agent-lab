"""Typed per-call LLM configuration in the canonical AI contract."""

from __future__ import annotations

import hmac
from typing import Annotated, Literal, Self

from pydantic import Field, PrivateAttr, StringConstraints, field_validator

from core.models import StrictBaseModel
from core.types import JsonObject, JsonValue, require_json_object

# Identifiers must survive round trips unchanged, including model IDs containing colons.
LLMIdentifier = Annotated[str, StringConstraints(strip_whitespace=False, min_length=1, pattern=r"^\S(.*\S)?$")]
ReasoningEffort = Literal["none", "minimal", "low", "medium", "high", "xhigh"]


def router_connection_id(provider: str, credential: str) -> str:
    """Bind a configured provider to its credential generation without exposing the key."""
    if not provider or not credential:
        raise ValueError("Incomplete Router connection")
    return hmac.digest(credential.encode(), f"router-connection-key-v1/{provider}".encode(), "sha256").hex()


class LLMCallConfig(StrictBaseModel):
    """Config for one concrete LLM attempt.

    The same typed payload is used for the primary and ordered secondary attempts.
    Authoring-time configs may omit provider/model only where the resolver fills
    them before execution.
    """

    provider: LLMIdentifier | None = Field(default=None)
    model: LLMIdentifier | None = Field(default=None)
    temperature: float | None = Field(default=None)
    max_tokens: int | None = Field(default=None)
    top_p: float | None = Field(default=None)
    top_k: int | None = Field(default=None)
    frequency_penalty: float | None = Field(default=None)
    presence_penalty: float | None = Field(default=None)
    seed: int | None = Field(default=None)
    reasoning_effort: ReasoningEffort | None = Field(default=None)
    extra_request_body: JsonObject | None = Field(default=None)

    source: str = Field(default="explicit", exclude=True)
    supported_parameters: frozenset[str] = Field(default_factory=frozenset, exclude=True)
    input_modalities: frozenset[str] = Field(default_factory=frozenset, exclude=True)
    output_modalities: frozenset[str] = Field(default_factory=frozenset, exclude=True)
    context_length: int | None = Field(default=None, exclude=True)
    capability_metadata_verified: bool = Field(default=False, exclude=True)

    _connection_id: str | None = PrivateAttr(default=None)

    @property
    def connection_id(self) -> str | None:
        return self._connection_id

    _base_url: str | None = PrivateAttr(default=None)
    _folder_id: str | None = PrivateAttr(default=None)

    @property
    def base_url(self) -> str | None:
        return self._base_url

    @property
    def folder_id(self) -> str | None:
        return self._folder_id

    def with_connection(
        self, reference: str | None, *, base_url: str | None = None, folder_id: str | None = None,
    ) -> Self:
        """Attach runtime transport after selection. Never read it from a graph or include it in a draft."""
        bound = self.model_copy()
        bound._connection_id = reference
        bound._base_url = base_url
        bound._folder_id = folder_id
        return bound

    @property
    def has_connection_overrides(self) -> bool:
        return bool(self.connection_id or self.base_url or self.folder_id or self.extra_request_body)

    @field_validator("extra_request_body", mode="before")
    @classmethod
    def _extra_body_must_be_object(cls, value: JsonValue) -> JsonObject | None:
        if value is None:
            return None
        return require_json_object(value, "extra_request_body")


def validate_fallback_model_configs(
    configs: list[LLMCallConfig] | None,
) -> list[LLMCallConfig] | None:
    if configs is None:
        return None
    for fallback_index, fallback_config in enumerate(configs):
        if not fallback_config.provider:
            raise ValueError(f"fallback_models[{fallback_index}].provider is required")
        if not fallback_config.model:
            raise ValueError(f"fallback_models[{fallback_index}].model is required")
    return configs


__all__ = ["router_connection_id", "LLMCallConfig", "LLMIdentifier", "ReasoningEffort", "validate_fallback_model_configs"]
