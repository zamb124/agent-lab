"""FastAPI entrypoint sandbox — супервизор runner, capability и guest workload."""

from __future__ import annotations

from apps.sandbox.api.v1 import router as v1_router
from apps.sandbox.config import SandboxSettings, get_sandbox_settings
from apps.sandbox.di import SandboxDi
from core.app import create_service_app

app = create_service_app(
    "sandbox",
    SandboxSettings,
    SandboxDi,
    database="shared_url",
    routers=[v1_router],
    cors_origins=["*"],
    title="Platform Sandbox Supervisor",
    description="Parent of code runners, capability gateway and guest runtime",
    version="1.0.0",
    api_version="v1",
    include_auth_middleware=False,
    include_tracing_lifecycle=True,
    include_platform_lifecycle=False,
    include_platform_routers=False,
    mount_repo_documentation=False,
    include_platform_pwa=False,
    documentation_gateway_prefix="sandbox",
)


if __name__ == "__main__":
    from core.app.server import serve

    serve("sandbox", "apps.sandbox.main:app", get_sandbox_settings())
