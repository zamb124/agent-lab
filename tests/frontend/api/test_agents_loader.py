"""Provision system and public catalogs once. Only the idempotency test repeats initialization."""

import json
from collections.abc import Awaitable, Callable

import pytest

from apps.flows.di import FlowsDi
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.services.flows_loader import FlowsLoader, load_tools_to_db
from apps.frontend.di import FrontendDi
from apps.networkle.di import NetworkleDi
from core.types import JsonObject, parse_json_object
from tests.fixtures.auth import Principal, seed_principal, temporary_company_context
from tests.fixtures.flow_catalog import InitializeFlows
from tests.fixtures.networkle_test_setup import networkle_workspace
from tests.fixtures.shared_setup import SharedFixture, SharedSetup

type LoaderCompany = Callable[[], Awaitable[Principal]]

pytestmark = pytest.mark.timeout(120, func_only=True)


@pytest.fixture
def loader_company(frontend_di: FrontendDi, networkle_di: NetworkleDi, unique_id: str) -> LoaderCompany:
    async def create() -> Principal:
        actor = await seed_principal(frontend_di, unique_id=unique_id)
        return await networkle_workspace(actor, networkle_di)

    return create


@pytest.fixture(scope="session")
async def system_flows(shared_setup: SharedSetup, initialize_company_flows: InitializeFlows, auth_token_system: str) -> JsonObject:
    async def publish() -> str:
        return json.dumps(await initialize_company_flows(Principal(auth_token_system)))

    return parse_json_object(await shared_setup.catalog(SharedFixture.system_flows, publish), "system flows")


@pytest.fixture
async def company_flows(
    shared_setup: SharedSetup, initialize_company_flows: InitializeFlows, loader_company: LoaderCompany,
) -> JsonObject:
    async def publish() -> str:
        actor = await loader_company()
        return json.dumps(await initialize_company_flows(actor))

    return parse_json_object(await shared_setup.catalog(SharedFixture.company_flows, publish), "company flows")


def test_init_company_resources_for_system(system_flows: JsonObject) -> None:
    assert system_flows["status"] == "completed"
    assert system_flows["company_id"] == "system"
    for field in ("flows", "nodes"):
        count = system_flows[field]
        assert isinstance(count, int) and count >= 0


async def test_init_company_resources_for_regular_company(company_flows: JsonObject) -> None:
    company_id = company_flows["company_id"]
    assert isinstance(company_id, str) and company_id != "system"
    assert company_flows["status"] == "completed"
    with temporary_company_context(company_id, subdomain=company_id):
        rows = await FlowConfig.list_current_by_created_at_desc(limit=1000)
        assert rows and "internal_admin" not in {row.flow_id for row in rows}


async def test_flows_loader_filter_public(di: FlowsDi, loader_company: LoaderCompany) -> None:
    actor = await loader_company()
    company_id = actor.company_id
    async with actor.context():
        _ = await load_tools_to_db(flow_access_service=di.flow_access_service, company_id=company_id)
        loader = FlowsLoader(
            flow_access_service=di.flow_access_service, files_service=di.files_service,
            agent_memory_provisioner=di.agent_memory_provisioner,
        )
        _ = await loader.load_all_for_company(company_id, filter_public=True)
        public = await FlowConfig.list_current_by_created_at_desc(limit=1000)
        for flow in public:
            _ = await FlowConfig.delete_by_flow_id(flow.flow_id)
        _ = await loader.load_all_for_company(company_id, filter_public=False)
        complete = await FlowConfig.list_current_by_created_at_desc(limit=1000)
        assert len(complete) >= len(public) > 0
        assert {flow.flow_id for flow in public} <= {flow.flow_id for flow in complete}


async def test_init_company_resources_idempotent_no_duplicate_versions(
    initialize_company_flows: InitializeFlows, loader_company: LoaderCompany,
) -> None:
    actor = await loader_company()

    async def versions() -> dict[str, list[str]]:
        async with actor.context():
            return {
                row.flow_id: await FlowConfig.list_version_strings_by_version_desc(row.flow_id)
                for row in await FlowConfig.list_current_by_created_at_desc(limit=10000)
            }

    first = await initialize_company_flows(actor)
    assert isinstance(first["flows"], int) and first["flows"] > 0
    before = await versions()
    assert before
    _ = await initialize_company_flows(actor)
    assert await versions() == before


def test_system_vs_company_loading(system_flows: JsonObject, company_flows: JsonObject) -> None:
    system, public = system_flows["flows"], company_flows["flows"]
    assert isinstance(system, int) and isinstance(public, int)
    assert system >= public
