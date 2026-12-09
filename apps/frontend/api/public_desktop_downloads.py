"""Публичная раздача релизов Linnex Agent из platform object storage.

Это byte-protocol boundary, а не REST-команда: анонимный updater и браузер
получают stable URL, хранилище и layout ключей остаются внутренними.
"""

from __future__ import annotations

from datetime import UTC
from email.utils import format_datetime

from fastapi import APIRouter, Request
from fastapi.responses import Response, StreamingResponse

from apps.frontend.di import Di
from apps.frontend.services.desktop_release_service import DesktopReleaseObject
from core.files.http_range import RangeNotSatisfiableError, normalize_s3_byte_range

router = APIRouter(
    prefix="/api/public/desktop/releases",
    tags=["public-desktop-downloads"],
    include_in_schema=False,
)


def _quoted_etag(release: DesktopReleaseObject) -> str:
    return f'"{release.etag}"'


def _validator_headers(release: DesktopReleaseObject) -> dict[str, str]:
    last_modified = release.last_modified.astimezone(UTC)
    return {
        "Accept-Ranges": "bytes",
        "Cache-Control": release.cache_control,
        "Content-Disposition": release.content_disposition,
        "ETag": _quoted_etag(release),
        "Last-Modified": format_datetime(last_modified, usegmt=True),
    }


def _if_none_match_matches(header: str | None, etag: str) -> bool:
    if header is None:
        return False
    for raw_token in header.split(","):
        token = raw_token.strip()
        if token == "*" or token == etag:
            return True
        if token.startswith("W/") and token[2:] == etag:
            return True
    return False


def _release_response(request: Request, release: DesktopReleaseObject) -> Response:
    etag = _quoted_etag(release)
    validator_headers = _validator_headers(release)
    if _if_none_match_matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=validator_headers)

    range_header = request.headers.get("range")
    try:
        span = normalize_s3_byte_range(range_header, release.content_length)
    except RangeNotSatisfiableError as exc:
        return Response(
            status_code=416,
            headers={
                "Accept-Ranges": "bytes",
                "Content-Range": f"bytes */{exc.total_size}",
            },
        )

    byte_range: str | None = None
    status_code = 200
    content_length = release.content_length
    headers = dict(validator_headers)
    if span is not None:
        start, end = span
        byte_range = f"bytes={start}-{end}"
        status_code = 206
        content_length = end - start + 1
        headers["Content-Range"] = f"bytes {start}-{end}/{release.content_length}"
    headers["Content-Length"] = str(content_length)

    if request.method.upper() == "HEAD":
        return Response(
            status_code=status_code,
            headers=headers,
            media_type=release.content_type,
        )
    return StreamingResponse(
        release.handle.stream(byte_range),
        status_code=status_code,
        media_type=release.content_type,
        headers=headers,
    )


@router.api_route("/latest.json", methods=["GET", "HEAD"], response_model=None)
async def download_desktop_updater_manifest(request: Request, di: Di) -> Response:
    release = await di.desktop_release_service.open_updater_manifest()
    return _release_response(request, release)


@router.api_route("/assets/{asset_name}", methods=["GET", "HEAD"], response_model=None)
async def download_desktop_release_asset(request: Request, di: Di, asset_name: str) -> Response:
    release = await di.desktop_release_service.open_installer_asset(asset_name)
    return _release_response(request, release)


@router.api_route("/versions/{version}/assets/{asset_name}", methods=["GET", "HEAD"], response_model=None)
async def download_desktop_versioned_release_asset(
    request: Request,
    di: Di,
    version: str,
    asset_name: str,
) -> Response:
    release = await di.desktop_release_service.open_versioned_installer_asset(version, asset_name)
    return _release_response(request, release)
