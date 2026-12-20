"""
Wiki Service — база знаний платформы.

Порт: 8023
БД: platform_wiki (service) + shared_db
"""

import importlib
from pathlib import Path

from fastapi import Request

from apps.wiki.api import get_api_router
from apps.wiki.config import WikiSettings
from apps.wiki.di import Di, WikiDi
from apps.wiki.realtime.command_router import WIKI_OPERATIONS
from apps.wiki.realtime.operations import op_pages_markdown
from core.app import create_service_app
from core.app.spa import mount_service_spa, resolve_ui_static_dir
from core.capabilities.catalog import invoke_connected
from core.capabilities.domain import ConnectedMethod
from core.capabilities.models import CapabilityCallRequest, CapabilityCallResponse, DelegatedRead
from core.capabilities.operations import admitted_action, invoke_operation
from core.capabilities.wiki_capabilities import WIKI
from core.clients.wiki_models import WikiPageIdArgs
from core.config import get_settings
from core.context import require_context
from core.context.capability import capability_context
from core.types import JsonObject, model_json_object
from core.websocket import raise_forbidden

# side-effect: регистрация типов событий wiki в каталоге платформы
_ = importlib.import_module("apps.wiki.events")

_UI_PATH = Path(__file__).parent / "ui"
_UI_INDEX = resolve_ui_static_dir(_UI_PATH) / "index.html"


app = create_service_app(
    "wiki",
    WikiSettings,
    WikiDi,
    database="wiki_url",
    operations=WIKI_OPERATIONS,
    services_spa_index=_UI_INDEX,
    routers=[get_api_router()],
    title="Wiki Service",
    description="База знаний платформы: дерево страниц внутри пространства",
    api_version="v1",
)

@app.post("/wiki/api/internal/capabilities", include_in_schema=False)
async def perform_operation(body: Request, di: Di) -> CapabilityCallResponse:
    command = await admitted_action(body, di.redis_client, di.authz_service, "wiki")
    definition = WIKI["get_markdown"].definition
    if command.operation != definition.name:
        raise_forbidden(ValueError("Unexpected Wiki operation"))

    async def read(args: JsonObject) -> JsonObject:
        payload = WikiPageIdArgs.model_validate(args)
        payload.wiki_page_id = WikiPageIdArgs.resolve_page_id(payload.wiki_page_id)
        return model_json_object(
            await op_pages_markdown(payload, user=require_context().user, di=di)
        )

    if isinstance(command, DelegatedRead):
        method = ConnectedMethod(definition, read, WIKI.target)
        return await invoke_connected(command, "wiki", di.mcp_access, method)

    async def execute(request: CapabilityCallRequest) -> JsonObject:
        async with capability_context(request.context):
            return await read(request.kwargs)

    return await invoke_operation(command.target(), di.redis_client, execute)


mount_service_spa(app, public_segment="wiki", ui_dir=_UI_PATH)


if __name__ == "__main__":
    from core.app.server import serve

    serve("wiki", "apps.wiki.main:app", get_settings())
