"""APNs recipients must not appear in structlog or third-party access logs."""

from logging import LogRecord

import pytest
import structlog

from core.logging.contract import REDACT_PLACEHOLDER
from core.logging.processors import LogEvent, redact_push_address
from core.logging.setup import _build_foreign_pre_chain
from core.push.apns_service import APNS_PROD_HOST, APNS_SANDBOX_HOST


@pytest.mark.parametrize("host", [APNS_PROD_HOST, APNS_SANDBOX_HOST])
def test_push_address_masked_before_log_rendering(host: str) -> None:
    prefix = host + "/3/device/"
    token = "test-registration-123"
    address = prefix + token
    safe = prefix + REDACT_PLACEHOLDER
    record = LogRecord("httpx2", 20, __file__, 1, 'HTTP Request: POST %s "HTTP/2 200 OK"', (address,), None)
    formatter = structlog.stdlib.ProcessorFormatter(
        processor=structlog.processors.JSONRenderer(),
        foreign_pre_chain=_build_foreign_pre_chain("realtime", None, "test"),
    )
    rendered = formatter.format(record)
    assert token not in rendered and safe in rendered and "200 OK" in rendered
    event: LogEvent = {"event": "failed", "message": f"send {address}", "url": address, "status": 400}
    _ = redact_push_address(record, "warning", event)
    assert event == {"event": "failed", "message": f"send {safe}", "url": safe, "status": 400}
    unrelated: LogEvent = {"url": "https://example.test/3/device/view", "message": None}
    assert redact_push_address(record, "info", unrelated)["url"] == "https://example.test/3/device/view"
