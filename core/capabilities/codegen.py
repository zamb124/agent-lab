"""Единый вход генерации и выполнения функций SDK."""

from __future__ import annotations

from typing import ClassVar, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.capabilities.discovery import rank_capabilities
from core.capabilities.models import (
    CODE_SANDBOX_DEFAULT_WALL_TIME_LIMIT_SECONDS,
    CapabilityLanguage,
    CapabilityManifest,
    CapabilitySdkUsage,
)
from core.types import JsonObject, JsonValue, parse_json_object, require_json_object

# One gateway admission for the generator plus 128 SDK calls across the entire invocation.
CODEGEN_MAX_GATEWAY_CALLS = 129


class CodegenAttemptsExhausted(Exception):
    """The request was valid, but generation never produced a usable function."""

    def __init__(self, attempts: int, language: CapabilityLanguage, feedback: str) -> None:
        self.attempts: int = attempts
        self.language: CapabilityLanguage = language
        super().__init__(f"sandbox.codegen: max_iterations exhausted (attempts={attempts}, language={language}): {feedback}")


class CodegenSnapshot(BaseModel):
    """Задание и справка строятся из одного ответа Sandbox."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")
    manifest: CapabilityManifest
    methods: dict[str, CapabilitySdkUsage]

    def documentation(self, *, task: str, limit: int) -> str:
        methods = self.methods
        # Keep signatures of explicitly requested methods ahead of all extended examples.
        entries: list[str] = []
        remaining = limit
        ranked = rank_capabilities(self.manifest.capabilities, task, {name: doc.label for name, doc in methods.items()})
        explicit_count = sum(not score[0] for score, _ in ranked)
        details: list[tuple[int, CapabilitySdkUsage]] = []
        others: list[str] = []
        for (implicit, negative_weight, _), cap in ranked:
            label = methods[cap.name].label
            if implicit and (negative_weight == 0 or len(details) >= 16):
                others.append(label)
                continue
            doc = methods[cap.name]
            signature = doc.signature
            cost = len(signature) + (2 if entries else 0)
            if cost > remaining:
                continue
            details.append((len(entries), doc))
            entries.append(signature)
            remaining -= cost
        for index, doc in details[:max(explicit_count, 4)]:
            for extra in (doc.insert_text, doc.documentation):
                if len(extra) + 1 <= remaining:
                    entries[index] += "\n" + extra
                    remaining -= len(extra) + 1
        for label in others:
            cost = len(label) + (2 if entries else 0)
            if cost <= remaining:
                entries.append(label)
                remaining -= cost
        return "\n\n".join(entries)

class CodegenParameters(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    task: str | None = Field(None, min_length=1, description="What the generated code must do.")
    code: str | None = Field(
        None, min_length=1,
        description="Complete SDK function on run_args. No LLM, session state or implicit SDK access. Supply exactly one of task and code.",
    )
    uses: list[str] = Field(
        default_factory=list, max_length=16,
        description="For code only. Exact read method names from the signed grant. Empty means pure computation.",
    )
    language: CapabilityLanguage = Field(
        "python",
        description="Target runtime language.",
    )
    entrypoint: str | None = Field(
        None,
        description="Name the entrypoint when the source declares multiple top-level functions.",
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
        if self.uses and (self.code is None or len(set(self.uses)) != len(self.uses)):
            raise ValueError("uses requires ready code and distinct read methods")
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
