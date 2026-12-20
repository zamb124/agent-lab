"""Доступ к зеркалу публичных релизных артефактов Linnex Agent.

Сервис знает точный whitelist публичных имён и скрывает layout платформенного
S3-бакета. Попадание артефактов в бакет — внешний release/mirror процесс.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from apps.frontend.config import DesktopReleaseConfig
from core.errors.boundary import PlatformNotFoundError
from core.files.object_store.gate import FileGate, PlatformObjectHandle
from core.utils.time import Instant

UPDATER_MANIFEST_NAME = "latest.json"
UPDATER_MANIFEST_CONTENT_TYPE = "application/json"
_VERSION_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


@dataclass(frozen=True, slots=True)
class DesktopReleaseAsset:
    """Публично разрешённый asset и его wire MIME."""

    content_type: str


# Имена соответствуют releaseAssetNamePattern desktop-release workflow, публичной
# странице продукта и допустимым вариантам mirror-скрипта. Для Linux arm64 текущий
# tauri-action пишет AppImage с aarch64, тогда как deb использует Debian-arch arm64;
# альтернативные написания остаются явными whitelist-именами, а не pattern matching.
DESKTOP_RELEASE_ASSETS: dict[str, DesktopReleaseAsset] = {
    "linnex-agent-macos-universal.dmg": DesktopReleaseAsset(
        content_type="application/x-apple-diskimage",
    ),
    "linnex-agent-macos-universal.app.tar.gz": DesktopReleaseAsset(
        content_type="application/gzip",
    ),
    "linnex-agent-windows-x64-setup.exe": DesktopReleaseAsset(
        content_type="application/vnd.microsoft.portable-executable",
    ),
    "linnex-agent-windows-x64-setup.nsis.zip": DesktopReleaseAsset(
        content_type="application/zip",
    ),
    "linnex-agent-windows-arm64-setup.exe": DesktopReleaseAsset(
        content_type="application/vnd.microsoft.portable-executable",
    ),
    "linnex-agent-windows-arm64-setup.nsis.zip": DesktopReleaseAsset(
        content_type="application/zip",
    ),
    "linnex-agent-linux-amd64.AppImage": DesktopReleaseAsset(
        content_type="application/vnd.appimage",
    ),
    "linnex-agent-linux-amd64.AppImage.tar.gz": DesktopReleaseAsset(
        content_type="application/gzip",
    ),
    "linnex-agent-linux-amd64.deb": DesktopReleaseAsset(
        content_type="application/vnd.debian.binary-package",
    ),
    "linnex-agent-linux-arm64.AppImage": DesktopReleaseAsset(
        content_type="application/vnd.appimage",
    ),
    "linnex-agent-linux-arm64.deb": DesktopReleaseAsset(
        content_type="application/vnd.debian.binary-package",
    ),
    "linnex-agent-linux-aarch64.AppImage": DesktopReleaseAsset(
        content_type="application/vnd.appimage",
    ),
    "linnex-agent-linux-aarch64.AppImage.tar.gz": DesktopReleaseAsset(
        content_type="application/gzip",
    ),
    "linnex-agent-linux-aarch64.deb": DesktopReleaseAsset(
        content_type="application/vnd.debian.binary-package",
    ),
}


@dataclass(frozen=True, slots=True)
class DesktopReleaseObject:
    """Открытый публичный объект релиза и заголовки его wire-формы."""

    asset_name: str
    content_type: str
    content_disposition: str
    cache_control: str
    content_length: int
    etag: str
    last_modified: Instant
    handle: PlatformObjectHandle


class DesktopReleaseService:
    """Whitelist → объект платформенного хранилища для публичной раздачи."""

    def __init__(self, config: DesktopReleaseConfig) -> None:
        self._config: DesktopReleaseConfig = config
        self._file_gate: FileGate = FileGate()

    async def open_updater_manifest(self) -> DesktopReleaseObject:
        return await self._open_object(
            UPDATER_MANIFEST_NAME,
            key_prefix=f"{self._config.object_prefix}/latest",
            content_type=UPDATER_MANIFEST_CONTENT_TYPE,
            disposition="inline",
            cache_control="no-cache",
        )

    async def open_installer_asset(self, asset_name: str) -> DesktopReleaseObject:
        asset = self._require_asset(asset_name)
        return await self._open_object(
            asset_name,
            key_prefix=f"{self._config.object_prefix}/latest",
            content_type=asset.content_type,
            disposition="attachment",
            cache_control=(
                "public, "
                f"max-age={self._config.asset_cache_max_age_seconds}, "
                "must-revalidate"
            ),
        )

    async def open_versioned_installer_asset(
        self,
        version: str,
        asset_name: str,
    ) -> DesktopReleaseObject:
        if _VERSION_RE.fullmatch(version) is None:
            raise PlatformNotFoundError(f"desktop release asset not found: {asset_name}")
        asset = self._require_asset(asset_name)
        return await self._open_object(
            asset_name,
            key_prefix=f"{self._config.object_prefix}/versions/{version}",
            content_type=asset.content_type,
            disposition="attachment",
            cache_control=(
                "public, "
                f"max-age={self._config.versioned_asset_cache_max_age_seconds}, "
                "immutable"
            ),
        )

    def _require_asset(self, asset_name: str) -> DesktopReleaseAsset:
        asset = DESKTOP_RELEASE_ASSETS.get(asset_name)
        if asset is None:
            raise PlatformNotFoundError(f"desktop release asset not found: {asset_name}")
        return asset

    async def _open_object(
        self,
        asset_name: str,
        *,
        key_prefix: str,
        content_type: str,
        disposition: str,
        cache_control: str,
    ) -> DesktopReleaseObject:
        object_key = f"{key_prefix}/{asset_name}"
        try:
            handle = await self._file_gate.open_platform_object(object_key)
            metadata = await handle.metadata()
        except PlatformNotFoundError as exc:
            raise PlatformNotFoundError(f"desktop release asset not found: {asset_name}") from exc
        return DesktopReleaseObject(
            asset_name=asset_name,
            content_type=content_type,
            content_disposition=f'{disposition}; filename="{asset_name}"',
            cache_control=cache_control,
            content_length=metadata.content_length,
            etag=metadata.etag,
            last_modified=metadata.last_modified,
            handle=handle,
        )
