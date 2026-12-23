"""record_llm_response: кастомный billing_resource_name."""


import pytest

import core.tracing.attributes as attr
from core.clients.llm.billing import LLMCallMeter, LLMClientBilling, record_llm_client_response
from core.clients.llm.openai_compat import merge_openai_compatible_usage_into_usage_data
from core.tracing.tracer import PlatformTracer, llm_operation_name
from core.types import JsonObject
from tests.core.tracing.spans import sdk_span, span_attr


@pytest.fixture
def tracer() -> PlatformTracer:
    return PlatformTracer(service_name="test")


async def test_router_span_retains_usage_but_never_reprices(tracer: PlatformTracer) -> None:
    with sdk_span({attr.ATTR_LLM_MODEL: "auto"}) as span:
        meter = LLMCallMeter(router_operation_id="receipt-1", resolved_model="selected", input_tokens=25, output_tokens=3)
        await record_llm_client_response(
            tracer=tracer, span=span, meter=meter, duration_ms=1,
            billing=LLMClientBilling(), fallback_provider="openrouter",
        )
        assert span_attr(span, attr.ATTR_ROUTER_OPERATION_ID) == "receipt-1"
        assert span_attr(span, attr.ATTR_LLM_MODEL) == "selected"
        assert span_attr(span, attr.ATTR_LLM_TOTAL_TOKENS) == 28
        assert span_attr(span, attr.ATTR_BILLING_PENDING_SETTLEMENT) is False


def test_record_llm_response_default_billing_uses_model(tracer: PlatformTracer) -> None:
    with sdk_span({attr.ATTR_LLM_MODEL: "my-model"}) as span:
        tracer.record_llm_response(span, 1, 2, False, 1.0)

        assert span_attr(span, attr.ATTR_BILLING_RESOURCE_NAME) == "llm:my-model"


def test_record_llm_response_billing_resource_name_override(tracer: PlatformTracer) -> None:
    with sdk_span({attr.ATTR_LLM_MODEL: "ignored"}) as span:
        tracer.record_llm_response(
            span, 1, 2, False, 1.0, billing_resource_name="llm:byok"
        )

        assert span_attr(span, attr.ATTR_BILLING_RESOURCE_NAME) == "llm:byok"


def test_record_llm_response_updates_span_model_and_source(tracer: PlatformTracer) -> None:
    with sdk_span({attr.ATTR_LLM_MODEL: "auto"}) as span:
        tracer.record_llm_response(
            span,
            10,
            5,
            False,
            1.0,
            llm_provider="openrouter",
            llm_model="qwen/qwen3-coder:free",
            candidate_source="platform_free",
        )

        assert span_attr(span, attr.ATTR_LLM_MODEL) == "qwen/qwen3-coder:free"
        assert span_attr(span, attr.ATTR_LLM_PROVIDER) == "openrouter"
        assert span_attr(span, attr.ATTR_LLM_CANDIDATE_SOURCE) == "platform_free"
        assert (
            span_attr(span, attr.ATTR_BILLING_RESOURCE_NAME)
            == "llm:qwen/qwen3-coder:free"
        )


def test_record_llm_response_writes_context_layer_observability(tracer: PlatformTracer) -> None:
    with sdk_span({attr.ATTR_LLM_MODEL: "model"}) as span:
        tracer.record_llm_response(
            span,
            10,
            5,
            False,
            1.0,
            llm_context={
                "usage": {
                    "max_input_tokens": 32,
                    "model_context_length": 32,
                    "total_input_tokens": 18,
                },
                "selected_blocks": [{"kind": "memory", "stable_key": "m1"}],
                "dropped_blocks": [{"kind": "rag", "stable_key": "r1"}],
            },
        )

        assert span_attr(span, attr.ATTR_LLM_CONTEXT_ENABLED) is True
        assert span_attr(span, attr.ATTR_LLM_CONTEXT_MAX_INPUT_TOKENS) == 32
        assert span_attr(span, attr.ATTR_LLM_CONTEXT_MODEL_CONTEXT_LENGTH) == 32
        assert span_attr(span, attr.ATTR_LLM_CONTEXT_TOTAL_INPUT_TOKENS) == 18
        assert span_attr(span, attr.ATTR_LLM_CONTEXT_SELECTED_BLOCKS_COUNT) == 1
        assert span_attr(span, attr.ATTR_LLM_CONTEXT_DROPPED_BLOCKS_COUNT) == 1
        context = span_attr(span, attr.ATTR_LLM_CONTEXT)
        assert isinstance(context, str)
        assert '"stable_key": "m1"' in context


def test_llm_operation_name_uses_resolved_span_model() -> None:
    with sdk_span({attr.ATTR_LLM_MODEL: "qwen/qwen3-coder:free"}) as span:
        assert llm_operation_name(span, "auto") == "llm.qwen/qwen3-coder:free"


async def test_missing_receipt_cannot_create_pending_llm_charge(tracer: PlatformTracer) -> None:
    with sdk_span() as span:
        with pytest.raises(RuntimeError, match="Missing Router operation ID"):
            await record_llm_client_response(
                tracer=tracer, span=span, meter=LLMCallMeter(provider_reported_cost=1.0),
                duration_ms=1.0, billing=LLMClientBilling(), fallback_provider="openrouter",
            )
        assert span_attr(span, attr.ATTR_BILLING_PENDING_SETTLEMENT) is None


async def test_byok_reported_cost_is_telemetry_only(tracer: PlatformTracer) -> None:
    with sdk_span() as span:
        await record_llm_client_response(
            tracer=tracer,
            span=span,
            meter=LLMCallMeter(
                resolved_provider="openrouter",
                resolved_model="example/model",
                input_tokens=12,
                output_tokens=2,
                provider_reported_cost=1.25, router_operation_id="byok",
            ),
            duration_ms=1.0,
            billing=LLMClientBilling(cost_origin="company", billing_resource_name="llm:byok"),
            fallback_provider="openrouter",
        )
        assert span_attr(span, attr.ATTR_BILLING_COST_ORIGIN) == "company"
        assert span_attr(span, attr.ATTR_BILLING_RESOURCE_NAME) == "llm:byok"
        assert span_attr(span, attr.ATTR_LLM_PROVIDER_REPORTED_COST) == 1.25
        assert span_attr(span, attr.ATTR_BILLING_SETTLEMENT_QUANTITY_RUB) is None

@pytest.mark.parametrize(
    ("details", "read", "write"),
    [
        ({"cached_tokens": 8.0, "cache_write_tokens": 2}, 8, 2),
        ({"cached_tokens": 0}, 0, None),
        ({"cache_write_tokens": 1}, None, 1),
        ({"cached_tokens": 10, "cache_write_tokens": 1}, None, None),
        ({"cached_tokens": -1}, None, None),
        ({"cached_tokens": True}, None, None),
        ({"cached_tokens": 0.5}, None, None),
        ({}, None, None),
    ],
)
async def test_cache_usage_is_included_in_prompt(
    tracer: PlatformTracer, details: JsonObject, read: int | None, write: int | None,
) -> None:
    usage: JsonObject = {"prompt_tokens_details": {"cached_tokens": 10}}
    merge_openai_compatible_usage_into_usage_data(
        {"prompt_tokens": 10, "completion_tokens": 2, "prompt_tokens_details": details, "cost": 0.125},
        usage,
    )
    meter = LLMCallMeter(router_operation_id="cache")
    meter.apply_usage(usage)
    with sdk_span() as span:
        await record_llm_client_response(
            tracer=tracer, span=span, meter=meter, duration_ms=1.0,
            billing=LLMClientBilling(cost_origin="company"), fallback_provider="openrouter",
        )
        assert span_attr(span, attr.ATTR_LLM_CACHE_READ_TOKENS) == read
        assert span_attr(span, attr.ATTR_LLM_CACHE_WRITE_TOKENS) == write
        assert span_attr(span, attr.ATTR_LLM_INPUT_TOKENS) == 10
        assert span_attr(span, attr.ATTR_LLM_TOTAL_TOKENS) == 12
        assert span_attr(span, attr.ATTR_LLM_PROVIDER_REPORTED_COST) == 0.125
