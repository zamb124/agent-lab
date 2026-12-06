"""FastAPI entrypoint sandbox node."""

from apps.sandbox.node.api.v1.analyze import router as analyze_router
from apps.sandbox.node.api.v1.execute import router as execute_router
from apps.sandbox.node.api.v1.lsp import router as lsp_router
from apps.sandbox.node.api.v1.validate import router as validate_router
from apps.sandbox.node.config import SandboxNodeSettings, get_sandbox_node_settings
from apps.sandbox.node.di import SandboxNodeDi
from core.app import create_service_app

app = create_service_app(
    "sandbox",
    SandboxNodeSettings,
    SandboxNodeDi,
    database=None,
    routers=[execute_router, validate_router, analyze_router, lsp_router],
    cors_origins=["*"],
    title="Platform Node Code Runner",
    description="Untrusted JavaScript/TypeScript sandbox runner",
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
        "apps.sandbox.node.main:app",
        get_sandbox_node_settings(),
    )
