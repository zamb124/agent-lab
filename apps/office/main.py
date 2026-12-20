"""
Документы OnlyOffice — BFF и Lit UI (процесс office, публичный путь /documents).
"""

import importlib
from pathlib import Path

from fastapi import Request

from apps.office.api.bff import router as bff_router
from apps.office.config import OfficeSettings, get_office_settings
from apps.office.di import Di, OfficeDi
from apps.office.realtime.command_router import OFFICE_OPERATIONS
from core.a2a.client_tools import LINNEX_AGENT_WEBVIEW_ORIGINS
from core.app import create_service_app
from core.app.health_payload import build_health_payload
from core.app.spa import mount_service_spa, resolve_ui_static_dir
from core.capabilities import CapabilityCallResponse
from core.capabilities.operations import admitted_operation
from core.di import recipe
from core.files.reader.lifecycle import configure_file_reader

# side-effect: register platform event catalog types
_ = importlib.import_module("apps.office.events")


_UI_PATH = Path(__file__).parent / "ui"
_UI_INDEX = resolve_ui_static_dir(_UI_PATH) / "index.html"


app = create_service_app(
    "office",
    OfficeSettings,
    OfficeDi,
    database="office_url",
    cors_origins=list(LINNEX_AGENT_WEBVIEW_ORIGINS),
    operations=OFFICE_OPERATIONS,
    lifecycle=(recipe(configure_file_reader),),
    services_spa_index=_UI_INDEX,
    routers=[bff_router],
    title="Documents",
    description="Документы Office через OnlyOffice Document Server",
    api_version="v1",
    documentation_gateway_prefix="documents",
)


@app.post("/office/api/internal/capabilities", include_in_schema=False)
async def perform_operation(body: Request, di: Di) -> CapabilityCallResponse:
    command = await admitted_operation(body, di.redis_client, di.authz_service, "office")
    return await di.document_operations.invoke(command.target())


@app.get("/documents/health")
async def documents_health():
    """Тот же JSON, что /health и /office/health; публичный префикс UI — /documents."""
    return build_health_payload(get_office_settings())


mount_service_spa(app, public_segment="documents", ui_dir=_UI_PATH)

if __name__ == "__main__":
    from core.app.server import serve

    serve("office", "apps.office.main:app", get_office_settings())
