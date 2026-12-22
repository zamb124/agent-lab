"""GET /namespaces/lara-summary для метаданных Lara."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import cast

import pytest
from httpx2 import AsyncClient, Response

from apps.networkle.models.networkle_entity import NetworkleEntity, index_networkle_entity
from apps.networkle.models.task import NetworkleTask
from core.context import clear_context, set_context
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.rag.constants import RAG_IN_PROCESS_PROVIDER_ID
from core.rag.factory import get_rag_provider
from tests.networkle.e2e._json_helpers import json_object
from tests.fixtures.billing import make_test_billing_service

pytestmark = pytest.mark.timeout(20, func_only=True)


def _http_json(response: Response) -> dict[str, object]:
    return json_object(cast(object, response.json()))


@pytest.mark.asyncio
async def test_lara_namespace_summary_zeros(
    networkle_client: AsyncClient,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    ns = f"g_{unique_id}"
    response = await networkle_client.get(
        "/networkle/api/v1/namespaces/lara-summary",
        params={"namespace": ns},
        headers=auth_headers_system,
    )
    assert response.status_code == 200, response.text
    body = _http_json(response)
    assert body["namespace"] == ns
    assert body["knowledge_imports_awaiting_review"] == 0
    assert body["knowledge_imports_in_progress"] == 0
    assert body["notes_with_analysis_draft_not_applied"] == 0


@pytest.mark.asyncio
async def test_lara_namespace_summary_import_awaiting_review(
    networkle_client: AsyncClient,
    networkle_di,
    auth_headers_system: dict[str, str],
    unique_id: str,
    system_user_id: str,
) -> None:
    ns = f"g_{unique_id}"
    task_id = f"ki_{uuid.uuid4().hex[:12]}"
    now = datetime.now(timezone.utc)
    row = NetworkleTask(
        task_id=task_id,
        task_type="knowledge_import",
        status="completed",
        stage="completed",
        progress_pct=100,
        company_id="system",
        namespace=ns,
        user_id=system_user_id,
        payload={
            "mode": "notes_only",
            "notes_created_count": 1,
            "entities_created_count": 0,
            "relationships_created_count": 0,
            "created_entity_ids": ["fake-entity-id"],
            "created_relationship_ids": [],
            "attachment_document_ids": [],
            "review_completed_at": None,
            "chunk_errors": [],
        },
        completed_at=now,
        created_at=now,
        updated_at=now,
    )
    ctx = Context(
        user=User(user_id=system_user_id, name="Test"),
        active_company=Company(company_id="system", name="System"),
        channel="test",
        active_namespace=ns,
    )
    set_context(ctx)
    try:
        _ = await NetworkleTask.create(row)
    finally:
        clear_context()

    response = await networkle_client.get(
        "/networkle/api/v1/namespaces/lara-summary",
        params={"namespace": ns},
        headers=auth_headers_system,
    )
    assert response.status_code == 200, response.text
    assert _http_json(response)["knowledge_imports_awaiting_review"] == 1


@pytest.mark.asyncio
async def test_lara_namespace_summary_note_draft_not_applied(
    networkle_client: AsyncClient,
    networkle_di,
    auth_headers_system: dict[str, str],
    unique_id: str,
    system_user_id: str,
) -> None:
    ns = f"g_{unique_id}"
    note_id = f"note_lara_{unique_id}"
    ctx = Context(
        user=User(user_id=system_user_id, name="Test"),
        active_company=Company(company_id="system", name="System"),
        channel="test",
        active_namespace=ns,
    )
    set_context(ctx)
    try:
        note = NetworkleEntity(
            entity_id=note_id,
            company_id="system",
            namespace=ns,
            entity_type="note",
            name=f"Lara summary note {unique_id}",
            description="body",
            user_id=system_user_id,
            attributes={"ai_analysis_draft": {"draft_version": 1, "entities": []}},
        )
        note = await NetworkleEntity.create(note)
        await index_networkle_entity(
            get_rag_provider(RAG_IN_PROCESS_PROVIDER_ID, billing_service=make_test_billing_service()),
            note,
            replace=False,
        )
    finally:
        clear_context()

    response = await networkle_client.get(
        "/networkle/api/v1/namespaces/lara-summary",
        params={"namespace": ns},
        headers=auth_headers_system,
    )
    assert response.status_code == 200, response.text
    assert _http_json(response)["notes_with_analysis_draft_not_applied"] == 1
