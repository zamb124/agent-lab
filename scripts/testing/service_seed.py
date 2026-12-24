"""Networkle indexes through Router before Flows and reconciliation start."""

import asyncio
import os
import sys
from pathlib import Path

from core.ai.providers import PROVIDER_INFERENCE
from core.app.factory import prepare_service_settings
from core.authz.service import AuthzService
from core.config import get_settings
from core.di import recipe
from core.di.kit import ProcessIdentity, Recipe
from core.di.platform_lifecycle import PLATFORM_LIFECYCLE
from core.di.process import open_di
from core.identity.company_membership import ensure_system_actor_membership
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.models.inference_model import InferenceModel
from scripts.testing.resources import RESOURCE_DIR, stack_stage, startup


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


def index_ready(models: list[InferenceModel], model: str) -> bool:
    """All seeded engines use one CPU queue. Wait before Router issues a short-lived permit."""
    index = next((row for row in models if row.api_model_id == model), None)
    if index is None:
        return False
    if index.kind != "embedding" or index.status in ("failed", "deleted"):
        raise RuntimeError(f"Index model {model} is {index.kind}/{index.status}")
    return index.routable and not any(
        row.status in ("pending", "downloading", "warming") for row in models
    )


async def _wait_for_index_model() -> None:
    """HTTP readiness precedes model warmup. Never retry the indexing operation."""
    with stack_stage("index-inference", owner="seed-networkle"):
        rag = get_settings().rag
        if not rag.enabled:
            return
        if rag.embedding.provider != PROVIDER_INFERENCE:
            raise ValueError("Test index requires local inference")
        await _wait_for_inference(rag.embedding.api.model)


async def _wait_for_inference(model: str) -> None:
    started = asyncio.get_running_loop().time()
    previous = "catalog not read"
    deadline = asyncio.timeout(240)
    try:
        async with deadline:
            while True:
                models = await InferenceModel.list_by_created_at_desc()
                state = ", ".join(
                    f"{row.kind}/{row.api_model_id}={row.status}"
                    + (" (not routable)" if row.status == "ready" and not row.routable else "")
                    for row in models
                ) or "empty catalog"
                if state != previous:
                    elapsed = asyncio.get_running_loop().time() - started
                    print(f"seed-networkle {elapsed:.1f}s inference: {state}", flush=True)
                    previous = state
                if index_ready(models, model):
                    return
                await asyncio.sleep(0.25)
    except TimeoutError as error:
        if deadline.expired():
            error.add_note(f"Index {model} waiting for local inference: {previous}")
        raise


async def _main(phase: str) -> None:
    if phase == "flows":
        await _seed_flows_bundle()
        return

    from apps.networkle.main import networkle_test_stack_reconcile, seed_system_company

    if phase == "reconcile":
        await _run_networkle((recipe(networkle_test_stack_reconcile),))
    elif phase == "networkle":
        await _run_networkle((recipe(_seed_system_actor), recipe(_wait_for_index_model), recipe(seed_system_company)))
    else:
        raise ValueError(f"Unknown seed phase: {phase}")


if __name__ == "__main__":
    asyncio.run(_main(sys.argv[1]))
