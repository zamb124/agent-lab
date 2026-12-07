"""HTTP-контракт кэшированного favicon proxy публичной выдачи."""

from __future__ import annotations

import base64
import json

import pytest
from httpx2 import AsyncClient

from apps.frontend.di import FrontendDi
from apps.frontend.services.public_search_favicon_service import FAVICON_CACHE_PREFIX


@pytest.mark.asyncio
async def test_cached_favicon_repeat_requests_do_not_rate_limit(
    frontend_client: AsyncClient,
    frontend_di: FrontendDi,
    unique_id: str,
) -> None:
    host = f"{unique_id.lower()}.example.com"
    key = f"{FAVICON_CACHE_PREFIX}:{host}"
    payload = {
        "status": "hit",
        "media_type": "image/x-icon",
        "content_b64": base64.b64encode(b"icon-bytes").decode("ascii"),
    }
    _ = await frontend_di.redis_client.setex(key, 3600, json.dumps(payload, separators=(",", ":")))
    try:
        for index in range(30):
            response = await frontend_client.get(f"/frontend/api/public/search/favicon?domain=www.{host}")
            assert response.status_code == 200, f"request {index + 1}: {response.text}"
            assert response.content == b"icon-bytes"
            assert response.headers["content-type"].startswith("image/x-icon")
            assert response.headers["x-favicon-status"] == "hit"
            assert "max-age=86400" in response.headers["cache-control"]
    finally:
        _ = await frontend_di.redis_client.delete(key)


@pytest.mark.asyncio
async def test_missing_favicon_is_quiet_image_state(
    frontend_client: AsyncClient,
    frontend_di: FrontendDi,
    unique_id: str,
) -> None:
    host = f"missing-{unique_id.lower()}.example.com"
    key = f"{FAVICON_CACHE_PREFIX}:{host}"
    _ = await frontend_di.redis_client.setex(key, 3600, json.dumps({"status": "missing"}))
    try:
        response = await frontend_client.get(f"/frontend/api/public/search/favicon?domain={host}")

        assert response.status_code == 200
        assert response.headers["content-type"].startswith("image/svg+xml")
        assert response.headers["x-favicon-status"] == "missing"
        assert response.content.startswith(b"<svg")
    finally:
        _ = await frontend_di.redis_client.delete(key)
