"""
Worktracker Service — платформенное ядро задач WorkItem.

Порт: 8021
БД: platform_worktracker (service) + shared_db
"""

import importlib
from pathlib import Path

from fastapi import Request

from apps.worktracker.api import get_api_router
from apps.worktracker.api.capabilities import execute_operation
from apps.worktracker.config import WorktrackerSettings
from apps.worktracker.di import Di, WorktrackerDi
from apps.worktracker.realtime.command_router import WORKTRACKER_OPERATIONS
from core.app import create_service_app
from core.app.spa import mount_service_spa, resolve_ui_static_dir
from core.capabilities import CapabilityCallResponse
from core.capabilities.operations import admitted_operation
from core.config import get_settings

# side-effect: register platform event catalog types
_ = importlib.import_module("core.worktracker.events")

_UI_PATH = Path(__file__).parent / "ui"
_UI_INDEX = resolve_ui_static_dir(_UI_PATH) / "index.html"


app = create_service_app(
    "worktracker",
    WorktrackerSettings,
    WorktrackerDi,
    database="worktracker_url",
    operations=WORKTRACKER_OPERATIONS,
    services_spa_index=_UI_INDEX,
    routers=[get_api_router()],
    title="Worktracker Service",
    description="Платформенное ядро задач WorkItem (канбан, очереди, HITL, агентские задачи)",
    api_version="v1",
)

@app.post("/worktracker/api/internal/capabilities", include_in_schema=False)
async def perform_operation(body: Request, di: Di) -> CapabilityCallResponse:
    command = await admitted_operation(body, di.redis_client, di.authz_service, "worktracker")
    return await execute_operation(command, di)


mount_service_spa(app, public_segment="worktracker", ui_dir=_UI_PATH)


if __name__ == "__main__":
    from core.app.server import serve

    serve("worktracker", "apps.worktracker.main:app", get_settings())
