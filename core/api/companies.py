"""
Универсальные API эндпоинты компаний (доступны на всех сервисах).
"""

from __future__ import annotations

from typing import ClassVar

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from core.app_state import get_request_token_data
from core.middleware.auth.company_resolver import CompanyResolver
from core.models.identity_models import Company, User
from core.models.identity_models.company import CompanyDirectoryEntry
from core.pagination import ListResponse

router = APIRouter(tags=["companies"])


class CompanyMembershipResponse(BaseModel):
    """Компания, в которой состоит текущий пользователь, с ролями и активным флагом."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    company_id: str
    name: str
    subdomain: str
    role: list[str]
    is_active: bool


async def current_company_membership(user: User, company_id: str) -> CompanyMembershipResponse | None:
    if not await CompanyResolver.has_current_membership(user, company_id):
        return None
    directory = await Company.directory_by_ids([company_id])
    return _membership(user, company_id, directory.get(company_id))


def _membership(user: User, company_id: str, company: CompanyDirectoryEntry | None) -> CompanyMembershipResponse:
    if company is None:
        raise HTTPException(status_code=404, detail=f"Company not found: {company_id}")
    if not company.subdomain:
        raise HTTPException(status_code=500, detail=f"Company subdomain is empty: {company_id}")
    return CompanyMembershipResponse(
        company_id=company.company_id,
        name=company.name,
        subdomain=company.subdomain,
        role=user.companies[company_id],
        is_active=company_id == user.active_company_id,
    )


async def build_my_companies_response(*, user: User) -> ListResponse[CompanyMembershipResponse]:
    directory = await Company.directory_by_ids(list(user.companies))
    items = [_membership(user, key, directory.get(key)) for key in user.companies]
    return ListResponse[CompanyMembershipResponse](items=items)


@router.get("/me", response_model=ListResponse[CompanyMembershipResponse])
async def get_my_companies(request: Request) -> ListResponse[CompanyMembershipResponse]:
    """Возвращает компании текущего пользователя с subdomain и ролями."""
    token_data = get_request_token_data(request)
    if token_data is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    user = await User.get(token_data.user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return await build_my_companies_response(
        user=user,
    )
