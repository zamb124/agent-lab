"""Временное членство тестового пользователя в группах своей компании."""

from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager

from httpx2 import AsyncClient

from core.authz.explorer import AuthzExplorerWhyResponse, AuthzWhyReason
from core.authz.group_sync import sync_user_groups
from core.authz.models import AuthzObject
from core.authz.service import AuthzService
from tests.fixtures.auth import Principal


@asynccontextmanager
async def temporary_flow_groups(
    authz: AuthzService, actor: Principal, groups: Sequence[str]
) -> AsyncGenerator[None]:
    """Группы с уникальными именами теста снимаются и при ошибке проверки."""

    async def sync(previous: Sequence[str], current: Sequence[str]) -> None:
        await sync_user_groups(
            authz,
            user_id=actor.user_id,
            company_ids=[actor.company_id],
            previous_groups=previous,
            groups=current,
        )

    await sync([], groups)
    try:
        yield
    finally:
        await sync(groups, [])


async def assert_flow_group_access(
    frontend_client_http: AsyncClient,
    *,
    admin: Principal,
    member: Principal,
    obj: AuthzObject,
    visible: bool,
) -> None:
    """Владелец видит групповое основание доступа только при действующем членстве."""
    assert admin.company_id == member.company_id
    response = await frontend_client_http.get(
        "/frontend/api/authz/explorer/why",
        headers=admin.headers,
        params={
            "user_id": member.user_id,
            "object_type": obj.object_type.value,
            "object_key": obj.object_key,
        },
    )
    assert response.status_code == 200
    assert AuthzExplorerWhyResponse.model_validate_json(
        response.content
    ) == AuthzExplorerWhyResponse(
        user_id=member.user_id,
        object_type=obj.object_type,
        object_key=obj.object_key,
        allowed=visible,
        reasons=[AuthzWhyReason.GROUP_MEMBERSHIP] if visible else [],
    )
