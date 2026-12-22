"""Provision the caller's company only for HTTP contract scenarios."""

import pytest_asyncio

from apps.flows.di import FlowsDi
from apps.networkle.di import NetworkleDi
from tests.flows.llm_proxy._helpers import company_id_from_auth_token, ensure_company_public_flows


@pytest_asyncio.fixture
async def seed_public_flows(auth_token: str, di: FlowsDi, networkle_di: NetworkleDi) -> None:
    await ensure_company_public_flows(company_id_from_auth_token(auth_token), di, networkle_di)
