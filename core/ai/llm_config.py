"""Typed per-call LLM configuration in the canonical AI contract."""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Mapping, Sequence
from typing import Annotated, Literal, Self

from pydantic import Field, PrivateAttr, StringConstraints, field_validator

from core.ai.providers.specs import (
    LINNEX_LLM_FREE_MODEL,
    LINNEX_LLM_PROVIDER,
    split_linnex_llms_model_ref,
)
from core.models import StrictBaseModel
from core.types import JsonObject, JsonValue, TokenLimit, require_json_object

# Identifiers must survive round trips unchanged, including model IDs containing colons.
LLMIdentifier = Annotated[str, StringConstraints(strip_whitespace=False, min_length=1, pattern=r"^\S(.*\S)?$")]
ReasoningEffort = Literal["none", "minimal", "low", "medium", "high", "xhigh"]
type ModelChoice = Literal["inherit", "free", "fixed", "incomplete"]


def model_choice(provider: str | None, model: str | None) -> ModelChoice:
    """Classify a selection without resolving defaults, credentials or provider aliases."""
    if provider is None and model is None:
        return "inherit"
    if not provider or not model:
        return "incomplete"
    if (provider, model) == (LINNEX_LLM_PROVIDER, LINNEX_LLM_FREE_MODEL):
        return "free"
    return "fixed"


def llm_connection_error(headers: Mapping[str, JsonValue] | None, body: JsonObject | None, api_key: str | None = None) -> str | None:
    """Check connection defaults only. Per-call fields are validated against the request profile."""
    if api_key or headers:
        return "Router does not accept inline API keys or custom HTTP headers for LLM requests"
    if body:
        return "Router does not accept custom request body defaults on the connection"
    return None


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
    context_length: TokenLimit | None = Field(default=None, exclude=True)
    input_token_limit: TokenLimit | None = Field(default=None, exclude=True)
    output_token_limit: TokenLimit | None = Field(default=None, exclude=True)
    capability_metadata_verified: bool = Field(default=False, exclude=True)

    _connection_id: str | None = PrivateAttr(default=None)

    @property
    def model_choice(self) -> ModelChoice:
        return model_choice(self.provider, self.model)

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

    def delivery_fingerprint(self) -> str:
        """Stable identity for continuing a multi-call job without persisting credentials."""
        fields = (
            self.model_dump(mode="json"), self.connection_id, self.base_url, self.folder_id,
            self.context_length, self.input_token_limit, self.output_token_limit,
        )
        return hashlib.sha256(json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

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


def validate_free_fallbacks(primary: str | None, fallbacks: Sequence[LLMCallConfig] | None) -> None:
    """A Free selection may only fall back to another explicit pool member."""
    for candidate in fallbacks or ():
        if candidate.provider != LINNEX_LLM_PROVIDER:
            if primary == LINNEX_LLM_PROVIDER:
                raise ValueError("Free requires a pinned free fallback model")
        elif split_linnex_llms_model_ref(candidate.model) is None or candidate.has_connection_overrides:
            raise ValueError("Free fallback requires a specific verified model without connection overrides")


def validate_fallback_model_configs(
    configs: list[LLMCallConfig] | None,
    *,
    primary: tuple[str | None, str | None] | None = None,
) -> list[LLMCallConfig] | None:
    if not configs:
        return configs
    seen: set[tuple[str, str, str | None]] = set()
    for fallback_index, fallback_config in enumerate(configs):
        if not fallback_config.provider:
            raise ValueError(f"fallback_models[{fallback_index}].provider is required")
        if not fallback_config.model:
            raise ValueError(f"fallback_models[{fallback_index}].model is required")
        identity = (fallback_config.provider, fallback_config.model, fallback_config.connection_id)
        if identity in seen or primary == identity[:2]:
            raise ValueError(f"fallback_models[{fallback_index}] repeats an earlier route")
        seen.add(identity)
    if primary is not None:
        validate_free_fallbacks(primary[0], configs)
    return configs


__all__ = [
    "ModelChoice", "model_choice", "llm_connection_error",
    "router_connection_id", "LLMCallConfig", "LLMIdentifier", "ReasoningEffort",
    "validate_fallback_model_configs", "validate_free_fallbacks",
]
