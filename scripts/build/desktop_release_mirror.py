"""Публикация релизных артефактов Linnex Desktop в S3-compatible object storage.

Release workflow сначала складывает артефакты в immutable `versions/<version>/`,
затем обновляет `latest/`: installer assets для страницы продукта и только после
них `latest.json`. Manifest updater переписывается на versioned public URLs backend
proxy, поэтому старый manifest всегда ссылается на неизменные старые бинарники.

Запуск: `uv run python -m scripts.build.desktop_release_mirror --source-dir <dir> --version <v>`.
Доступы задаются только env (`DESKTOP_RELEASE_S3_*`), секретов в репозитории нет.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, cast
from urllib.parse import quote, urlparse

from core.files.object_store.s3_client import S3Client
from core.types import parse_json_object

# tauri-action пишет macOS platform token как `darwin`; наружу продуктовая страница
# и backend whitelist дают понятный стабильный `macos`. Остальные имена совпадают.
INTERNAL_TO_PUBLIC_ASSET_NAMES = {
    "linnex-agent-darwin-universal.dmg": "linnex-agent-macos-universal.dmg",
    "linnex-agent-darwin-universal.app.tar.gz": "linnex-agent-macos-universal.app.tar.gz",
    "linnex-agent-windows-x64-setup.exe": "linnex-agent-windows-x64-setup.exe",
    "linnex-agent-windows-x64-setup.nsis.zip": "linnex-agent-windows-x64-setup.nsis.zip",
    "linnex-agent-windows-arm64-setup.exe": "linnex-agent-windows-arm64-setup.exe",
    "linnex-agent-windows-arm64-setup.nsis.zip": "linnex-agent-windows-arm64-setup.nsis.zip",
    "linnex-agent-linux-amd64.AppImage": "linnex-agent-linux-amd64.AppImage",
    "linnex-agent-linux-amd64.AppImage.tar.gz": "linnex-agent-linux-amd64.AppImage.tar.gz",
    "linnex-agent-linux-amd64.deb": "linnex-agent-linux-amd64.deb",
    "linnex-agent-linux-aarch64.AppImage": "linnex-agent-linux-aarch64.AppImage",
    "linnex-agent-linux-aarch64.AppImage.tar.gz": "linnex-agent-linux-aarch64.AppImage.tar.gz",
    "linnex-agent-linux-arm64.deb": "linnex-agent-linux-arm64.deb",
}
MANIFEST_NAME = "latest.json"
DEFAULT_OBJECT_PREFIX = "desktop-releases"

CONTENT_TYPES = {
    ".dmg": "application/x-apple-diskimage",
    ".gz": "application/gzip",
    ".exe": "application/vnd.microsoft.portable-executable",
    ".zip": "application/zip",
    ".AppImage": "application/vnd.appimage",
    ".deb": "application/vnd.debian.binary-package",
    ".json": "application/json",
}

# В актуальном Tauri v2 Windows/Linux updater artifacts — сами установщики
# (.exe/.AppImage/.deb), а macOS обновляется архивом .app.tar.gz. Архивы
# .nsis.zip/.AppImage.tar.gz остаются optional mapping для старых toolchain.


@dataclass(frozen=True, slots=True)
class MirrorConfig:
    endpoint_url: str
    region_name: str
    provider_name: str
    bucket: str
    access_key_id: str
    secret_access_key: str
    object_prefix: str
    public_base_url: str


def _required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if value == "":
        raise RuntimeError(f"environment variable {name} is required")
    return value


def _validate_version(version: str) -> str:
    value = version.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", value):
        raise ValueError("version must be a safe S3 path segment")
    return value


def _validate_prefix(value: str) -> str:
    prefix = value.strip().strip("/")
    parts = prefix.split("/")
    if prefix == "" or "\\" in prefix or any(part in ("", ".", "..") for part in parts):
        raise ValueError("object prefix must be a relative S3 prefix without dot segments")
    return prefix


def _validate_public_base_url(value: str) -> str:
    base = value.strip().rstrip("/")
    parsed = urlparse(base)
    if parsed.scheme not in {"https", "http"} or parsed.netloc == "":
        raise ValueError("public base URL must be an HTTP(S) URL")
    return base


def config_from_env(public_base_url: str, object_prefix: str | None) -> MirrorConfig:
    return MirrorConfig(
        endpoint_url=_required_env("DESKTOP_RELEASE_S3_ENDPOINT_URL"),
        region_name=os.environ.get("DESKTOP_RELEASE_S3_REGION", "us-east-1").strip() or "us-east-1",
        provider_name=os.environ.get("DESKTOP_RELEASE_S3_PROVIDER", "aws").strip() or "aws",
        bucket=_required_env("DESKTOP_RELEASE_S3_BUCKET"),
        access_key_id=_required_env("DESKTOP_RELEASE_S3_ACCESS_KEY_ID"),
        secret_access_key=_required_env("DESKTOP_RELEASE_S3_SECRET_ACCESS_KEY"),
        object_prefix=_validate_prefix(object_prefix or os.environ.get("DESKTOP_RELEASE_OBJECT_PREFIX", DEFAULT_OBJECT_PREFIX)),
        public_base_url=_validate_public_base_url(public_base_url),
    )


def s3_client(config: MirrorConfig) -> S3Client:
    return S3Client(
        bucket_name=config.bucket,
        access_key_id=config.access_key_id,
        secret_access_key=config.secret_access_key,
        region_name=config.region_name,
        endpoint_url=config.endpoint_url,
        provider_name=config.provider_name,
    )


def content_type_for(path: Path) -> str:
    for suffix, content_type in CONTENT_TYPES.items():
        if path.name.endswith(suffix):
            return content_type
    return "application/octet-stream"


def required_assets_for_platforms(platforms: list[str]) -> set[str]:
    """Internal asset names, обязательные для платформ updater-манифеста.

    Полный CI-релиз покрывает все платформы и требует весь набор; локальный
    partial-релиз (например только macOS) валидируется по своим платформам —
    отсутствующие в манифесте платформы просто не получают обновление.
    """
    required: set[str] = set()
    for platform in platforms:
        if platform.startswith("darwin"):
            required.add("linnex-agent-darwin-universal.app.tar.gz")
            required.add("linnex-agent-darwin-universal.dmg")
        elif platform.startswith("windows-x86_64"):
            required.add("linnex-agent-windows-x64-setup.exe")
        elif platform.startswith("windows-aarch64"):
            required.add("linnex-agent-windows-arm64-setup.exe")
        elif platform.startswith("linux-x86_64"):
            required.add("linnex-agent-linux-amd64.AppImage")
            required.add("linnex-agent-linux-amd64.deb")
        elif platform.startswith("linux-aarch64"):
            required.add("linnex-agent-linux-aarch64.AppImage")
            required.add("linnex-agent-linux-arm64.deb")
        else:
            raise ValueError(f"updater manifest references unknown platform {platform}")
    return required


def collect_assets(source_dir: Path) -> dict[str, Path]:
    """Собирает internal artifact names и возвращает mapping public name → file."""
    if not source_dir.is_dir():
        raise ValueError(f"source directory does not exist: {source_dir}")
    internal_assets: dict[str, Path] = {}
    for path in sorted(source_dir.iterdir()):
        if not path.is_file():
            continue
        if path.name in INTERNAL_TO_PUBLIC_ASSET_NAMES:
            internal_assets[path.name] = path
    manifest_path = source_dir / MANIFEST_NAME
    if not manifest_path.is_file():
        raise ValueError(f"{MANIFEST_NAME} is missing in {source_dir}")
    payload = parse_json_object(manifest_path.read_text(encoding="utf-8"), "updater manifest")
    platforms = payload.get("platforms")
    if not isinstance(platforms, dict) or not platforms:
        raise ValueError("updater manifest has no platforms")
    required = required_assets_for_platforms(list(platforms))
    missing = sorted(required - internal_assets.keys())
    if missing:
        raise ValueError(f"required release assets are missing: {', '.join(missing)}")
    assets = {
        INTERNAL_TO_PUBLIC_ASSET_NAMES[name]: path
        for name, path in internal_assets.items()
    }
    assets[MANIFEST_NAME] = manifest_path
    return assets


def rewrite_manifest(manifest_path: Path, config: MirrorConfig, version: str) -> bytes:
    payload = parse_json_object(manifest_path.read_text(encoding="utf-8"), "updater manifest")
    platforms = payload.get("platforms")
    if not isinstance(platforms, dict) or not platforms:
        raise ValueError("updater manifest has no platforms")
    for platform, entry in platforms.items():
        if not isinstance(entry, dict):
            raise ValueError(f"updater manifest platform {platform} is not an object")
        url = entry.get("url")
        if not isinstance(url, str) or url.strip() == "":
            raise ValueError(f"updater manifest platform {platform} has no url")
        internal_asset_name = Path(urlparse(url).path).name
        asset_name = INTERNAL_TO_PUBLIC_ASSET_NAMES.get(internal_asset_name)
        if asset_name is None:
            raise ValueError(
                f"updater manifest platform {platform} references disallowed asset {internal_asset_name}"
            )
        entry["url"] = (
            f"{config.public_base_url}/versions/{quote(version, safe='')}/assets/{quote(asset_name, safe='')}"
        )
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


async def upload_file(client: S3Client, path: Path, key: str) -> None:
    _ = await client.upload_file(path, key, content_type=content_type_for(path))


async def copy_object(client: S3Client, source_key: str, target_key: str) -> None:
    _ = await client.copy_object(source_key, target_key)


async def mirror(source_dir: Path, version: str, config: MirrorConfig, *, dry_run: bool) -> list[str]:
    version = _validate_version(version)
    assets = collect_assets(source_dir)
    manifest_bytes = rewrite_manifest(assets[MANIFEST_NAME], config, version)
    actions: list[str] = []
    if dry_run:
        for name in sorted(assets):
            actions.append(f"upload {name} -> versions/{version}/{name}")
        actions.append("copy installer assets -> latest/")
        actions.append("copy rewritten latest.json -> latest/latest.json")
        return actions

    client = s3_client(config)
    version_prefix = f"{config.object_prefix}/versions/{version}"
    latest_prefix = f"{config.object_prefix}/latest"

    try:
        for name, path in sorted(assets.items()):
            if name == MANIFEST_NAME:
                continue
            key = f"{version_prefix}/{name}"
            await upload_file(client, path, key)
            actions.append(f"uploaded {key}")

        manifest_key = f"{version_prefix}/{MANIFEST_NAME}"
        _ = await client.upload_bytes(manifest_bytes, manifest_key, content_type="application/json")
        actions.append(f"uploaded {manifest_key}")

        # Manifest обновляется последним: до этого updater продолжает читать
        # versioned assets прошлого релиза, а не частично обновлённые latest keys.
        for name, path in sorted(assets.items()):
            if name == MANIFEST_NAME:
                continue
            source_key = f"{version_prefix}/{name}"
            target_key = f"{latest_prefix}/{name}"
            await copy_object(client, source_key, target_key)
            actions.append(f"copied {source_key} -> {target_key}")

        await copy_object(client, manifest_key, f"{latest_prefix}/{MANIFEST_NAME}")
        actions.append(f"copied {manifest_key} -> {latest_prefix}/{MANIFEST_NAME}")
        return actions
    finally:
        await client.close()



class _Args(Protocol):
    source_dir: Path
    version: str
    public_base_url: str
    object_prefix: str | None
    dry_run: bool


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--source-dir", required=True, type=Path)
    _ = parser.add_argument("--version", required=True)
    _ = parser.add_argument(
        "--public-base-url",
        required=True,
        help="Публичный backend base URL релизов без trailing slash, например https://<host>/api/public/desktop/releases",
    )
    _ = parser.add_argument("--object-prefix", default=None)
    _ = parser.add_argument("--dry-run", action="store_true")
    args = cast(_Args, cast(object, parser.parse_args()))
    try:
        config = config_from_env(args.public_base_url, args.object_prefix)
        actions = asyncio.run(mirror(args.source_dir, args.version, config, dry_run=args.dry_run))
    except Exception as exc:
        print(f"desktop release mirror: {exc}", file=sys.stderr)
        return 1
    for action in actions:
        print(action)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
