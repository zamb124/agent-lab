"""
Каталог правил списания по spans: матчинг и выбор правил (без I/O).
"""

from __future__ import annotations

import re
from enum import Enum
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

import core.tracing.attributes as trace_attr
from core.models.billing_models import UsageType
from core.tracing.models import Span
from core.types import JsonObject, JsonValue, parse_json_value, require_json_object

_SETTLEMENT_MODEL_CONFIG: ConfigDict = ConfigDict(
    extra="forbid",
    validate_assignment=True,
    str_strip_whitespace=True,
    validate_default=True,
)


class SettlementApplicationMode(str, Enum):
    """Как применять несколько совпавших правил после учёта exclusive_group."""

    ALL_MATCHING = "all_matching"
    FIRST_WIN = "first_win"


class SettlementRuleMatch(BaseModel):
    """Условия на поля span; заданные поля объединяются через AND."""

    model_config: ClassVar[ConfigDict] = _SETTLEMENT_MODEL_CONFIG

    operation_name_prefix: str | None = None
    operation_name_equals: str | None = None
    operation_name_regex: str | None = None
    service_name_equals: str | None = None
    service_name_regex: str | None = None
    event_type_equals: str | None = None
    event_type_regex: str | None = None
    attribute_equals: dict[str, JsonValue] = Field(default_factory=dict)
    attribute_regex: dict[str, str] = Field(
        default_factory=dict,
        description="Все перечисленные attributes должны матчить regex через re.search(str(value))",
    )
    attribute_keys_present: list[str] = Field(
        default_factory=list,
        description="Все перечисленные ключи должны быть в attributes и не None",
    )

    @model_validator(mode="after")
    def regex_patterns_must_compile(self) -> "SettlementRuleMatch":
        patterns: list[tuple[str, str | None]] = [
            ("operation_name_regex", self.operation_name_regex),
            ("service_name_regex", self.service_name_regex),
            ("event_type_regex", self.event_type_regex),
        ]
        for key, value in self.attribute_regex.items():
            if value:
                patterns.append((f"attribute_regex.{key}", value))
        for label, pattern in patterns:
            if pattern:
                try:
                    _ = re.compile(pattern)
                except re.error as e:
                    raise ValueError(f"invalid regex {label}: {e}") from e
        return self


class SettlementRule(BaseModel):
    model_config: ClassVar[ConfigDict] = _SETTLEMENT_MODEL_CONFIG

    rule_id: str = Field(min_length=1)
    enabled: bool = True
    priority: int = 100
    exclusive_group: str | None = None
    resource_name: str = Field(min_length=3)
    resource_name_from_span: bool = Field(
        default=False,
        description=(
            "Брать resource_name из атрибута span platform.billing.resource_name "
            "(категория обязана совпадать с категорией правила): per-provider цены stt/tts/rerank"
        ),
    )
    usage_type: UsageType
    quantity_from: str = Field(default="const:1")
    match: SettlementRuleMatch = Field(default_factory=SettlementRuleMatch)

    @field_validator("resource_name")
    @classmethod
    def resource_name_format(cls, v: str) -> str:
        if ":" not in v:
            raise ValueError(f"resource_name expected as category:resource, got {v!r}")
        return v

    def resolve_resource_name(self, span: Span) -> str:
        if not self.resource_name_from_span:
            return self.resource_name
        span_resource = span.required_billing_resource_name()
        rule_category = self.resource_name.split(":", 1)[0]
        if span_resource.split(":", 1)[0] != rule_category:
            raise ValueError(
                f"span {span.span_id}: resource_name {span_resource!r} is outside the rule category {self.rule_id!r} ({rule_category})"
            )
        return span_resource


class SettlementRulesDocument(BaseModel):
    model_config: ClassVar[ConfigDict] = _SETTLEMENT_MODEL_CONFIG

    version: int = 1
    application_mode: SettlementApplicationMode = SettlementApplicationMode.ALL_MATCHING
    rules: list[SettlementRule] = Field(default_factory=list)


def parse_settlement_rules_json(raw: str) -> SettlementRulesDocument:
    parsed = parse_json_value(raw, "settlement rules")
    if not isinstance(parsed, dict):
        raise ValueError('settlement rules: root must be an object')
    data = require_json_object(parsed, "settlement rules")
    return SettlementRulesDocument.model_validate(data)


def _attr_value(attrs: JsonObject, key: str) -> JsonValue:
    if key in attrs:
        return attrs[key]
    return None


def _regex_matches(pattern: str | None, value: JsonValue) -> bool:
    if not pattern:
        return True
    if value is None:
        return False
    try:
        return re.search(pattern, str(value)) is not None
    except re.error as e:
        raise ValueError(f"invalid regex {pattern!r}: {e}") from e


def rule_matches_span(rule: SettlementRule, span: Span) -> bool:
    m = rule.match
    if m.operation_name_prefix:
        if not span.operation_name.startswith(m.operation_name_prefix):
            return False
    if m.operation_name_equals is not None:
        if span.operation_name != m.operation_name_equals:
            return False
    if not _regex_matches(m.operation_name_regex, span.operation_name):
        return False
    if m.service_name_equals is not None:
        if span.service_name != m.service_name_equals:
            return False
    if not _regex_matches(m.service_name_regex, span.service_name):
        return False
    if m.event_type_equals is not None:
        if span.event_type != m.event_type_equals:
            return False
    if not _regex_matches(m.event_type_regex, span.event_type):
        return False
    attrs = span.attributes
    for attr_key, expected in m.attribute_equals.items():
        if _attr_value(attrs, attr_key) != expected:
            return False
    for attr_key, pattern in m.attribute_regex.items():
        if not _regex_matches(pattern, _attr_value(attrs, attr_key)):
            return False
    for key in m.attribute_keys_present:
        if key not in attrs or attrs.get(key) is None:
            return False
    return True


def resolve_matched_rules_by_priority_asc(doc: SettlementRulesDocument, span: Span) -> list[SettlementRule]:
    if (trace_attr.ATTR_ROUTER_OPERATION_ID in span.attributes
            or trace_attr.ATTR_BILLING_RECONCILIATION_REASON in span.attributes):
        return []
    matched = [r for r in doc.rules if r.enabled and rule_matches_span(r, span)]
    if not matched:
        return []
    # Итог поставщика уже включает токены. Общее число токенов включает ввод, кеш и вывод.
    rub = f"attr:{trace_attr.ATTR_BILLING_SETTLEMENT_QUANTITY_RUB}"
    total = f"attr:{trace_attr.ATTR_LLM_TOTAL_TOKENS}"
    if span.operation_name.startswith("llm.") and trace_attr.ATTR_BILLING_SETTLEMENT_QUANTITY_RUB in span.attributes:
        # A stored company ruleset may predate monetary settlement. Never reprice that call by tokens.
        quotes = [rule for rule in matched if rule.quantity_from == rub]
        return sorted(quotes, key=lambda rule: rule.priority)[:1]
    aggregate = [rule for rule in matched if rule.quantity_from in {rub, total}]
    if aggregate:
        winner = min(aggregate, key=lambda rule: (rule.quantity_from != rub, rule.priority))
        covered = {
            rub, total,
            f"attr:{trace_attr.ATTR_LLM_INPUT_TOKENS}",
            f"attr:{trace_attr.ATTR_LLM_OUTPUT_TOKENS}",
            f"attr:{trace_attr.ATTR_LLM_CACHE_READ_TOKENS}",
            f"attr:{trace_attr.ATTR_LLM_CACHE_WRITE_TOKENS}",
            f"attr:{trace_attr.ATTR_LLM_CACHE_WRITE_5M_TOKENS}",
            f"attr:{trace_attr.ATTR_LLM_CACHE_WRITE_1H_TOKENS}",
            f"attr:{trace_attr.ATTR_LLM_CACHE_WRITE_30M_TOKENS}",
            f"attr:{trace_attr.ATTR_LLM_CACHE_WRITE_12H_TOKENS}",
        }
        if span.operation_name.startswith("llm."):
            covered.add(f"attr:{trace_attr.ATTR_BILLING_QUANTITY}")
        matched = [rule for rule in matched if rule is winner or rule.quantity_from not in covered]

    by_group: dict[str | None, list[SettlementRule]] = {}
    standalone: list[SettlementRule] = []
    for r in matched:
        if r.exclusive_group is None:
            standalone.append(r)
        else:
            by_group.setdefault(r.exclusive_group, []).append(r)

    after_groups: list[SettlementRule] = list(standalone)
    for _g, items in by_group.items():
        items_sorted = sorted(items, key=lambda x: x.priority)
        after_groups.append(items_sorted[0])

    after_groups.sort(key=lambda x: x.priority)
    if doc.application_mode == SettlementApplicationMode.FIRST_WIN:
        return [after_groups[0]] if after_groups else []
    return after_groups


def quantity_from_span(quantity_from: str, span: Span) -> int:
    if quantity_from.startswith("const:"):
        rest = quantity_from[len("const:") :].strip()
        q = int(rest)
        if q < 0:
            raise ValueError(f"const quantity must be >= 0: {quantity_from!r}")
        return q
    if quantity_from.startswith("attr:"):
        key = quantity_from[len("attr:") :].strip()
        if not key:
            raise ValueError(f"empty attribute key in {quantity_from!r}")
        if key not in span.attributes:
            raise ValueError(f"attribute {key!r} is missing for quantity_from")
        q = _json_value_to_int(span.attributes[key], f"атрибут {key!r}")
        if q < 0:
            raise ValueError(f"quantity from attribute {key!r} must be >= 0")
        return q
    raise ValueError(f"unknown quantity_from format: {quantity_from!r}")


def _json_value_to_int(value: JsonValue, label: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{label} must be an integer")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not value.is_integer():
            raise ValueError(f"{label} must be an integer")
        return int(value)
    if isinstance(value, str):
        return int(value)
    raise ValueError(f"{label} must be an integer")
