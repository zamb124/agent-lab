"""Search existing Documents indexes without duplicating the ingestion work."""

import pytest

from apps.flows.tools.files.files import read_file
from core.capabilities.documents_capabilities import DOCUMENTS
from core.clients.documents_client import DocumentsClient
from core.clients.service_client import ServiceClient, ServiceClientError
from core.context import require_context
from core.files.checksum import compute_content_checksum_sha256
from core.files.reader.models import DEFAULT_VIRTUAL_PAGE_SIZE, ReadFileEnvelope
from core.files.selection import FileSelection
from core.rag.models import VectorDocument
from core.types import JsonObject, require_json_array, require_json_object
from tests.fixtures.auth import service_client_asgi_auth_context
from tests.fixtures.sandbox import BuiltinTool
from tests.flows.fixtures.state import workflow_state
from tests.networkle.memory_test_helpers import ensure_memory_namespace
from tests.office.access_helpers import create_public_catalog, upload_txt_document
from tests.office.helpers import enable_catalog_rag_index
from tests.rag.helpers import wait_rag_document_status


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.usefixtures("app")
@pytest.mark.timeout(180)
async def test_selected_files_reuse_catalog_index(
    builtin_tool: BuiltinTool,
    office_client, rag_client, rag_service, rag_worker, auth_headers_system, unique_id,
):
    headers = auth_headers_system
    catalog = await create_public_catalog(office_client, headers, unique_id)
    other = await create_public_catalog(office_client, headers, unique_id, title_prefix="outside")
    index = await enable_catalog_rag_index(office_client, catalog, headers)
    namespace = str(index["rag_namespace_id"])
    text = b"Payment due ten business days after delivery."
    checksum = compute_content_checksum_sha256(text)
    ids = [
        await upload_txt_document(
            office_client, headers, catalog_id=folder, title=f"contract-{n}-{unique_id}", content=text
        )
        for n, folder in enumerate((catalog, catalog, other))
    ]
    first, second, outside = ids
    assert len(set(ids)) == 3
    before = [await wait_rag_document_status(rag_client, namespace, fid, headers) for fid in ids[:2]]
    assert all(status["status"] == "completed" for status in before), before
    assert await VectorDocument.count_rows_for_namespace(namespace) == 2
    url = f"/documents/api/v1/catalogs/{catalog}/rag-index/search"
    for selection, expected, complete in (
        ({}, {first, second}, True),
        ({"file_ids": [first, first]}, {first}, True),
        ({"file_ids": [first, second, first]}, {first, second}, True),
        ({"refs": [{"file_id": second, "checksum": checksum, "page_end": 0}]}, {second}, True),
        ({"file_ids": [outside, second]}, {second}, False),
        ({"file_ids": [outside]}, set(), False),
    ):
        response = await office_client.post(
            url, headers=headers, json={"query": "Payment due", "match_mode": "semantic", **selection}
        )
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["complete"] is complete
        if selection:
            assert result["searched"] == len(expected)
        assert len(result["items"]) == len(expected), result
        assert {item["file_id"] for item in result["items"]} == expected
        for item in result["items"]:
            assert item["page"] == 1
            assert item["ref"]["checksum"] == checksum
            assert item["ref"]["file_id"] == item["file_id"]
    with service_client_asgi_auth_context(headers):
        client = DocumentsClient(ServiceClient())
        tool = builtin_tool("documents_find")
        state = workflow_state(
            flow_id="files_read_e2e_flow", files=[], user_id=require_context().user.user_id
        )
        args: JsonObject = {"query": "Payment due", "catalog_id": catalog, "refs": [{"file_id": second}]}
        for raw in (
            await tool.run(args, state),
            await DOCUMENTS["find"].call(client, {**args, "mode": "semantic"}),
        ):
            found = require_json_object(raw)
            assert found["mode_used"] == "semantic"
            assert found["complete"] and found["searched"] == 1
            item, = require_json_array(found["items"])
            hit = require_json_object(item)
            assert hit["page"] == 1
            ref = require_json_object(hit["ref"])
            assert ref["file_id"] == second and ref["checksum"] == checksum
        with pytest.raises(ServiceClientError) as error:
            await tool.run({**args, "catalog_id": other}, state)
        assert error.value.status_code == 400
        assert "rag_index_disabled" in (error.value.response_text or "")
        with pytest.raises(ValueError, match="Selected files"):
            await tool.run({**args, "mode": "lexical"}, state)
    after = [await wait_rag_document_status(rag_client, namespace, fid, headers) for fid in ids[:2]]
    assert after == before
    assert await VectorDocument.count_rows_for_namespace(namespace) == 2


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.usefixtures("app")
@pytest.mark.timeout(180)
async def test_same_passage_in_preview_rag_chat_and_memory(
    builtin_tool: BuiltinTool,
    office_client, rag_client, rag_service, rag_worker, networkle_client, auth_headers_system, unique_id,
):
    headers = auth_headers_system
    catalog = await create_public_catalog(office_client, headers, unique_id)
    index = await enable_catalog_rag_index(office_client, catalog, headers)
    clause = "Оплата по счёту в течение двадцати дней с даты приёмки."
    context = "Обязанности поставщика. " * DEFAULT_VIRTUAL_PAGE_SIZE
    text = context[:DEFAULT_VIRTUAL_PAGE_SIZE] + clause + " " + context[:4 * DEFAULT_VIRTUAL_PAGE_SIZE]
    raw = text.encode()
    fid = await upload_txt_document(
        office_client, headers, catalog_id=catalog, title=f"order-{unique_id}", content=raw,
    )
    status = await wait_rag_document_status(rag_client, str(index["rag_namespace_id"]), fid, headers)
    assert status["status"] == "completed", status
    preview = await office_client.get(f"/documents/api/v1/files/{fid}/preview", headers=headers)
    assert preview.status_code == 200, preview.text
    view = preview.json()
    assert view["truncated"] and view["text"] == text[:len(view["text"])]
    span = view["pages"][1]
    selection = FileSelection(file_id=fid, checksum=compute_content_checksum_sha256(raw), page_start=1, page_end=1)
    assert FileSelection.model_validate(span["ref"]) == selection
    page = view["text"][span["start"]:span["end"]]
    assert len(page) == span["full_length"] and page.startswith(clause)
    result = await office_client.post(
        f"/documents/api/v1/catalogs/{catalog}/rag-index/search", headers=headers,
        json={"query": clause, "match_mode": "semantic", "refs": [span["ref"]]},
    )
    assert result.status_code == 200, result.text
    hits = result.json()["items"]
    assert hits and all(FileSelection.model_validate(hit["ref"]) == selection for hit in hits), hits
    citation = next(hit["ref"] for hit in hits if clause in hit["snippet"])
    with service_client_asgi_auth_context(headers):
        state = workflow_state(
            flow_id="files_read_e2e_flow", files=[], user_id=require_context().user.user_id
        )
        response = await builtin_tool(read_file.name).run(
            {"refs": [citation], "allow_models": False}, state,
        )
    envelope = ReadFileEnvelope.model_validate(response)
    assert envelope.success, response
    document, = envelope.files
    assert document.file_id == fid and document.source_checksum == selection.checksum
    part, = document.results
    assert part.page == selection.page_start and part.result == page
    namespace = f"memblock-{unique_id}"
    await ensure_memory_namespace(networkle_client, headers, namespace)
    review = await networkle_client.post("/networkle/api/v1/memory/import", headers=headers, json={
        "namespace": namespace,
        "selections": [{"ref": citation, "subject": "Договор", "start": 0, "end": len(page)}],
    })
    assert review.status_code == 200, review.text
    item, = review.json()["items"]
    assert FileSelection.model_validate(item["evidence"]["ref"]) == selection
    assert item["excerpt"] == page
