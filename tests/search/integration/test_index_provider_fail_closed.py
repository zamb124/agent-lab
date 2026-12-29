"""IndexSearchProvider fail-closed integration tests (real RAG + search HTTP)."""


import pytest

from core.models.identity_models import SYSTEM_COMPANY_ID
from core.rag.models import VectorDocument
from core.utils.time import utcnow
from tests.search.builders import poll_index_search, search_index_once
from tests.search.conftest import make_search_index_slug
from tests.search.integration.snippet_support import strip_snippet_highlight

pytestmark = pytest.mark.timeout(120, func_only=True)


async def test_index_search_keeps_published_sources_during_rebuild(
    search_client, rag_client, rag_provider_pgvector, auth_headers_system, unique_id,
):
    index = make_search_index_slug(unique_id)
    namespace = f"{index}:ns"
    response = await search_client.post("/search/api/v1/search-indexes", json={
        "search_index_id": index, "display_name": index,
        "rag_namespace_id": namespace, "rag_collection_id": index,
    })
    assert response.status_code == 201
    response = await rag_client.post(
        "/rag/api/v1/namespaces", json={"name": namespace, "description": "Rebuilding"},
        headers=auth_headers_system,
    )
    assert response.status_code in {201, 400}
    now = utcnow()
    base = f"https://integration.test/{unique_id}"
    try:
        for key, space in (("published", "old"), ("staged", rag_provider_pgvector.embedding_space)):
            _ = await VectorDocument.replace_chunks([VectorDocument(
                vector_document_id=f"{index}_{key}", namespace_id=namespace, document_id=key, document_name=key,
                company_id=SYSTEM_COMPANY_ID, content="Толкиен написал книгу о Средиземье.",
                metadata={"collection_id": index, "company_id": SYSTEM_COMPANY_ID, "source_url": f"{base}/{key}"},
                embedding=[1.0] + [0.0] * 1023, embedding_space=space, created_at=now, updated_at=now,
            )])
        payload = await search_index_once(search_client, search_index_id=index, query="толкиен")
        assert payload.providers["index"].ok
        assert [hit.url for hit in payload.results] == [f"{base}/published"]
    finally:
        _ = await VectorDocument.delete_by_namespace(namespace)


@pytest.mark.asyncio
async def test_index_provider_fail_closed_empty_namespace(
    search_client,
    rag_client,
    rag_worker,
    inference_service,
    auth_headers_system,
    unique_id,
):
    _ = rag_worker, inference_service
    search_index_id = make_search_index_slug(unique_id)
    rag_namespace_id = f"{search_index_id}:ns"

    create_index = await search_client.post(
        "/search/api/v1/search-indexes",
        json={
            "search_index_id": search_index_id,
            "display_name": f"Empty index {unique_id}",
            "rag_namespace_id": rag_namespace_id,
            "rag_collection_id": search_index_id,
        },
    )
    assert create_index.status_code == 201

    namespace_response = await rag_client.post(
        "/rag/api/v1/namespaces",
        json={"name": rag_namespace_id, "description": "empty namespace test"},
        headers=auth_headers_system,
    )
    assert namespace_response.status_code in {201, 400}

    payload = await search_index_once(
        search_client,
        search_index_id=search_index_id,
        query=f"empty_namespace_query_{unique_id}",
    )
    index_status = payload.providers["index"]
    assert index_status.ok is False
    assert index_status.error == "index returned no results"
    assert payload.results == []


@pytest.mark.asyncio
async def test_index_provider_fail_closed_missing_source_url(
    search_client,
    rag_client,
    rag_worker,
    inference_service,
    auth_headers_system,
    unique_id,
):
    _ = rag_worker, inference_service
    search_index_id = make_search_index_slug(unique_id)
    rag_namespace_id = f"{search_index_id}:ns"
    marker = f"no_source_url_marker_{unique_id}"
    doc_text = (
        f"Документ без source_url для fail-closed теста содержит маркер {marker}. "
        "Текст достаточно длинный для chunking и семантического поиска в RAG."
    )

    create_index = await search_client.post(
        "/search/api/v1/search-indexes",
        json={
            "search_index_id": search_index_id,
            "display_name": f"No source url {unique_id}",
            "rag_namespace_id": rag_namespace_id,
            "rag_collection_id": search_index_id,
        },
    )
    assert create_index.status_code == 201

    ingest = await rag_client.post(
        f"/rag/api/v1/namespaces/{rag_namespace_id}/ingest-text",
        json={
            "text": doc_text,
            "document_name": "no-source-url.md",
            "metadata": {"collection_id": search_index_id},
        },
        headers=auth_headers_system,
    )
    assert ingest.status_code == 200

    rag_search = await rag_client.post(
        f"/rag/api/v1/namespaces/{rag_namespace_id}/search",
        json={"query": doc_text, "limit": 3},
        headers=auth_headers_system,
    )
    assert rag_search.status_code == 200
    rag_results = rag_search.json().get("results", [])
    assert rag_results
    assert marker in " ".join(item.get("content", "") for item in rag_results)

    payload = await search_index_once(
        search_client,
        search_index_id=search_index_id,
        query=doc_text,
    )
    index_status = payload.providers["index"]
    assert index_status.ok is False
    assert index_status.error == "index returned no results"
    assert payload.results == []


@pytest.mark.asyncio
async def test_index_provider_ok_with_source_url(
    search_client,
    rag_client,
    rag_worker,
    inference_service,
    auth_headers_system,
    unique_id,
):
    _ = rag_worker, inference_service
    search_index_id = make_search_index_slug(unique_id)
    rag_namespace_id = f"{search_index_id}:ns"
    source_url = f"https://integration.test/{unique_id}/fail-closed-ok"
    marker = f"fail_closed_ok_marker_{unique_id}"
    doc_text = (
        f"Документ с source_url для fail-closed ok path содержит маркер {marker}. "
        "Текст достаточно длинный для chunking и семантического поиска в RAG."
    )

    create_index = await search_client.post(
        "/search/api/v1/search-indexes",
        json={
            "search_index_id": search_index_id,
            "display_name": f"Source url ok {unique_id}",
            "rag_namespace_id": rag_namespace_id,
            "rag_collection_id": search_index_id,
        },
    )
    assert create_index.status_code == 201

    ingest = await rag_client.post(
        f"/rag/api/v1/namespaces/{rag_namespace_id}/ingest-text",
        json={
            "text": doc_text,
            "document_name": "with-source-url.md",
            "metadata": {
                "source_url": source_url,
                "collection_id": search_index_id,
            },
        },
        headers=auth_headers_system,
    )
    assert ingest.status_code == 200

    payload = await poll_index_search(
        search_client,
        search_index_id=search_index_id,
        query=doc_text,
    )
    assert payload.providers["index"].ok is True
    assert payload.results
    assert payload.results[0].url == source_url
    assert marker in strip_snippet_highlight(payload.results[0].snippet)
