"""Публикация снимков сторонних репозиториев с явной командой и локальным окружением."""
from __future__ import annotations

import io
import json
import tarfile

import pytest

from core.http import get_httpx_client
from tests.sandbox.guest import repositories
from tests.sandbox.publication import guest_project

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(900, func_only=True)]


async def _fetch_real_tree(url: str) -> dict[str, bytes]:
    client = get_httpx_client(timeout=120.0)
    response = await client.get(url, follow_redirects=True)
    assert response.status_code == 200, f"tarball fetch failed: {response.status_code}"
    contents: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(response.content), mode="r:gz") as tar:
        for member in tar.getmembers():
            if not member.isfile():
                continue
            parts = member.name.split("/")
            if len(parts) < 2:
                continue
            rel = "/".join(parts[1:])
            if any(part in (".git", "__pycache__") for part in parts):
                continue
            data = tar.extractfile(member)
            if data is not None:
                contents[rel] = data.read()
    return contents


@pytest.mark.parametrize(("url", "language", "manifest", "argv"), [
    (repositories.CHEETAH.tarball, "python", "pyproject.toml", ["python3", "main.py"]),
    (repositories.COLLY.tarball, "go", "go.mod", ["go", "run", "./cmd/colly"]),
    (repositories.ZOXIDE.tarball, "rust", "Cargo.toml", ["cargo", "run", "--offline"]),
    (repositories.GSON.tarball, "java", "pom.xml", ["mvn", "--offline", "test"]),
    (repositories.MARKUP.tarball, "ruby", "Gemfile", ["ruby", "bin/github-markup"]),
    (repositories.SKELETON.tarball, "php", "composer.json", ["php", "bin/console"]),
    (repositories.DOTNET_OUTDATED.tarball, "dotnet", "DotNetOutdated.sln", ["dotnet", "run"]),
    (repositories.AGENTS_FROM_SCRATCH.tarball, "node", "package-lock.json", ["npm", "start"]),
])
async def test_publish_project(
    sandbox_client, system_user_id: str, unique_id: str, url: str, language: str, manifest: str, argv: list[str],
) -> None:
    contents = await _fetch_real_tree(url)
    assert manifest in contents
    contents["sandbox.toml"] = f'[invoke]\nkind="cli"\nargv={json.dumps(argv)}\n'.encode()
    published = await sandbox_client.rebuild(guest_project(contents, system_user_id, unique_id, language))
    try:
        assert published.build_status == "ready"
        assert published.image_bytes and published.image_bytes > 0
        assert published.image_digest
    finally:
        await sandbox_client.drop(published.sandbox_guest_id)
