"""Изолированный заявитель с настоящим членством и собственным токеном."""

from core.authz import AuthzService
from core.identity.company_membership import remove_company_membership, set_company_member_roles
from core.models.identity_models import Company, User
from core.utils.tokens import TokenType, get_token_service


async def add_applicant(authz: AuthzService, user: User, company_id: str) -> None:
    company = await Company.get(company_id)
    assert company is not None
    _ = await set_company_member_roles(authz=authz, company=company, user=user, roles=["member"])


async def create_applicant(authz: AuthzService, unique_id: str, company_id: str) -> User:
    user = User(user_id=f"applicant_{unique_id}", name="Заявитель", active_company_id=company_id)
    _ = await User.set(user)
    await add_applicant(authz, user, company_id)
    return user


async def release_applicant(authz: AuthzService, user: User, company_id: str, *, delete: bool = True) -> None:
    company = await Company.get(company_id)
    assert company is not None
    await remove_company_membership(authz=authz, user=user, company=company, allow_empty_companies=True)
    if delete:
        assert await User.delete_by_id(user.user_id)


def applicant_token(user: User, company_id: str, kind: TokenType = TokenType.SESSION) -> str:
    return get_token_service().create_token(user.user_id, company_id=company_id, roles=["member"], token_type=kind)


def applicant_headers(user: User, company: str, kind: TokenType = TokenType.SESSION) -> dict[str, str]:
    token = applicant_token(user, company, kind)
    return {"Authorization": f"Bearer {token}"}
