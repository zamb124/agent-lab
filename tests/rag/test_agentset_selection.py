"""Agentset HTTP contract. The local endpoint records the real provider request."""

import pytest
from aiohttp import web

from apps.rag.file_scope import selection_filter
from core.config.models import RAGProviderConfig
from core.files.selection import FileSelection
from core.rag.providers.agentset_provider import AgentsetRAGProvider
from core.scopes import combine_rag_filters
from tests.fixtures.aiohttp_ephemeral import tcp_site_assigned_port


@pytest.mark.asyncio
async def test_agentset_sends_version_pairs_before_top_k() -> None:
    requests = []
    metadata = {"external_file_owner": "peer", "document_id": "a", "source_checksum": "v1", "page_index": 2}

    async def search(request: web.Request) -> web.Response:
        requests.append(await request.json())
        return web.json_response({"data": [{"id": "chunk", "score": 0.98, "text": "Net 10", "metadata": metadata}]})

    async def documents(request: web.Request) -> web.Response:
        if "cursor" not in request.query:
            return web.json_response({
                "data": [{"id": "unknown"}], "pagination": {"hasMore": True, "nextCursor": "second"},
            })
        assert request.query["cursor"] == "second"
        return web.json_response({"data": [{
            "id": "remote", "name": "a::terms.pdf",
            "config": {"metadata": {**metadata, "file_id": "a", "s3_key": "private", "signed_url": "secret"}},
        }], "pagination": {"hasMore": False}})

    app = web.Application()
    app.router.add_get("/v1/namespace/agreements/documents", documents)
    app.router.add_post("/v1/namespace/agreements/search", search)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    provider = AgentsetRAGProvider(RAGProviderConfig(
        api_key="local-fixture", base_url=f"http://127.0.0.1:{tcp_site_assigned_port(site)}"
    ))
    try:
        scope = {"collection_id": "current"}
        filters = combine_rag_filters(scope, selection_filter([
            FileSelection(file_id="a", checksum="v1", page_start=1, page_end=2),
            FileSelection(file_id="b", checksum="v2"),
        ]))
        hits = await provider.search("agreements", "payment", limit=1, filters=filters)
        assert len(requests) == 1 and requests[0]["topK"] == 1
        assert requests[0]["filter"] == {"$and": [scope, {"$and": [
            {"external_file_owner": "peer"},
            {"$or": [
                {"$and": [
                    {"document_id": "a", "source_checksum": "v1", "page_index": {"$gte": 1}},
                    {"page_index": {"$lte": 2}},
                ]},
                {"document_id": "b", "source_checksum": "v2"},
            ]},
        ]}]}
        assert [(hit.document_id, hit.chunk_id, hit.page_index) for hit in hits] == [("a", "chunk", 2)]
        assert hits[0].attributes == metadata
        document, = await provider.list_documents("agreements")
        assert document.document_id == "remote" and document.name == "terms.pdf"
        assert document.metadata == {
            "document_id": "a", "file_id": "a", "external_file_owner": "peer", "source_checksum": "v1",
        }
    finally:
        await provider.close()
        await runner.cleanup()
