"""Пользователь SYSTEM_ADMIN_EMAIL для hot path воркеров.

``load_system_admin_membership`` только читает: нет пользователя с этим email
и ролью admin в компании system — фоновая задача падает. Стенд создаёт его
один раз на сессию pytest.
"""

from __future__ import annotations

from core.authz.company_sync import sync_company_member_roles
from core.authz.service import AuthzService
from core.identity.system_bootstrap import (
    ADMIN_ROLE,
    SYSTEM_ADMIN_EMAIL,
    ensure_system_admin_membership,
)
from core.models.identity_models import SYSTEM_COMPANY_ID, User

TEST_SYSTEM_ADMIN_USER_ID = "user_zambas124_yandex_ru_test"


async def ensure_test_system_admin(authz: AuthzService) -> None:
    company, admin_user = await ensure_system_admin_membership(authz=authz)
    if admin_user is not None:
        # test-up can recreate the OpenFGA store while preserving the database.
        # The production bootstrap only writes tuples when membership changes.
        if not await authz.check_company_admin(company_id=company.company_id, user_id=admin_user.user_id):
            await sync_company_member_roles(
                authz, company_id=company.company_id, user_id=admin_user.user_id,
                roles=company.members[admin_user.user_id],
            )
        return
    _ = await User.set(
        User(
            user_id=TEST_SYSTEM_ADMIN_USER_ID,
            name="Platform System Admin",
            emails=[SYSTEM_ADMIN_EMAIL],
            companies={SYSTEM_COMPANY_ID: [ADMIN_ROLE]},
        )
    )
    _, admin_user = await ensure_system_admin_membership(authz=authz)
    if admin_user is None:
        raise ValueError(f"system admin user {SYSTEM_ADMIN_EMAIL} was not stored")
