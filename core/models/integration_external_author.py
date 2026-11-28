"""Внешний автор интеграции → user_id платформы. Таблица ``integration_external_authors``."""

from __future__ import annotations

from typing import ClassVar, Self
from uuid import uuid4

from oxyde import Field as DbField
from oxyde import Index
from oxyde.exceptions import UniqueViolationError

from core.models.platform_model import PlatformModel


class IntegrationExternalAuthor(PlatformModel):
    """Одна связь внешнего id с пользователем компании."""

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    mapping_id: str = DbField(db_pk=True, max_length=36)

    class Meta:
        is_table: bool = True
        table_name: str = "integration_external_authors"
        indexes: list[Index] = [
            Index(
                ["company_id", "provider_id", "account_key", "external_user_id"],
                unique=True,
                name="external_author_lookup_uidx",
            ),
        ]

    company_id: str = DbField(max_length=64)
    provider_id: str = DbField(max_length=64)
    account_key: str = DbField(max_length=200)
    external_user_id: str = DbField(max_length=200)
    user_id: str = DbField(max_length=64, db_index=True)

    @classmethod
    async def for_external(
        cls,
        *,
        company_id: str,
        provider_id: str,
        account_key: str,
        external_user_id: str,
    ) -> Self | None:
        rows = await cls.objects.filter(
            company_id=company_id,
            provider_id=provider_id,
            account_key=account_key,
            external_user_id=external_user_id,
        ).limit(2).all()
        if len(rows) > 1:
            raise RuntimeError(
                f"duplicate external author mapping for {company_id}/{provider_id}/{account_key}/{external_user_id}"
            )
        if not rows:
            return None
        return rows[0]

    @classmethod
    async def bind(
        cls,
        *,
        company_id: str,
        provider_id: str,
        account_key: str,
        external_user_id: str,
        user_id: str,
    ) -> Self:
        if user_id.strip() == "":
            raise ValueError("user_id is required")
        row = cls(
            mapping_id=str(uuid4()),
            company_id=company_id,
            provider_id=provider_id,
            account_key=account_key,
            external_user_id=external_user_id,
            user_id=user_id,
        )
        try:
            _ = await cls.set(row)
        except UniqueViolationError:
            current = await cls.for_external(
                company_id=company_id,
                provider_id=provider_id,
                account_key=account_key,
                external_user_id=external_user_id,
            )
            if current is None or current.user_id != user_id:
                raise ValueError(
                    "external author is already bound to another user"
                ) from None
            return current
        return row

    @classmethod
    async def delete_for_external(
        cls,
        *,
        company_id: str,
        provider_id: str,
        account_key: str,
        external_user_id: str,
    ) -> None:
        current = await cls.for_external(
            company_id=company_id,
            provider_id=provider_id,
            account_key=account_key,
            external_user_id=external_user_id,
        )
        if current is not None:
            _ = await cls.delete_by_id(current.mapping_id)
