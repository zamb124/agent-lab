"""Управляемый канал компании. Права выдаются только через членство в FGA."""

from __future__ import annotations

from oxyde import atomic

from apps.sync.models.channel import SyncChannel
from apps.sync.models.channel_company_grant import SyncChannelCompanyGrant
from apps.sync.services.sync_channel_access_service import SyncChannelAccessService
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.worktracker.models import WorkQueue


class SupportChannelService:
    def __init__(self, channel_access: SyncChannelAccessService) -> None:
        self._channel_access: SyncChannelAccessService = channel_access

    @staticmethod
    def _audience(company_id: str, private: bool) -> list[str]:
        return [] if private else sorted({company_id, SYSTEM_COMPANY_ID})

    async def audit(self, company_id: str) -> list[str]:
        """Сверка без записи даже для отсутствующего канала. Не возвращает тексты переписки."""
        return await self._inspect(company_id, await SyncChannel.list_support_by_channel_id_asc(company_id))

    async def _inspect(self, company_id: str, channels: list[SyncChannel]) -> list[str]:
        issues: list[str] = []
        seen: set[str | None] = set()
        for row in channels:
            requester = row.support_requester_id
            if requester in seen:
                issues.append("duplicate")
            seen.add(requester)
            audience = self._audience(company_id, requester is not None)
            grants = await SyncChannelCompanyGrant.list_company_ids_for_channel_asc(row.channel_id)
            if set(grants) != set(audience):
                issues.append("grants")
            additions, removals = await self._channel_access.support_access_changes(
                row.channel_id, company_id=company_id, audience=audience, requester=requester,
                queue_id=WorkQueue.SUPPORT_ID if requester is not None else None,
            )
            if additions:
                issues.append("missing_access")
            if removals:
                issues.append("extra_access")
        if None not in seen:
            issues.append("missing_shared")
        return issues

    async def reconcile_company(
        self, company_id: str, *, creator_id: str | None, dry_run: bool,
    ) -> list[str]:
        """Only creation needs a creator. Repair preserves original attribution and audience."""
        rows = await SyncChannel.list_support_by_channel_id_asc(company_id)
        issues = await self._inspect(company_id, rows)
        missing = "missing_shared" in issues
        if missing and not creator_id:
            issues.append("missing_creator")
        if dry_run:
            return issues
        if "duplicate" in issues or (missing and not creator_id):
            raise ValueError(f"Check support conflicts for {company_id}")
        if missing and creator_id:
            _ = await self.ensure_support_channel(company_id, created_by_user_id=creator_id)
        for row in rows:
            requester = row.support_requester_id
            _ = await self.ensure_support_channel(
                company_id, created_by_user_id=row.created_by_user_id if requester is None else requester,
                private_queue_id=WorkQueue.SUPPORT_ID if requester is not None else None,
            )
        if await self.audit(company_id):
            raise ValueError(f"Support rights differ after reconciliation for {company_id}")
        return issues

    async def ensure_support_channel(
        self, company_id: str, *, created_by_user_id: str, private_queue_id: str | None = None
    ) -> SyncChannel:
        """Первый вход, init и backfill используют один путь.

        При сбое FGA транзакция откатывает зеркало. Повторный запуск
        сверяет фактические права, в том числе у ранее созданных каналов.
        """
        private = private_queue_id is not None
        audience = self._audience(company_id, private)
        async with atomic(using="sync"):
            channel = await SyncChannel.ensure_support(
                company_id, created_by_user_id=created_by_user_id, private=private
            )
            channel_id = channel.channel_id
            current = await SyncChannelCompanyGrant.list_company_ids_for_channel_asc(channel_id)
            for cid in audience:
                if cid not in current:
                    await SyncChannelCompanyGrant.ensure_grant(
                        channel_id, cid, created_by_user_id=created_by_user_id
                    )
            for cid in current:
                if cid not in audience:
                    _ = await SyncChannelCompanyGrant.delete_grant(channel_id, company_id=cid)
            await self._channel_access.reconcile_support_access(
                channel_id, company_id=company_id, audience=audience,
                requester=channel.support_requester_id, queue_id=private_queue_id,
            )
            return channel
