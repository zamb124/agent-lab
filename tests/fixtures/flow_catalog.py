"""Populate a real company through the Flows task, with the same identity as its clients."""

from collections.abc import Awaitable, Callable

import pytest

from apps.flows.di import FlowsDi
from core.context import get_context
from core.types import JsonObject
from tests.fixtures.auth import Principal
from tests.fixtures.shared_setup import SharedFixture, SharedSetup

type InitializeFlows = Callable[[Principal], Awaitable[JsonObject]]


@pytest.fixture(scope="session")
async def initialize_company_flows(
    shared_setup: SharedSetup, di: FlowsDi, auth_token_system: str,
) -> InitializeFlows:
    """One external MCP discovery per run. Each tenant still owns its tools and flows."""
    from apps.flows.src.services.mcp_catalog_crawler import upsert_allowlist_seed_entries_only
    from apps.flows.src.tasks.company_init_tasks import init_company_resources

    async def discover() -> None:
        async with Principal(auth_token_system).context():
            _ = await upsert_allowlist_seed_entries_only()

    await shared_setup.once(SharedFixture.initialize_company_flows, discover)

    async def initialize(actor: Principal) -> JsonObject:
        async with actor.context() as context:
            company = context.active_company
            if company is None or not company.subdomain:
                raise ValueError("Flows initialization requires a company with a subdomain")
            result = await init_company_resources(
                company_id=company.company_id, company_name=company.name, subdomain=company.subdomain, di=di,
            )
            if get_context() is not None:
                raise AssertionError("Flows initialization leaked the task context")
            if result.get("status") != "completed" or result.get("company_id") != actor.company_id:
                raise AssertionError(f"Flows initialization failed for {actor.company_id}")
            return result

    return initialize
