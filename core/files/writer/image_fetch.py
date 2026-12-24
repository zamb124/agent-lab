"""Загрузка байтов по http(s) для вставки изображений из markdown."""

from __future__ import annotations

import asyncio
import mimetypes
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from urllib.parse import urlparse

import httpx2

from core.files.writer.exceptions import FileWriteError
from core.http import public_download_client


def _normalize_image_url(raw: str) -> str:
    u = raw.strip().strip("<>").strip()
    if not u:
        raise FileWriteError("Empty URL in markdown image markup")
    parsed = urlparse(u)
    if parsed.scheme not in ("http", "https"):
        raise FileWriteError(f"Image URL must be http or https (standard markdown ![]()): {u!r}")
    return u


def fetch_url_bytes(
    url: str, *, max_bytes: int, timeout_seconds: float,
) -> tuple[bytes, str | None]:
    """Synchronous adapter for document renderers. FileWriter.write already runs off-loop."""
    def download() -> tuple[bytes, str | None]:
        return asyncio.run(fetch_image_bytes(url, max_bytes=max_bytes, timeout_seconds=timeout_seconds))

    try:
        _ = asyncio.get_running_loop()
    except RuntimeError:
        return download()
    # Direct build_bytes callers can own a running loop. Never run a nested loop.
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(copy_context().run, download).result()


async def fetch_image_bytes(
    url: str, *, max_bytes: int, timeout_seconds: float,
) -> tuple[bytes, str | None]:
    """Bound the entire download, including redirects and alternative routes."""
    normalized = _normalize_image_url(url)
    data = bytearray()
    try:
        async with (
            public_download_client(timeout_seconds) as client,
            client.stream("GET", normalized) as response,
        ):
            _ = response.raise_for_status()
            async for chunk in response.aiter_bytes():
                if len(data) + len(chunk) > max_bytes:
                    raise FileWriteError(f"Image {normalized!r} exceeds the limit of {max_bytes} bytes")
                data.extend(chunk)
    except TimeoutError as exc:
        raise FileWriteError("Image download deadline exceeded") from exc
    except httpx2.HTTPStatusError as exc:
        raise FileWriteError(
            f"Failed to download image {normalized!r}: HTTP {exc.response.status_code}"
        ) from exc
    except httpx2.RequestError as exc:
        raise FileWriteError(
            f"Network error while downloading image {normalized!r}: {exc}"
        ) from exc

    if len(data) == 0:
        raise FileWriteError(f"Empty response while downloading image {normalized!r}")

    mime: str | None = None
    if "content-type" in response.headers:
        ct_header = response.headers["content-type"]
        mime = ct_header.split(";")[0].strip()
    if mime is None or mime == "application/octet-stream":
        guessed, _ = mimetypes.guess_type(normalized)
        if guessed:
            mime = guessed
    return bytes(data), mime
