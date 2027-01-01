"""Бизнес-функции worktracker: один `op_*` на verb для REST и WS RPC."""

from __future__ import annotations

from typing import Never

from pydantic import Field

from apps.worktracker.di import Di
from core.authz.errors import AuthzDenied
from core.authz.models import AuthzObject
from core.authz.types import AuthzRelation
from core.context import require_active_company
from core.context.command import protect_command_reply
from core.events.contract import DeliveryRequirement
from core.mail.models import INBOX_FOLDER, MailboxBinding, MailboxBindingKind, StoredMailMessage
from core.models import StrictBaseModel
from core.models.identity_models import SYSTEM_COMPANY_ID, User
from core.pagination import OffsetPage
from core.websocket import (
    WsCommandError,
    raise_conflict,
    raise_forbidden,
    raise_invalid,
    raise_not_found,
)
from core.worktracker.events import operator_requirement, queue_view_requirement
from core.worktracker.models import (
    Board,
    MailThreadLink,
    QueueAssignment,
    SystemActor,
    UserActor,
    WorkItem,
    WorkItemComment,
    WorkItemCommentRole,
    WorkItemResolution,
    WorkQueue,
    WorkQueueMember,
    build_interaction_policy,
)
from core.worktracker.models.work_item import WorkItemFilters, WorkItemNotFound
from core.worktracker.requests import (
    BoardCreateRequest,
    BoardUpdateRequest,
    WorkItemAssignRequest,
    WorkItemCancelRequest,
    WorkItemCommentRequest,
    WorkItemCommentsList,
    WorkItemCompleteRequest,
    WorkItemCreateRequest,
    WorkItemListRequest,
    WorkItemMoveRequest,
    WorkItemUpdateRequest,
    WorkQueueCreateRequest,
    WorkQueueMemberAddRequest,
    WorkQueueMemberRemoveRequest,
    WorkQueueMembersList,
    WorkQueueUpdateRequest,
)
from core.worktracker.service import (
    WorkItemClaimConflict,
    WorkItemCompletion,
    WorkItemMineSummary,
    WorkItemTitleConflict,
    WorkQueueNotFound,
)


class RegisterMailPayload(StrictBaseModel):
    mailbox_binding_id: str = Field(min_length=1, max_length=255)
    uid: int = Field(ge=1)


class MailWorkItemAddress(StrictBaseModel):
    work_item_id: str
    mailbox_binding_id: str
    uid: int


class WorkItemsMineSummaryPayload(StrictBaseModel):
    pass


class WorkItemIdPayload(StrictBaseModel):
    work_item_id: str = Field(min_length=1)


class WorkItemUpdatePayload(WorkItemUpdateRequest):
    expected_title: str | None = None
    work_item_id: str = Field(min_length=1)


class WorkItemAssignPayload(WorkItemAssignRequest):
    work_item_id: str = Field(min_length=1)


class WorkItemMovePayload(WorkItemMoveRequest):
    work_item_id: str = Field(min_length=1)


class WorkItemCommentPayload(WorkItemCommentRequest):
    work_item_id: str = Field(min_length=1)


class WorkItemCancelPayload(WorkItemCancelRequest):
    work_item_id: str = Field(min_length=1)


class WorkItemCompletePayload(WorkItemCompleteRequest):
    work_item_id: str = Field(min_length=1)


class BoardsListPayload(StrictBaseModel):
    namespace: str | None = None
    limit: int = Field(default=200, ge=1, le=1000)
    offset: int = Field(default=0, ge=0)


class BoardIdPayload(StrictBaseModel):
    board_id: str = Field(min_length=1)


class BoardUpdatePayload(BoardUpdateRequest):
    board_id: str = Field(min_length=1)


class WorkQueuesListPayload(StrictBaseModel):
    limit: int = Field(default=200, ge=1, le=1000)
    offset: int = Field(default=0, ge=0)


class WorkQueueIdPayload(StrictBaseModel):
    work_queue_id: str = Field(min_length=1)


class WorkQueueUpdatePayload(WorkQueueUpdateRequest):
    work_queue_id: str = Field(min_length=1)


class WorkQueueMemberAddPayload(WorkQueueMemberAddRequest):
    work_queue_id: str = Field(min_length=1)


class WorkQueueMemberRemovePayload(WorkQueueMemberRemoveRequest):
    work_queue_id: str = Field(min_length=1)


def _company_id() -> str:
    return require_active_company().company_id


def _actor(user: User) -> UserActor:
    return UserActor(user_id=user.user_id)


async def _with_policy(
    di: Di,
    item: WorkItem,
    user: User,
) -> WorkItem:
    authorized = await di.work_item_service.operator_authorized(item, user.user_id)
    policy = build_interaction_policy(item, operator_authorized=authorized)
    return item.model_copy(update={"interaction_policy": policy})


async def op_work_items_list(
    payload: WorkItemListRequest,
    *,
    user: User,
    di: Di,
) -> OffsetPage[WorkItem]:
    company_id = _company_id()
    operators = set(await di.work_item_service.operator_queue_ids(user.user_id))
    if payload.work_queue_id is not None:
        operators.intersection_update([payload.work_queue_id])
    if payload.work_queue_ids is not None:
        operators.intersection_update(payload.work_queue_ids)
    filters = WorkItemFilters(
        operator_queue_ids=sorted(operators),
        before_work_item_id=payload.before_work_item_id,
        work_item_id=payload.work_item_id,
        board_id=payload.board_id,
        namespace=payload.namespace,
        kind=payload.kind,
        state=payload.state,
        work_queue_id=payload.work_queue_id,
        creator_user_id=user.user_id if payload.created_by_me else None,
        assignee_user_id=payload.assignee_user_id,
        assignee_flow_id=payload.assignee_flow_id,
        exclude_terminal=payload.exclude_terminal,
        queue_unclaimed_only=payload.queue_unclaimed_only,
        response_filter=payload.response_filter,
        work_queue_ids=payload.work_queue_ids,
    )
    page = await WorkItem.list_page_by_created_desc(
        company_id, **filters, limit=payload.limit, offset=payload.offset,
    )
    # total включает задачи за пределами окна, даже при пустой странице.
    if page.total == len(page.items):
        operators = {
            item.assignment.work_queue_id for item in page.items
            if item.queue_only and isinstance(item.assignment, QueueAssignment)
        }
    protect_command_reply(*(operator_requirement(queue_id) for queue_id in sorted(operators)))
    return page


async def op_work_items_mine_summary(
    payload: WorkItemsMineSummaryPayload,
    *,
    user: User,
    di: Di,
) -> WorkItemMineSummary:
    _ = payload
    return await di.work_item_service.mine_summary(_company_id(), user.user_id)


async def op_work_items_get(
    payload: WorkItemIdPayload,
    *,
    user: User,
    di: Di,
) -> WorkItem:
    try:
        item = await di.work_item_service.require_visible(_company_id(), payload.work_item_id, user.user_id)
    except ValueError as exc:
        raise_not_found(exc)
    return await _with_policy(di, item, user)


async def _require_role_mailbox(di: Di, user: User, binding_id: str) -> None:
    binding = await MailboxBinding.by_mailbox_binding_id(SYSTEM_COMPANY_ID, binding_id)
    if (
        binding is None or binding.kind != MailboxBindingKind.ROLE
        or not await di.authz_service.can_view(AuthzObject.mailbox_binding(binding_id), user_id=user.user_id)
    ):
        raise_forbidden(PermissionError("No access to role mailbox"))
    protect_command_reply(DeliveryRequirement(obj=AuthzObject.mailbox_binding(binding_id), relation=AuthzRelation.CAN_VIEW))


async def op_work_items_register_mail(payload: RegisterMailPayload, *, user: User, di: Di) -> MailWorkItemAddress:
    """Только явный выбор оператора. Письмо и вложения остаются в Почте."""
    if _company_id() != SYSTEM_COMPANY_ID:
        raise_forbidden(PermissionError("Support operators only"))
    await _require_role_mailbox(di, user, payload.mailbox_binding_id)
    queue = await di.work_item_service.ensure_support_queue()
    if queue.work_queue_id not in await di.work_item_service.operator_queue_ids(user.user_id):
        raise_forbidden(PermissionError("Support operators only"))
    protect_command_reply(operator_requirement(queue.work_queue_id))
    message = await StoredMailMessage.by_binding_folder_uid(
        payload.mailbox_binding_id, folder=INBOX_FOLDER, uid=payload.uid,
    )
    if message is None or message.company_id != SYSTEM_COMPANY_ID or message.draft:
        raise_not_found(ValueError("Mail unavailable"))
    try:
        key = message.thread_key()
    except ValueError as exc:
        raise_invalid(exc)
    source = MailThreadLink(mailbox_binding_id=payload.mailbox_binding_id, thread_key=key)
    item = await di.work_item_service.create(
        company_id=SYSTEM_COMPANY_ID, created_by=SystemActor(), title=f"Mail · {key[:8]}",
        source=source, assignment=QueueAssignment(work_queue_id=queue.work_queue_id),
    )
    return MailWorkItemAddress(
        work_item_id=item.work_item_id, mailbox_binding_id=payload.mailbox_binding_id, uid=message.uid,
    )


async def op_work_items_resolve_mail(payload: WorkItemIdPayload, *, user: User, di: Di) -> MailWorkItemAddress:
    if _company_id() != SYSTEM_COMPANY_ID:
        raise_forbidden(PermissionError("Support operators only"))
    try:
        item = await di.work_item_service.require_visible(SYSTEM_COMPANY_ID, payload.work_item_id, user.user_id)
    except ValueError as exc:
        raise_not_found(exc)
    if not item.queue_only or not item.links or not isinstance(item.links[0], MailThreadLink):
        raise_not_found(ValueError("Mail unavailable"))
    source = item.links[0]
    await _require_role_mailbox(di, user, source.mailbox_binding_id)
    uid = await StoredMailMessage.first_incoming_by_uid_desc(
        SYSTEM_COMPANY_ID, source.mailbox_binding_id, source.thread_key,
    )
    if uid is None:
        raise_not_found(ValueError("Mail unavailable"))
    return MailWorkItemAddress(work_item_id=item.work_item_id, mailbox_binding_id=source.mailbox_binding_id, uid=uid)


async def op_work_items_create(
    payload: WorkItemCreateRequest,
    *,
    user: User,
    di: Di,
    manual: bool = False,
) -> WorkItem:
    create = (
        di.work_item_service.create_manual_task
        if manual or payload.assignment is None
        else di.work_item_service.create
    )
    return await create(
        company_id=_company_id(),
        title=payload.title,
        created_by=_actor(user),
        description=payload.description,
        kind=payload.kind,
        namespace=payload.namespace,
        board_id=payload.board_id,
        board_column_id=payload.board_column_id,
        priority=payload.priority,
        due_date=payload.due_date,
        labels=payload.labels,
        assignment=payload.assignment,
        blocking=payload.blocking,
        links=payload.links,
        variables=payload.variables,
        attachments=payload.attachments,
    )


async def op_work_items_update(
    payload: WorkItemUpdatePayload,
    *,
    user: User,
    di: Di,
) -> WorkItem:
    try:
        return await di.work_item_service.update(
            actor_user_id=user.user_id,
            company_id=_company_id(),
            work_item_id=payload.work_item_id,
            title=payload.title,
            expected_title=payload.expected_title,
            description=payload.description,
            priority=payload.priority,
            due_date=payload.due_date,
            labels=payload.labels,
            links=payload.links,
            variables=payload.variables,
            attachments=payload.attachments,
        )
    except WorkItemTitleConflict as exc:
        raise_conflict(exc)
    except ValueError as exc:
        raise_not_found(exc)


def _raise_transition_error(exc: ValueError) -> Never:
    if isinstance(exc, WorkItemNotFound):
        raise_not_found(exc)
    raise_invalid(exc)


async def op_work_items_assign(
    payload: WorkItemAssignPayload,
    *,
    user: User,
    di: Di,
) -> WorkItem:
    try:
        return await di.work_item_service.reassign(
            actor_user_id=user.user_id,
            company_id=_company_id(),
            work_item_id=payload.work_item_id,
            assignment=payload.assignment,
        )
    except ValueError as exc:
        _raise_transition_error(exc)


async def op_work_items_move(
    payload: WorkItemMovePayload,
    *,
    user: User,
    di: Di,
) -> WorkItem:
    try:
        return await di.work_item_service.move(
            actor_user_id=user.user_id,
            company_id=_company_id(),
            work_item_id=payload.work_item_id,
            board_column_id=payload.board_column_id,
            state=payload.state,
        )
    except ValueError as exc:
        _raise_transition_error(exc)


async def op_work_items_claim(
    payload: WorkItemIdPayload,
    *,
    user: User,
    di: Di,
) -> WorkItem:
    try:
        item = await di.work_item_service.claim(
            company_id=_company_id(),
            work_item_id=payload.work_item_id,
            user_id=user.user_id,
        )
    except WorkItemClaimConflict as exc:
        raise_conflict(exc, error_code="conflict", error_params={
            "work_item_id": exc.work_item_id, "claimed_by_user_id": exc.claimed_by_user_id,
            "updated_at": exc.updated_at, "can_open": True, "can_refresh": True,
        })
    except PermissionError as exc:
        raise_forbidden(exc)
    except ValueError as exc:
        _raise_transition_error(exc)
    return await _with_policy(di, item, user)


async def op_work_items_comment(
    payload: WorkItemCommentPayload,
    *,
    user: User,
    di: Di,
    role: WorkItemCommentRole = WorkItemCommentRole.OPERATOR,
) -> WorkItemComment:
    try:
        return await di.work_item_service.add_comment(
            company_id=_company_id(),
            work_item_id=payload.work_item_id,
            author=_actor(user),
            role=role,
            text=payload.text,
            files=payload.files,
        )
    except ValueError as exc:
        raise_not_found(exc)


async def op_work_items_comments_list(
    payload: WorkItemIdPayload,
    *,
    user: User,
    di: Di,
) -> WorkItemCommentsList:
    try:
        _ = await di.work_item_service.require_comment_access(_company_id(), payload.work_item_id, user.user_id)
    except ValueError as exc:
        raise_not_found(exc)
    items = await WorkItemComment.list_for_work_item_by_created_at_asc(_company_id(), payload.work_item_id)
    return WorkItemCommentsList(items=items)


async def op_work_items_complete(
    payload: WorkItemCompletePayload,
    *,
    user: User,
    di: Di,
) -> WorkItem:
    completion = await complete_work_item(payload, user=user, di=di)
    return await _with_policy(di, completion.work_item, user)


async def complete_work_item(
    payload: WorkItemCompletePayload,
    *,
    user: User,
    di: Di,
) -> WorkItemCompletion:
    resolution = WorkItemResolution(
        resolution_id=payload.resolution_id,
        text=payload.resolution_text,
        files=payload.resolution_files,
        resolved_by=_actor(user),
    )
    try:
        completion = await di.work_item_service.complete(
            actor_user_id=user.user_id,
            company_id=_company_id(),
            work_item_id=payload.work_item_id,
            resolution=resolution,
            terminal_state=payload.terminal_state,
            expected_activity_at=payload.expected_activity_at,
        )
    except ValueError as exc:
        _raise_transition_error(exc)
    return completion


async def op_work_items_cancel(
    payload: WorkItemCancelPayload,
    *,
    user: User,
    di: Di,
) -> WorkItem:
    completion = await cancel_work_item(payload, user=user, di=di)
    return await _with_policy(di, completion.work_item, user)


async def cancel_work_item(
    payload: WorkItemCancelPayload,
    *,
    user: User,
    di: Di,
) -> WorkItemCompletion:
    try:
        completion = await di.work_item_service.cancel(
            expected_activity_at=payload.expected_activity_at,
            actor_user_id=user.user_id,
            company_id=_company_id(),
            work_item_id=payload.work_item_id,
        )
    except ValueError as exc:
        _raise_transition_error(exc)
    return completion


async def op_boards_list(
    payload: BoardsListPayload,
    *,
    user: User,
    di: Di,
) -> OffsetPage[Board]:
    _ = user
    items = await di.work_item_service.list_boards(
        _company_id(), namespace=payload.namespace
    )
    total = len(items)
    page_items = items[payload.offset : payload.offset + payload.limit]
    return OffsetPage[Board](
        items=page_items, total=total, limit=payload.limit, offset=payload.offset
    )


async def op_boards_get(
    payload: BoardIdPayload,
    *,
    user: User,
    di: Di,
) -> Board:
    _ = user, di
    try:
        return await Board.require_in_company(_company_id(), payload.board_id)
    except ValueError as exc:
        raise_not_found(exc)


async def op_boards_create(
    payload: BoardCreateRequest,
    *,
    user: User,
    di: Di,
) -> Board:
    _ = user
    return await di.work_item_service.create_board(
        company_id=_company_id(),
        name=payload.name,
        columns=payload.columns,
        namespace=payload.namespace,
        board_key=payload.board_key,
    )


async def op_boards_update(
    payload: BoardUpdatePayload,
    *,
    user: User,
    di: Di,
) -> Board:
    _ = user
    try:
        return await di.work_item_service.update_board(
            company_id=_company_id(),
            board_id=payload.board_id,
            name=payload.name,
            columns=payload.columns,
        )
    except ValueError as exc:
        raise_not_found(exc)


async def op_work_queues_list(
    payload: WorkQueuesListPayload,
    *,
    user: User,
    di: Di,
) -> OffsetPage[WorkQueue]:
    items = await di.work_item_service.list_queues(
        _company_id(), user_id=user.user_id
    )
    protect_command_reply(*(queue_view_requirement(queue.work_queue_id) for queue in items))
    total = len(items)
    page_items = items[payload.offset : payload.offset + payload.limit]
    return OffsetPage[WorkQueue](
        items=page_items, total=total, limit=payload.limit, offset=payload.offset
    )


async def op_work_queues_create(
    payload: WorkQueueCreateRequest,
    *,
    user: User,
    di: Di,
) -> WorkQueue:
    try:
        queue = await di.work_item_service.create_queue(
            company_id=_company_id(),
            name=payload.name,
            slug=payload.slug,
            description=payload.description,
            creator=_actor(user),
        )
    except ValueError as exc:
        raise_conflict(exc)
    protect_command_reply(queue_view_requirement(queue.work_queue_id))
    return queue


async def op_work_queues_update(
    payload: WorkQueueUpdatePayload,
    *,
    user: User,
    di: Di,
) -> WorkQueue:
    try:
        queue = await di.work_item_service.update_queue(
            company_id=_company_id(),
            work_queue_id=payload.work_queue_id,
            response_policy=payload.response_policy,
            name=payload.name,
            description=payload.description,
            actor_user_id=user.user_id,
        )
    except AuthzDenied as exc:
        raise_forbidden(exc)
    except ValueError as exc:
        raise_not_found(exc)
    protect_command_reply(queue_view_requirement(queue.work_queue_id))
    return queue


async def op_work_queues_delete(
    payload: WorkQueueIdPayload,
    *,
    user: User,
    di: Di,
) -> None:
    try:
        await di.work_item_service.delete_queue(
            company_id=_company_id(),
            work_queue_id=payload.work_queue_id,
            actor_user_id=user.user_id,
        )
    except AuthzDenied as exc:
        raise_forbidden(exc)
    except ValueError as exc:
        raise_not_found(exc)


async def op_work_queues_members_list(
    payload: WorkQueueIdPayload,
    *,
    user: User,
    di: Di,
) -> WorkQueueMembersList:
    try:
        await di.authz_service.require_can_view(
            AuthzObject.work_queue(payload.work_queue_id), user_id=user.user_id
        )
        items = await di.work_item_service.list_queue_members(_company_id(), payload.work_queue_id)
    except AuthzDenied as exc:
        raise_forbidden(exc)
    except WorkQueueNotFound as exc:
        raise_not_found(exc)
    protect_command_reply(queue_view_requirement(payload.work_queue_id))
    return WorkQueueMembersList(items=items)


async def op_work_queues_member_add(
    payload: WorkQueueMemberAddPayload,
    *,
    user: User,
    di: Di,
) -> WorkQueueMember:
    try:
        member = await di.work_item_service.add_queue_member(
            company_id=_company_id(),
            work_queue_id=payload.work_queue_id,
            member=payload.member,
            role=payload.role,
            actor_user_id=user.user_id,
        )
    except AuthzDenied as exc:
        raise_forbidden(exc)
    except WorkQueueNotFound as exc:
        raise_not_found(exc)
    except ValueError as exc:
        raise_invalid(exc)
    protect_command_reply(queue_view_requirement(payload.work_queue_id))
    return member


async def op_work_queues_member_remove(
    payload: WorkQueueMemberRemovePayload,
    *,
    user: User,
    di: Di,
) -> None:
    try:
        removed = await di.work_item_service.remove_queue_member(
            company_id=_company_id(),
            work_queue_id=payload.work_queue_id,
            member=payload.member,
            actor_user_id=user.user_id,
        )
    except AuthzDenied as exc:
        raise_forbidden(exc)
    except WorkQueueNotFound as exc:
        raise_not_found(exc)
    except ValueError as exc:
        raise_invalid(exc)
    if not removed:
        raise WsCommandError("not_found", "Queue member not found", error_code='not_found')
