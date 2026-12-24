"""
HTTP клиент с поддержкой прокси.
"""

from core.http.client import (
    ProxyStrategy,
    get_httpx_client,
    http_header_text,
    public_download_client,
    request_public_oauth,
)
from core.http.ssrf import (
    OutboundSsrfError,
    assert_outbound_http_url,
    is_blocked_outbound_ip,
    request_outbound_http,
)

__all__ = [
    "OutboundSsrfError",
    "ProxyStrategy",
    "assert_outbound_http_url",
    "get_httpx_client",
    "http_header_text",
    "is_blocked_outbound_ip",
    "public_download_client",
    "request_outbound_http",
    "request_public_oauth",
]
