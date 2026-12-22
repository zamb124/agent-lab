"""index_search flows tool — real Sandbox, real search + RAG stack."""

import pytest

from apps.flows.tools.web.index_search import index_search
from core.search.models import MetaSearchResponse
from tests.flows.fixtures.state import workflow_state
from tests.search.conftest import make_search_index_slug
from tests.search.integration.snippet_support import strip_snippet_highlight

pytestmark = [pytest.mark.no_test_doubles, pytest.mark.timeout(120, func_only=True)]


@pytest.mark.asyncio
async def test_index_search_tool_calls_real_search_service(
    search_client_http,
    rag_client_http,
    rag_worker,
    provider_litserve_service,
    search_system_context,
    auth_headers_system,
    sandbox_client,
    unique_id,
):
    _ = rag_worker, provider_litserve_service, search_system_context
    search_index_id = make_search_index_slug(unique_id)
    rag_namespace_id = f"{search_index_id}:ns"
    marker = f"index_search_tool_marker_{unique_id}"
    doc_text = (
        f"Flows tool index_search integration marker {marker}. "
        "Длинный текст для стабильного RAG chunk и platform index search."
    )

    create_index = await search_client_http.post(
        "/search/api/v1/search-indexes",
        headers=auth_headers_system,
        json={
            "search_index_id": search_index_id,
            "display_name": f"Tool index {unique_id}",
            "rag_namespace_id": rag_namespace_id,
            "rag_collection_id": search_index_id,
        },
    )
    assert create_index.status_code == 201

    ingest = await rag_client_http.post(
        f"/rag/api/v1/namespaces/{rag_namespace_id}/ingest-text",
        json={
            "text": doc_text,
            "document_name": "tool-test.md",
            "metadata": {
                "source_url": f"https://tool.test/{unique_id}",
                "collection_id": search_index_id,
            },
        },
        headers=auth_headers_system,
    )
    assert ingest.status_code == 200

    rag_ready = await rag_client_http.post(
        f"/rag/api/v1/namespaces/{rag_namespace_id}/search",
        json={"query": doc_text, "limit": 1},
        headers=auth_headers_system,
    )
    assert rag_ready.status_code == 200
    assert rag_ready.json().get("results")

    raw = await index_search.with_dependencies((sandbox_client,)).run(
        {"query": doc_text, "search_index_ids": [search_index_id], "limit": 5},
        workflow_state(unique_id=unique_id, user_id=search_system_context.user.user_id),
    )
    payload = MetaSearchResponse.model_validate(raw)

    assert payload.query == doc_text
    assert payload.providers["index"].ok is True
    assert payload.results
    assert payload.results[0].search_index_id == search_index_id
    assert marker in strip_snippet_highlight(payload.results[0].snippet)


@pytest.mark.asyncio
async def test_index_search_tool_fail_closed_empty_index(
    search_client_http,
    rag_client_http,
    rag_worker,
    provider_litserve_service,
    search_system_context,
    sandbox_client,
    auth_headers_system,
    unique_id,
):
    _ = rag_worker, provider_litserve_service, search_system_context
    search_index_id = make_search_index_slug(unique_id)
    rag_namespace_id = f"{search_index_id}:ns"

    create_index = await search_client_http.post(
        "/search/api/v1/search-indexes",
        headers=auth_headers_system,
        json={
            "search_index_id": search_index_id,
            "display_name": f"Empty tool index {unique_id}",
            "rag_namespace_id": rag_namespace_id,
            "rag_collection_id": search_index_id,
        },
    )
    assert create_index.status_code == 201

    namespace_response = await rag_client_http.post(
        "/rag/api/v1/namespaces",
        json={"name": rag_namespace_id, "description": "empty tool index"},
        headers=auth_headers_system,
    )
    assert namespace_response.status_code in {201, 400}

    raw = await index_search.with_dependencies((sandbox_client,)).run(
        {
            "query": f"empty_tool_index_query_{unique_id}",
            "search_index_ids": [search_index_id],
            "limit": 5,
        },
        workflow_state(unique_id=unique_id, user_id=search_system_context.user.user_id),
    )
    payload = MetaSearchResponse.model_validate(raw)

    assert payload.providers["index"].ok is False
    assert payload.providers["index"].error == "index returned no results"
    assert payload.results == []
