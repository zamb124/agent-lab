"""Вопросы из Sync поступают в одну очередь Worktracker. Переписка остаётся в Sync."""

from __future__ import annotations

import asyncio
import os
import socket
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from time import monotonic
from uuid import NAMESPACE_URL, uuid5

from apps.sync.events import (
    MessageCreatedEventPayload,
    SupportChangedPayload,
    channel_requirement,
    sync_platform_event,
)
from apps.sync.models.channel_member import SyncChannelMember
from apps.sync.models.message import SyncMessage
from apps.sync.models.thread_read import SupportDeskRead
from apps.sync.models.threads import SyncThread
from apps.sync.services.sync_channel_access_service import SyncChannelAccessService
from core.config.models import DatabaseConfig
from core.context.command import protect_command_reply
from core.db.advisory_lock import session_advisory_lock, try_session_advisory_lock
from core.events import PlatformEvent, PlatformEventGroupConsumer, publish_events
from core.identity.flow_employee import is_flow_employee_user_id
from core.lanes import expire_cutoff, expire_lane_commits, relay_cutoff, relay_lane_commits
from core.lanes.databases import SUPPORT_LANE_DATABASES
from core.logging import get_logger
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.utils.background import finish_background_task, run_with_log_context
from core.utils.time import format_instant, utcnow
from core.websocket import WsCommandError
from core.websocket.publisher import Notification, NotificationType, notify_users
from core.worktracker.events import (
    WORK_ITEM_ASSIGNED,
    WORK_ITEM_COMMENT_CREATED,
    WORK_ITEM_COMPLETED,
    WORK_ITEM_MOVED,
    WORK_ITEM_UPDATED,
    WorkItemAssignedEventPayload,
    WorkItemCommentEventPayload,
    WorkItemEventPayload,
    operator_requirement,
)
from core.worktracker.models import (
    TERMINAL_WORK_ITEM_STATES,
    QueueAssignment,
    SyncMessageLink,
    SystemActor,
    UserActor,
    WorkItem,
    WorkQueue,
)
from core.worktracker.models.response import QueueResponse, ReplyIntent
from core.worktracker.service import WorkItemService

logger = get_logger(__name__)


class SupportRegistration:
    def __init__(self, work_items: WorkItemService, channel_access: SyncChannelAccessService, database: DatabaseConfig) -> None:
        self._database: DatabaseConfig = database
        self._channel_access: SyncChannelAccessService = channel_access
        self._work_items: WorkItemService = work_items
        self._projection_cursor: str = ""
        self._next_cleanup: dict[str, float] = {}

    async def ensure_queue(self) -> WorkQueue:
        return await self._work_items.ensure_support_queue()

    @staticmethod
    def source(question: SyncThread) -> SyncMessageLink:
        return SyncMessageLink(
            channel_id=question.channel_id, message_id=question.root_message_id,
            requester_user_id=question.created_by_user_id,
        )

    @staticmethod
    def matches_destination(thread: SyncThread, item: WorkItem) -> bool:
        link = item.links[0] if item.links else None
        return (
            item.queue_only and item.company_id == SYSTEM_COMPANY_ID
            and isinstance(item.assignment, QueueAssignment) and item.assignment.work_queue_id == WorkQueue.SUPPORT_ID
            and isinstance(link, SyncMessageLink) and link.message_id == thread.root_message_id
            and link.channel_id == thread.channel_id and link.requester_user_id == thread.created_by_user_id
            and item.work_item_id == WorkItemService.source_id(SYSTEM_COMPANY_ID, link)
        )

    async def operator_desk(self, thread_id: str, user_id: str) -> SupportDeskRead:
        question = await SyncThread.get(thread_id)
        if (
            not question or not question.is_support_question
            or not await self._channel_access.can_view(question.channel_id, user_id=user_id)
        ):
            raise WsCommandError("not_found", "Question unavailable", error_code="not_found")
        protect_command_reply(channel_requirement(question.channel_id))
        if WorkQueue.SUPPORT_ID not in await self._work_items.operator_queue_ids(user_id):
            contact = await self._work_items.support_contact(user_id)
            return SupportDeskRead(thread_id=thread_id, contact_user_id=contact)
        item = await self.register(question)
        if not self.matches_destination(question, item) or not isinstance(item.assignment, QueueAssignment):
            raise WsCommandError("not_found", "Question unavailable", error_code="not_found")
        protect_command_reply(operator_requirement(item.assignment.work_queue_id))
        return SupportDeskRead(
            thread_id=thread_id, work_item_id=item.work_item_id,
            claimed_by_user_id=item.assignment.claimed_by_user_id, confirming=item.reply_intent is not None,
        )

    @staticmethod
    async def _require_latest(question: SyncThread, message_id: str) -> None:
        latest = await SyncMessage.first_visible_reply_by_sent_at_and_message_id_desc(question.thread_id)
        if (latest.message_id if latest else question.root_message_id) != message_id:
            raise WsCommandError("conflict", "Read the newest reply first", error_code="conflict")

    async def confirm_solution(
        self, *, thread_id: str, after_message_id: str, company_id: str, user_id: str,
    ) -> SupportChangedPayload:
        async with session_advisory_lock(self._database.sync_url, "sync:question", thread_id, wait_timeout=10):
            question = await SyncThread.get(thread_id)
            if (
                not question or not question.is_support_question or question.created_by_user_id != user_id
                or question.company_id != company_id
                or not await self._channel_access.is_company_member(company_id, user_id)
                or not await self._channel_access.can_view(question.channel_id, user_id=user_id)
            ):
                raise WsCommandError("not_found", "Question unavailable", error_code="not_found")
            await self._require_latest(question, after_message_id)
            try:
                item = await self.register(question)
                if not self.matches_destination(question, item):
                    raise ValueError("Invalid question destination")
                result = await self._work_items.complete(
                    company_id=SYSTEM_COMPANY_ID, work_item_id=item.work_item_id, actor_user_id=user_id,
                    expected_activity_at=question.activity_at, confirmation=self.source(question),
                )
            except ValueError as exc:
                raise WsCommandError("conflict", "Refresh the question before confirming", error_code="conflict") from exc
            return await self._project(question, result.work_item)

    @asynccontextmanager
    async def delivering(self, question: SyncThread, intent: ReplyIntent) -> AsyncGenerator[None]:
        """Одна отправка на вопрос. Блокировки строк живут только внутри методов владельца."""
        async with session_advisory_lock(self._database.sync_url, "sync:question", question.thread_id, wait_timeout=10):
            if question.registered_at is None:
                _ = await self.register(question)
            if intent.decision:
                await self._require_latest(question, intent.decision.after_message_id)
            try:
                item = await self._work_items.reserve_reply(SYSTEM_COMPANY_ID, self.source(question), intent)
            except ValueError as exc:
                raise WsCommandError("conflict", "Check question state and assignment", error_code="conflict") from exc
            try:
                yield
            finally:
                await self._confirm(question.thread_id, item, intent)

    async def _confirm(self, thread_id: str, item: WorkItem, intent: ReplyIntent) -> None:
        message = await SyncMessage.by_message_id(intent.message_id)
        if not message:
            await self._work_items.discard_reply(SYSTEM_COMPANY_ID, item.work_item_id, intent)
            return
        question = await SyncThread.get(thread_id)
        if (
            not question or message.thread_id != thread_id or message.channel_id != question.channel_id
            or message.company_id != question.company_id or message.sender_user_id != intent.sender_id
            or message.support_team_reply != intent.team or message.reply_decision != intent.decision
            or item.work_item_id != self._work_items.source_id(SYSTEM_COMPANY_ID, self.source(question))
        ):
            raise ValueError("Reply receipt does not match the reserved question")
        _ = await self.register(question, receipt=intent)

    async def _recover_reply(self, item: WorkItem) -> None:
        source = item.links[0]
        if not isinstance(source, SyncMessageLink) or not source.message_id:
            raise ValueError("Expected the addressed question")
        question = (await SyncThread.support_questions([source.message_id]))[source.message_id]
        async with try_session_advisory_lock(self._database.sync_url, "sync:question", question.thread_id) as locked:
            if locked:
                current = await WorkItem.require_in_company(SYSTEM_COMPANY_ID, item.work_item_id)
                if current.reply_intent:
                    await self._confirm(question.thread_id, current, current.reply_intent)

    async def register(self, question: SyncThread, *, receipt: ReplyIntent | None = None) -> WorkItem:
        if not question.is_support_question:
            raise ValueError("Expected a customer question")
        response = QueueResponse(
            activity_at=question.activity_at, waiting_since=question.waiting_since,
            first_answered_at=question.first_answered_at,
        ) if question.activity_at else None
        source = self.source(question)
        if question.registered_at is not None:
            item = await WorkItem.require_in_company(
                SYSTEM_COMPANY_ID, self._work_items.source_id(SYSTEM_COMPANY_ID, source)
            )
        else:
            queue = await self.ensure_queue()
            root = await SyncMessage.by_message_id(question.root_message_id)
            if root and root.parent_message_id:
                previous = (await SyncThread.support_questions([root.parent_message_id])).get(root.parent_message_id)
                if (
                    previous and previous.channel_id == question.channel_id and previous.company_id == question.company_id
                    and previous.support_state in TERMINAL_WORK_ITEM_STATES and previous.thread_id != question.thread_id
                ):
                    source = source.model_copy(update={"continues_message_id": previous.root_message_id})
            item = await self._work_items.create(
                company_id=SYSTEM_COMPANY_ID, created_by=SystemActor(),
                title=f"Sync · {question.root_message_id[:8]}",
                assignment=QueueAssignment(work_queue_id=queue.work_queue_id),
                source=source, response=response,
            )
        if response and question.response_pending:
            item = await self._work_items.record_response(SYSTEM_COMPANY_ID, item.work_item_id, response, receipt=receipt)
            if not item.reply_intent and item.response and item.response.activity_at >= response.activity_at:
                await SyncThread.acknowledge_response(question.thread_id, response.activity_at)
        _ = await self._project(question, item)
        return item

    async def process(self, thread_id: str) -> None:
        question = await SyncThread.get(thread_id)
        if question and question.is_support_question:
            _ = await self.register(question)

    async def _project(self, question: SyncThread, item: WorkItem) -> SupportChangedPayload:
        payload = SupportChangedPayload(
            support_thread_id=question.thread_id,
            channel_id=question.channel_id, message_id=question.root_message_id,
            support_state=item.state, support_updated_at=item.updated_at,
        )
        if not await SyncThread.apply_support_state(question.thread_id, item.state, item.updated_at):
            return payload
        recipients = await self._channel_access.list_member_user_ids(question.channel_id)
        if recipients:
            await publish_events([sync_platform_event(
                type="sync/message/support_changed", company_id=question.company_id, channel_id=question.channel_id,
                recipient_user_ids=recipients, payload=payload.model_dump(mode="json"),
            )])
        return payload

    async def consume(self, event: PlatformEvent) -> None:
        if event.type in (WORK_ITEM_UPDATED, WORK_ITEM_MOVED, WORK_ITEM_COMPLETED, WORK_ITEM_ASSIGNED, WORK_ITEM_COMMENT_CREATED):
            if event.company_id != SYSTEM_COMPANY_ID:
                return
            note = None
            if event.type == WORK_ITEM_COMMENT_CREATED:
                note = WorkItemCommentEventPayload.model_validate(event.payload).comment
                if note.company_id != SYSTEM_COMPANY_ID or not isinstance(note.author, UserActor):
                    return
                item = await WorkItem.objects.filter(
                    work_item_id=note.work_item_id, company_id=note.company_id, queue_only=True,
                ).get_or_none()
                if not item or not isinstance(item.assignment, QueueAssignment):
                    return
                owner = item.assignment.claimed_by_user_id
                if not owner or owner == note.author.user_id or item.state in TERMINAL_WORK_ITEM_STATES:
                    return
            elif event.type == WORK_ITEM_ASSIGNED:
                item = WorkItemAssignedEventPayload.model_validate(event.payload).work_item
            else:
                item = WorkItemEventPayload.model_validate(event.payload).work_item
            if not item.queue_only or item.company_id != SYSTEM_COMPANY_ID or not item.links:
                return
            source = item.links[0]
            if not isinstance(source, SyncMessageLink) or not source.message_id:
                return
            question = (await SyncThread.support_questions([source.message_id])).get(source.message_id)
            if question and self.matches_destination(question, item):
                if note and isinstance(item.assignment, QueueAssignment) and item.assignment.claimed_by_user_id:
                    await self._notify_change(question, item, item.assignment.claimed_by_user_id, note_id=note.comment_id)
                elif event.type == WORK_ITEM_ASSIGNED:
                    assignment = item.assignment
                    if isinstance(assignment, QueueAssignment) and assignment.claimed_by_user_id:
                        current = await WorkItem.require_in_company(item.company_id, item.work_item_id)
                        if current.assignment == assignment and current.state not in TERMINAL_WORK_ITEM_STATES:
                            await self._notify_change(question, item, assignment.claimed_by_user_id)
                else:
                    _ = await self._project(question, item)
                    if (
                        event.type == WORK_ITEM_COMPLETED and item.state in TERMINAL_WORK_ITEM_STATES
                        and not (item.response and (item.response.resolved_by_reply or item.response.confirmed_by_requester))
                    ):
                        await self._notify_change(question, item, question.created_by_user_id, done=True)
            return
        if event.type != "sync/message/created" or not isinstance(event.payload, dict):
            return
        if event.payload.get("channel_type") != "support":
            return
        payload = MessageCreatedEventPayload.model_validate(event.payload)
        thread_id = payload.support_thread_id or payload.thread_id
        question = await SyncThread.get(thread_id) if thread_id else None
        if question and (question.channel_id != payload.channel_id or question.company_id != event.company_id):
            return
        if question and not question.is_support_question:
            question = None
        if question and (question.registered_at is None or question.response_pending):
            _ = await self.register(question)
        await self._notify_message(event.company_id, payload, question)

    async def _notify_message(
        self, company_id: str, payload: MessageCreatedEventPayload, question: SyncThread | None,
    ) -> None:
        """Один сигнал на человека. Сторона реплики неизменна, доступ проверяется при доставке."""
        mentioned = set(payload.mentioned_user_ids or [])
        if not mentioned and not (question and payload.thread_id):
            return
        message = await SyncMessage.get(payload.message_id)
        if (
            not message or message.deleted_at or message.company_id != company_id
            or message.channel_id != payload.channel_id or message.thread_id != payload.thread_id
            or message.sender_user_id != payload.sender.user_id
        ):
            return
        customers: set[str] = set()
        if question and message.thread_id == question.thread_id and message.support_team_reply:
            customers = await message.previous_customer_ids()
            customers.add(question.created_by_user_id)
        recipients = (customers | mentioned).intersection(payload.recipient_user_ids) - {message.sender_user_id}
        if not recipients:
            return
        resolved = message.reply_decision is not None and message.reply_decision.action == "resolve"
        muted = await SyncChannelMember.muted_users(message.channel_id, sorted(recipients))
        for uid in sorted(recipients - set(muted)):
            if is_flow_employee_user_id(uid) or not await self._channel_access.can_view(message.channel_id, user_id=uid):
                continue
            route = company_id
            if not await self._channel_access.is_company_member(company_id, uid):
                if uid in customers or not await self._channel_access.is_company_member(SYSTEM_COMPANY_ID, uid):
                    continue
                route = SYSTEM_COMPANY_ID
            key = f"sync.message:{message.channel_id}:{message.message_id}:{uid}"
            await notify_users([uid], Notification(
                type=NotificationType.MENTION if uid in mentioned else NotificationType.SYNC_NEW_MESSAGE,
                service="sync", title="Поддержка", priority="high",
                message=(
                    "Вас упомянули в поддержке" if uid in mentioned else
                    "Вам ответили и закрыли вопрос" if resolved else "Новый ответ на ваш вопрос"
                ),
                action_url=f"/sync/c/{message.channel_id}?message={message.message_id}",
                data={"channel_id": message.channel_id, "message_id": message.message_id},
            ), company_id=route, event_id=uuid5(NAMESPACE_URL, key).hex,
                requirements=(channel_requirement(message.channel_id),),
            )

    async def _notify_change(
        self, question: SyncThread, item: WorkItem, recipient: str, *, done: bool = False, note_id: str | None = None,
    ) -> None:
        if done:
            if not await self._channel_access.is_company_member(question.company_id, recipient):
                return
        elif recipient == question.created_by_user_id or not await self._work_items.operator_authorized(item, recipient):
            return
        if not await self._channel_access.can_view(question.channel_id, user_id=recipient):
            return
        if await SyncChannelMember.muted_users(question.channel_id, [recipient]):
            return
        version = note_id or format_instant(item.updated_at)
        key = f"{item.work_item_id}:{version}:{recipient}:{done}"
        await notify_users([recipient], Notification(
            type=NotificationType.SYNC_NEW_MESSAGE, service="sync", title="Поддержка",
            message="Новая внутренняя заметка" if note_id else "Вопрос закрыт" if done else "Вам передали вопрос",
            action_url=f"/sync/c/{question.channel_id}?message={question.root_message_id}",
            data={"channel_id": question.channel_id, "message_id": question.root_message_id},
        ), company_id=question.company_id if done else SYSTEM_COMPANY_ID, event_id=uuid5(NAMESPACE_URL, key).hex,
            requirements=(channel_requirement(question.channel_id),) if done else (
                channel_requirement(question.channel_id), operator_requirement(WorkQueue.SUPPORT_ID),
            ),
        )

    async def deliver(self, item: WorkItem, users: list[str], escalate: bool, event_id: str) -> None:
        source = item.links[0]
        if not isinstance(source, SyncMessageLink) or not source.message_id:
            raise ValueError("Invalid support source")
        question = (await SyncThread.support_questions([source.message_id])).get(source.message_id)
        if not question or question.channel_id != source.channel_id or not question.is_support_question:
            raise ValueError("Question missing")
        if question.response_pending:
            raise ValueError("A newer message is pending")
        allowed = set(await self._channel_access.list_member_user_ids(source.channel_id))
        muted = await SyncChannelMember.muted_users(source.channel_id, users)
        target, excluded = await SyncMessage.response_trigger(question)
        if escalate:
            excluded = {question.created_by_user_id}
        recipients = sorted(allowed.intersection(users) - muted - excluded)
        if recipients:
            await notify_users(
                recipients, Notification(
                    type=NotificationType.SYNC_NEW_MESSAGE, service="sync", title="Поддержка",
                    message=("Требуется внимание ответственного" if escalate else
                             "Новый вопрос" if target == source.message_id else "Вопрос дополнен"),
                    priority="high" if escalate else "normal",
                    action_url=f"/sync/c/{source.channel_id}?message={target}",
                    data={"channel_id": source.channel_id, "message_id": target},
                ), company_id=SYSTEM_COMPANY_ID, event_id=event_id,
                requirements=(channel_requirement(source.channel_id), operator_requirement(WorkQueue.SUPPORT_ID)),
            )

    async def reconcile_states(self, *, after: str, limit: int) -> str:
        """Сверяем окно подтверждённых задач. Потеря события статуса не требует повторной отправки."""
        if limit < 1:
            raise ValueError("limit must be positive")
        rows = await SyncThread.list_questions_by_thread_id_asc(after=after, limit=limit)
        threads = {
            self._work_items.source_id(SYSTEM_COMPANY_ID, self.source(thread)): thread
            for thread in rows if thread.registered_at
        }
        if threads:
            for key, item in (await WorkItem.get_many(list(threads))).items():
                thread = threads[key]
                if thread.support_updated_at and thread.support_updated_at >= item.updated_at:
                    continue
                if not self.matches_destination(thread, item):
                    continue
                try:
                    _ = await self._project(thread, item)
                except Exception:
                    logger.exception("sync.support.projection_failed", thread_id=thread.thread_id)
        return rows[-1].thread_id if len(rows) == limit else ""

    async def reconcile(self) -> None:
        """Чередуем пакеты трёх очередей. Ошибка одной записи не блокирует следующие."""
        through = utcnow()
        batch = 100
        replies: str | None = ""
        questions: str | None = ""
        alerts: str | None = ""
        while replies is not None or questions is not None or alerts is not None:
            if replies is not None:
                intents = await WorkItem.list_pending_by_work_item_id_asc(
                    SYSTEM_COMPANY_ID, through, kind="reply", after=replies, limit=batch,
                )
                replies = intents[-1].work_item_id if len(intents) == batch else None
                for item in intents:
                    try:
                        await self._recover_reply(item)
                    except Exception:
                        logger.exception("sync.support.reply_confirmation_failed", work_item_id=item.work_item_id)
            if questions is not None:
                pending = await SyncThread.list_questions_by_thread_id_asc(
                    pending_through=through, after=questions, limit=batch,
                )
                questions = pending[-1].thread_id if len(pending) == batch else None
                for question in pending:
                    try:
                        _ = await self.register(question)
                    except Exception:
                        logger.exception("sync.support.registration_failed", thread_id=question.thread_id)
            if alerts is not None:
                alarms = await WorkItem.list_pending_by_work_item_id_asc(
                    SYSTEM_COMPANY_ID, through, kind="alarm", after=alerts, limit=batch,
                )
                alerts = alarms[-1].work_item_id if len(alarms) == batch else None
                for item in alarms:
                    try:
                        await self._work_items.check_response_alarm(item.company_id, item.work_item_id, through, self.deliver)
                    except Exception:
                        logger.exception("sync.support.alarm_failed", work_item_id=item.work_item_id)
        _ = await self._work_items.release_inactive_claims(SYSTEM_COMPANY_ID, WorkQueue.SUPPORT_ID)
        self._projection_cursor = await self.reconcile_states(after=self._projection_cursor, limit=200)

    async def recover_publications(self) -> None:
        """Both event catalogs are loaded by the Sync worker. Keep the two sweeps independent."""
        for database in SUPPORT_LANE_DATABASES:
            try:
                _ = await relay_lane_commits(using=database, created_before=relay_cutoff(), limit=200)
                if monotonic() >= self._next_cleanup.get(database, 0):
                    _ = await expire_lane_commits(using=database, published_before=expire_cutoff())
                    self._next_cleanup[database] = monotonic() + 3600
            except Exception:
                logger.exception("sync.support.publication_recovery_failed", database=database)

    async def recover(self) -> None:
        """Подхват после недоставленных событий, остановки воркера и смены графика."""
        while True:
            try:
                await self.recover_publications()
                await self.reconcile()
            except Exception:
                logger.exception("sync.support.recovery_failed")
            await asyncio.sleep(30)


async def support_lifecycle(support_registration: SupportRegistration) -> AsyncIterator[None]:
    consumer = PlatformEventGroupConsumer(
        group="sync", consumer_name=f"{socket.gethostname()}-{os.getpid()}",
        on_event=support_registration.consume,
    )
    await consumer.prepare()
    listener = run_with_log_context(
        consumer.run(), name="platform_events.sync_consumer", background_kind="startup"
    )
    recovery = run_with_log_context(
        support_registration.recover(), name="sync.support.recover", background_kind="startup"
    )
    try:
        yield
    finally:
        await finish_background_task(listener)
        await finish_background_task(recovery)
