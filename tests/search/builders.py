from __future__ import annotations

import asyncio
import time

import pytest
from httpx2 import AsyncClient, Response

import apps.search.services.crawl.orchestrator_service as orchestrator_module
from core.search.models import MetaSearchResponse
from core.tasks import TaskSpec
from tests.fixtures.taskiq_capture import taskiq_task_name


async def ingest_runet_document(
    client: AsyncClient, headers: dict[str, str], *, text: str, name: str, url: str,
) -> None:
    """Publish to the shared platform index provisioned by search_worker_prerequisites."""
    response = await client.post(
        "/rag/api/v1/namespaces/runet:platform/ingest-text",
        json={
            "text": text, "document_name": name,
            "metadata": {"source_url": url, "collection_id": "runet"},
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "completed", response.text


async def _index_request(client: AsyncClient, search_index_id: str, query: str) -> Response:
    return await client.post(
        "/search/api/v1/search",
        json={"query": query, "limit": 5, "providers": ["index"], "index_ids": [search_index_id]},
    )


async def search_index_once(
    client: AsyncClient, *, search_index_id: str, query: str,
) -> MetaSearchResponse:
    response = await _index_request(client, search_index_id, query)
    assert response.status_code == 200, response.text
    return MetaSearchResponse.model_validate_json(response.content, strict=True)


async def poll_index_search(
    search_client: AsyncClient,
    *,
    search_index_id: str,
    query: str,
    timeout_seconds: float = 90.0,
) -> MetaSearchResponse:
    deadline = time.monotonic() + timeout_seconds
    last_status = None
    while time.monotonic() < deadline:
        response = await _index_request(search_client, search_index_id, query)
        last_status = response.status_code
        if response.status_code == 200:
            payload = MetaSearchResponse.model_validate_json(response.content, strict=True)
            index_status = payload.providers.get("index")
            if index_status is not None and index_status.ok and payload.results:
                return payload
        await asyncio.sleep(1.0)
    raise AssertionError(
        f"index search timeout for index={search_index_id!r}, last_status={last_status}"
    )


def record_enqueued(monkeypatch: pytest.MonkeyPatch) -> list[tuple[object, ...]]:
    recorded: list[tuple[object, ...]] = []

    async def record(task: TaskSpec | str, *args: object, **kwargs: object) -> None:
        _ = kwargs
        recorded.append((taskiq_task_name(task), *args))

    monkeypatch.setattr(orchestrator_module, "enqueue", record)
    return recorded
