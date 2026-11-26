"""Typed HTTP client for search service."""

from __future__ import annotations

from core.clients.service_client import ServiceClient
from core.search.models import MetaSearchRequest, MetaSearchResponse
from core.search.public import PUBLIC_SEARCH_WALL_TIME_SECONDS


class SearchClient:
    def __init__(self, service_client: ServiceClient | None = None) -> None:
        self._client: ServiceClient = service_client if service_client is not None else ServiceClient()

    async def search(self, request: MetaSearchRequest) -> MetaSearchResponse:
        response = await self._client.post(
            "search",
            "/search/api/v1/search",
            json=request.model_dump(mode="json"),
            timeout=PUBLIC_SEARCH_WALL_TIME_SECONDS,
        )
        return MetaSearchResponse.model_validate(response)
