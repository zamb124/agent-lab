"""Real storage → TaskIQ → pgvector → scoped search and page citations."""

import asyncio
from datetime import datetime, timezone

import pymupdf
import pytest
from oxyde import execute_raw

from apps.flows.tools.files.files import read_file
from apps.rag.models import SearchResponse
from core.capabilities.rag_capabilities import RAG
from core.clients.rag_client import RagClient
from core.clients.service_client import ServiceClient, ServiceClientError
from core.context import require_context
from core.errors.boundary import InvalidOperationArguments, PlatformConflictError
from core.files.checksum import compute_content_checksum_sha256
from core.files.models import FileRecord
from core.files.reader.models import ReadFileEnvelope
from core.files.selection import FileSelection
from core.rag.models import DocumentProcessingStatus, VectorDocument
from core.types import JsonObject, parse_json_object, require_json_object
from tests.core.files.corpus.e2e_helpers import capability_files_read_request, file_caller
from tests.fixtures.auth import service_client_asgi_auth_context
from tests.fixtures.sandbox import BuiltinTool
from tests.flows.fixtures.state import workflow_state
from tests.office.access_helpers import (
    create_private_catalog,
    patch_access_members,
    upload_txt_document,
)
from tests.rag.helpers import upload_rag_document_bytes, wait_rag_document_status

# Flows lifespan binds the real tool permission checks for rag_search and read_file.
pytestmark = [pytest.mark.asyncio, pytest.mark.real_taskiq, pytest.mark.usefixtures("app"), pytest.mark.timeout(180)]


async def test_three_versions_before_top_k_in_thousand(
    builtin_tool: BuiltinTool,
    rag_client, rag_worker, unique_namespace_name, auth_headers_system,
):
    headers = auth_headers_system
    ns = unique_namespace_name
    created = await rag_client.post("/rag/api/v1/namespaces", json={"name": ns}, headers=headers)
    assert created.status_code == 201, created.text
    url = f"/rag/api/v1/namespaces/{ns}/search"
    query = "payment deadline"
    refs = []
    for index in range(4):
        raw = (query if index == 3 else f"Net terms within {index + 1} days").encode()
        uploaded = await upload_rag_document_bytes(
            rag_client, headers, namespace_id=ns, filename=f"terms-{index}.txt", content=raw,
            metadata={"collection_id": "terms"},
        )
        fid = uploaded["document_id"]
        status = await wait_rag_document_status(rag_client, ns, fid, headers)
        assert status["status"] == "completed", status
        refs.append({"file_id": fid, "checksum": compute_content_checksum_sha256(raw)})

    # Replicate the closest distractor inside the real vector index. Leave just
    # three slots for the selected sources, so post-filtering top-k cannot pass.
    _ = await execute_raw(
        """
        INSERT INTO vector_documents (
            vector_document_id, namespace_id, company_id, document_id, document_name, content,
            embedding, embedding_space, chunk_index, total_chunks, metadata, created_at, updated_at
        )
        SELECT md5(v.vector_document_id || n::text), namespace_id, company_id,
               'excluded-' || n::text, document_name, content, embedding, embedding_space,
               chunk_index, total_chunks, metadata || jsonb_build_object('document_id','excluded-' || n::text),
               created_at, updated_at
        FROM vector_documents v CROSS JOIN generate_series(1,996) n
        WHERE namespace_id=$1 AND document_id=$2
        """,
        [ns, refs[-1]["file_id"]], using="rag",
    )
    assert await VectorDocument.count_rows_for_namespace(ns) == 1000
    hidden = await FileRecord.get(refs[-1]["file_id"])
    assert hidden is not None and hidden.uploaded_by
    await FileRecord.mark_trashed(hidden, user_id=hidden.uploaded_by, deleted_at=datetime.now(timezone.utc))
    pages = []
    for offset in range(4):
        listing = await rag_client.get(
            f"/rag/api/v1/namespaces/{ns}/documents", params={"offset": offset, "limit": 1}, headers=headers,
        )
        assert listing.status_code == 200, listing.text
        assert listing.json()["total"] == 3
        pages.extend(doc["document_id"] for doc in listing.json()["items"])
    assert pages == sorted(ref["file_id"] for ref in refs[:3])
    body = {
        "query": query, "limit": 3, "per_channel_top_k": 3, "rerank": False,
        "refs": [*refs[:3], refs[0]], "filters": {"collection_id":"terms"},
    }
    for lexical in (False, True):
        response = await rag_client.post(
            url, headers=headers, json={**body, "channels":{"semantic":True, "lexical":lexical}},
        )
        assert response.status_code == 200, response.text
        hits = response.json()["results"]
        assert len(hits) == 3, hits
        expected = {ref["file_id"]: ref["checksum"] for ref in refs[:3]}
        assert {hit["document_id"] for hit in hits} == set(expected)
        for hit in hits:
            assert FileSelection.model_validate(hit["ref"]) == FileSelection(
                file_id=hit["document_id"], checksum=expected[hit["document_id"]], page_start=0, page_end=0,
            )
            assert query not in hit["content"]
    denied = await rag_client.post(url, headers=headers, json={**body, "refs": refs})
    assert denied.status_code in (403, 404), denied.text
    global_result = await rag_client.post(
        "/rag/api/v1/search", json={**body, "namespace_ids": [ns]}, headers=headers
    )
    assert global_result.status_code == 200, global_result.text
    assert {hit["document_id"] for hit in global_result.json()["results"][ns]} == set(expected)
    with service_client_asgi_auth_context(headers):
        http = ServiceClient()
        client = RagClient(http)
        state = workflow_state(
            flow_id="files_read_e2e_flow", files=[], user_id=require_context().user.user_id
        )
        args: JsonObject = {
            "namespace_id": ns, "query": query, "refs": [refs[1]],
            "channels": {"semantic": True, "lexical": False}, "rerank": False,
        }
        tool = builtin_tool("rag_search")
        found = SearchResponse.model_validate(await tool.run(args, state))
        assert [hit.document_id for hit in found.results] == [refs[1]["file_id"]]
        citation = found.results[0].ref
        assert citation is not None
        narrowed = SearchResponse.model_validate(
            await RAG["search"].call(client, {**args, "collection_id": "terms"})
        )
        assert [hit.ref for hit in narrowed.results] == [citation]
        excluded = SearchResponse.model_validate(await tool.run({**args, "collection_id": "other"}, state))
        assert not excluded.results
        with pytest.raises(InvalidOperationArguments) as error:
            await tool.run({"namespace_id": ns, "query": query}, state)
        cause = error.value.__cause__
        assert isinstance(cause, ServiceClientError)
        assert cause.status_code == 400 and cause.response_text
        rejection = parse_json_object(cause.response_text, "rag_search rejection")
        assert rejection["error_code"] == InvalidOperationArguments.error_code
        assert rejection["detail"] == str(error.value) == "Select a collection or files for search"
        opened = ReadFileEnvelope.model_validate(await builtin_tool(read_file.name).run(
            {"refs": [citation.model_dump(mode="json")], "allow_models": False}, state
        ))
        assert opened.success, opened
        assert opened.files[0].file_id == refs[1]["file_id"]
        assert "within 2 days" in opened.files[0].results[0].result

    for overrides in (
        {"filters":{"collection_id":"other"}},
        {"refs":[dict(refs[0], page_start=1)]},
    ):
        response = await rag_client.post(url, json={**body, **overrides}, headers=headers)
        assert response.status_code == 200, response.text
        assert not response.json()["results"]
    for invalid in ([], [dict(refs[0], checksum="outdated")], [dict(refs[0], path=["entry-0"])]):
        response = await rag_client.post(url, json={**body, "refs":invalid}, headers=headers)
        assert response.status_code in (400,422), response.text
    response = await rag_client.post(
        url, json={**body, "refs":[refs[0], {"file_id":"missing"}]}, headers=headers
    )
    assert response.status_code in (403,404), response.text
    assert await VectorDocument.count_rows_for_namespace(ns) == 1000


async def test_search_opens_only_cited_page_in_read_file(
    builtin_tool: BuiltinTool,
    rag_client, rag_worker, unique_namespace_name, auth_headers_system,
):
    headers = auth_headers_system
    ns = unique_namespace_name
    created = await rag_client.post("/rag/api/v1/namespaces", json={"name": ns}, headers=headers)
    assert created.status_code == 201, created.text
    with pymupdf.open() as doc:
        for days in (15, 30, 45):
            page = doc.new_page()
            page.insert_textbox(
                pymupdf.Rect(72, 72, 490, 600),
                f"Payment deadline is {days} days after receipt of the purchase order. "
                "Written confirmation of acceptance is required for each shipment. "
                "The supplier sends an invoice together with the delivery note.",
            )
        content = doc.tobytes()
    uploaded = await upload_rag_document_bytes(
        rag_client, headers, namespace_id=ns, filename="schedule.pdf", content=content,
        content_type="application/pdf",
    )
    fid = uploaded["document_id"]
    status = await wait_rag_document_status(rag_client, ns, fid, headers)
    assert status["status"] == "completed", status
    selected = {"file_id": fid, "checksum": compute_content_checksum_sha256(content), "page_start": 1, "page_end": 1}
    response = await rag_client.post(
        f"/rag/api/v1/namespaces/{ns}/search", headers=headers,
        json={"query": "Payment deadline", "refs": [selected], "limit": 10, "rerank": False},
    )
    assert response.status_code == 200, response.text
    hits = response.json()["results"]
    assert hits and {hit["page_index"] for hit in hits} == {1}, hits
    citation = hits[0]["ref"]
    assert FileSelection.model_validate(citation) == FileSelection.model_validate(selected)
    with service_client_asgi_auth_context(headers):
        state = workflow_state(
            flow_id="files_read_e2e_flow", files=[], user_id=require_context().user.user_id
        )
        opened = ReadFileEnvelope.model_validate(await builtin_tool(read_file.name).run(
            {"refs": [citation], "allow_models": False}, state
        ))
    assert opened.success, opened
    pages = opened.files[0].results
    assert [page.page for page in pages] == [1]
    assert "30 days" in pages[0].result


async def test_revoked_document_disappears_from_shared_index(
    rag_client, rag_worker, office_client, frontend_client, auth_headers_system, auth_headers_system_user2,
    system_user2_id, unique_namespace_name, unique_id,
):
    owner, peer = auth_headers_system, auth_headers_system_user2
    ns = unique_namespace_name
    created = await rag_client.post("/rag/api/v1/namespaces", json={"name": ns}, headers=owner)
    assert created.status_code == 201, created.text
    catalog = await create_private_catalog(office_client, owner, unique_id)
    secret = "Contractual penalty payable within seventeen days"
    fid = await upload_txt_document(
        office_client, owner, catalog_id=catalog, title="Penalty", content=secret.encode(),
    )
    path = f"/documents/api/v1/documents/{fid}/access"
    await patch_access_members(
        office_client, owner, resource_path=path, members=[{"user_id": system_user2_id, "relation": "viewer"}],
    )
    base = f"/rag/api/v1/namespaces/{ns}"
    docs = f"{base}/documents"
    queued = await rag_client.post(f"{docs}/index-file", headers=owner, json={"file_id": fid})
    assert queued.status_code == 202, queued.text
    status = await wait_rag_document_status(rag_client, ns, fid, owner)
    assert status["status"] == "completed", status

    async def check(headers, visible):
        content = await rag_client.get(f"{docs}/{fid}/content", headers=headers)
        assert content.status_code == (200 if visible else 404), content.text
        assert (secret in content.text) == visible
        listing = await rag_client.get(docs, headers=headers)
        assert listing.status_code == 200, listing.text
        assert (fid in listing.text) == visible
        one = await rag_client.get(f"/rag/api/v1/namespaces/{ns}/documents/{fid}/status", headers=headers)
        assert one.status_code == (200 if visible else 404), one.text
        batch = await rag_client.post(
            "/rag/api/v1/documents/statuses", headers=headers, json={"namespace_id": ns, "document_ids": [fid]},
        )
        assert batch.status_code == 200, batch.text
        assert (batch.json()["statuses"][fid] is not None) == visible
        query = {"query": "contractual penalty", "rerank": False}
        for url, options in ((f"{base}/search", {}), ("/rag/api/v1/search", {"namespace_ids": [ns]})):
            response = await rag_client.post(url, headers=headers, json={**query, **options})
            assert response.status_code == 200, response.text
            assert (secret in response.text) == visible, response.text
            assert (fid in response.text) == visible

    await check(peer, True)
    await patch_access_members(office_client, owner, resource_path=path, members=[])
    await check(peer, False)
    await check(owner, True)
    denied = await rag_client.delete(f"{docs}/{fid}", headers=owner)
    assert denied.status_code == 403, denied.text
    assert (await rag_client.delete(f"{docs}/{fid}/index", headers=owner)).status_code == 200
    await check(owner, False)
    assert await FileRecord.get(fid) is not None


async def test_delayed_worker_cannot_replace_new_file_version(
    rag_client, rag_worker, frontend_di, unique_namespace_name, auth_headers_system,
):
    headers, ns = auth_headers_system, unique_namespace_name
    created = await rag_client.post("/rag/api/v1/namespaces", json={"name": ns}, headers=headers)
    assert created.status_code == 201, created.text
    raw = b"Fee payable in thirty days"
    first = await upload_rag_document_bytes(
        rag_client, headers, namespace_id=ns, filename="fee.txt", content=raw,
    )
    fid = first["document_id"]
    completed = await wait_rag_document_status(rag_client, ns, fid, headers)
    assert completed["status"] == "completed", completed
    stale = await VectorDocument.list_for_namespace_and_document_by_chunk_index_asc(ns, fid)
    superseded_task = completed["task_id"]
    assert stale and stale[0].metadata["index_task_id"] == superseded_task
    files = frontend_di.files_service
    updated = b"Fee payable in five days"
    await files.replace_content(
        await files.get(fid), updated, content_type="text/plain", expected_checksum=compute_content_checksum_sha256(raw),
    )
    docs = f"/rag/api/v1/namespaces/{ns}/documents"
    for url in (f"{docs}/{fid}/content", f"/rag/api/v1/namespaces/{ns}/documents/{fid}/status"):
        hidden = await rag_client.get(url, headers=headers)
        assert hidden.status_code == 404, hidden.text
    queued = await rag_client.post(f"{docs}/index-file", headers=headers, json={"file_id": fid})
    assert queued.status_code == 202, queued.text
    assert not await DocumentProcessingStatus.mark_processing(fid, superseded_task)
    assert not await DocumentProcessingStatus.mark_indexing_failed(fid, "late failure", task_id=superseded_task)
    assert await DocumentProcessingStatus.mark_indexing_completed(fid, 99, task_id=superseded_task) is None
    current = await wait_rag_document_status(rag_client, ns, fid, headers)
    assert current["status"] == "completed" and current["task_id"] == queued.json()["task_id"]
    with pytest.raises(PlatformConflictError):
        await VectorDocument.replace_chunks(stale)
    assert await DocumentProcessingStatus.mark_indexing_completed(fid, 99, task_id=current["task_id"]) is None
    final = await DocumentProcessingStatus.by_task_id(current["task_id"])
    assert final is not None and final.extra_metadata
    assert final.extra_metadata["indexing_run_count"] == 2 and final.chunks_count == 1
    content = await rag_client.get(f"{docs}/{fid}/content", headers=headers)
    assert content.status_code == 200 and updated.decode() in content.text and raw.decode() not in content.text


async def test_ttl_removes_only_expired_index_and_preserves_document(
    rag_client, rag_worker, rag_worker_di, frontend_client, office_client, auth_headers_system,
    unique_namespace_name, unique_id,
):
    from apps.rag.tasks.maintenance_tasks import rag_cleanup_expired_documents_tick
    from core.config import get_settings

    ns, owner = unique_namespace_name, auth_headers_system
    created = await rag_client.post("/rag/api/v1/namespaces", json={"name": ns}, headers=owner)
    assert created.status_code == 201, created.text
    catalog = await create_private_catalog(office_client, owner, unique_id)
    fid = await upload_txt_document(office_client, owner, catalog_id=catalog, title="Terms", content=b"Net thirty")
    docs = f"/rag/api/v1/namespaces/{ns}/documents"
    queued = await rag_client.post(
        f"{docs}/index-file", headers=owner, json={"file_id": fid, "metadata": {"ttl_seconds": 30}},
    )
    assert queued.status_code == 202, queued.text
    status = await wait_rag_document_status(rag_client, ns, fid, owner)
    assert status["status"] == "completed", status
    orphan = f"standalone_{unique_id}"
    response = await rag_client.post(
        f"/rag/api/v1/namespaces/{ns}/ingest-text", headers=owner,
        json={"document_id": orphan, "document_name": "Standalone", "text": "Text to expire", "metadata": {"ttl_seconds": 30}},
    )
    assert response.is_success, response.text
    await execute_raw(
        "UPDATE document_processing_status SET completed_at=now()-interval '1 day' WHERE document_id=$1",
        [fid], using="rag",
    )
    await execute_raw(
        "UPDATE vector_documents SET created_at=now()-interval '1 day' WHERE namespace_id=$1 AND document_id=$2",
        [ns, orphan], using="rag",
    )
    config = get_settings().rag.ttl
    original = config.cleanup_enabled
    config.cleanup_enabled = True
    try:
        result = await rag_cleanup_expired_documents_tick(di=rag_worker_di)
    finally:
        config.cleanup_enabled = original
    assert result["deleted_documents"] >= 2 and result["failed_documents"] == 0, result
    assert await DocumentProcessingStatus.by_task_id(status["task_id"]) is None
    assert await VectorDocument.count_rows_for_namespace(ns) == 0
    download = await office_client.get(f"/documents/api/v1/files/download/{fid}", headers=owner)
    assert download.status_code == 200 and download.content == b"Net thirty"


async def test_parallel_namespace_indexes_keep_distinct_status_and_lifetime(
    rag_client, rag_worker, office_client, auth_headers_system, unique_namespace_name, unique_id,
):
    headers = auth_headers_system
    catalog = await create_private_catalog(office_client, headers, unique_id)
    fid = await upload_txt_document(
        office_client, headers, catalog_id=catalog, title="Terms", content=b"One source, two independent indexes",
    )
    primary, secondary = unique_namespace_name, f"other-{unique_id}"
    for namespace in (primary, secondary):
        response = await rag_client.post("/rag/api/v1/namespaces", json={"name": namespace}, headers=headers)
        assert response.status_code == 201, response.text

    async def index(namespace, ttl):
        response = await rag_client.post(
            f"/rag/api/v1/namespaces/{namespace}/documents/index-file", headers=headers,
            json={"file_id": fid, "metadata": {"ttl_seconds": ttl}},
        )
        assert response.status_code == 202, response.text
        return response.json()["task_id"]

    first, second = await asyncio.gather(index(primary, 30), index(secondary, 0))
    assert first != second
    for namespace, task, ttl in ((primary, first, 30), (secondary, second, 0)):
        status = await wait_rag_document_status(rag_client, namespace, fid, headers)
        assert status["task_id"] == task and status["ttl_seconds"] == ttl
        assert status["extra_metadata"]["indexing_run_count"] == 1
        assert "s3_key" not in status and "s3_bucket" not in status
        assert await VectorDocument.count_rows_for_namespace(namespace) == 1
    retry = await index(primary, 60)
    assert retry not in (first, second)
    refreshed = await wait_rag_document_status(rag_client, primary, fid, headers)
    assert refreshed["extra_metadata"]["indexing_run_count"] == 2
    assert await DocumentProcessingStatus.by_task_id(first) is None
    assert not await DocumentProcessingStatus.mark_processing(fid, first)

    removed = await rag_client.delete(
        f"/rag/api/v1/namespaces/{primary}/documents/{fid}/index", headers=headers,
    )
    assert removed.status_code == 200, removed.text
    assert await VectorDocument.count_rows_for_namespace(primary) == 0
    assert await VectorDocument.count_rows_for_namespace(secondary) == 1
    with service_client_asgi_auth_context(headers):
        client = RagClient(ServiceClient())
        for namespace in (primary, secondary):
            batch = await RAG["get_documents_processing_statuses"].call(client, {
                "namespace_id": namespace, "document_ids": [fid, fid],
            })
            if namespace == primary:
                assert batch == {"statuses": {fid: None}}
            else:
                status = await RAG["get_document_processing_status"].call(client, {
                    "namespace_id": namespace, "document_id": fid,
                })
                assert batch == {"statuses": {fid: status}}
                current = require_json_object(status)
                assert current["task_id"] == second
                assert require_json_object(current["extra_metadata"])["indexing_run_count"] == 1
    assert await FileRecord.get(fid) is not None


async def test_transfer_selection_rechecks_each_source_in_destination(
    rag_client, rag_worker, office_client, sandbox_client, auth_headers_system, auth_headers_system_user2,
    system_user2_id, unique_namespace_name, unique_id,
):
    """Move references between indexes. Membership in the destination gives no extra file access."""
    owner, recipient = auth_headers_system, auth_headers_system_user2
    source, destination = unique_namespace_name, f"destination-{unique_id}"
    catalog = await create_private_catalog(office_client, owner, unique_id)
    refs = []
    for title, clause in (("Terms", b"Delivery in May"), ("Private", b"Secret budget 75000")):
        fid = await upload_txt_document(office_client, owner, catalog_id=catalog, title=title, content=clause)
        refs.append({"file_id": fid, "checksum": compute_content_checksum_sha256(clause), "page_start": 0, "page_end": 0})
    shared, private = refs
    grant = f"/documents/api/v1/documents/{shared['file_id']}/access"
    await patch_access_members(
        office_client, owner, resource_path=grant, members=[{"user_id": system_user2_id, "relation": "viewer"}],
    )
    base = "/rag/api/v1/namespaces"
    for namespace in (source, destination):
        created = await rag_client.post(base, headers=owner, json={"name": namespace})
        assert created.status_code == 201, created.text
        for ref in refs:
            response = await rag_client.post(
                f"{base}/{namespace}/documents/index-file", headers=owner, json={"file_id": ref["file_id"]},
            )
            assert response.status_code == 202, response.text
            await wait_rag_document_status(rag_client, namespace, ref["file_id"], owner)
    for ref in refs:
        removed = await rag_client.delete(f"{base}/{source}/documents/{ref['file_id']}/index", headers=owner)
        assert removed.status_code == 200, removed.text
    assert await VectorDocument.count_rows_for_namespace(source) == 0

    async def search(headers, selection):
        return await rag_client.post(
            f"{base}/{destination}/search", headers=headers,
            json={"query": "Delivery budget", "refs": selection, "rerank": False},
        )

    both = await search(owner, refs)
    assert both.status_code == 200 and {hit["document_id"] for hit in both.json()["results"]} == {
        ref["file_id"] for ref in refs
    }, both.text
    rejected = await search(recipient, refs)
    assert rejected.status_code in (403, 404) and "75000" not in rejected.text
    listing = await rag_client.get(f"{base}/{destination}/documents", headers=recipient)
    assert listing.status_code == 200 and shared["file_id"] in listing.text and private["file_id"] not in listing.text
    selected = await search(recipient, [shared])
    assert selected.status_code == 200, selected.text
    citation = selected.json()["results"][0]["ref"]
    assert FileSelection.model_validate(citation) == FileSelection.model_validate(shared)
    call = file_caller(sandbox_client.call, capability_files_read_request(
        user_id=system_user2_id, file_ids=[ref["file_id"] for ref in refs], context_id=unique_id,
    ))
    assert "Delivery in May" in str(await call("read", {"refs": [citation]}))
    with pytest.raises(ServiceClientError) as error:
        await call("read", {"refs": [private]})
    assert error.value.status_code == 403
    await patch_access_members(office_client, owner, resource_path=grant, members=[])
    assert (await search(recipient, [citation])).status_code in (403, 404)
    with pytest.raises(ServiceClientError) as error:
        await call("read", {"refs": [citation]})
    assert error.value.status_code == 403
    assert (await search(owner, refs)).status_code == 200
