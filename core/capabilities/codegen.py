"""Единый вход генерации и выполнения функций SDK."""

from __future__ import annotations

from typing import ClassVar, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.capabilities.models import (
    CODE_SANDBOX_DEFAULT_WALL_TIME_LIMIT_SECONDS,
    CapabilityLanguage,
)
from core.types import JsonObject, JsonValue, parse_json_object, require_json_object

# One gateway admission for the generator plus 128 SDK calls across the entire invocation.
CODEGEN_MAX_GATEWAY_CALLS = 129


class CodegenParameters(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    task: str | None = Field(None, min_length=1, description="What the generated code must do.")
    code: str | None = Field(
        None, min_length=1,
        description="Complete SDK function for a pure calculation on run_args, without tools or LLM. Supply exactly one of task and code.",
    )
    language: CapabilityLanguage = Field(
        "python",
        description="Target runtime language.",
    )
    entrypoint: str | None = Field(
        None,
        description="Function/export name to execute. None means the first function in source.",
    )
    run_args: JsonObject | None = Field(
        None,
        description="Arguments for entrypoint(args, state). Send a JSON object string for arbitrary keys.",
    )
    output_json_schema: str | None = Field(
        None,
        max_length=32768,
        description="JSON Schema 2020-12 for the result, depth up to 32. No references or regex keywords.",
    )
    max_iterations: int = Field(
        5,
        ge=1,
        le=20,
        description="Max generate-execute-feedback attempts before giving up.",
    )
    max_doc_chars: int = Field(
        120_000,
        ge=5_000,
        le=500_000,
        description="Max characters of capability documentation injected into the codegen prompt.",
    )
    model: str = Field(
        default="",
        description=(
            "Explicit LLM model for code generation when company llm_codegen override is not set."
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def _use_defaults_for_nulls(cls, value: JsonValue) -> JsonValue:
        # Strict tool schemas require every optional field, using null for omissions.
        if not isinstance(value, dict):
            return value
        return {k: v for k, v in value.items() if v is not None or k not in cls.model_fields}

    @field_validator(
        "run_args", "run_variables", mode="before", check_fields=False,
        json_schema_input_type=JsonObject | str | None,
    )
    @classmethod
    def _coerce_json_object(cls, value: JsonValue) -> JsonObject | None:
        if value is None:
            return None
        if isinstance(value, dict):
            return require_json_object(value, "sandbox_codegen.json_object")
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                raise ValueError("expected non-empty JSON object string")
            return parse_json_object(stripped, "sandbox_codegen.json_object")
        raise ValueError(f"expected object or JSON object string, got {type(value).__name__}")

    @model_validator(mode="after")
    def validate_source(self) -> Self:
        if (self.task is None) == (self.code is None):
            raise ValueError("Supply exactly one of task and code")
        if self.task is not None and not self.task.strip():
            raise ValueError("task must not be blank")
        if self.code is not None and not self.code.strip():
            raise ValueError("code must not be blank")
        return self


class SandboxCodegenCapabilityArgs(CodegenParameters):
    state: JsonObject = Field(default_factory=dict, description="Projected execution state.")
    wall_time_limit_seconds: int = Field(
        default=CODE_SANDBOX_DEFAULT_WALL_TIME_LIMIT_SECONDS, ge=1,
        le=CODE_SANDBOX_DEFAULT_WALL_TIME_LIMIT_SECONDS, description="Maximum duration of one attempt.",
    )
