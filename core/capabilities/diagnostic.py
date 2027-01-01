"""Structured execution diagnostics shared by Sandbox, Flows and the editor."""

from __future__ import annotations

import hashlib
from typing import Annotated, Literal, Self, TypeAlias

from pydantic import Field, model_validator

from core.models.base import StrictBaseModel

CapabilityLanguage: TypeAlias = Literal["python", "javascript", "typescript", "go", "csharp"]
Coordinate: TypeAlias = Annotated[int, Field(strict=True, gt=0, le=1_048_577)]
Position: TypeAlias = Annotated[list[Coordinate], Field(min_length=2, max_length=2)]


class SourceRevision(StrictBaseModel):
    language: CapabilityLanguage
    entrypoint: str = Field(max_length=1024)
    revision: str = Field(pattern=r"^sha256:[a-f0-9]{64}$")


class SourceLine(StrictBaseModel):
    kind: Literal["line"]
    line: Coordinate


class SourcePoint(StrictBaseModel):
    kind: Literal["point"]
    start: Position


class SourceRange(StrictBaseModel):
    kind: Literal["range"]
    start: Position
    end: Position

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.end <= self.start:
            raise ValueError("Invalid source interval")
        return self


class MissingLocation(StrictBaseModel):
    kind: Literal["unavailable"]
    reason: Literal["external", "unsupported_location"]


class ExecutionFrame(StrictBaseModel):
    function: str = Field(max_length=128)
    scope: Literal["user", "library"]
    role: Literal["origin", "creation", "caller"]
    location: Annotated[SourceRange | SourcePoint | SourceLine | MissingLocation, Field(discriminator="kind")]


class ExceptionCause(StrictBaseModel):
    parent: int | None = Field(ge=0)
    exception_type: str = Field(max_length=128)
    message: str = Field(max_length=4096)
    frames: list[ExecutionFrame] = Field(max_length=64)


class CodeDiagnostic(StrictBaseModel):
    kind: Literal["exception", "thrown_value", "panic", "returned_error", "build"]
    source: SourceRevision
    frames: list[ExecutionFrame] = Field(max_length=64)
    causes: list[ExceptionCause] = Field(max_length=8)
    truncated: bool
    reason: Literal["no_stack"] | None = None

    def first_position(self, code: str, language: CapabilityLanguage) -> str | None:
        """Only numbers from this exact attempt are suitable for code generation feedback."""
        if self.source.language != language or self.source.revision != "sha256:" + hashlib.sha256(code.encode()).hexdigest():
            return None
        for frame in self.frames:
            loc = frame.location
            if frame.scope == "user" and loc.kind != "unavailable":
                return str(loc.line) if loc.kind == "line" else f"{loc.start[0]}:{loc.start[1]}"
        return None

    @model_validator(mode="after")
    def validate_chain(self) -> Self:
        if bool(self.frames) == bool(self.reason):
            raise ValueError("Expected frames or a reason")
        if len(self.frames) + sum(len(c.frames) for c in self.causes) > 64:
            raise ValueError("Frame budget exceeded")
        depths: list[int] = []
        for index, cause in enumerate(self.causes):
            if cause.parent is not None and cause.parent >= index:
                raise ValueError("Invalid parent frame")
            depth = depths[cause.parent] + 1 if cause.parent is not None else 1
            if depth > 4:
                raise ValueError("Cause nesting exceeds budget")
            depths.append(depth)
        return self


class CodeExecutionErrorEnvelope(StrictBaseModel):
    service: str = Field(min_length=1)
    stage: str = Field(min_length=1)
    message: str = Field(min_length=1)
    exception_type: str = Field(min_length=1)
    diagnostic: CodeDiagnostic | None = None
    request_id: str | None = None
    trace_id: str | None = None

    @model_validator(mode="after")
    def check_origin(self) -> Self:
        if self.stage == "user" and self.diagnostic is None:
            raise ValueError("Missing execution diagnostic")
        if self.diagnostic is not None:
            expected = "build" if self.diagnostic.kind == "build" else "user"
            if self.stage != expected:
                raise ValueError("Unexpected diagnostic stage")
        return self


class ExecutionFailure(StrictBaseModel):
    error: CodeExecutionErrorEnvelope
    item_index: int | None = Field(default=None, ge=0)
