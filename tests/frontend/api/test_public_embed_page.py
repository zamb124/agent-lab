"""Public first-party session for EmbedConfig.presentation=page."""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from tests.fixtures.embed_e2e import EmbedFactory


@pytest.mark.asyncio
async def test_public_embed_page_session_requires_presentation_page(
    frontend_client: AsyncClient,
    embeds: EmbedFactory,
):
    embed_id = await embeds.create(name="Drawer only", presentation="drawer", same_origin=True)

    origin = str(frontend_client.base_url).rstrip("/")
    denied = await frontend_client.post(
        "/frontend/api/public/embed-page/session",
        json={"embed_id": embed_id, "origin": origin},
    )
    assert denied.status_code == 403

    patch = await frontend_client.patch(
        f"/frontend/api/embed/configs/{embed_id}",
        headers=embeds.flow.actor.headers,
        json={"presentation": "page"},
    )
    assert patch.status_code == 200
    assert patch.json()["presentation"] == "page"

    ok = await frontend_client.post(
        "/frontend/api/public/embed-page/session",
        json={"embed_id": embed_id, "origin": origin},
    )
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["token_type"] == "Bearer"
    assert isinstance(body["token"], str) and body["token"]
    assert body["flows_base_url"].endswith("/flows")
    assert body["flow_id"] == embeds.flow.flow_id


@pytest.mark.asyncio
async def test_flow_embed_page_html_served(frontend_client: AsyncClient):
    response = await frontend_client.get("/flow-embed-page?embed=embed_demo_x")
    assert response.status_code == 200
    assert "text/html" in response.headers.get("content-type", "")
    assert "flow-ui-page-host" in response.text
    assert "embed_demo_x" in response.text
