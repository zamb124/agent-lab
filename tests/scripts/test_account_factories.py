"""Auth factories must bind a single identity across storage, JWT and transport."""

import asyncio
from dataclasses import replace

import pytest

from apps.frontend.di import FrontendDi
from core.models.identity_models import Company, User
from core.utils.tokens import TokenType, get_token_service
from tests.fixtures.auth import Accounts, Principal, ensure_test_company_member


async def test_parallel_company_creation_keeps_every_member(unique_id: str) -> None:
    company_id = f"shared-{unique_id}"
    members = {f"{unique_id}-{index}": ["member"] for index in range(8)}
    _ = await asyncio.gather(*(
        ensure_test_company_member(
            company_id=company_id, company_name="Shared", user_id=user_id, roles=roles,
        )
        for user_id, roles in members.items()
    ))
    company = await Company.get(company_id)
    assert company is not None
    assert company.members == members
    assert company.owner_user_id in members


async def test_adding_a_member_preserves_platform_model_selection(unique_id: str) -> None:
    company_id = f"platform-{unique_id}"
    await ensure_test_company_member(
        company_id=company_id, company_name="Platform", user_id=f"owner-{unique_id}",
        roles=["owner"], platform_llm=True,
    )
    original = await Company.get(company_id)
    assert original and "ai_providers" not in original.metadata
    member = f"member-{unique_id}"
    await ensure_test_company_member(
        company_id=company_id, company_name="Platform", user_id=member, roles=["member"],
    )
    current = await Company.get(company_id)
    assert current and current.members[member] == ["member"]
    assert current.metadata == original.metadata


def test_reject_overlapping_accounts(accounts: Accounts) -> None:
    first, second = accounts.primary, accounts.secondary
    with pytest.raises(ValueError, match="distinct IDs"):
        _ = replace(first, member_id=first.owner_id)
    with pytest.raises(ValueError, match="distinct companies"):
        _ = Accounts(first, replace(second, company=first.company))
    with pytest.raises(ValueError, match="distinct users"):
        _ = Accounts(first, replace(second, owner_id=first.member_id))


@pytest.mark.parametrize(
    ("kind", "company"), [(TokenType.API, "system"), (TokenType.SESSION, "")]
)
def test_reject_non_company_session(kind: TokenType, company: str) -> None:
    token = get_token_service().create_token("actor", company_id=company, token_type=kind)
    with pytest.raises(ValueError, match="company session"):
        _ = Principal(token)


async def test_reject_invalid_membership_before_writes(
    accounts: Accounts, frontend_di: FrontendDi, unique_id: str,
) -> None:
    for roles in ([], ["member"]):
        with pytest.raises(ValueError, match="membership roles"):
            _ = await accounts.primary.company.provision(
                frontend_di, user_id=unique_id, name="Invalid", roles=roles, platform_admin=True,
            )
    assert await User.get(unique_id) is None


async def test_backend_personas(
    accounts: Accounts, auth_token_system: str, auth_token_system_user2: str,
    auth_token_company2: str, auth_token_company2_user2: str,
) -> None:
    for tenant, company_id, owner, member in (
        (accounts.primary, "system", auth_token_system, auth_token_system_user2),
        (accounts.secondary, "company2", auth_token_company2, auth_token_company2_user2),
    ):
        company = await Company.get(company_id)
        assert company is not None
        for raw, uid, roles in (
            (owner, tenant.owner_id, ["owner", "admin"]),
            (member, tenant.member_id, ["member"]),
        ):
            actor = Principal(raw)
            assert (actor.company_id, actor.user_id) == (company_id, uid)
            assert company.members[uid] == roles
            user = await User.get(uid)
            assert user is not None and user.companies[company_id] == roles
            actor.headers.clear()
            assert actor.headers == {"Authorization": f"Bearer {raw}"}
            assert raw not in repr(actor)


async def test_company_sessions_bind_each_owner_before_parallel_setup(
    accounts: Accounts, auth_token_system: str, auth_token_company2: str,
) -> None:
    with pytest.raises(ValueError, match="different company"):
        _ = accounts.sessions(auth_token_company2, auth_token_system)
    sessions = accounts.sessions(auth_token_system, auth_token_company2)
    barrier = asyncio.Barrier(2)
    owners: dict[str, str] = {}

    async def record(actor: Principal) -> None:
        async with actor.context() as context:
            _ = await barrier.wait()
            assert context.active_company and context.user
            owners[context.active_company.company_id] = context.user.user_id

    async with asyncio.timeout(5):
        await sessions.prepare_companies(record)
    assert owners == {
        accounts.primary.company.company_id: accounts.primary.owner_id,
        accounts.secondary.company.company_id: accounts.secondary.owner_id,
    }
