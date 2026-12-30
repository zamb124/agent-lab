"""Публичная ссылка каталога или файла. Одна ссылка на цель."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import ClassVar, Literal, Self

from oxyde import Field as DbField
from oxyde import Index as OxydeIndex

from core.errors.boundary import PlatformAccessDeniedError
from core.identity.legal_access import current_workspace
from core.models.platform_model import PlatformModel, instant_field
from core.utils.time import utcnow

LinkTargetKind = Literal["catalog", "file"]


class DocumentLink(PlatformModel):
    __database_alias__: ClassVar[str | None] = "office"
    __global_model__: ClassVar[bool] = True

    link_id: str = DbField(db_pk=True, max_length=64)
    company_id: str = DbField(max_length=100, db_index=True)
    target_kind: str = DbField(max_length=16)
    target_id: str = DbField(max_length=128)
    enabled: bool = DbField(default=False)
    token_hash: str | None = DbField(default=None, max_length=128)
    permission: str = DbField(default="viewer", max_length=16)
    created_by_user_id: str = DbField(max_length=100)
    created_at: datetime = instant_field()
    updated_at: datetime = instant_field()

    class Meta:
        is_table: bool = True
        table_name: str = "document_links"
        indexes: list[OxydeIndex] = [
            OxydeIndex(["target_kind", "target_id"], unique=True),
            OxydeIndex(["token_hash"], unique=True, where="token_hash IS NOT NULL"),
        ]

    async def _current(self) -> Self:
        if self.enabled:
            try:
                _ = await current_workspace(self.company_id, delegated_at=self.updated_at)
            except PlatformAccessDeniedError:
                # The settings form must offer a new link rather than re-enable the old token.
                self.enabled = False
                self.token_hash = None
        return self

    @classmethod
    async def for_target(cls, target_kind: str, target_id: str) -> Self | None:
        link = await cls.objects.filter(target_kind=target_kind, target_id=target_id).get_or_none()
        return await link._current() if link else None

    @classmethod
    async def by_enabled_token(cls, token_hash: str) -> Self | None:
        link = await cls.objects.filter(token_hash=token_hash, enabled=True).get_or_none()
        if link and (await link._current()).enabled:
            return link
        return None

    @classmethod
    async def ensure(
        cls,
        *,
        company_id: str,
        target_kind: str,
        target_id: str,
        created_by_user_id: str,
    ) -> Self:
        existing = await cls.for_target(target_kind, target_id)
        if existing is not None:
            return existing
        now = utcnow()
        return await cls.objects.create(
            instance=cls(
                link_id=uuid.uuid4().hex,
                company_id=company_id,
                target_kind=target_kind,
                target_id=target_id,
                enabled=False,
                token_hash=None,
                permission="viewer",
                created_by_user_id=created_by_user_id,
                created_at=now,
                updated_at=now,
            )
        )

    @classmethod
    async def update_enabled_token_hash_and_permission(
        cls,
        link: Self,
        *,
        enabled: bool,
        token_hash: str | None,
        permission: str,
    ) -> Self:
        """Пишет enabled, token_hash и permission и обновляет updated_at. token_hash None снимает токен."""
        now = utcnow()
        if enabled:
            issued = link.updated_at if link.token_hash == token_hash else now
            _ = await current_workspace(link.company_id, delegated_at=issued)
        link.enabled = enabled
        link.token_hash = token_hash
        link.permission = permission
        link.updated_at = now
        _ = await link.save()
        return link
