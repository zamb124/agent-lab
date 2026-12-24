"""Pure origin rules shared by configuration, HTTP clients and Router admission."""

from urllib.parse import urlparse, urlsplit


def normalized_http_origin(absolute_url: str) -> str:
    """
    Нормализует origin для ключа Redis: lower host, explicit port (80/443 по умолчанию).
    Только absolute URL с netloc.
    """
    parsed = urlparse(absolute_url)
    if not parsed.scheme or not parsed.hostname:
        raise ValueError("egress preference requires absolute URL with host")
    scheme = parsed.scheme.lower()
    host = parsed.hostname.lower().rstrip(".")
    if ":" in host:
        host = f"[{host}]"
    port = parsed.port
    if port is None:
        port = 443 if scheme == "https" else 80
    return f"{scheme}://{host}:{port}"


def trusted_router_url(url: str) -> bool:
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 or ch in "?#\\" for ch in url):
        return False
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        return False
    return bool(
        parsed.hostname and parsed.username is None and not parsed.query and not parsed.fragment
        and port != 0 and (parsed.scheme == "https" or (
            parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "::1")
        ))
    )
