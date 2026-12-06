"""FastAPI entrypoint capability-gateway."""

from apps.sandbox.capability.api.v1.capabilities import router as capabilities_router
from apps.sandbox.capability.config import (
    SandboxCapabilitySettings,
    get_sandbox_capability_settings,
)
from apps.sandbox.capability.di import CAPABILITY_GATEWAY_LIFECYCLE, SandboxCapabilityDi
from core.app import create_service_app

app = create_service_app(
    "sandbox",
    SandboxCapabilitySettings,
    SandboxCapabilityDi,
    database="shared_url",
    routers=[capabilities_router],
    lifecycle=CAPABILITY_GATEWAY_LIFECYCLE,
    cors_origins=["*"],
    title="Platform Capability Gateway",
    description="Trusted gateway for sandbox platform capabilities",
    version="1.0.0",
    api_version="v1",
    include_auth_middleware=False,
    include_platform_routers=False,
    mount_repo_documentation=False,
    include_platform_pwa=False,
    documentation_gateway_prefix="capability",
)


if __name__ == "__main__":
    from core.app.server import serve

    serve(
        "sandbox",
        "apps.sandbox.capability.main:app",
        get_sandbox_capability_settings(),
    )
