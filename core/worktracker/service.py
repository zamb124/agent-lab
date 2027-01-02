"""
WorkItemService — чистая стейт-машина и валидация гибкого ядра задач.

Сервис нейтрален: репозиторий + правила переходов + публикация событий на
шину `platform:events`. Назначение задачи — first-class и сменяемое
(`reassign`) для любого `kind`; HITL отличается `blocking=True` и binding
в `hooks` (resume читает consumer group `flows` по `worktracker/work_item/completed`).
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime

from oxyde import atomic
from oxyde.exceptions import IntegrityError
from pydantic import Field

from core.authz.models import AuthzObject, AuthzSubject
from core.authz.service import AuthzService
from core.authz.types import AuthzObjectType, AuthzRelation, AuthzSubjectKind
from core.context.command import protect_command_reply
from core.events.contract import DeliveryRequirement
from core.files.file_ref import FileRef
from core.identity.flow_employee import is_flow_employee_user_id
from core.lanes import publish_lane_run
from core.logging import get_logger
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.utils.time import format_instant, utcnow
from core.variables.models import VariableMap, normalize_variables_map
from core.websocket.publisher import Notification, NotificationType, notify_user
from core.worktracker.events import (
    WORK_ITEM_COMMENT_CREATED,
    WORK_ITEM_COMPLETED,
    WORK_ITEM_CREATED,
    WORK_ITEM_MOVED,
    WORK_ITEM_UPDATED,
    WorkItemEventType,
    operator_requirement,
    publish_catalog_changed,
    publish_queue_access_changed,
    publish_work_item_assigned,
    publish_work_item_events,
    queue_view_requirement,
    work_item_platform_event,
)
from core.worktracker.hook_dispatcher import hook_dispatch_internal_user_id
from core.worktracker.models import (
    TERMINAL_WORK_ITEM_STATES,
    Board,
    BoardColumn,
    MailThreadLink,
    QueueAssignment,
    SyncMessageLink,
    SystemActor,
    UnassignedAssignment,
    UserActor,
    UsersAssignment,
    WorkActor,
    WorkItem,
    WorkItemAssignment,
    WorkItemComment,
    WorkItemCommentRole,
    WorkItemHook,
    WorkItemInteractionMode,
    WorkItemInteractionSpec,
    WorkItemKind,
    WorkItemLink,
    WorkItemLinkRelation,
    WorkItemPriority,
    WorkItemResolution,
    WorkItemState,
    WorkItemToWorkItemLink,
    WorkQueue,
    WorkQueueMember,
    WorktrackerModel,
    build_generic_board_columns,
)
from core.worktracker.models.response import QueueResponse, ReplyIntent, ResponsePolicy
from core.worktracker.models.work_item import WorkItemNotFound
from core.worktracker.queue_access import WorkQueueAccessPort, WorkQueueMemberRelation

logger = get_logger(__name__)


class WorkItemTitleConflict(ValueError):
    """The title changed since the user saw the action."""


class WorkItemClaimConflict(ValueError):
    """Версия назначения известна только участнику с правом захвата."""

    def __init__(self, item: WorkItem, owner: str) -> None:
        super().__init__("Task is already claimed by another queue member")
        self.work_item_id: str = item.work_item_id
        self.claimed_by_user_id: str = owner
        self.updated_at: str = format_instant(item.updated_at)


class WorkQueueNotFound(ValueError):
    """В активной компании нет очереди с таким именем."""


class WorkItemCompletion:
    """Результат завершения: задача + признак первого терминала."""

    def __init__(self, work_item: WorkItem, newly_terminal: bool) -> None:
        self.work_item: WorkItem = work_item
        self.newly_terminal: bool = newly_terminal


class WorkItemMineSummary(WorktrackerModel):
    assigned_open_count: int = Field(..., ge=0)
    queue_inbox_count: int = Field(..., ge=0)
    work_queue_ids: list[str] = Field(default_factory=list)


class WorkItemService:
    """Бизнес-логика гибкого ядра задач."""

    def __init__(
        self,
        queue_access: WorkQueueAccessPort,
        authz: AuthzService,
    ) -> None:
        self._queue_access: WorkQueueAccessPort = queue_access
        self._authz: AuthzService = authz

    # === Чтение ===

    async def operator_queue_ids(self, user_id: str) -> list[str]:
        if is_flow_employee_user_id(user_id):
            return []
        objects = await self._authz.list_objects(
            AuthzSubject.user(user_id), AuthzRelation.OPERATOR, AuthzObjectType.WORK_QUEUE
        )
        return [obj.object_key for obj in objects]

    async def require_visible(self, company_id: str, work_item_id: str, user_id: str) -> WorkItem:
        item = await WorkItem.require_in_company(company_id, work_item_id)
        await self._require_visibility(item, user_id)
        return item

    async def _require_visibility(self, item: WorkItem, user_id: str | None) -> None:
        if item.queue_only:
            if not isinstance(item.assignment, QueueAssignment) or not user_id or not await self._can_operate(item, user_id):
                raise WorkItemNotFound(item.work_item_id)
            protect_command_reply(operator_requirement(item.assignment.work_queue_id))

    async def _can_operate(self, item: WorkItem, user_id: str) -> bool:
        if not isinstance(item.assignment, QueueAssignment) or is_flow_employee_user_id(user_id):
            return False
        return await self._authz.check(
            AuthzSubject.user(user_id), AuthzRelation.OPERATOR,
            AuthzObject.work_queue(item.assignment.work_queue_id),
        )

    @staticmethod
    def _is_requester(item: WorkItem, user_id: str) -> bool:
        source = item.links[0] if item.queue_only and item.links else None
        return isinstance(source, SyncMessageLink) and source.requester_user_id == user_id

    async def _require_claim(self, item: WorkItem, user_id: str | None) -> None:
        if not item.queue_only:
            return
        await self._require_visibility(item, user_id)
        if item.reply_intent:
            raise ValueError("A reply is pending")
        if (
            not isinstance(item.assignment, QueueAssignment)
            or not user_id
            or item.assignment.claimed_by_user_id != user_id
            or self._is_requester(item, user_id)
        ):
            raise ValueError("This operation requires the active claim")

    async def mine_summary(self, company_id: str, user_id: str) -> WorkItemMineSummary:
        assigned_open_count = await WorkItem.count_for_filters(
            company_id,
            assignee_user_id=user_id,
            exclude_terminal=True,
        )
        queue_ids = await self._queue_access.list_viewable_queue_ids(user_id=user_id)
        company_queue_ids = {
            queue.work_queue_id
            for queue in await WorkQueue.list_unordered_for_company(company_id)
        }
        queue_ids = [qid for qid in queue_ids if qid in company_queue_ids]
        queue_inbox_count = 0
        if queue_ids:
            operators = set(await self.operator_queue_ids(user_id)).intersection(queue_ids)
            protect_command_reply(*(
                operator_requirement(qid) if qid in operators else queue_view_requirement(qid) for qid in queue_ids
            ))
            queue_inbox_count = await WorkItem.count_for_filters(
                company_id,
                exclude_terminal=True,
                queue_unclaimed_only=True,
                work_queue_ids=queue_ids,
                operator_queue_ids=sorted(operators),
            )
        return WorkItemMineSummary(
            assigned_open_count=assigned_open_count,
            queue_inbox_count=queue_inbox_count,
            work_queue_ids=queue_ids,
        )

    # === Создание ===

    @staticmethod
    def source_id(company_id: str, source: SyncMessageLink | MailThreadLink) -> str:
        if isinstance(source, MailThreadLink):
            key = f"worktracker:{company_id}:mail:{source.mailbox_binding_id}:{source.thread_key}"
        elif not source.message_id:
            raise ValueError("A source must address one Sync message")
        else:
            key = f"worktracker:{company_id}:sync:{source.channel_id}:{source.message_id}"
        return f"wi_{uuid.uuid5(uuid.NAMESPACE_URL, key).hex}"

    async def create(
        self,
        *,
        company_id: str,
        title: str,
        created_by: WorkActor,
        description: str = "",
        kind: WorkItemKind = WorkItemKind.GENERIC,
        namespace: str | None = None,
        board_id: str | None = None,
        board_column_id: str | None = None,
        priority: WorkItemPriority = WorkItemPriority.NORMAL,
        due_date: datetime | None = None,
        labels: list[str] | None = None,
        assignment: WorkItemAssignment | None = None,
        blocking: bool = False,
        interaction: WorkItemInteractionSpec | None = None,
        hooks: list[WorkItemHook] | None = None,
        links: list[WorkItemLink] | None = None,
        variables: VariableMap | None = None,
        attachments: list[FileRef] | None = None,
        source: SyncMessageLink | MailThreadLink | None = None,
        response: QueueResponse | None = None,
    ) -> WorkItem:
        if (
            isinstance(assignment, QueueAssignment)
            and assignment.work_queue_id in WorkQueue.RESERVED.values()
            and (assignment.work_queue_id != WorkQueue.SUPPORT_ID or source is None or company_id != SYSTEM_COMPANY_ID)
        ):
            raise ValueError("This queue only accepts registered support questions")
        if links and any(isinstance(link, MailThreadLink) for link in links):
            raise ValueError("Mail threads must be registered from a role mailbox")
        state, resolved_column_id = await self._resolve_board_placement(
            company_id, board_id, board_column_id
        )
        now = utcnow()
        item = WorkItem(
            work_item_id=self.source_id(company_id, source) if source else f"wi_{uuid.uuid4().hex}",
            company_id=company_id,
            namespace=namespace,
            title=title,
            description=description,
            kind=kind,
            state=state,
            board_id=board_id,
            board_column_id=resolved_column_id,
            priority=priority,
            due_date=due_date,
            labels=labels or [],
            created_by=created_by,
            assignment=assignment if assignment is not None else UnassignedAssignment(),
            blocking=blocking,
            interaction=interaction,
            hooks=hooks or [],
            resolution=None,
            queue_only=source is not None,
            links=[source] if source else links or [],
            variables=variables or {},
            attachments=attachments or [],
            created_at=now,
            updated_at=now,
        )
        if source is not None:
            if links or not isinstance(created_by, SystemActor) or not isinstance(assignment, QueueAssignment):
                raise ValueError("Source registration requires a queue, system actor and a single source")
            if assignment.claimed_by_user_id:
                raise ValueError("A registered source must enter its queue unclaimed")
            if response is not None:
                queue = await WorkQueue.by_id(company_id, assignment.work_queue_id)
                if queue is None:
                    raise ValueError("Unknown source queue")
                item.response = response
                item.due_date, item.response_alert_at = response.alarms(queue.response_policy)
            recipients = await self._queue_recipients(item)
            if not recipients:
                raise ValueError("Queue has no members")
            event = work_item_platform_event(
                type=WORK_ITEM_CREATED, item=item, recipient_user_ids=recipients,
                payload={"work_item": item.model_dump(mode="json")},
            )
            run = await WorkItem.create_from_source(item, event=event, actor_user_id=hook_dispatch_internal_user_id(item))
            await publish_lane_run(run, using="worktracker")
            return await WorkItem.require_in_company(company_id, item.work_item_id)
        saved = await WorkItem.create(item)
        await self._publish(saved, WORK_ITEM_CREATED)
        await self._after_assignment_change(saved)
        logger.info(
            "worktracker.work_item.created",
            work_item_id=saved.work_item_id,
            kind=saved.kind.value,
            blocking=saved.blocking,
        )
        return saved

    async def reserve_reply(self, company_id: str, source: SyncMessageLink, intent: ReplyIntent) -> WorkItem:
        """Зафиксировать право ответа до отправки. Транзакция завершается до записи в Sync."""
        work_item_id = self.source_id(company_id, source)
        if intent.team:
            _ = await self.require_visible(company_id, work_item_id, intent.sender_id)
        async with WorkItem.for_change(company_id, work_item_id) as item:
            if (
                not item.queue_only or not isinstance(item.assignment, QueueAssignment)
                or not item.links or not isinstance(item.links[0], SyncMessageLink)
                or item.links[0].channel_id != source.channel_id or item.links[0].message_id != source.message_id
                or item.state in TERMINAL_WORK_ITEM_STATES
            ):
                raise ValueError("Question is closed or unavailable")
            if intent.team and (
                item.assignment.claimed_by_user_id != intent.sender_id or self._is_requester(item, intent.sender_id)
            ):
                raise ValueError("This operation requires the active claim")
            if intent.decision and not intent.team:
                raise ValueError("Only the operator can decide the outcome")
            if item.reply_intent:
                raise ValueError("A reply is pending")
            item.reply_intent = intent
            _ = await WorkItem.set(item)
        return item

    async def discard_reply(self, company_id: str, work_item_id: str, intent: ReplyIntent) -> None:
        """Только после проверки отсутствия квитанции у источника."""
        async with WorkItem.for_change(company_id, work_item_id) as item:
            if item.reply_intent == intent:
                item.reply_intent = None
                _ = await WorkItem.set(item)

    async def record_response(
        self, company_id: str, work_item_id: str, response: QueueResponse, *, receipt: ReplyIntent | None = None,
    ) -> WorkItem:
        """Меняем фазу и применяем решение только при подтверждённой доставке."""
        event = WORK_ITEM_UPDATED
        async with WorkItem.for_change(company_id, work_item_id) as item:
            if not item.queue_only or not isinstance(item.assignment, QueueAssignment):
                raise ValueError("Expected registered work")
            current = item.response
            if item.reply_intent != receipt or item.state in TERMINAL_WORK_ITEM_STATES:
                return item
            if current and current.activity_at >= response.activity_at:
                return item
            if current and current.waiting_since == response.waiting_since:
                response.notified, response.escalated = current.notified, current.escalated
            queue = await WorkQueue.by_id(company_id, item.assignment.work_queue_id)
            if queue is None:
                raise ValueError("Unknown source queue")
            item.response = response
            item.due_date, item.response_alert_at = response.alarms(queue.response_policy)
            item.reply_intent = None
            if current and current.waiting_for_customer and item.state == WorkItemState.BLOCKED:
                await self._set_state(item, WorkItemState.IN_PROGRESS if item.assignment.claimed_by_user_id else WorkItemState.OPEN)
            if receipt and receipt.decision and not response.waiting_since:
                if receipt.decision.action == "wait":
                    response.waiting_for_customer = True
                    await self._set_state(item, WorkItemState.BLOCKED)
                else:
                    response.resolved_by_reply = True
                    await self._mark_terminal(item, WorkItemState.DONE)
                    event = WORK_ITEM_COMPLETED
            item.updated_at = utcnow()
            _ = await WorkItem.set(item)
        await self._publish(item, event)
        return item

    async def release_inactive_claims(self, company_id: str, queue_id: str) -> int:
        """После отзыва прав работа возвращается в свободные даже без нового сообщения и графика."""
        operators = await self._operators(queue_id)
        if not operators:
            return 0
        released = 0
        after = ""
        while pending := await WorkItem.list_sources_by_work_item_id_asc(
            company_id, queue_id, after=after, limit=100, claimed_outside=operators,
        ):
            after = pending[-1].work_item_id
            for candidate in pending:
                async with WorkItem.for_change(company_id, candidate.work_item_id) as item:
                    assignment = item.assignment
                    if (
                        item.reply_intent or not item.queue_only or item.state in TERMINAL_WORK_ITEM_STATES
                        or not isinstance(assignment, QueueAssignment) or assignment.work_queue_id != queue_id
                        or not assignment.claimed_by_user_id or await self._can_operate(item, assignment.claimed_by_user_id)
                    ):
                        continue
                    item.assignment = QueueAssignment(work_queue_id=queue_id)
                    await self._set_state(item, WorkItemState.OPEN)
                    item.updated_at = utcnow()
                    _ = await WorkItem.set(item)
                await self._publish(item, WORK_ITEM_UPDATED)
                released += 1
        return released

    async def check_response_alarm(
        self, company_id: str, work_item_id: str, now: datetime,
        deliver: Callable[[WorkItem, list[str], bool, str], Awaitable[None]],
    ) -> None:
        """Сверяем актуальные права, смену, срок и стадию под блокировкой задачи."""
        async with WorkItem.for_change(company_id, work_item_id) as item:
            phase = item.response
            if (
                item.reply_intent or not phase or not phase.waiting_since or not item.queue_only
                or item.state in TERMINAL_WORK_ITEM_STATES or not isinstance(item.assignment, QueueAssignment)
                or item.response_alert_at is None or item.response_alert_at > now
            ):
                return
            queue = await WorkQueue.by_id(company_id, item.assignment.work_queue_id)
            if queue is None:
                raise ValueError("Unknown source queue")
            policy = queue.response_policy
            due, alarm = phase.alarms(policy)
            if alarm and alarm <= now:
                members = {uid for uid in await self._queue_recipients(item) if not self._is_requester(item, uid)}
                assignee = item.assignment.claimed_by_user_id
                duty = members
                if policy and policy.enabled and policy.operator_ids:
                    duty = members.intersection(policy.operator_ids)
                if assignee and assignee in members:
                    duty = {assignee}
                elif assignee:
                    item.assignment.claimed_by_user_id = None
                    await self._set_state(item, WorkItemState.OPEN)
                overdue = due is not None and due <= now
                escalate = overdue or not duty
                if escalate:
                    duty = {queue.owner_user_id} if queue.owner_user_id in members else members
                if not duty:
                    raise ValueError("Queue needs another active operator")
                key = f"{work_item_id}:{format_instant(phase.waiting_since)}:{escalate}"
                await deliver(item, sorted(duty), escalate, uuid.uuid5(uuid.NAMESPACE_URL, key).hex)
                phase.notified = True
                phase.escalated = escalate
                due, alarm = phase.alarms(policy)
            item.due_date, item.response_alert_at = due, alarm
            item.updated_at = utcnow()
            _ = await WorkItem.set(item)
        await self._publish(item, WORK_ITEM_UPDATED)

    async def create_manual_task(
        self,
        *,
        company_id: str,
        title: str,
        created_by: WorkActor,
        description: str = "",
        kind: WorkItemKind = WorkItemKind.GENERIC,
        namespace: str | None = None,
        board_id: str | None = None,
        board_column_id: str | None = None,
        priority: WorkItemPriority = WorkItemPriority.NORMAL,
        due_date: datetime | None = None,
        labels: list[str] | None = None,
        assignment: WorkItemAssignment | None = None,
        blocking: bool = False,
        links: list[WorkItemLink] | None = None,
        variables: VariableMap | None = None,
        attachments: list[FileRef] | None = None,
    ) -> WorkItem:
        """Создание задачи с доской generic: UI (UserActor → self-assign) или system."""
        resolved_assignment = assignment
        if resolved_assignment is None:
            if isinstance(created_by, UserActor):
                resolved_assignment = UsersAssignment(user_ids=[created_by.user_id])
            else:
                resolved_assignment = UnassignedAssignment()
        resolved_board_id = board_id
        if resolved_board_id is None:
            board = await self.ensure_generic_board(company_id=company_id, namespace=namespace)
            resolved_board_id = board.board_id
        return await self.create(
            company_id=company_id,
            title=title,
            created_by=created_by,
            description=description,
            kind=kind,
            namespace=namespace,
            board_id=resolved_board_id,
            board_column_id=board_column_id,
            priority=priority,
            due_date=due_date,
            labels=labels,
            assignment=resolved_assignment,
            blocking=blocking,
            links=links,
            variables=variables,
            attachments=attachments,
        )

    # === Изменение ===

    @staticmethod
    async def _validate_related_task(
        item: WorkItem, actor_user_id: str | None, links: list[WorkItemLink],
    ) -> None:
        """Однонаправленная связь. Никакой ссылки на закрытый источник в публичной задаче."""
        if (
            item.state in TERMINAL_WORK_ITEM_STATES or not item.links or links[:1] != item.links[:1]
            or not actor_user_id
        ):
            raise ValueError("A registered source is immutable")
        existing, proposed = item.links[1:], links[1:]
        if len(proposed) + 1 == len(existing) and any(proposed == existing[:i] + existing[i + 1:] for i in range(len(existing))):
            return
        if not proposed or proposed[:-1] != existing or proposed[-1] in existing:
            raise ValueError("Change one related task at a time")
        link = proposed[-1]
        if not isinstance(link, WorkItemToWorkItemLink) or link.relation != WorkItemLinkRelation.RELATED:
            raise ValueError("Expected a related task")
        target = await WorkItem.require_in_company(item.company_id, link.work_item_id)
        if (
            target.queue_only or not isinstance(target.created_by, UserActor)
            or target.created_by.user_id != actor_user_id
        ):
            raise ValueError("Choose a task you created")

    async def update(
        self,
        *,
        company_id: str,
        work_item_id: str,
        actor_user_id: str | None = None,
        title: str | None = None,
        expected_title: str | None = None,
        description: str | None = None,
        priority: WorkItemPriority | None = None,
        due_date: datetime | None = None,
        labels: list[str] | None = None,
        links: list[WorkItemLink] | None = None,
        variables: VariableMap | None = None,
        attachments: list[FileRef] | None = None,
    ) -> WorkItem:
        async with WorkItem.for_change(company_id, work_item_id) as item:
            await self._require_claim(item, actor_user_id)
            if expected_title is not None and item.title != expected_title:
                raise WorkItemTitleConflict("Task title changed. Refresh the task before retrying.")
            if item.response and due_date is not None and due_date != item.due_date:
                raise ValueError("Response deadlines are set by the queue")
            if links is not None and links != item.links:
                if item.queue_only:
                    await self._validate_related_task(item, actor_user_id, links)
                elif any(isinstance(link, MailThreadLink) for link in links):
                    raise ValueError("Mail threads must be registered from a role mailbox")
            if title is not None:
                item.title = title
            if description is not None:
                item.description = description
            if priority is not None:
                item.priority = priority
            if due_date is not None:
                item.due_date = due_date
            if labels is not None:
                item.labels = labels
            if links is not None:
                item.links = links
            if variables is not None:
                item.variables = normalize_variables_map(variables)
            if attachments is not None:
                item.attachments = list(attachments)
            item.updated_at = utcnow()
            _ = await WorkItem.set(item)
        saved = item
        await self._publish(saved, WORK_ITEM_UPDATED)
        if title is not None or description is not None:
            await self._notify_assignees(saved, NotificationType.WORK_ITEM_UPDATED)
        return saved

    async def reassign(
        self,
        *,
        company_id: str,
        work_item_id: str,
        actor_user_id: str | None = None,
        assignment: WorkItemAssignment,
    ) -> WorkItem:
        """Сменить исполнителя любой non-terminal задачи (человек/очередь/агент).

        Работает для всех kind, включая operator_handoff (оператор -> flow и обратно).
        """
        async with WorkItem.for_change(company_id, work_item_id) as item:
            await self._require_claim(item, actor_user_id)
            if item.state in TERMINAL_WORK_ITEM_STATES:
                raise ValueError(
                    f"WorkItem {work_item_id!r} is in terminal state {item.state.value!r}"
                )
            if item.queue_only:
                if (
                    not isinstance(item.assignment, QueueAssignment)
                    or not isinstance(assignment, QueueAssignment)
                    or assignment.work_queue_id != item.assignment.work_queue_id
                ):
                    raise ValueError("A registered source must stay in its queue")
                successor = assignment.claimed_by_user_id
                if successor is not None:
                    if successor == actor_user_id:
                        return item
                    if self._is_requester(item, successor):
                        raise ValueError("Cannot assign a question to its requester")
                    if not await self._can_operate(item, successor):
                        raise ValueError("Only active operators can take over")
                await self._set_state(item, WorkItemState.IN_PROGRESS if successor else WorkItemState.OPEN)
            elif isinstance(assignment, QueueAssignment) and assignment.work_queue_id in WorkQueue.RESERVED.values():
                raise ValueError("This queue only accepts registered support questions")
            item.assignment = assignment
            item.updated_at = utcnow()
            _ = await WorkItem.set(item)
        saved = item
        await self._publish(saved, WORK_ITEM_UPDATED)
        await self._after_assignment_change(saved)
        return saved

    async def move(
        self,
        *,
        company_id: str,
        work_item_id: str,
        actor_user_id: str | None = None,
        board_column_id: str | None = None,
        state: WorkItemState | None = None,
    ) -> WorkItem:
        async with WorkItem.for_change(company_id, work_item_id) as item:
            await self._require_claim(item, actor_user_id)
            if item.queue_only and state in TERMINAL_WORK_ITEM_STATES:
                raise ValueError("Complete the task through its resolution")
            if item.state in TERMINAL_WORK_ITEM_STATES:
                raise ValueError(
                    f"WorkItem {work_item_id!r} is in terminal state {item.state.value!r}"
                )
            self._assert_transition(item.state)
            if board_column_id is not None:
                column = await self._require_column(company_id, item.board_id, board_column_id)
                item.board_column_id = board_column_id
                item.state = column.state
            elif state is not None:
                await self._set_state(item, state)
            item.updated_at = utcnow()
            _ = await WorkItem.set(item)
        saved = item
        await self._publish(saved, WORK_ITEM_MOVED)
        return saved

    async def claim(
        self,
        *,
        company_id: str,
        work_item_id: str,
        user_id: str,
    ) -> WorkItem:
        async with WorkItem.for_change(company_id, work_item_id) as item:
            if not isinstance(item.assignment, QueueAssignment):
                raise ValueError('claim is available only for queued tasks')
            if not await self._can_view_queue(item, user_id):
                if item.queue_only:
                    raise WorkItemNotFound(work_item_id)
                raise PermissionError('No access to this task queue')
            if item.queue_only:
                protect_command_reply(operator_requirement(item.assignment.work_queue_id))
            if self._is_requester(item, user_id):
                raise PermissionError("Cannot claim one's own question")
            self._assert_transition(item.state)
            if item.assignment.claimed_by_user_id == user_id:
                return item
            if item.reply_intent:
                raise ValueError("A reply is pending")
            if (
                item.assignment.claimed_by_user_id is not None
                and item.assignment.claimed_by_user_id != user_id
                and (not item.queue_only or await self._can_operate(item, item.assignment.claimed_by_user_id))
            ):
                raise WorkItemClaimConflict(item, item.assignment.claimed_by_user_id)
            item.assignment = QueueAssignment(
                work_queue_id=item.assignment.work_queue_id,
                claimed_by_user_id=user_id,
            )
            if item.state == WorkItemState.OPEN:
                await self._set_state(item, WorkItemState.IN_PROGRESS)
            item.updated_at = utcnow()
            _ = await WorkItem.set(item)
        saved = item
        await self._publish(saved, WORK_ITEM_UPDATED)
        return saved

    @staticmethod
    async def _set_state(item: WorkItem, state: WorkItemState) -> None:
        item.state = state
        if not item.board_id:
            return
        board = await Board.require_in_company(item.company_id, item.board_id)
        # Preserve a specific lane among several with the same state. Boards may
        # intentionally omit a state (e.g. cancelled). Keep the last lane then.
        matches = [column for column in board.columns if column.state == state]
        if matches and not any(column.board_column_id == item.board_column_id for column in matches):
            item.board_column_id = min(matches, key=lambda column: column.position).board_column_id

    async def _mark_terminal(self, item: WorkItem, state: WorkItemState) -> None:
        await self._set_state(item, state)
        if item.response:
            item.response.waiting_for_customer = False
            item.response_alert_at = None
            item.due_date = None

    async def complete(
        self,
        *,
        company_id: str,
        work_item_id: str,
        actor_user_id: str | None = None,
        resolution: WorkItemResolution | None = None,
        terminal_state: WorkItemState = WorkItemState.DONE,
        expected_activity_at: datetime | None = None,
        confirmation: SyncMessageLink | None = None,
    ) -> WorkItemCompletion:
        if terminal_state not in TERMINAL_WORK_ITEM_STATES:
            raise ValueError(f"{terminal_state.value!r} is not a terminal state")
        async with WorkItem.for_change(company_id, work_item_id) as item:
            if confirmation is None:
                await self._require_claim(item, actor_user_id)
            else:
                # The source owner verifies channel membership before calling this internal path.
                if (
                    not actor_user_id or not self._is_requester(item, actor_user_id)
                    or confirmation.requester_user_id != actor_user_id
                    or self.source_id(company_id, confirmation) != work_item_id
                    or not isinstance(item.assignment, QueueAssignment)
                    or not isinstance(item.links[0], SyncMessageLink)
                    or item.links[0].channel_id != confirmation.channel_id
                    or item.links[0].message_id != confirmation.message_id
                    or item.reply_intent or terminal_state != WorkItemState.DONE or resolution is not None
                ):
                    raise ValueError("Invalid source confirmation")
            if item.state in TERMINAL_WORK_ITEM_STATES:
                return WorkItemCompletion(item, newly_terminal=False)
            if item.queue_only and item.response and item.response.activity_at != expected_activity_at:
                raise ValueError("Read the latest reply before completing the question")
            if (
                terminal_state == WorkItemState.DONE
                and item.kind == WorkItemKind.OPERATOR_HANDOFF
                and item.interaction is not None
                and item.interaction.mode == WorkItemInteractionMode.SINGLE_REPLY
            ):
                resolution_text = ""
                resolution_files: list[FileRef] = []
                if resolution is not None:
                    resolution_text = resolution.text.strip()
                    resolution_files = resolution.files
                if resolution_text == "" and len(resolution_files) == 0:
                    raise ValueError(
                        "HITL single_reply complete requires resolution text or files"
                    )
            if confirmation and item.response:
                item.response.confirmed_by_requester = True
            await self._mark_terminal(item, terminal_state)
            if resolution is not None:
                item.resolution = resolution
            item.updated_at = utcnow()
            _ = await WorkItem.set(item)
        saved = item
        await self._publish(saved, WORK_ITEM_COMPLETED)
        logger.info(
            "worktracker.work_item.completed",
            work_item_id=saved.work_item_id,
            state=saved.state.value,
        )
        return WorkItemCompletion(saved, newly_terminal=True)

    async def cancel(
        self, *, company_id: str, work_item_id: str, actor_user_id: str | None = None,
        expected_activity_at: datetime | None = None,
    ) -> WorkItemCompletion:
        return await self.complete(
            company_id=company_id,
            work_item_id=work_item_id,
            terminal_state=WorkItemState.CANCELLED,
            expected_activity_at=expected_activity_at,
            actor_user_id=actor_user_id,
        )

    async def reject(
        self, *, company_id: str, work_item_id: str, reason: str = ""
    ) -> WorkItemCompletion:
        return await self.complete(
            company_id=company_id,
            work_item_id=work_item_id,
            resolution=WorkItemResolution(text=reason),
            terminal_state=WorkItemState.FAILED,
        )

    # === Комментарии ===

    async def require_comment_access(self, company_id: str, work_item_id: str, user_id: str) -> WorkItem:
        item = await self.require_visible(company_id, work_item_id, user_id)
        if self._is_requester(item, user_id):
            raise WorkItemNotFound(work_item_id)
        return item

    async def add_comment(
        self,
        *,
        company_id: str,
        work_item_id: str,
        author: WorkActor,
        role: WorkItemCommentRole = WorkItemCommentRole.SYSTEM,
        text: str = "",
        files: list[FileRef] | None = None,
    ) -> WorkItemComment:
        if isinstance(author, UserActor):
            item = await self.require_comment_access(company_id, work_item_id, author.user_id)
        else:
            item = await WorkItem.require_in_company(company_id, work_item_id)
            if item.queue_only:
                raise WorkItemNotFound(work_item_id)
        comment = WorkItemComment(
            comment_id=f"wic_{uuid.uuid4().hex}",
            work_item_id=work_item_id,
            company_id=company_id,
            author=author,
            role=role,
            text=text,
            files=files or [],
            created_at=utcnow(),
        )
        saved = await WorkItemComment.create(comment)
        recipients = (
            [uid for uid in await self._queue_recipients(item) if not self._is_requester(item, uid)]
            if item.queue_only else self._recipient_user_ids(item)
        )
        await publish_work_item_events(
            [
                work_item_platform_event(
                    type=WORK_ITEM_COMMENT_CREATED,
                    payload={
                        "work_item_id": work_item_id,
                        "comment": saved.model_dump(mode="json"),
                    },
                    item=item,
                    recipient_user_ids=recipients,
                )
            ]
        )
        author_user_id = author.user_id if isinstance(author, UserActor) else None
        await self._notify_assignees(
            item,
            NotificationType.WORK_ITEM_COMMENT,
            message=text,
            skip_user_ids={author_user_id} if author_user_id is not None else None,
        )
        return saved

    # === Очереди ===

    async def ensure_support_queue(self) -> WorkQueue:
        return await self._reserved_queue(WorkQueue.SUPPORT_SLUG, "Поддержка")

    async def support_contact(self, user_id: str) -> str | None:
        """Для команды System публикуем только контакт действующего владельца поддержки."""
        company = AuthzObject.company(SYSTEM_COMPANY_ID)
        if is_flow_employee_user_id(user_id) or not await self._authz.check(
            AuthzSubject.user(user_id), AuthzRelation.MEMBER, company
        ):
            return None
        queue = await WorkQueue.by_id(SYSTEM_COMPANY_ID, WorkQueue.SUPPORT_ID)
        if not queue or not await self._authz.can_admin(
            AuthzObject.work_queue(queue.work_queue_id), user_id=queue.owner_user_id
        ) or not await self._authz.check(AuthzSubject.user(queue.owner_user_id), AuthzRelation.MEMBER, company):
            return None
        protect_command_reply(DeliveryRequirement(obj=company, relation=AuthzRelation.MEMBER))
        return queue.owner_user_id

    async def _reserved_queue(self, slug: str, name: str) -> WorkQueue:
        queue = await WorkQueue.by_slug(SYSTEM_COMPANY_ID, slug)
        if queue is None:
            try:
                queue = await self.create_queue(company_id=SYSTEM_COMPANY_ID, name=name, slug=slug)
            except ValueError:
                queue = await WorkQueue.by_slug(SYSTEM_COMPANY_ID, slug)
                if queue is None:
                    raise
        if queue.work_queue_id != WorkQueue.RESERVED[slug]:
            raise ValueError("The reserved queue address is occupied")
        return queue

    async def archive_contract(self, reference: str) -> WorkItem:
        """Register a completed fact, without creating an open support case or assigning a user."""
        if len(reference) != 32 or uuid.UUID(hex=reference).hex != reference:
            raise ValueError("Invalid contract reference")
        queue = await self._reserved_queue(WorkQueue.CONTRACTS_SLUG, "Договоры")
        now = utcnow()
        item = WorkItem(
            work_item_id=f"wi_contract_{reference}", company_id=SYSTEM_COMPANY_ID,
            title=f"Договор принят · {reference[:10].upper()}", created_by=SystemActor(),
            description="Условия приняты при создании компании. Ответ не требуется.",
            assignment=QueueAssignment(work_queue_id=queue.work_queue_id), queue_only=True,
            created_at=now, updated_at=now, state=WorkItemState.DONE,
            resolution=WorkItemResolution(resolved_by=SystemActor(), text="Копия сохранена"),
        )
        saved = await self._register_system_record(item)
        if saved.state != WorkItemState.DONE:
            raise ValueError("Conflicting contract ticket")
        return saved

    async def open_payment_case(
        self, *, reference: str, title: str, description: str, due_date: datetime,
    ) -> WorkItem:
        """One queue-only incident. Redelivery must respect existing claims and resolutions."""
        if len(reference) != 32 or uuid.UUID(hex=reference).hex != reference:
            raise ValueError("Invalid payment case reference")
        queue = await self._reserved_queue(WorkQueue.PAYMENTS_SLUG, "Сверка платежей")
        now = utcnow()
        return await self._register_system_record(WorkItem(
            work_item_id=f"wi_payment_{reference}", company_id=SYSTEM_COMPANY_ID,
            title=title, description=description, created_by=SystemActor(), queue_only=True,
            assignment=QueueAssignment(work_queue_id=queue.work_queue_id),
            priority=WorkItemPriority.HIGH, created_at=now, updated_at=now, due_date=due_date,
        ))

    async def _register_system_record(self, item: WorkItem) -> WorkItem:
        recipients = await self._queue_recipients(item)
        if not recipients:
            raise ValueError("The system queue has no owner")
        event = work_item_platform_event(
            type=WORK_ITEM_CREATED, item=item, recipient_user_ids=recipients,
            payload={"work_item": item.model_dump(mode="json")},
        )
        run = await WorkItem.create_from_source(item, event=event, actor_user_id=hook_dispatch_internal_user_id(item))
        await publish_lane_run(run, using="worktracker")
        saved = await WorkItem.require_in_company(item.company_id, item.work_item_id)
        if (not saved.queue_only or not isinstance(saved.assignment, QueueAssignment)
                or not isinstance(item.assignment, QueueAssignment)
                or saved.assignment.work_queue_id != item.assignment.work_queue_id):
            raise ValueError("Conflicting system ticket")
        return saved

    async def create_queue(
        self,
        *,
        company_id: str,
        name: str,
        slug: str,
        description: str | None = None,
        creator: WorkActor | None = None,
    ) -> WorkQueue:
        reserved = company_id == SYSTEM_COMPANY_ID and slug in WorkQueue.RESERVED
        if reserved and creator is not None:
            raise ValueError("Reserved queue address")
        existing = await WorkQueue.by_slug(company_id, slug)
        if existing is not None:
            raise ValueError(f"Queue with slug {slug!r} already exists")
        if creator is not None and not isinstance(creator, UserActor):
            raise ValueError('queue owner must be UserActor')
        if isinstance(creator, UserActor):
            owner_user_id = creator.user_id
        else:
            owner_user_id = await self._queue_access.resolve_company_admin_owner(company_id)
        now = utcnow()
        queue = WorkQueue(
            work_queue_id=WorkQueue.RESERVED[slug] if reserved else f"wq_{uuid.uuid4().hex}",
            company_id=company_id,
            name=name,
            work_queue_slug=slug,
            description=description,
            owner_user_id=owner_user_id,
            created_at=now,
            updated_at=now,
        )
        # A concurrent register audit must not see the queue before its
        # operator is visible. A losing insert waits for this transaction.
        try:
            async with atomic(using="worktracker"):
                saved = await WorkQueue.create(queue)
                try:
                    await self._queue_access.sync_queue_created(
                        saved.work_queue_id, company_id=company_id, owner_user_id=owner_user_id,
                    )
                except Exception:
                    await self._queue_access.sync_queue_deleted(saved.work_queue_id)
                    raise
        except IntegrityError as exc:
            # Re-read only after rollback, outside the aborted transaction.
            raced = await WorkQueue.by_slug(company_id, slug)
            if raced is not None:
                raise ValueError(f"Queue with slug {slug!r} already exists") from exc
            raise
        await publish_catalog_changed(company_id, "work_queues")
        return saved

    @staticmethod
    async def _require_queue(company_id: str, work_queue_id: str) -> WorkQueue:
        queue = await WorkQueue.by_id(company_id, work_queue_id)
        if queue is None:
            raise WorkQueueNotFound(f"Queue {work_queue_id!r} not found")
        return queue

    async def delete_queue(
        self,
        *,
        company_id: str,
        work_queue_id: str,
        actor_user_id: str,
    ) -> None:
        await self._authz.require_can_admin(
            AuthzObject.work_queue(work_queue_id), user_id=actor_user_id
        )
        _ = await self._require_queue(company_id, work_queue_id)
        if work_queue_id in WorkQueue.RESERVED.values():
            raise ValueError("This queue is managed by the platform")
        await self._queue_access.sync_queue_deleted(work_queue_id)
        _ = await WorkQueue.delete_for_company(company_id, work_queue_id)
        await publish_catalog_changed(company_id, "work_queues")

    async def update_queue(
        self,
        *,
        company_id: str,
        work_queue_id: str,
        name: str | None = None,
        description: str | None = None,
        response_policy: ResponsePolicy | None = None,
        actor_user_id: str,
    ) -> WorkQueue:
        await self._authz.require_can_admin(
            AuthzObject.work_queue(work_queue_id), user_id=actor_user_id
        )
        queue = await self._require_queue(company_id, work_queue_id)
        if name is not None:
            queue.name = name
        if description is not None:
            queue.description = description
        changed = response_policy is not None and response_policy != queue.response_policy
        if changed and response_policy is not None:
            members = await self._operators(work_queue_id)
            if set(response_policy.operator_ids).difference(members):
                raise ValueError("Select active queue operators")
            queue.response_policy = response_policy
        queue.updated_at = utcnow()
        async with atomic(using="worktracker"):
            _ = await WorkQueue.set(queue)
            if changed:
                await WorkItem.reschedule_queue(company_id, work_queue_id, queue.updated_at)
        await publish_catalog_changed(company_id, "work_queues")
        return queue

    async def get_queue_by_slug(self, company_id: str, slug: str) -> WorkQueue:
        queue = await WorkQueue.by_slug(company_id, slug)
        if queue is None:
            raise WorkQueueNotFound(f"Queue with slug {slug!r} not found")
        return queue

    async def list_queues(self, company_id: str, *, user_id: str) -> list[WorkQueue]:
        viewable = set(await self._queue_access.list_viewable_queue_ids(user_id=user_id))
        return [
            queue
            for queue in await WorkQueue.list_by_created_at_asc(company_id)
            if queue.work_queue_id in viewable
        ]

    async def add_queue_member(
        self,
        *,
        company_id: str,
        work_queue_id: str,
        member: WorkActor,
        role: WorkQueueMemberRelation = "member",
        actor_user_id: str | None = None,
    ) -> WorkQueueMember:
        if not isinstance(member, UserActor):
            raise ValueError('queue member must be UserActor')
        if work_queue_id in WorkQueue.RESERVED.values() and (
            company_id != SYSTEM_COMPANY_ID or is_flow_employee_user_id(member.user_id)
            or not await self._authz.check(
                AuthzSubject.user(member.user_id), AuthzRelation.MEMBER, AuthzObject.company(company_id)
            )
        ):
            raise ValueError("Support operators must be members of the platform team")
        if actor_user_id is not None:
            await self._authz.require_can_admin(
                AuthzObject.work_queue(work_queue_id), user_id=actor_user_id
            )
        queue = await self._require_queue(company_id, work_queue_id)
        await self._queue_access.set_member(
            work_queue_id, user_id=member.user_id, relation=role
        )
        await publish_queue_access_changed(queue, member.user_id, removed=False)
        return WorkQueueMember(work_queue_id=work_queue_id, member=member, role=role)

    async def remove_queue_member(
        self,
        *,
        company_id: str,
        work_queue_id: str,
        member: WorkActor,
        actor_user_id: str,
    ) -> bool:
        if not isinstance(member, UserActor):
            raise ValueError('queue member must be UserActor')
        await self._authz.require_can_admin(
            AuthzObject.work_queue(work_queue_id), user_id=actor_user_id
        )
        queue = await self._require_queue(company_id, work_queue_id)
        if not await self._authz.can_view(
            AuthzObject.work_queue(work_queue_id), user_id=member.user_id
        ):
            return False
        if work_queue_id in WorkQueue.RESERVED.values() and queue.owner_user_id == member.user_id:
            raise ValueError("This queue requires an owner")
        await self._queue_access.remove_member(work_queue_id, user_id=member.user_id)
        await publish_queue_access_changed(queue, member.user_id, removed=True)
        return True

    async def list_queue_members(self, company_id: str, work_queue_id: str) -> list[WorkQueueMember]:
        _ = await self._require_queue(company_id, work_queue_id)
        rows = await self._queue_access.list_member_rows_by_user_id_asc(work_queue_id)
        return [
            WorkQueueMember(
                work_queue_id=work_queue_id,
                member=UserActor(user_id=user_id),
                role=role,
            )
            for user_id, role in rows
        ]

    async def is_member(self, work_queue_id: str, member: WorkActor) -> bool:
        if not isinstance(member, UserActor):
            return False
        return await self._authz.can_view(
            AuthzObject.work_queue(work_queue_id), user_id=member.user_id
        )

    async def operator_authorized(self, item: WorkItem, user_id: str) -> bool:
        """Оператор допущен к задаче: участник очереди и (если claim) он же claimed."""
        assignment = item.assignment
        if not isinstance(assignment, QueueAssignment):
            return False
        if (
            assignment.claimed_by_user_id is not None
            and assignment.claimed_by_user_id != user_id
        ):
            return False
        return not self._is_requester(item, user_id) and await self._can_view_queue(item, user_id)

    async def _can_view_queue(self, item: WorkItem, user_id: str) -> bool:
        if not isinstance(item.assignment, QueueAssignment):
            return False
        if item.queue_only:
            return await self._can_operate(item, user_id)
        return await self._authz.can_view(
            AuthzObject.work_queue(item.assignment.work_queue_id), user_id=user_id
        )

    # === Доски ===

    async def create_board(
        self,
        *,
        company_id: str,
        name: str,
        columns: list[BoardColumn],
        namespace: str | None = None,
        board_key: str = "generic",
    ) -> Board:
        resolved_columns = columns if columns else build_generic_board_columns()
        now = utcnow()
        board = Board(
            board_id=f"wb_{uuid.uuid4().hex}",
            company_id=company_id,
            namespace=namespace,
            board_key=board_key,
            name=name,
            columns=resolved_columns,
            created_at=now,
            updated_at=now,
        )
        saved = await Board.create(board)
        await publish_catalog_changed(company_id, "boards")
        return saved

    async def update_board(
        self,
        *,
        company_id: str,
        board_id: str,
        name: str | None = None,
        columns: list[BoardColumn] | None = None,
    ) -> Board:
        board = await Board.require_in_company(company_id, board_id)
        if name is not None:
            board.name = name
        if columns is not None:
            board.columns = columns
        board.updated_at = utcnow()
        _ = await Board.set(board)
        await publish_catalog_changed(company_id, "boards")
        return board

    async def list_boards(self, company_id: str, *, namespace: str | None = None) -> list[Board]:
        boards = await Board.list_for_company_by_created_at_asc(company_id, namespace=namespace)
        if boards:
            return boards
        return [await self.ensure_generic_board(company_id=company_id, namespace=namespace)]

    async def ensure_generic_board(
        self,
        *,
        company_id: str,
        namespace: str | None = None,
    ) -> Board:
        return await self.resolve_board_for(
            company_id=company_id,
            board_key="generic",
            default_name="Tasks",
            default_columns=build_generic_board_columns(),
            namespace=namespace,
        )

    async def resolve_board_for(
        self,
        *,
        company_id: str,
        board_key: str,
        default_name: str,
        default_columns: list[BoardColumn],
        namespace: str | None = None,
    ) -> Board:
        """Найти доску по (namespace, board_key) или создать с дефолтными колонками."""
        boards = await Board.list_for_company_by_created_at_asc(company_id, namespace=namespace)
        for board in boards:
            if board.board_key == board_key:
                return board
        return await self.create_board(
            company_id=company_id,
            name=default_name,
            columns=default_columns,
            namespace=namespace,
            board_key=board_key,
        )

    # === Внутреннее ===

    async def _resolve_board_placement(
        self, company_id: str, board_id: str | None, board_column_id: str | None
    ) -> tuple[WorkItemState, str | None]:
        if board_id is None:
            return WorkItemState.OPEN, None
        board = await Board.require_in_company(company_id, board_id)
        if not board.columns:
            return WorkItemState.OPEN, None
        if board_column_id is not None:
            column = self._find_column(board, board_column_id)
            return column.state, column.board_column_id
        first = board.columns[0]
        return first.state, first.board_column_id

    async def _require_column(
        self, company_id: str, board_id: str | None, board_column_id: str
    ) -> BoardColumn:
        if board_id is None:
            raise ValueError('A task without a board cannot have a column')
        board = await Board.require_in_company(company_id, board_id)
        return self._find_column(board, board_column_id)

    @staticmethod
    def _find_column(board: Board, board_column_id: str) -> BoardColumn:
        for column in board.columns:
            if column.board_column_id == board_column_id:
                return column
        raise ValueError(
            f"Column {board_column_id!r} is missing on board {board.board_id!r}"
        )

    @staticmethod
    def _assert_transition(current: WorkItemState) -> None:
        if current in TERMINAL_WORK_ITEM_STATES:
            raise ValueError(
                f"Transition from terminal state {current.value!r} is forbidden"
            )

    async def _after_assignment_change(self, item: WorkItem) -> None:
        await self._notify_assignees(item, NotificationType.WORK_ITEM_ASSIGNED)
        await publish_work_item_assigned(
            item,
            assigned_by_user_id=hook_dispatch_internal_user_id(item),
        )

    async def _queue_recipients(self, item: WorkItem) -> list[str]:
        if not isinstance(item.assignment, QueueAssignment):
            raise ValueError("A restricted work item must have a queue")
        return await self._operators(item.assignment.work_queue_id)

    async def _operators(self, work_queue_id: str) -> list[str]:
        subjects = await self._authz.list_users(
            AuthzObject.work_queue(work_queue_id), AuthzRelation.OPERATOR
        )
        return sorted({
            s.value for s in subjects
            if s.kind is AuthzSubjectKind.USER and not is_flow_employee_user_id(s.value)
        })

    async def _publish(self, item: WorkItem, event_type: WorkItemEventType) -> None:
        company_broadcast_types: frozenset[WorkItemEventType] = frozenset(
            {
                WORK_ITEM_CREATED,
                WORK_ITEM_UPDATED,
                WORK_ITEM_MOVED,
                WORK_ITEM_COMPLETED,
            }
        )
        recipients = await self._queue_recipients(item) if item.queue_only else (
            None
            if event_type in company_broadcast_types
            else self._recipient_user_ids(item)
        )
        await publish_work_item_events(
            [
                work_item_platform_event(
                    type=event_type,
                    payload={"work_item": item.model_dump(mode="json")},
                    item=item,
                    recipient_user_ids=recipients,
                )
            ]
        )

    @staticmethod
    def _recipient_user_ids(item: WorkItem) -> list[str] | None:
        if isinstance(item.assignment, UsersAssignment):
            return list(item.assignment.user_ids)
        return None

    @staticmethod
    async def _notify_assignees(
        item: WorkItem,
        notification_type: NotificationType,
        *,
        message: str | None = None,
        skip_user_ids: set[str] | None = None,
    ) -> None:
        if not isinstance(item.assignment, UsersAssignment):
            return
        for user_id in item.assignment.user_ids:
            if is_flow_employee_user_id(user_id):
                continue
            if skip_user_ids is not None and user_id in skip_user_ids:
                continue
            if message is not None and message != "":
                notify_message = message
            elif item.description != "":
                notify_message = item.description
            else:
                notify_message = item.title
            await notify_user(
                user_id,
                Notification(
                    type=notification_type,
                    title=item.title,
                    message=notify_message,
                    service="worktracker",
                    action_url=f"/worktracker/tasks/{item.work_item_id}",
                    data={"work_item_id": item.work_item_id},
                ),
            )

__all__ = ["WorkItemService", "WorkItemTitleConflict", "WorkItemClaimConflict", "WorkItemCompletion", "WorkItemMineSummary"]
