"""
Дефолтный каталог settlement: матчинг по operation_name для основных спанов платформы.
"""

from __future__ import annotations

from datetime import datetime, timezone

import core.tracing.attributes as trace_attr
from core.billing.default_settlement_rules import default_settlement_rules_document
from core.billing.settlement_rules import resolve_matched_rules_by_priority_asc
from core.tracing.models import Span
from core.types import JsonObject


def _span(operation_name: str, attrs: JsonObject | None = None) -> Span:
    return Span(
        span_id="s1",
        trace_id="t1",
        operation_name=operation_name,
        start_time=datetime(2026, 1, 1, tzinfo=timezone.utc),
        service_name="flows",
        attributes=attrs if attrs is not None else {},
    )


def test_default_document_first_win_single_rule_per_family() -> None:
    doc = default_settlement_rules_document()
    assert doc.application_mode.value == "first_win"
    assert len(doc.rules) == 18


def test_matches_llm_tracer_with_total_tokens() -> None:
    doc = default_settlement_rules_document()
    span = _span(
        "llm.gpt-4o",
        {trace_attr.ATTR_LLM_TOTAL_TOKENS: 100},
    )
    matched = resolve_matched_rules_by_priority_asc(doc, span)
    assert len(matched) == 1
    assert matched[0].rule_id == "llm_tracer_tokens"


def test_router_receipt_excludes_even_requeued_spans() -> None:
    span = _span("llm.model", {
        trace_attr.ATTR_LLM_TOTAL_TOKENS: 99,
        trace_attr.ATTR_BILLING_SETTLEMENT_QUANTITY_RUB: "2.51",
        trace_attr.ATTR_BILLING_PENDING_SETTLEMENT: True,
    })
    doc = default_settlement_rules_document()
    assert resolve_matched_rules_by_priority_asc(doc, span)
    span.attributes[trace_attr.ATTR_ROUTER_OPERATION_ID] = "already-settled"
    assert not resolve_matched_rules_by_priority_asc(doc, span)


def test_provider_reported_cost_does_not_override_model_tariff() -> None:
    doc = default_settlement_rules_document()
    span = _span(
        "llm.gpt-4o",
        {
            trace_attr.ATTR_LLM_PROVIDER: "openrouter",
            trace_attr.ATTR_LLM_PROVIDER_REPORTED_COST: 0.025,
            trace_attr.ATTR_LLM_TOTAL_TOKENS: 9999,
        },
    )
    matched = resolve_matched_rules_by_priority_asc(doc, span)
    assert len(matched) == 1
    assert matched[0].rule_id == "llm_tracer_tokens"
    assert matched[0].resource_name == "llm:*"


def test_matches_flows_llm_resource() -> None:
    doc = default_settlement_rules_document()
    span = _span(
        "flows.llm_resource.chat",
        {trace_attr.ATTR_BILLING_QUANTITY: 1},
    )
    matched = resolve_matched_rules_by_priority_asc(doc, span)
    assert len(matched) == 1
    assert matched[0].rule_id == "flows_llm_resource_qty"


def test_matches_flows_llm_invoke() -> None:
    doc = default_settlement_rules_document()
    span = _span(
        "flows.llm.invoke_task",
        {trace_attr.ATTR_BILLING_QUANTITY: 50},
    )
    matched = resolve_matched_rules_by_priority_asc(doc, span)
    assert len(matched) == 1
    assert matched[0].rule_id == "flows_llm_invoke_qty"


def test_matches_rag_embed() -> None:
    doc = default_settlement_rules_document()
    span = _span(
        "rag.embed.batch",
        {trace_attr.ATTR_BILLING_QUANTITY: 120},
    )
    matched = resolve_matched_rules_by_priority_asc(doc, span)
    assert len(matched) == 1
    assert matched[0].rule_id == "rag_embed_tokens"


def test_matches_livekit_prefix() -> None:
    doc = default_settlement_rules_document()
    span = _span("livekit.room.create", {})
    matched = resolve_matched_rules_by_priority_asc(doc, span)
    assert len(matched) == 1
    assert matched[0].rule_id == "livekit_ops"


def test_matches_livekit_room_session_usage_minutes() -> None:
    doc = default_settlement_rules_document()
    span = _span(
        "livekit.room.session_usage",
        {trace_attr.ATTR_BILLING_QUANTITY: 3},
    )
    matched = resolve_matched_rules_by_priority_asc(doc, span)
    assert len(matched) == 1
    assert matched[0].rule_id == "livekit_room_session_minutes"
    assert matched[0].resource_name == "livekit:room_minute"


def test_matches_livekit_egress_composite_usage_minutes() -> None:
    doc = default_settlement_rules_document()
    span = _span(
        "livekit.egress.composite_usage",
        {trace_attr.ATTR_BILLING_QUANTITY: 2},
    )
    matched = resolve_matched_rules_by_priority_asc(doc, span)
    assert len(matched) == 1
    assert matched[0].rule_id == "livekit_egress_composite_minutes"


def test_matches_livekit_egress_segmented_usage_minutes() -> None:
    doc = default_settlement_rules_document()
    span = _span(
        "livekit.egress.segmented_usage",
        {trace_attr.ATTR_BILLING_QUANTITY: 7},
    )
    matched = resolve_matched_rules_by_priority_asc(doc, span)
    assert len(matched) == 1
    assert matched[0].rule_id == "livekit_egress_segmented_minutes"


def test_matches_search_provider_call() -> None:
    doc = default_settlement_rules_document()
    span = _span("search.provider.tavily", {})
    matched = resolve_matched_rules_by_priority_asc(doc, span)
    assert len(matched) == 1
    assert matched[0].rule_id == "search_tavily_call"
    assert matched[0].resource_name == "search:tavily"


def test_no_rule_for_sync_stt_observability_only() -> None:
    doc = default_settlement_rules_document()
    span = _span("sync.stt.transcribe_audio_message", {})
    matched = resolve_matched_rules_by_priority_asc(doc, span)
    assert len(matched) == 0


def test_no_rule_for_flows_external_api_observability_only() -> None:
    doc = default_settlement_rules_document()
    span = _span("flows.external_api.call", {})
    matched = resolve_matched_rules_by_priority_asc(doc, span)
    assert len(matched) == 0
