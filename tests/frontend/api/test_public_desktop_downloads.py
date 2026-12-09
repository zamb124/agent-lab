"""HTTP и storage-contract тесты публичного зеркала релизов Linnex Agent."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from botocore.exceptions import ClientError
from httpx2 import AsyncClient

from apps.frontend.config import DesktopReleaseConfig, get_frontend_settings
from apps.frontend.services.desktop_release_service import DesktopReleaseService
from core.errors.boundary import PlatformNotFoundError, PlatformUnavailableError
from core.files.object_store.gate import raise_object_read_error
from core.files.object_store.s3_client import S3ClientFactory
from core.types import parse_json_object

_MANIFEST_BYTES = (
    b'{"version":"0.1.0","platforms":{"linux-x86_64":'
    b'{"signature":"test-signature","url":"https://example.invalid/asset"}}}'
)
_ASSET_NAME = "linnex-agent-linux-amd64.deb"
_ASSET_BYTES = bytes(range(256)) * 2


@pytest_asyncio.fixture
async def desktop_release_mirror(unique_id: str) -> AsyncIterator[tuple[str, ...]]:
    """Кладёт deterministic latest/versioned артефакты в реальный platform bucket."""
    client = S3ClientFactory.create_platform_client()
    prefix = get_frontend_settings().desktop_release.object_prefix
    version = f"0.0.0-test-{unique_id}"
    keys = [
        f"{prefix}/latest/latest.json",
        f"{prefix}/latest/{_ASSET_NAME}",
        f"{prefix}/versions/{version}/{_ASSET_NAME}",
    ]
    _ = await client.upload_bytes(
        _MANIFEST_BYTES,
        keys[0],
        content_type="application/octet-stream",
    )
    _ = await client.upload_bytes(
        _ASSET_BYTES,
        keys[1],
        content_type="application/octet-stream",
    )
    _ = await client.upload_bytes(
        _ASSET_BYTES,
        keys[2],
        content_type="application/octet-stream",
    )
    yield (version, *keys)
    for key in keys:
        _ = await client.delete_file(key)
    await client.close()


@pytest.mark.asyncio
async def test_public_desktop_release_downloads_stream_headers_and_ranges(
    frontend_client: AsyncClient,
    desktop_release_mirror: tuple[str, ...],
) -> None:
    """GET/HEAD, ETag и Range работают на root и /frontend зеркалах без сессии."""
    version = desktop_release_mirror[0]
    release_config = get_frontend_settings().desktop_release
    for base in (
        "/api/public/desktop/releases",
        "/frontend/api/public/desktop/releases",
    ):
        manifest = await frontend_client.get(f"{base}/latest.json")
        assert manifest.status_code == 200
        assert manifest.content == _MANIFEST_BYTES
        assert manifest.headers["content-type"].startswith("application/json")
        assert manifest.headers["content-disposition"] == 'inline; filename="latest.json"'
        assert manifest.headers["cache-control"] == "no-cache"
        assert manifest.headers["accept-ranges"] == "bytes"
        assert manifest.headers["content-length"] == str(len(_MANIFEST_BYTES))
        etag = manifest.headers["etag"]
        assert etag.startswith('"') and etag.endswith('"')
        assert "last-modified" in manifest.headers

        manifest_head = await frontend_client.head(f"{base}/latest.json")
        assert manifest_head.status_code == 200
        assert manifest_head.content == b""
        assert manifest_head.headers["content-length"] == str(len(_MANIFEST_BYTES))
        assert manifest_head.headers["etag"] == etag

        not_modified = await frontend_client.get(
            f"{base}/latest.json",
            headers={"If-None-Match": etag},
        )
        assert not_modified.status_code == 304
        assert not_modified.content == b""

        manifest_range = await frontend_client.get(
            f"{base}/latest.json",
            headers={"Range": "bytes=2-7"},
        )
        assert manifest_range.status_code == 206
        assert manifest_range.content == _MANIFEST_BYTES[2:8]
        assert manifest_range.headers["content-range"] == f"bytes 2-7/{len(_MANIFEST_BYTES)}"
        assert manifest_range.headers["content-length"] == "6"

        asset = await frontend_client.get(f"{base}/assets/{_ASSET_NAME}")
        assert asset.status_code == 200
        assert asset.content == _ASSET_BYTES
        assert asset.headers["content-type"].startswith("application/vnd.debian.binary-package")
        assert asset.headers["content-disposition"] == f'attachment; filename="{_ASSET_NAME}"'
        assert asset.headers["cache-control"] == (
            f"public, max-age={release_config.asset_cache_max_age_seconds}, must-revalidate"
        )
        assert asset.headers["accept-ranges"] == "bytes"
        assert asset.headers["content-length"] == str(len(_ASSET_BYTES))

        asset_range_head = await frontend_client.head(
            f"{base}/assets/{_ASSET_NAME}",
            headers={"Range": "bytes=0-3"},
        )
        assert asset_range_head.status_code == 206
        assert asset_range_head.content == b""
        assert asset_range_head.headers["content-length"] == "4"
        assert asset_range_head.headers["content-range"] == f"bytes 0-3/{len(_ASSET_BYTES)}"

        unsatisfiable = await frontend_client.get(
            f"{base}/assets/{_ASSET_NAME}",
            headers={"Range": f"bytes={len(_ASSET_BYTES)}-"},
        )
        assert unsatisfiable.status_code == 416
        assert unsatisfiable.headers["content-range"] == f"bytes */{len(_ASSET_BYTES)}"

        versioned = await frontend_client.get(f"{base}/versions/{version}/assets/{_ASSET_NAME}")
        assert versioned.status_code == 200
        assert versioned.content == _ASSET_BYTES
        assert versioned.headers["content-type"].startswith("application/vnd.debian.binary-package")
        assert versioned.headers["content-disposition"] == f'attachment; filename="{_ASSET_NAME}"'
        assert versioned.headers["cache-control"] == (
            f"public, max-age={release_config.versioned_asset_cache_max_age_seconds}, immutable"
        )
        assert versioned.headers["content-length"] == str(len(_ASSET_BYTES))


@pytest.mark.asyncio
async def test_desktop_release_asset_whitelist_rejects_unknown_without_spa(
    frontend_client: AsyncClient,
    unique_id: str,
) -> None:
    """Имя вне whitelist — platform not_found JSON даже при браузерном Accept: text/html."""
    response = await frontend_client.get(
        f"/frontend/api/public/desktop/releases/assets/linnex-agent-unknown-{unique_id}.exe",
        headers={"Accept": "text/html"},
    )
    assert response.status_code == 404
    assert "application/json" in response.headers["content-type"]
    payload = parse_json_object(response.text)
    assert payload["error_code"] == "not_found"
    assert "<html" not in response.text.lower()


@pytest.mark.asyncio
async def test_desktop_release_service_missing_object_is_not_found(unique_id: str) -> None:
    """Whitelisted asset, которого нет в object storage, — PlatformNotFoundError."""
    service = DesktopReleaseService(
        DesktopReleaseConfig(object_prefix=f"desktop-releases/test-missing-{unique_id}"),
    )
    with pytest.raises(PlatformNotFoundError):
        _ = await service.open_installer_asset(_ASSET_NAME)
    with pytest.raises(PlatformNotFoundError):
        _ = await service.open_versioned_installer_asset("../latest", _ASSET_NAME)


def test_object_storage_server_error_is_unavailable() -> None:
    """Ошибка object storage 5xx не уходит сырым 500: boundary видит unavailable."""
    error = ClientError(
        {
            "Error": {"Code": "InternalError", "Message": "storage failed"},
            "ResponseMetadata": {"HTTPStatusCode": 500},
        },
        "HeadObject",
    )
    with pytest.raises(PlatformUnavailableError):
        raise_object_read_error(error)
