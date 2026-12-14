"""Публикация снимков сторонних репозиториев с явной командой и локальным окружением."""
from __future__ import annotations

import io
import json
import tarfile
from pathlib import Path

import pytest

from core.http import get_httpx_client
from core.sandbox.build import ProgramBuild
from core.sandbox.program import ProgramStore
from scripts.testing.sandbox_kata import evict, local_kit, local_worker

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(900, func_only=True)]

CHEETAH_TARBALL = (
    "https://codeload.github.com/zub123123123/cheetah-agent/tar.gz/"
    "70eb6c3c6909d1f975d9c7e6c723bae5db897478"
)
COLLY_TARBALL = (
    "https://codeload.github.com/gocolly/colly/tar.gz/"
    "deeb4e7b771de1d973d58a0c18da533928e79a44"
)
ZOXIDE_TARBALL = (
    "https://codeload.github.com/ajeetdsouza/zoxide/tar.gz/"
    "155acd3c836306a662b02983e4b77bcfe3a5e9dd"
)
GSON_TARBALL = (
    "https://codeload.github.com/google/gson/tar.gz/"
    "e5ab9264f801b68c775091be52fe76fd5b5f7511"
)
MARKUP_TARBALL = (
    "https://codeload.github.com/github/markup/tar.gz/"
    "8ea04e1d97aac7007563e4d31edd42fb376cf620"
)
SKELETON_TARBALL = (
    "https://codeload.github.com/php-pds/skeleton/tar.gz/"
    "75afe0c74131620b18239174bc67d6229bea273a"
)
DOTNET_OUTDATED_TARBALL = (
    "https://codeload.github.com/dotnet-outdated/dotnet-outdated/tar.gz/"
    "ef385b222e8bae5d6bbc187be651dc9b645784f1"
)
AGENTS_FROM_SCRATCH_TARBALL = (
    "https://codeload.github.com/langchain-ai/agents-from-scratch-ts/tar.gz/"
    "21202b5f47fb05fc1997f69e32c9074e12a6e05d"
)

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
    (CHEETAH_TARBALL, "python", "pyproject.toml", ["python3", "main.py"]),
    (COLLY_TARBALL, "go", "go.mod", ["go", "run", "./cmd/colly"]),
    (ZOXIDE_TARBALL, "rust", "Cargo.toml", ["cargo", "run", "--offline"]),
    (GSON_TARBALL, "java", "pom.xml", ["mvn", "--offline", "test"]),
    (MARKUP_TARBALL, "ruby", "Gemfile", ["ruby", "bin/github-markup"]),
    (SKELETON_TARBALL, "php", "composer.json", ["php", "bin/console"]),
    (DOTNET_OUTDATED_TARBALL, "dotnet", "DotNetOutdated.sln", ["dotnet", "run"]),
    (AGENTS_FROM_SCRATCH_TARBALL, "node", "package-lock.json", ["npm", "start"]),
])
async def test_publish_project(
    tmp_path: Path, unique_id: str, url: str, language: str, manifest: str, argv: list[str],
) -> None:
    contents = await _fetch_real_tree(url)
    assert manifest in contents
    contents["sandbox.toml"] = f'[invoke]\nkind="cli"\nargv={json.dumps(argv)}\n'.encode()
    store = ProgramStore(tmp_path, company_id=unique_id, max_bytes=1 << 30)
    worker = local_worker(store)
    job = ProgramBuild.from_directory(local_kit() / "sdk" / language, store, contents)
    digest = await job.deploy(worker, timeout=600)
    try:
        assert await worker.installed(digest)
        assert store.image_bytes(digest, architecture="arm64") > 0
    finally:
        evict(worker, digest)
