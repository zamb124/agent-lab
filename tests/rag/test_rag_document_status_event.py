"""Проверяем адресную доставку событий реальной задачи индексации."""

import pytest

from apps.rag.events import RAG_DOCUMENT_STATUS_UPDATED
from tests.fixtures.platform_events import platform_events_listener
from tests.rag.helpers import upload_rag_document_bytes, wait_rag_document_status


@pytest.mark.asyncio
@pytest.mark.real_taskiq
async def test_publish_rag_document_status_updated_on_stream(
    rag_client, rag_worker, auth_headers_system, system_user_id, unique_namespace_name,
) -> None:
    ns, headers = unique_namespace_name, auth_headers_system
    created = await rag_client.post("/rag/api/v1/namespaces", json={"name": ns}, headers=headers)
    assert created.status_code == 201, created.text
    async with platform_events_listener() as receive:
        queued = await upload_rag_document_bytes(
            rag_client, headers, namespace_id=ns, filename="report.txt", content=b"Private report",
        )
        fid = queued["document_id"]
        completed = await wait_rag_document_status(rag_client, ns, fid, headers)
        assert completed["status"] == "completed"
        events = await receive(RAG_DOCUMENT_STATUS_UPDATED, None, 3.0)
        matched = [e for e in events if e["payload"].get("document_id") == fid]
        assert [e["payload"]["status"] for e in matched] == ["processing", "completed"]
        assert matched[-1]["payload"]["chunks_count"] == 1
        for event in matched:
            assert event["company_id"] == "system"
            assert event["delivery"]["user_ids"] == [system_user_id]
            assert "error_message" not in event["payload"]
