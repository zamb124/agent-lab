"""CLI индексирует файл в RAG и читает список провайдеров поиска."""

from __future__ import annotations

from pathlib import Path

import pytest
from platform_sdk.commands import (
    _poll_document,
    cmd_rag_index,
    cmd_rag_ns,
    cmd_rag_search,
    cmd_search_providers,
)
from platform_sdk.context_store import PlatformContext
from platform_sdk.errors import EXIT_CONFLICT, EXIT_UNAVAILABLE, PlatformCliError
from platform_sdk.http import PlatformClient
from platform_sdk.wire import IndexAccepted

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(90)]


def _client(http_client, headers: dict[str, str]) -> PlatformClient:
    token = headers["Authorization"].removeprefix("Bearer ").strip()
    context = PlatformContext(
        name="test", host="http://localhost", api_key=token, company_subdomain="system"
    )
    return PlatformClient(context, timeout=60, http=http_client)


@pytest.mark.real_taskiq
async def test_rag_index_then_search(
    rag_client,
    rag_worker,
    auth_headers_system: dict[str, str],
    unique_namespace_name: str,
    unique_id: str,
    tmp_path: Path,
) -> None:
    sdk = _client(rag_client, auth_headers_system)
    created = await cmd_rag_ns(sdk, unique_namespace_name, "cli")
    assert created == 0
    document = tmp_path / "note.txt"
    marker = f"platform-cli-marker-{unique_id}"
    document.write_text(f"Python notes {marker}\n", encoding="utf-8")
    assert (
        await cmd_rag_index(
            sdk,
            namespace=unique_namespace_name,
            path=document,
            file_id=None,
            wait=True,
            timeout=60,
        )
        == 0
    )
    assert await cmd_rag_search(sdk, unique_namespace_name, marker, 5) == 0
    listing = await rag_client.get(
        f"/rag/api/v1/namespaces/{unique_namespace_name}/documents", headers=auth_headers_system,
    )
    assert listing.status_code == 200, listing.text
    item, = listing.json()["items"]
    superseded = IndexAccepted(document_id=item["document_id"], task_id=f"previous-{unique_id}")
    with pytest.raises(PlatformCliError) as conflict:
        await _poll_document(sdk, unique_namespace_name, superseded, 5)
    assert conflict.value.exit_code == EXIT_CONFLICT
    with pytest.raises(PlatformCliError) as timeout:
        await _poll_document(sdk, unique_namespace_name, superseded, 0)
    assert timeout.value.exit_code == EXIT_UNAVAILABLE


async def test_search_providers_returns_json(
    search_client, auth_headers_system: dict[str, str]
) -> None:
    sdk = _client(search_client, auth_headers_system)
    assert await cmd_search_providers(sdk) == 0
