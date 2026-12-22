"""Smoke: rag.* capabilities via capability-gateway + живой RAG."""

from __future__ import annotations

import pytest

from core.capabilities import (
    CapabilityCallRequest,
    CapabilityManifest,
)
from core.capabilities.rag_capabilities import RAG
from core.clients.rag_client import RagClient
from core.context.capability import capability_context
from tests.capabilities.capability_language_helpers import assert_domain_methods
from tests.capabilities.requests_factory import namespace_execution
from tests.sync.api._helpers import seed_namespace_via_repo

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("rag_service")]


async def test_rag_capabilities_cover_every_client_method(sdk_manifest: CapabilityManifest) -> None:
    assert_domain_methods(sdk_manifest, RAG, RagClient)
    assert "files_download_url_path" not in RAG.names


async def test_rag_capability_create_namespace_and_ingest_text(
    frontend_di,
    unique_id: str,
    sandbox_client,
) -> None:
    namespace = f"rag_cap_{unique_id}"
    await seed_namespace_via_repo(frontend_di, "system", namespace)
    context = namespace_execution(namespace=namespace)

    async with capability_context(context):
        created_response = await sandbox_client.call(
            CapabilityCallRequest(
                context=context,
                name="rag.create_namespace",
                kwargs={"name": namespace, "description": "capability smoke"},
            )
        )
    assert created_response.status == "ok", created_response
    created = created_response.result
    assert isinstance(created, dict)
    assert created.get("name") == namespace

    ingest_response = await sandbox_client.call(
        CapabilityCallRequest(
            context=context,
            name="rag.ingest_text",
            kwargs={
                "namespace_id": namespace,
                "collection_id": "smoke",
                "text": "Capability gateway indexed this fragment.",
                "document_name": "cap.txt",
            },
        )
    )
    assert ingest_response.status == "ok", ingest_response
    ingested = ingest_response.result
    assert isinstance(ingested, dict)
    assert ingested.get("namespace_id") == namespace
    assert ingested.get("status") == "completed"
    document_id = ingested.get("document_id")
    assert isinstance(document_id, str) and document_id.strip()


async def test_python_code_node_rag_create_namespace(
    rag_service,
    flows_client_http,
    auth_headers_system,
    unique_id: str,
) -> None:
    _ = rag_service
    namespace = f"rag_code_{unique_id}"
    code = (
        "async def run(args, state):\n"
        "    created = await rag.create_namespace(\n"
        "        name=args['name'],\n"
        "        description='code node',\n"
        "    )\n"
        "    ingested = await rag.ingest_text(\n"
        "        namespace_id=created['name'],\n"
        "        collection_id='code',\n"
        "        text='Indexed from code_node.',\n"
        "        document_name='code.txt',\n"
        "    )\n"
        "    return {'name': created['name'], 'status': ingested['status']}\n"
    )
    response = await flows_client_http.post(
        "/flows/api/v1/code/execute",
        json={
            "node_type": "code",
            "node_config": {"node_type": "code", "language": "python", "code": code},
            "state": {},
            "args": {"name": namespace},
        },
        headers=auth_headers_system,
        timeout=180.0,
    )
    response.raise_for_status()
    body = response.json()
    assert body["success"] is True, body
    assert body["output_state"]["name"] == namespace
    assert body["output_state"]["status"] == "completed"
