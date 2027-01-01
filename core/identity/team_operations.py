"""Команда списка участников компании — общая для консоли (`frontend/team/list_requested`),
Documents (`office/company_members/list_requested`) и REST `GET /{svc}/api/team/members`."""

from __future__ import annotations

from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from core.di.platform import PlatformDi
from core.errors.boundary import PlatformNotFoundError
from core.identity.flow_employee import (
    active_employee,
    flow_employee_curator_user_ids,
    require_flow_employee_flow_id,
)
from core.models.base import StrictBaseModel
from core.models.identity_models import Company, User
from core.pagination import OffsetPage
from core.request_scope import require_company_viewer
from core.utils.time import Instant
from core.websocket import Operation


class TeamMembersListPayload(StrictBaseModel):
    limit: int = Field(default=200, ge=1, le=1000)
    offset: int = Field(default=0, ge=0)


class TeamMemberResponse(BaseModel):
    user_id: str
    name: str
    email: str | None = None
    roles: list[str] = Field(default_factory=list)
    joined_at: Instant | None = None
    avatar_url: str | None = None
    is_flow_employee: bool = False
    flow_id: str | None = None
    curator_user_ids: list[str] = Field(default_factory=list)


async def op_team_members_list(
    payload: TeamMembersListPayload, *, user: User, di: PlatformDi
) -> OffsetPage[TeamMemberResponse]:
    """Roster активной компании с признаками flow-сотрудников; Check `company` viewer."""
    _ = user
    scope = await require_company_viewer(di.authz_service)
    company = await Company.get(scope.company_id)
    if company is None:
        raise PlatformNotFoundError(f"Company {scope.company_id} not found", error_code="not_found")
    members = await team_members(company)
    return OffsetPage[TeamMemberResponse](
        items=members[payload.offset : payload.offset + payload.limit],
        total=len(members),
        limit=payload.limit,
        offset=payload.offset,
    )


class TeamListMembersArgs(StrictBaseModel):
    """Active company roster — no args."""


class TeamResolveUserArgs(StrictBaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str = Field(
        ...,
        min_length=1,
        description=(
            "Имя или email (фрагмент) для поиска среди members активной компании. "
            "Не глобальный поиск по платформе."
        ),
    )
    limit: int = Field(
        default=10,
        ge=1,
        le=50,
        description="Максимум кандидатов (1–50).",
    )


async def team_members(
    company: Company, search: TeamResolveUserArgs | None = None, *, user_id: str | None = None,
) -> list[TeamMemberResponse]:
    needle = search.query.casefold() if search is not None else ""
    if user_id is not None and user_id not in company.members:
        return []
    ids = list(company.members) if user_id is None else [user_id]
    users_by_id = await User.get_many(ids)
    members: list[TeamMemberResponse] = []
    for member_user_id in ids:
        roles = company.members[member_user_id]
        member_user = users_by_id.get(member_user_id)
        if member_user is None:
            continue
        if needle and needle not in member_user.name.casefold() and (
            not member_user.emails or needle not in member_user.emails[0].casefold()
        ):
            continue
        member_is_employee = active_employee(member_user, company)
        members.append(
            TeamMemberResponse(
                user_id=member_user_id,
                name=member_user.name,
                email=member_user.emails[0] if member_user.emails else None,
                roles=roles,
                joined_at=member_user.created_at,
                avatar_url=member_user.avatar_url,
                is_flow_employee=member_is_employee,
                flow_id=require_flow_employee_flow_id(member_user) if member_is_employee else None,
                curator_user_ids=flow_employee_curator_user_ids(member_user) if member_is_employee else [],
            )
        )
        if search is not None and len(members) >= search.limit:
            break
    return members


TEAM_MEMBERS_LIST_OPERATION: Operation[TeamMembersListPayload, PlatformDi] = Operation(
    payload_model=TeamMembersListPayload, fn=op_team_members_list
)
