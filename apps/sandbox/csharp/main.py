"""FastAPI entrypoint sandbox csharp."""

from apps.sandbox.csharp.api.v1.analyze import router as analyze_router
from apps.sandbox.csharp.api.v1.execute import router as execute_router
from apps.sandbox.csharp.api.v1.lsp import router as lsp_router
from apps.sandbox.csharp.api.v1.validate import router as validate_router
from apps.sandbox.csharp.config import (
    SandboxCsharpSettings,
    get_sandbox_csharp_settings,
)
from apps.sandbox.csharp.di import SandboxCsharpDi
from core.app import create_service_app

app = create_service_app(
    "sandbox",
    SandboxCsharpSettings,
    SandboxCsharpDi,
    database=None,
    routers=[execute_router, validate_router, analyze_router, lsp_router],
    cors_origins=["*"],
    title="Platform C# Code Runner",
    description="Untrusted C# sandbox runner",
    version="1.0.0",
    api_version="v1",
    include_auth_middleware=False,
    include_tracing_lifecycle=True,
    include_platform_lifecycle=False,
    include_platform_routers=False,
    mount_repo_documentation=False,
    include_platform_pwa=False,
    documentation_gateway_prefix="exec",
)


if __name__ == "__main__":
    from core.app.server import serve

    serve(
        "sandbox",
        "apps.sandbox.csharp.main:app",
        get_sandbox_csharp_settings(),
    )
