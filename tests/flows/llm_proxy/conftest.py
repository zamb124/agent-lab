"""Provision the caller's company only for HTTP contract scenarios."""

import pytest
import pytest_asyncio

from apps.flows.di import FlowsDi
from apps.networkle.di import NetworkleDi
from tests.flows.llm_proxy._helpers import (
    company_id_from_auth_token,
    ensure_company_public_flows,
    office_editor_bearer,
)


@pytest_asyncio.fixture
async def seed_public_flows(auth_token: str, di: FlowsDi, networkle_di: NetworkleDi) -> None:
    await ensure_company_public_flows(company_id_from_auth_token(auth_token), di, networkle_di)


@pytest.fixture(scope="session")
def office_catalog_bearer(auth_token_system: str) -> str:
    """Read the catalog seeded at stack startup. Mutating scenarios use a private company."""
    return office_editor_bearer(auth_token=auth_token_system)
