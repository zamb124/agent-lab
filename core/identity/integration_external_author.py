"""
Сопоставление внешнего автора интеграции (например пользователь AmoCRM) с user_id платформы.

Профиль пользователя хранится только в user:{id} (shared users). Ключи integration_ext_author:*
в той же таблице storage — это индекс внешний_id → user_id, без дублирования email в отдельной модели.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from core.authz.company_sync import sync_company_member_roles
from core.authz.service import AuthzService
from core.models.identity_models import Company, User
from core.models.integration_external_author import IntegrationExternalAuthor

PREPROVISION_ROLE = "viewer"


def _merge_roles(existing: list[str], role: str) -> list[str]:
    return list(dict.fromkeys([*existing, role]))


class IntegrationExternalAuthorService:
    def __init__(self, *, authz: AuthzService) -> None:
        self._authz: AuthzService = authz

    async def resolve_platform_user_id(
        self,
        *,
        company_id: str,
        provider_id: str,
        account_key: str,
        external_user_id: str,
        email: str,
        display_name: str | None = None,
    ) -> str:
        ext = str(external_user_id).strip()
        if not ext:
            raise ValueError('external_user_id is required')
        email_norm = email.strip().lower()
        if not email_norm:
            raise ValueError('email is required to bind an external author')
        prov = str(provider_id).strip()
        if not prov:
            raise ValueError('provider_id is required')
        acc = str(account_key).strip()
        if not acc:
            raise ValueError('account_key is required')

        mapped = await IntegrationExternalAuthor.for_external(
            company_id=company_id,
            provider_id=prov,
            account_key=acc,
            external_user_id=ext,
        )
        if mapped is not None:
            if mapped.user_id.strip() == "":
                raise ValueError(
                    f"Corrupt mapping record: {company_id}/{prov}/{acc}/{ext}"
                )
            existing = await User.get(mapped.user_id)
            if existing is not None:
                return mapped.user_id
            await IntegrationExternalAuthor.delete_for_external(
                company_id=company_id,
                provider_id=prov,
                account_key=acc,
                external_user_id=ext,
            )

        matches = await User.list_containing_email_ci_by_user_id_asc(email_norm)
        if len(matches) > 1:
            raise ValueError(
                f"Multiple users with email {email_norm}: "
                + f"{', '.join(u.user_id for u in matches)}"
            )

        company = await Company.get(company_id)
        if company is None:
            raise ValueError(f"Company not found: {company_id}")

        if len(matches) == 1:
            user = matches[0]
            await self._ensure_company_membership(
                user=user, company_id=company_id, company=company
            )
            user.updated_at = datetime.now(timezone.utc)
            _ = await User.set(user)
            _ = await Company.set(company)
            await sync_company_member_roles(
                self._authz,
                company_id=company_id,
                user_id=user.user_id,
                roles=company.members[user.user_id],
            )
        else:
            user_id = f"user_{uuid.uuid4().hex[:12]}"
            nm = (display_name or "").strip() or email_norm
            user = User(
                user_id=user_id,
                name=nm,
                emails=[email_norm],
                companies={company_id: [PREPROVISION_ROLE]},
                active_company_id=company_id,
            )
            mr = company.members.get(user.user_id, [])
            company.members[user.user_id] = _merge_roles(mr, PREPROVISION_ROLE)
            _ = await User.set(user)
            _ = await Company.set(company)
            await sync_company_member_roles(
                self._authz,
                company_id=company_id,
                user_id=user.user_id,
                roles=company.members[user.user_id],
            )

        _ = await IntegrationExternalAuthor.bind(
            company_id=company_id,
            provider_id=prov,
            account_key=acc,
            external_user_id=ext,
            user_id=user.user_id,
        )
        return user.user_id

    async def _ensure_company_membership(
        self,
        *,
        user: User,
        company_id: str,
        company: Company,
    ) -> None:
        cr = user.companies.get(company_id, [])
        user.companies[company_id] = _merge_roles(cr, PREPROVISION_ROLE)
        if not (user.active_company_id or "").strip():
            user.active_company_id = company_id
        mr = company.members.get(user.user_id, [])
        company.members[user.user_id] = _merge_roles(mr, PREPROVISION_ROLE)
