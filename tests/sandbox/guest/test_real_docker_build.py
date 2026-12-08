"""Docker build реального langgraph-агента из GitHub — доказательство «любого кода».

Реальные зависимости (langgraph, openai, a2a-sdk, uvicorn) ставятся в образ
через manifest-first слой uv. Без моков: реальный tarball, реальный docker build.
"""

from __future__ import annotations

import hashlib
import io
import tarfile
from pathlib import Path

import pytest

from apps.sandbox.guest.services.slots import build_docker_image, maybe_delete_docker_image
from core.http import get_httpx_client
from core.sandbox.guest.models import GuestExecutorKind, GuestLanguage
from tests.sandbox.guest.test_docker_slots import require_docker_configured

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(900, func_only=True)]

CHEETAH_TARBALL = (
    "https://codeload.github.com/zub123123123/cheetah-agent/tar.gz/"
    "70eb6c3c6909d1f975d9c7e6c723bae5db897478"
)


async def _fetch_real_tree(url: str) -> dict[str, bytes]:
    client = get_httpx_client()
    response = await client.get(url, timeout=120.0, follow_redirects=True)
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


async def test_real_langgraph_agent_docker_build(tmp_path: Path, unique_id: str) -> None:
    """Реальный langgraph-агент: дерево из GitHub → образ с настоящими deps собирается."""
    await require_docker_configured()
    contents = await _fetch_real_tree(CHEETAH_TARBALL)
    assert "main.py" in contents
    assert "pyproject.toml" in contents
    assert b"langgraph" in contents["pyproject.toml"]
    flow_id = f"ca_lg_{unique_id}"
    image_digest, image_bytes = await build_docker_image(
        language=GuestLanguage.PYTHON,
        contents=contents,
        data_dir=tmp_path,
        flow_id=flow_id,
        node_id="agent",
        source_digest_hex=hashlib.sha256(flow_id.encode()).hexdigest(),
    )
    try:
        assert image_bytes > 0, "image must be non-empty"
        assert image_digest.startswith("sha256:") or len(image_digest) > 12
    finally:
        await maybe_delete_docker_image(image_digest, GuestExecutorKind.DOCKER)


COLLY_TARBALL = (
    "https://codeload.github.com/gocolly/colly/tar.gz/"
    "deeb4e7b771de1d973d58a0c18da533928e79a44"
)
ZOXIDE_TARBALL = (
    "https://codeload.github.com/ajeetdsouza/zoxide/tar.gz/"
    "155acd3c836306a662b02983e4b77bcfe3a5e9dd"
)


async def test_real_go_colly_docker_build(tmp_path: Path, unique_id: str) -> None:
    """Реальный go-проект: multi-stage builder компилирует cmd/colly в slim-образ."""
    await require_docker_configured()
    contents = await _fetch_real_tree(COLLY_TARBALL)
    assert "go.mod" in contents
    assert "cmd/colly/colly.go" in contents
    flow_id = f"ca_go_{unique_id}"
    image_digest, image_bytes = await build_docker_image(
        language=GuestLanguage.GO,
        contents=contents,
        data_dir=tmp_path,
        flow_id=flow_id,
        node_id="agent",
        source_digest_hex=hashlib.sha256(flow_id.encode()).hexdigest(),
    )
    try:
        assert image_bytes > 0, "image must be non-empty"
    finally:
        await maybe_delete_docker_image(image_digest, GuestExecutorKind.DOCKER)


async def test_real_rust_zoxide_docker_build(tmp_path: Path, unique_id: str) -> None:
    """Реальный rust-проект: cargo build --release в multi-stage, бинарь в slim."""
    await require_docker_configured()
    contents = await _fetch_real_tree(ZOXIDE_TARBALL)
    assert "Cargo.toml" in contents
    flow_id = f"ca_rs_{unique_id}"
    image_digest, image_bytes = await build_docker_image(
        language=GuestLanguage.RUST,
        contents=contents,
        data_dir=tmp_path,
        flow_id=flow_id,
        node_id="agent",
        source_digest_hex=hashlib.sha256(flow_id.encode()).hexdigest(),
    )
    try:
        assert image_bytes > 0, "image must be non-empty"
    finally:
        await maybe_delete_docker_image(image_digest, GuestExecutorKind.DOCKER)
