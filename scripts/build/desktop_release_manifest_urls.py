"""Переводит updater manifest от tauri-action на browser download URLs.

tauri-action пишет в `latest.json` API URL вида `/releases/assets/<id>`. Такой URL
не содержит имени файла, поэтому mirror не может безопасно сопоставить signature с
artifact. Job уже скачал assets через `gh`; здесь используется та же GitHub CLI
сессия и manifest переписывается на `browser_download_url` перед mirror.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path
from typing import Protocol, cast
from urllib.parse import urlparse

from core.types import parse_json_object

_API_ASSET_RE = re.compile(r"/releases/assets/(?P<id>[0-9]+)\z")


def release_assets(repo: str, tag: str) -> dict[str, str]:
    """Возвращает mapping numeric asset id → browser download URL через `gh release view`."""
    proc = subprocess.run(
        ["gh", "release", "view", tag, "--repo", repo, "--json", "assets"],
        check=True,
        capture_output=True,
        text=True,
    )
    payload = parse_json_object(proc.stdout, "gh release view assets")
    assets = payload.get("assets")
    if not isinstance(assets, list):
        raise ValueError("gh release view returned no assets list")
    result: dict[str, str] = {}
    for item in assets:
        if not isinstance(item, dict):
            continue
        asset_id = item.get("id")
        download_url = item.get("url")
        api_url = item.get("apiUrl")
        if not isinstance(download_url, str) or download_url.strip() == "":
            continue
        if isinstance(asset_id, str) and asset_id.isdigit():
            result[asset_id] = download_url
            continue
        if isinstance(api_url, str):
            match = _API_ASSET_RE.search(urlparse(api_url).path)
            if match is not None:
                result[match.group("id")] = download_url
    return result


def rewrite_api_asset_urls(manifest_path: Path, repo: str, tag: str) -> int:
    payload = parse_json_object(manifest_path.read_text(encoding="utf-8"), "updater manifest")
    platforms = payload.get("platforms")
    if not isinstance(platforms, dict) or not platforms:
        raise ValueError("updater manifest has no platforms")
    assets = release_assets(repo, tag)
    rewritten = 0
    for platform, entry in platforms.items():
        if not isinstance(entry, dict):
            raise ValueError(f"updater manifest platform {platform} is not an object")
        url = entry.get("url")
        if not isinstance(url, str) or url.strip() == "":
            raise ValueError(f"updater manifest platform {platform} has no url")
        match = _API_ASSET_RE.search(urlparse(url).path)
        if match is None:
            continue
        asset_id = match.group("id")
        download_url = assets.get(asset_id)
        if download_url is None:
            raise ValueError(f"updater manifest platform {platform} references unknown asset id {asset_id}")
        entry["url"] = download_url
        rewritten += 1
    _ = manifest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return rewritten


class _Args(Protocol):
    manifest: Path
    repo: str
    tag: str


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--manifest", required=True, type=Path)
    _ = parser.add_argument("--repo", required=True)
    _ = parser.add_argument("--tag", required=True)
    args = cast(_Args, cast(object, parser.parse_args()))
    rewritten = rewrite_api_asset_urls(args.manifest, args.repo, args.tag)
    print(f"updater manifest asset URLs rewritten: {rewritten}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
