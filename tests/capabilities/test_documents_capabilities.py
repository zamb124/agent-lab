"""Smoke: documents.* capabilities via capability-gateway + ASGI office."""

from __future__ import annotations

import pytest

from core.capabilities import (
    CapabilityCallRequest,
    CapabilityManifest,
)
from core.context.capability import capability_context
from tests.capabilities.requests_factory import namespace_execution
from tests.sync.api._helpers import seed_namespace_via_repo

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("office_app")]


async def test_documents_capabilities_in_manifest(sdk_manifest: CapabilityManifest) -> None:
    names = {item.name for item in sdk_manifest.capabilities}
    assert "documents.create_catalog" in names
    assert "documents.create_empty" in names
    assert "documents.find" in names
    documents_names = {name for name in names if name.startswith("documents.")}
    assert len(documents_names) >= 20


async def test_documents_capability_create_catalog_and_empty(
    frontend_di,
    unique_id: str,
    sandbox_client,
) -> None:
    namespace = f"docs-cap-{unique_id}"
    await seed_namespace_via_repo(frontend_di, "system", namespace)

    context = namespace_execution(namespace=namespace)

    async with capability_context(context):
        catalog_response = await sandbox_client.call(
            CapabilityCallRequest(
                context=context,
                name="documents.create_catalog",
                kwargs={"title": f"Cap folder {unique_id}"},
            )
        )
    assert catalog_response.status == "ok"
    catalog = catalog_response.result
    assert isinstance(catalog, dict)
    catalog_id = catalog.get("catalog_id")
    assert isinstance(catalog_id, str) and catalog_id.strip()

    empty_response = await sandbox_client.call(
        CapabilityCallRequest(
            context=context,
            name="documents.create_empty",
            kwargs={
                "title": f"Cap doc {unique_id}",
                "catalog_id": catalog_id,
                "document_type": "word",
            },
        )
    )
    assert empty_response.status == "ok"
    created = empty_response.result
    assert isinstance(created, dict)
    file_id = created.get("file_id")
    assert isinstance(file_id, str) and file_id.strip()
    assert created.get("catalog_id") == catalog_id
