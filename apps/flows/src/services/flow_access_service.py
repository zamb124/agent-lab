"""Flow / branch / tool access: OpenFGA tuple dual-write + list filters."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Protocol

from apps.flows.authz.tuples import (
    flow_branch_permission_tuples,
    flow_company_link,
    flow_owner_tuple,
    flow_permission_tuples,
    flow_platform_link,
    flow_ui_share_flow_link,
    flow_ui_share_owner_tuple,
    flow_ui_share_public_editor_tuple,
    flow_ui_share_public_viewer_tuple,
    tool_permission_tuples,
)
from apps.flows.src.models.flow_config import FlowConfig
from core.authz.company_sync import company_role_tuples
from core.authz.errors import AuthzDenied
from core.authz.group_sync import group_member_tuple
from core.authz.ids import parse_namespace_key
from core.authz.models import AuthzCheckItem, AuthzObject, AuthzSubject, AuthzTuple
from core.authz.service import AuthzService
from core.authz.types import AuthzObjectType, AuthzRelation
from core.context import require_active_company
from core.identity.embed_sessions import current_public_embed
from core.utils.time import utcnow


async def require_visible_flow(
    authz: AuthzService, *, flow_id: str, branch_id: str, user_id: str,
) -> FlowConfig | None:
    """Одна проверка графа и его ветки для входящего сообщения и передачи управления."""
    company_id = require_active_company().company_id
    scope = current_public_embed()
    contextual: list[AuthzTuple] = []
    if scope is not None:
        if (scope.flow_id != flow_id or scope.branch_id != branch_id or scope.visitor_id != user_id
                or scope.company_id != company_id or scope.expires_at <= utcnow()):
            raise AuthzDenied("Outside the published conversation")
        # Only these two Check calls see the guest. Keep the published flow's own ACL.
        contextual = company_role_tuples(company_id, user_id, ["guest"])
        contextual.append(group_member_tuple("guest", user_id, company_id=company_id))

    async def require_view(target: AuthzObject) -> None:
        await authz.require(
            AuthzSubject.user(user_id), AuthzRelation.CAN_VIEW, target, contextual_tuples=contextual or None,
        )

    await require_view(AuthzObject.flow(flow_id, company_id=company_id))
    config = await FlowConfig.current_for_flow(flow_id)
    if config is not None and config.execution_branch(branch_id) is not None:
        await require_view(AuthzObject.flow_branch(flow_id, branch_id, company_id=company_id))
    return config


class _ViewableIdsFilter(Protocol):
    async def __call__(
        self,
        object_ids: Sequence[str],
        *,
        user_id: str,
        company_id: str,
    ) -> list[str]: ...


def _object_ids_in_company(objects: Sequence[AuthzObject], company_id: str) -> list[str]:
    """Только object_key `{company}/{id}`. Битый ключ — AuthzConfigError (fail-closed)."""
    object_ids: list[str] = []
    for obj in objects:
        object_company_id, object_id = parse_namespace_key(obj.object_key)
        if object_company_id == company_id:
            object_ids.append(object_id)
    return object_ids


class FlowAccessService:
    def __init__(self, authz: AuthzService) -> None:
        self._authz: AuthzService = authz

    async def filter_viewable_flow_ids(
        self, object_ids: Sequence[str], *, user_id: str, company_id: str
    ) -> list[str]:
        return await self._filter_viewable_ids(
            object_ids,
            user_id=user_id,
            obj_factory=lambda object_id: AuthzObject.flow(
                object_id, company_id=company_id
            ),
        )

    async def _page_viewable_ids(
        self,
        object_ids: Sequence[str],
        *,
        user_id: str,
        company_id: str,
        offset: int,
        limit: int,
        filter_ids: _ViewableIdsFilter,
    ) -> list[str]:
        if not object_ids or limit <= 0:
            return []
        if offset < 0:
            raise ValueError("offset must be >= 0")
        needed = offset + limit
        viewable: list[str] = []
        pos = 0
        while pos < len(object_ids) and len(viewable) < needed:
            remaining = needed - len(viewable)
            window = object_ids[pos : pos + remaining]
            pos += len(window)
            allowed = await filter_ids(
                window, user_id=user_id, company_id=company_id
            )
            viewable.extend(allowed)
        return viewable[offset : offset + limit]

    async def page_viewable_flow_ids(
        self,
        flow_ids: Sequence[str],
        *,
        user_id: str,
        company_id: str,
        offset: int,
        limit: int,
    ) -> list[str]:
        """Viewable ids in catalog order for one OffsetPage.

        Walks ``flow_ids`` and ``batch_check``s windows until ``offset+limit``
        viewable ids (or the catalog ends). Does not Check the remainder of a
        large company catalog on every list request. Sole PDP remains OpenFGA
        Check (TTU ``admin from platform`` included); ListObjects is not used.
        """
        return await self._page_viewable_ids(
            flow_ids,
            user_id=user_id,
            company_id=company_id,
            offset=offset,
            limit=limit,
            filter_ids=self.filter_viewable_flow_ids,
        )

    async def page_viewable_tool_ids(
        self,
        tool_ids: Sequence[str],
        *,
        user_id: str,
        company_id: str,
        offset: int,
        limit: int,
    ) -> list[str]:
        """Как ``page_viewable_flow_ids``: catalog order, windowed OpenFGA Check, без ListObjects."""
        return await self._page_viewable_ids(
            tool_ids,
            user_id=user_id,
            company_id=company_id,
            offset=offset,
            limit=limit,
            filter_ids=self.filter_viewable_tool_ids,
        )

    async def filter_viewable_tool_ids(
        self, object_ids: Sequence[str], *, user_id: str, company_id: str
    ) -> list[str]:
        return await self._filter_viewable_ids(
            object_ids,
            user_id=user_id,
            obj_factory=lambda object_id: AuthzObject.tool(
                object_id, company_id=company_id
            ),
        )

    async def list_viewable_flow_ids(self, *, user_id: str, company_id: str) -> list[str]:
        objects = await self._authz.list_objects(
            AuthzSubject.user(user_id),
            AuthzRelation.CAN_VIEW,
            AuthzObjectType.FLOW,
        )
        return _object_ids_in_company(objects, company_id)

    async def list_viewable_tool_ids(self, *, user_id: str, company_id: str) -> list[str]:
        objects = await self._authz.list_objects(
            AuthzSubject.user(user_id),
            AuthzRelation.CAN_VIEW,
            AuthzObjectType.TOOL,
        )
        return _object_ids_in_company(objects, company_id)

    async def _filter_viewable_ids(
        self,
        object_ids: Sequence[str],
        *,
        user_id: str,
        obj_factory: Callable[[str], AuthzObject],
    ) -> list[str]:
        if not object_ids:
            return []
        allowed = await self._authz.batch_check(
            [
                AuthzCheckItem(
                    subject=AuthzSubject.user(user_id),
                    relation=AuthzRelation.CAN_VIEW,
                    obj=obj_factory(object_id),
                    correlation_id=object_id,
                )
                for object_id in object_ids
            ]
        )
        return [
            object_id
            for object_id, ok in zip(object_ids, allowed, strict=True)
            if ok
        ]

    async def sync_flow_saved(
        self,
        config: FlowConfig,
        *,
        company_id: str,
        owner_user_id: str | None,
    ) -> None:
        flow_id = config.flow_id
        existing = await self._authz.list_tuples(
            AuthzObject.flow(flow_id, company_id=company_id)
        )
        if owner_user_id is None:
            owners = [item for item in existing if item.relation == AuthzRelation.OWNER]
            if not owners:
                raise ValueError(f"Cannot reload flow {flow_id!r} without a registered owner")
        else:
            owners = [flow_owner_tuple(flow_id, owner_user_id, company_id=company_id)]
        writes: list[AuthzTuple] = [
            flow_company_link(flow_id, company_id),
            flow_platform_link(flow_id, company_id=company_id),
            *owners,
            *flow_permission_tuples(
                flow_id=flow_id,
                company_id=company_id,
                permission=config.permission,
            ),
        ]
        desired_set = frozenset(writes)
        existing_set = frozenset(existing)
        await self._authz.write_and_delete(
            list(desired_set - existing_set),
            list(existing_set - desired_set),
        )
        branch_writes: list[AuthzTuple] = []
        branch_deletes: list[AuthzTuple] = []
        for branch_id, branch in config.branches.items():
            branch_obj = AuthzObject.flow_branch(
                flow_id, branch_id, company_id=company_id
            )
            branch_existing = await self._authz.list_tuples(branch_obj)
            branch_desired = flow_branch_permission_tuples(
                flow_id, branch_id, company_id, branch.permission,
            )
            branch_desired_set = frozenset(branch_desired)
            branch_existing_set = frozenset(branch_existing)
            branch_writes.extend(branch_desired_set - branch_existing_set)
            branch_deletes.extend(branch_existing_set - branch_desired_set)
        if branch_writes or branch_deletes:
            await self._authz.write_and_delete(branch_writes, branch_deletes)

    async def sync_flow_deleted(
        self, flow_id: str, *, company_id: str, branch_ids: Sequence[str]
    ) -> None:
        deletes = await self._authz.list_tuples(
            AuthzObject.flow(flow_id, company_id=company_id)
        )
        for branch_id in branch_ids:
            deletes.extend(
                await self._authz.list_tuples(
                    AuthzObject.flow_branch(flow_id, branch_id, company_id=company_id)
                )
            )
        if deletes:
            await self._authz.delete(deletes)

    async def sync_branch_deleted(
        self, flow_id: str, branch_id: str, *, company_id: str
    ) -> None:
        deletes = await self._authz.list_tuples(
            AuthzObject.flow_branch(flow_id, branch_id, company_id=company_id)
        )
        if deletes:
            await self._authz.delete(deletes)

    async def sync_tool_saved(
        self,
        tool_id: str,
        *,
        company_id: str,
        permission: Sequence[str],
    ) -> None:
        existing = await self._authz.list_tuples(
            AuthzObject.tool(tool_id, company_id=company_id)
        )
        desired_set = frozenset(tool_permission_tuples(tool_id, company_id, permission))
        existing_set = frozenset(existing)
        writes = list(desired_set - existing_set)
        deletes = list(existing_set - desired_set)
        await self._authz.write_and_delete(writes, deletes)

    async def sync_tool_deleted(self, tool_id: str, *, company_id: str) -> None:
        deletes = await self._authz.list_tuples(
            AuthzObject.tool(tool_id, company_id=company_id)
        )
        if deletes:
            await self._authz.delete(deletes)

    async def sync_share_created(
        self,
        *,
        share_grant_id: str,
        flow_id: str,
        company_id: str,
        owner_user_id: str,
        permission: str,
    ) -> None:
        writes: list[AuthzTuple] = [
            flow_ui_share_flow_link(share_grant_id, flow_id, company_id=company_id),
            flow_ui_share_owner_tuple(share_grant_id, owner_user_id),
        ]
        if permission == "editor":
            writes.append(flow_ui_share_public_editor_tuple(share_grant_id))
        elif permission == "viewer":
            writes.append(flow_ui_share_public_viewer_tuple(share_grant_id))
        else:
            raise ValueError(f"unsupported flow_ui_share permission: {permission}")
        await self._authz.write(writes)

    async def sync_share_revoked(self, share_grant_id: str) -> None:
        deletes = await self._authz.list_tuples(AuthzObject.flow_ui_share(share_grant_id))
        if deletes:
            await self._authz.delete(deletes)
