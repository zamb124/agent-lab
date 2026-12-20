"""FastAPI entrypoint for search service."""

from collections.abc import AsyncIterator

from fastapi import Request

from apps.search.api.mcp import router as search_mcp_router
from apps.search.api.v1.crawl import router as crawl_v1_router
from apps.search.api.v1.search import router as search_v1_router
from apps.search.api.v1.search_indexes import router as search_indexes_v1_router
from apps.search.api.v1.search_providers import router as search_providers_v1_router
from apps.search.config import SearchSettings, get_search_settings
from apps.search.di import Di, SearchDi
from apps.search.realtime.command_router import SEARCH_OPERATIONS
from apps.search.realtime.operations import op_query_search
from core.app.factory import create_service_app
from core.capabilities import CapabilityCallRequest, CapabilityCallResponse
from core.capabilities.operations import admitted_operation, invoke_operation
from core.clients.redis_client import RedisClient
from core.context.capability import capability_context
from core.di import recipe
from core.errors.boundary import PlatformNotFoundError
from core.search.models import MetaSearchRequest
from core.types import JsonValue


async def connect_search_redis(redis_client: RedisClient) -> AsyncIterator[None]:
    """Соединение Redis до обслуживания; закрытие делает recipe ``PlatformDi``."""
    await redis_client.connect()
    yield


app = create_service_app(
    "search",
    SearchSettings,
    SearchDi,
    database="search_url",
    operations=SEARCH_OPERATIONS,
    lifecycle=(recipe(connect_search_redis),),
    routers=[
        search_mcp_router,
        search_v1_router,
        search_indexes_v1_router,
        search_providers_v1_router,
        crawl_v1_router,
    ],
    cors_origins=["*"],
    title="Platform Search",
    description="Search provider gateway and MCP server",
    version="1.0.0",
    api_version="v1",
    include_platform_routers=False,
    mount_repo_documentation=False,
    include_platform_pwa=False,
)


@app.post("/search/api/internal/capabilities", include_in_schema=False)
async def perform_operation(body: Request, di: Di) -> CapabilityCallResponse:
    command = await admitted_operation(body, di.redis_client, di.authz_service, "search")
    if command.operation != "search.query":
        raise PlatformNotFoundError("Unknown search operation")

    async def query(request: CapabilityCallRequest) -> JsonValue:
        async with capability_context(request.context) as actor:
            payload = MetaSearchRequest.model_validate(request.kwargs)
            result = await op_query_search(payload, user=actor.user, di=di)
            return result.model_dump(mode="json")

    return await invoke_operation(command.target(), di.redis_client, query)


if __name__ == "__main__":  # pragma: no cover
    from core.app.server import serve

    serve("search", "apps.search.main:app", get_search_settings())
