"""Sync channel access: OpenFGA sole PDP."""

from __future__ import annotations

from apps.sync.authz.tuples import (
    sync_channel_company_link,
    sync_channel_company_member_tuple,
    sync_channel_member_tuple,
)
from apps.sync.models.channels import ChannelMemberRole
from core.authz.models import AuthzObject, AuthzSubject, AuthzTuple
from core.authz.service import AuthzService
from core.authz.types import AuthzRelation, AuthzSubjectKind

_CHANNEL_MEMBER_RELATIONS: tuple[AuthzRelation, ...] = (
    AuthzRelation.OWNER,
    AuthzRelation.ADMIN,
    AuthzRelation.MEMBER,
)


def _role_relation(role: ChannelMemberRole) -> AuthzRelation:
    if role == "owner":
        return AuthzRelation.OWNER
    if role == "admin":
        return AuthzRelation.ADMIN
    return AuthzRelation.MEMBER


def _relation_role(relation: AuthzRelation) -> ChannelMemberRole:
    if relation is AuthzRelation.OWNER:
        return "owner"
    if relation is AuthzRelation.ADMIN:
        return "admin"
    if relation is AuthzRelation.MEMBER:
        return "member"
    raise ValueError(f"unsupported sync channel relation: {relation}")


class SyncChannelAccessService:
    def __init__(self, authz: AuthzService) -> None:
        self._authz: AuthzService = authz

    def _obj(self, channel_id: str) -> AuthzObject:
        return AuthzObject.sync_channel(channel_id)

    async def sync_channel_created(
        self,
        channel_id: str,
        *,
        company_id: str,
        owner_user_id: str,
        member_user_ids: list[str],
    ) -> None:
        writes: list[AuthzTuple] = [
            sync_channel_company_link(channel_id, company_id),
            sync_channel_member_tuple(channel_id, owner_user_id, AuthzRelation.OWNER),
        ]
        for user_id in member_user_ids:
            if user_id == owner_user_id:
                continue
            writes.append(sync_channel_member_tuple(channel_id, user_id, AuthzRelation.MEMBER))
        await self._authz.write(writes)

    async def set_member(
        self,
        channel_id: str,
        *,
        user_id: str,
        relation: ChannelMemberRole,
    ) -> None:
        target = _role_relation(relation)
        deletes = [
            sync_channel_member_tuple(channel_id, user_id, item)
            for item in _CHANNEL_MEMBER_RELATIONS
            if item is not target
        ]
        write = sync_channel_member_tuple(channel_id, user_id, target)
        await self._authz.write_and_delete([write], deletes)

    async def remove_member(self, channel_id: str, *, user_id: str) -> None:
        deletes = [
            sync_channel_member_tuple(channel_id, user_id, item)
            for item in _CHANNEL_MEMBER_RELATIONS
        ]
        await self._authz.delete(deletes)

    async def sync_channel_deleted(self, channel_id: str) -> None:
        deletes = await self._authz.list_tuples(self._obj(channel_id))
        if deletes:
            await self._authz.delete(deletes)

    async def list_member_rows_by_user_id_asc(
        self, channel_id: str
    ) -> list[tuple[str, ChannelMemberRole]]:
        items: list[tuple[str, ChannelMemberRole]] = []
        for relation in _CHANNEL_MEMBER_RELATIONS:
            tuples = await self._authz.list_tuples(self._obj(channel_id), relation=relation)
            for item in tuples:
                if item.subject.kind is not AuthzSubjectKind.USER:
                    continue
                items.append((item.subject.value, _relation_role(relation)))
        items.sort(key=lambda row: row[0])
        return items

    async def support_access_changes(
        self, channel_id: str, *, company_id: str, audience: list[str],
        requester: str | None, queue_id: str | None,
    ) -> tuple[list[AuthzTuple], list[AuthzTuple]]:
        """Один расчёт ожидаемых прав для сверки и записи."""
        current = await self._authz.list_tuples(self._obj(channel_id))
        expected = [sync_channel_company_link(channel_id, company_id)]
        expected.extend(sync_channel_company_member_tuple(channel_id, cid) for cid in audience)
        if requester is not None:
            if audience or not queue_id:
                raise ValueError("A private channel requires a queue and no company grants")
            expected.extend([
                AuthzTuple(AuthzSubject.user(requester), AuthzRelation.REQUESTER, self._obj(channel_id)),
                AuthzTuple(
                    AuthzSubject.object_ref(AuthzObject.work_queue(queue_id)),
                    AuthzRelation.SUPPORT_QUEUE, self._obj(channel_id),
                ),
            ])
        writes = [item for item in expected if item not in current]
        deletes = [item for item in current if item not in expected]
        return writes, deletes

    async def reconcile_support_access(
        self, channel_id: str, *, company_id: str, audience: list[str],
        requester: str | None, queue_id: str | None,
    ) -> None:
        writes, deletes = await self.support_access_changes(
            channel_id, company_id=company_id, audience=audience, requester=requester, queue_id=queue_id,
        )
        if writes or deletes:
            await self._authz.write_and_delete(writes, deletes)

    async def set_company_grant(self, channel_id: str, *, company_id: str) -> None:
        await self._authz.write([sync_channel_company_member_tuple(channel_id, company_id)])

    async def remove_company_grant(self, channel_id: str, *, company_id: str) -> None:
        await self._authz.delete([sync_channel_company_member_tuple(channel_id, company_id)])

    async def list_company_grant_ids(self, channel_id: str) -> list[str]:
        company_ids: list[str] = []
        tuples = await self._authz.list_tuples(self._obj(channel_id), relation=AuthzRelation.MEMBER)
        for item in tuples:
            if item.subject.kind is AuthzSubjectKind.COMPANY_MEMBER:
                company_ids.append(item.subject.value)
        return sorted(company_ids)

    async def can_view(self, channel_id: str, *, user_id: str) -> bool:
        return await self._authz.can_view(self._obj(channel_id), user_id=user_id)

    async def can_admin(self, channel_id: str, *, user_id: str) -> bool:
        return await self._authz.can_admin(self._obj(channel_id), user_id=user_id)

    async def is_company_member(self, company_id: str, user_id: str) -> bool:
        return await self._authz.check(
            AuthzSubject.user(user_id), AuthzRelation.MEMBER, AuthzObject.company(company_id),
        )

    async def list_member_user_ids(self, channel_id: str) -> list[str]:
        """Адресаты берутся из вычисляемого права, включая текущий состав очереди."""
        subjects = await self._authz.list_users(self._obj(channel_id), AuthzRelation.CAN_VIEW)
        return sorted({s.value for s in subjects if s.kind is AuthzSubjectKind.USER})
