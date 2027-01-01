"""Validated tool contract shared by the picker and preview."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from core.models import StrictBaseModel
from core.types import JsonObject

ToolArgumentSource = Literal["model", "binding", "runtime", "secret_ref"]
ToolEffect = Literal[
    "read",
    "create",
    "update",
    "delete",
    "external_send",
    "financial",
    "admin",
    "code_execute",
]
ToolIdempotency = Literal["none", "supported", "required"]
ConfirmationFloor = Literal["none", "preview", "approval"]
ToolExecutorKind = Literal["sandbox_code", "mcp", "flow"]


class ToolDefinition(StrictBaseModel):
    """Execution contract for the program or external target."""

    definition_id: str = Field(..., min_length=1)
    machine_name: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)
    canonical_input_schema: JsonObject
    canonical_output_schema: JsonObject
    argument_sources: dict[str, ToolArgumentSource] = Field(default_factory=dict)
    effects: list[ToolEffect] = Field(default_factory=list)
    required_scopes: list[str] = Field(default_factory=list)
    confirmation_floor: ConfirmationFloor = "none"
    idempotency: ToolIdempotency = "none"
    executor_kind: ToolExecutorKind
    limits: JsonObject | None = None
