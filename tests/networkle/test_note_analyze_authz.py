"""NETWORKLE note-analyze HTTP Check goes through AuthzDenied, not AccessService."""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from core.authz.models import AuthzObject

pytestmark = pytest.mark.asyncio


async def test_note_analyze_without_can_edit_returns_403(
    networkle_client: AsyncClient,
    networkle_di,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> None:
    ns = f"g_{unique_id}"
    note_resp = await networkle_client.post(
        "/networkle/api/v1/entities",
        json={
            "entity_type": "note",
            "name": f"Authz note {unique_id}",
            "namespace": ns,
        },
        headers=auth_headers_system,
    )
    assert note_resp.status_code in (200, 201), note_resp.text
    note_id = note_resp.json()["entity_id"]
    leftover = await networkle_di.authz_service.list_tuples(
        AuthzObject.networkle_entity(note_id)
    )
    if leftover:
        await networkle_di.authz_service.delete(leftover)

    resp = await networkle_client.post(
        "/networkle/api/v1/tasks/note-analyze",
        json={"note_id": note_id},
        headers=auth_headers_system,
    )
    assert resp.status_code == 403, resp.text
