"""Policy for the working copy of a conversation. Sources and receipts stay immutable."""

from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from core.models import StrictBaseModel

Metric = Literal[
    "input_percent", "input_tokens", "remaining_tokens", "messages", "turns",
    "tool_tokens", "tool_percent", "tool_calls", "largest_result",
]


class Condition(StrictBaseModel):
    metric: Metric
    value: int = Field(strict=True, gt=0)

    @model_validator(mode="after")
    def valid_threshold(self) -> "Condition":
        if self.metric.endswith("_percent") and self.value > 100:
            raise ValueError("A percentage cannot exceed 100")
        return self

    def matches(self, values: dict[str, int]) -> bool:
        if self.metric == "remaining_tokens":
            return values[self.metric] <= self.value
        return values[self.metric] >= self.value


class ContextRule(StrictBaseModel):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    enabled: bool = True
    when: list[Annotated[list[Condition], Field(min_length=1, max_length=9)]] = Field(min_length=1, max_length=8)
    action: Literal["trim_results", "hide_results", "drop_completed_groups", "summarize"]
    keep_waves: int = Field(default=1, ge=0, le=1000)
    target_percent: int = Field(default=65, ge=1, le=99)
    exclude_tools: list[str] = Field(default_factory=list, max_length=128)

    @model_validator(mode="after")
    def unique_metrics(self) -> "ContextRule":
        for group in self.when:
            if len({condition.metric for condition in group}) != len(group):
                raise ValueError("Duplicate condition in a group")
        return self

    def matches(self, values: dict[str, int]) -> bool:
        return self.enabled and any(all(item.matches(values) for item in group) for group in self.when)


def default_rules() -> list[ContextRule]:
    return [
        ContextRule(
            id="trim", action="trim_results", keep_waves=2, target_percent=50,
            when=[[Condition(metric="input_percent", value=60), Condition(metric="tool_percent", value=15)]],
        ),
        ContextRule(
            id="calls", action="drop_completed_groups", target_percent=60,
            when=[[Condition(metric="input_percent", value=72)]],
        ),
        ContextRule(
            id="history", action="summarize",
            when=[[Condition(metric="input_percent", value=80)],
                  [Condition(metric="turns", value=24), Condition(metric="input_percent", value=50)]],
        ),
    ]


class SummaryModel(StrictBaseModel):
    provider: str = Field(min_length=1, max_length=160, pattern=r"^\S+$")
    model: str = Field(min_length=1, max_length=512, pattern=r"^\S+$")


class SummaryPatch(StrictBaseModel):
    model: Literal["current", "company"] | SummaryModel | None = None
    keep_last_messages: int | None = Field(default=None, ge=0, le=10000)
    max_output_tokens: int | None = Field(default=None, ge=32, le=32768)
    max_chars: int | None = Field(default=None, ge=128, le=128000)
    chunk_tokens: int | None = Field(default=None, ge=64, le=1000000)
    max_calls: int | None = Field(default=None, ge=1, le=128)
    timeout_seconds: int | None = Field(default=None, ge=1, le=300)
    prompt: str | None = Field(default=None, max_length=16000)

    @field_validator("prompt")
    @classmethod
    def validate_prompt(cls, value: str | None) -> str | None:
        if value is not None:
            variables = re.findall(r"\{([^{}]*)\}", value)
            if set(variables) - {"dialog_text", "previous_summary", "max_tokens", "max_chars"}:
                raise ValueError("Unknown summary prompt placeholder")
            for key in ("dialog_text", "previous_summary"):
                if variables.count(key) > 1:
                    raise ValueError("Duplicate summary input")
        return value


class SummaryPolicy(StrictBaseModel):
    model: Literal["current", "company"] | SummaryModel = "current"
    keep_last_messages: int = 6
    max_output_tokens: int = 640
    max_chars: int = 4000
    chunk_tokens: int | None = None
    max_calls: int = 12
    timeout_seconds: int = 45
    prompt: str = ""

    @model_validator(mode="after")
    def check_limits(self) -> "SummaryPolicy":
        _ = SummaryPatch.model_validate(self.model_dump())
        return self


def validate_rules(rules: list[ContextRule] | None) -> list[ContextRule] | None:
    if rules is not None and (len(rules) > 16 or len({rule.id for rule in rules}) != len(rules)):
        raise ValueError("Expected at most 16 rules with distinct IDs")
    return rules
