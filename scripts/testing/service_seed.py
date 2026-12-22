"""Изолированные фазы стека. Networkle до спауна, Flows и reconcile параллельно после readiness."""

import asyncio
import os
import sys
from pathlib import Path

from core.app.factory import prepare_service_settings
from core.authz.service import AuthzService
from core.di import recipe
from core.di.kit import ProcessIdentity, Recipe
from core.di.platform_lifecycle import PLATFORM_LIFECYCLE
from core.di.process import open_di
from core.identity.company_membership import ensure_system_actor_membership
from core.models.identity_models import SYSTEM_COMPANY_ID
from scripts.testing.resources import RESOURCE_DIR, startup


async def _seed_flows_bundle() -> None:
    from apps.flows.config import FlowSettings
    from apps.flows.di import FlowsDi, bind_browser_preview_sessions
    from scripts.testing.flows_bundle_seed import seed_testing_bundle

    settings, _project_root, files_segment = prepare_service_settings(
        "flows", FlowSettings, documentation_gateway_prefix=None
    )
    async with open_di(
        FlowsDi,
        settings=settings,
        identity=ProcessIdentity(
            service_name="flows", files_route_segment=files_segment
        ),
        database="flows_url",
        lifecycle=(
            *PLATFORM_LIFECYCLE,
            bind_browser_preview_sessions,
            recipe(seed_testing_bundle),
        ),
    ):
        pass


async def _run_networkle(lifecycle: tuple[Recipe, ...]) -> None:
    from apps.networkle.config import NetworkleSettings
    from apps.networkle.di import NetworkleDi

    settings, _project_root, files_segment = prepare_service_settings(
        "networkle", NetworkleSettings, documentation_gateway_prefix=None
    )
    async with open_di(
        NetworkleDi,
        settings=settings,
        identity=ProcessIdentity(service_name="networkle", files_route_segment=files_segment),
        database="networkle_url",
        lifecycle=(*PLATFORM_LIFECYCLE, *lifecycle),
    ):
        pass


async def _seed_system_actor(authz_service: AuthzService) -> None:
    """Sandbox and Flows require a real active member before the first request."""
    await ensure_system_actor_membership(authz=authz_service, company_id=SYSTEM_COMPANY_ID)

    # Under make test the existing DI owns the shared data before any xdist
    # worker starts. A standalone pytest invocation has its own resource dir.
    if directory := os.environ.get(RESOURCE_DIR):
        from tests.fixtures.platform_setup import prepare_platform

        with startup(Path(directory), "platform", owner="seed-networkle"):
            await prepare_platform(authz_service)


async def _main(phase: str) -> None:
    if phase == "flows":
        await _seed_flows_bundle()
        return

    from apps.networkle.main import networkle_test_stack_reconcile, networkle_test_stack_seed

    if phase == "reconcile":
        await _run_networkle((recipe(networkle_test_stack_reconcile),))
    elif phase == "networkle":
        await _run_networkle((recipe(_seed_system_actor), recipe(networkle_test_stack_seed)))
    else:
        raise ValueError(f"Unknown seed phase: {phase}")


if __name__ == "__main__":
    asyncio.run(_main(sys.argv[1]))
