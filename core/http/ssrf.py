"""Защита исходящих HTTP-вызовов от SSRF (приватные сети, метаданные облака, DNS rebinding, редиректы)."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import SplitResult, urljoin, urlparse, urlsplit, urlunsplit

import httpx2

from core.config import get_settings
from core.config.testing import is_testing
from core.http.client import ProxyStrategy, get_httpx_client, http_header_text
from core.types import JsonValue

_CGNAT_IPV4_NETWORK = ipaddress.ip_network("100.64.0.0/10")
_BLOCKED_HOST_NAMES = frozenset(
    {
        "localhost",
        "metadata",
        "metadata.google.internal",
        "instance-data",
    }
)
_BLOCKED_HOST_SUFFIXES = (
    ".local",
    ".localhost",
    ".internal",
    ".svc",
    ".cluster.local",
)
_REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})
DEFAULT_MAX_OUTBOUND_REDIRECTS = 5


class OutboundSsrfError(PermissionError):
    """Исходящий HTTP-запрос указывает во внутреннюю сеть или заблокированный узел."""


@dataclass(frozen=True, slots=True)
class VerifiedOutboundTarget:
    original_url: str
    connect_url: str
    host_header: str | None


def _normalized_ip(raw_ip: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    parsed = ipaddress.ip_address(raw_ip)
    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
        return parsed.ipv4_mapped
    return parsed


def is_blocked_outbound_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if isinstance(ip, ipaddress.IPv4Address) and ip in _CGNAT_IPV4_NETWORK:
        return True
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def _testing_gateway_origin_matches(scheme: str, host: str, port: int) -> bool:
    if not is_testing():
        return False
    gateway_url = get_settings().server.get_service_url("sandbox")
    parsed_gateway = urlparse(gateway_url)
    gateway_host = (parsed_gateway.hostname or "").strip().lower().rstrip(".")
    gateway_scheme = parsed_gateway.scheme.lower()
    gateway_port = parsed_gateway.port or (443 if gateway_scheme == "https" else 80)
    return (
        scheme == gateway_scheme
        and host == gateway_host
        and port == gateway_port
        and gateway_host in {"127.0.0.1", "localhost", "::1"}
    )


def _format_ip_netloc(
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address,
    port: int,
    scheme: str,
) -> str:
    default_port = 443 if scheme == "https" else 80
    ip_host = f"[{ip.compressed}]" if isinstance(ip, ipaddress.IPv6Address) else ip.compressed
    if port == default_port:
        return ip_host
    return f"{ip_host}:{port}"


def _format_host_header(host: str, port: int, scheme: str) -> str:
    default_port = 443 if scheme == "https" else 80
    host_literal = f"[{host}]" if ":" in host and not host.startswith("[") else host
    if port == default_port:
        return host_literal
    return f"{host_literal}:{port}"


async def resolve_verified_outbound_url(
    url: str,
    *,
    allow_testing_gateway_loopback: bool = False,
) -> VerifiedOutboundTarget:
    normalized = url.strip()
    if not normalized:
        raise ValueError("url must be a non-empty http/https URL")
    split: SplitResult = urlsplit(normalized)
    scheme = split.scheme.lower()
    if not scheme:
        raise ValueError("url must be an absolute http/https URL")
    if scheme not in {"http", "https"}:
        raise OutboundSsrfError("Outbound URL scheme is blocked: only http/https is allowed")
    if split.username is not None or split.password is not None:
        raise OutboundSsrfError("Outbound URL userinfo credentials are not allowed")
    raw_host = split.hostname
    if raw_host is None or not raw_host.strip():
        raise ValueError("url must include hostname")
    host = raw_host.strip().lower().rstrip(".")
    try:
        port = split.port or (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise ValueError("url has invalid port") from exc

    if allow_testing_gateway_loopback and _testing_gateway_origin_matches(scheme, host, port):
        return VerifiedOutboundTarget(
            original_url=normalized,
            connect_url=normalized,
            host_header=None,
        )

    if host in _BLOCKED_HOST_NAMES:
        raise OutboundSsrfError(f"Outbound HTTP host is blocked: {host}")
    if host.endswith(_BLOCKED_HOST_SUFFIXES) or ".svc." in host:
        raise OutboundSsrfError(f"Outbound HTTP internal domain is blocked: {host}")

    literal_ip: ipaddress.IPv4Address | ipaddress.IPv6Address | None
    try:
        literal_ip = _normalized_ip(host)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        if is_blocked_outbound_ip(literal_ip):
            raise OutboundSsrfError(f"Outbound HTTP IP address is blocked: {host}")
        return VerifiedOutboundTarget(
            original_url=normalized,
            connect_url=normalized,
            host_header=None,
        )

    if "." not in host:
        raise OutboundSsrfError(f"Outbound HTTP single-label host is blocked: {host}")
    # A numeric address must pass the literal parser above. Do not rely on
    # platform-specific resolver behaviour for ambiguous IPv4 spellings.
    if all(part.isascii() and part.isdigit() for part in host.split(".")):
        raise OutboundSsrfError("Outbound HTTP non-canonical numeric address is blocked")

    try:
        addr_infos = await asyncio.to_thread(
            socket.getaddrinfo,
            host,
            port,
            0,
            socket.SOCK_STREAM,
        )
    except socket.gaierror as exc:
        raise ValueError(f"DNS resolution failed for host {host!r}") from exc
    if not addr_infos:
        raise ValueError(f"DNS resolution returned no addresses for host {host!r}")

    resolved_ips: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    for info in addr_infos:
        sockaddr_ip = info[4][0]
        if not isinstance(sockaddr_ip, str):
            raise ValueError(f"Unexpected sockaddr format for host {host!r}")
        candidate_ip = _normalized_ip(sockaddr_ip)
        if is_blocked_outbound_ip(candidate_ip):
            raise OutboundSsrfError(
                f"Outbound HTTP host {host!r} resolves to blocked address {candidate_ip}"
            )
        resolved_ips.append(candidate_ip)

    if scheme == "http":
        pinned_netloc = _format_ip_netloc(resolved_ips[0], port, scheme)
        pinned_url = urlunsplit(
            (scheme, pinned_netloc, split.path or "/", split.query, "")
        )
        return VerifiedOutboundTarget(
            original_url=normalized,
            connect_url=pinned_url,
            host_header=_format_host_header(host, port, scheme),
        )

    return VerifiedOutboundTarget(
        original_url=normalized,
        connect_url=normalized,
        host_header=None,
    )


async def assert_outbound_http_url(
    url: str,
    *,
    allow_testing_gateway_loopback: bool = False,
) -> str:
    verified = await resolve_verified_outbound_url(
        url,
        allow_testing_gateway_loopback=allow_testing_gateway_loopback,
    )
    return verified.original_url


async def request_outbound_http(
    method: str,
    url: str,
    *,
    headers: Mapping[str, str] | None = None,
    params: Mapping[str, str | int | float | bool] | None = None,
    json_body: JsonValue | None = None,
    body: str | None = None,
    timeout_seconds: float = 30.0,
    max_redirects: int = DEFAULT_MAX_OUTBOUND_REDIRECTS,
    allow_testing_gateway_loopback: bool = False,
) -> httpx2.Response:
    current_method = method.upper()
    current_url = url
    current_params = params or None
    current_json = json_body
    current_body = body
    base_headers: dict[str, str] = dict(headers) if headers is not None else {}

    async with get_httpx_client(
        timeout=timeout_seconds,
        strategy=ProxyStrategy.DIRECT_ONLY,
        direct_attempts=1,
        follow_redirects=False,
    ) as client:
        for redirect_step in range(max_redirects + 1):
            verified = await resolve_verified_outbound_url(
                current_url,
                allow_testing_gateway_loopback=allow_testing_gateway_loopback,
            )
            step_headers = dict(base_headers)
            if verified.host_header is not None and not any(
                key.lower() == "host" for key in step_headers
            ):
                step_headers["Host"] = verified.host_header

            response = await client.request(
                current_method,
                verified.connect_url,
                headers=step_headers,
                params=current_params,
                json=current_json,
                content=current_body,
                follow_redirects=False,
            )
            if response.status_code not in _REDIRECT_STATUS_CODES:
                return response

            location = http_header_text(response.headers, "location")
            if location is None or not location.strip():
                return response
            if redirect_step >= max_redirects:
                await response.aclose()
                raise ValueError(f"Exceeded maximum redirects ({max_redirects})")

            next_url = urljoin(verified.original_url, location.strip())
            next_origin = urlsplit(next_url)
            prev_origin = urlsplit(verified.original_url)
            if (
                next_origin.scheme.lower() != prev_origin.scheme.lower()
                or next_origin.netloc.lower() != prev_origin.netloc.lower()
            ):
                base_headers = {
                    key: val
                    for key, val in base_headers.items()
                    if key.lower() not in {"authorization", "cookie", "proxy-authorization"}
                }

            if response.status_code == 303 or (
                response.status_code in {301, 302} and current_method == "POST"
            ):
                current_method = "GET"
                current_json = None
                current_body = None
            current_url = next_url
            current_params = None
            await response.aclose()

    raise ValueError(f"Exceeded maximum redirects ({max_redirects})")
