from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager

from opentelemetry.sdk.trace import Span as SDKSpan
from opentelemetry.util.types import AttributeValue

from core.tracing.provider import ensure_tracer_provider
from core.types import OtelAttributeValue


@contextmanager
def sdk_span(attributes: dict[str, OtelAttributeValue] | None = None) -> Generator[SDKSpan]:
    otel_tracer = ensure_tracer_provider("test").get_tracer("test")
    with otel_tracer.start_as_current_span(
        "test.llm",
        attributes=attributes,
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        assert isinstance(span, SDKSpan)
        yield span


def span_attr(span: SDKSpan, key: str) -> AttributeValue:
    span_attrs = span.attributes
    assert span_attrs is not None
    return span_attrs.get(key)
