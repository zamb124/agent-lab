"""One private company, one membership contract across all participating services."""

import asyncio

import pytest
from httpx2 import Response

from apps.frontend.di import FrontendDi
from core.identity.team_operations import TeamMemberResponse
from core.pagination import OffsetPage
from tests.fixtures.auth import Principal, seed_principal
from tests.fixtures.clients import asgi_client
from tests.fixtures.service_processes import ServiceProcesses

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(30)]
_SERVICES = ("frontend", "flows", "networkle", "rag", "sync", "office")


async def _members(processes: ServiceProcesses, service: str, actor: Principal | None) -> Response:
    segment = "documents" if service == "office" else service
    async with asgi_client(await processes.app(service), actor.headers if actor else None) as client:
        return await client.get(f"/{segment}/api/team/members")


@pytest.mark.parametrize("extra_member", [False, True], ids=["owner", "owner-and-member"])
async def test_team_members_consistent_across_services(
    service_processes: ServiceProcesses, frontend_di: FrontendDi, unique_id: str, extra_member: bool,
) -> None:
    owner = await seed_principal(frontend_di, unique_id=unique_id)
    expected = {owner.user_id}
    if extra_member:
        member = await seed_principal(
            frontend_di, unique_id=f"member-{unique_id}", company_id=owner.company_id, roles=["member"],
        )
        expected.add(member.user_id)
    responses = await asyncio.gather(*(_members(service_processes, name, owner) for name in _SERVICES))
    for response in responses:
        assert response.status_code == 200, (response.url, response.text)
        page = OffsetPage[TeamMemberResponse].model_validate_json(response.content, strict=True)
        assert page.total == len(page.items) == len(expected), response.url
        assert {member.user_id for member in page.items} == expected, response.url
        assert all("roles" in member.model_fields_set for member in page.items), response.url


async def test_team_members_unauthorized(service_processes: ServiceProcesses) -> None:
    responses = await asyncio.gather(*(_members(service_processes, name, None) for name in _SERVICES))
    for response in responses:
        assert response.status_code == 401, response.url
