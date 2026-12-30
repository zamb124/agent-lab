"""Двусторонняя сверка адресов Sync и Worktracker. Только чтение, без переписки в отчёте."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from apps.sync.models.channel import SyncChannel
from apps.sync.models.message import SyncMessage
from apps.sync.models.threads import SyncThread
from apps.sync.services.support_registration import SupportRegistration
from core.lanes import LaneCommit, relay_cutoff
from core.lanes.databases import SUPPORT_LANE_DATABASES
from core.models.identity_models import SYSTEM_COMPANY_ID, Company
from core.utils.time import Instant
from core.worktracker.models import (
    MailThreadLink,
    SyncMessageLink,
    WorkItem,
    WorkQueue,
)
from core.worktracker.service import WorkItemService


@dataclass
class SupportAudit:
    questions: int = 0
    chat_items: int = 0
    mail_items: int = 0
    roots_without_question: int = 0
    issues: Counter[str] = field(default_factory=Counter)
    oldest_unconfirmed_at: Instant | None = None

    def _check_question(self, thread: SyncThread, item: WorkItem | None) -> None:
        self.questions += 1
        if thread.registered_at is None or thread.response_pending or (item and item.reply_intent):
            self.issues["unconfirmed"] += 1
            at = thread.activity_at or thread.created_at
            if self.oldest_unconfirmed_at is None or at < self.oldest_unconfirmed_at:
                self.oldest_unconfirmed_at = at
        if item is None:
            self.issues["missing_work_item"] += 1
            return
        if not SupportRegistration.matches_destination(thread, item):
            self.issues["invalid_destination"] += 1
        if thread.support_state != item.state or thread.support_updated_at != item.updated_at:
            self.issues["state_mismatch"] += 1
        if thread.activity_at and (
            not item.response or item.response.activity_at != thread.activity_at
            or item.response.waiting_since != thread.waiting_since
            or item.response.first_answered_at != thread.first_answered_at
        ):
            self.issues["activity_mismatch"] += 1

    async def _check_roots(self, threads: list[SyncThread]) -> None:
        roots = await SyncMessage.get_many([t.root_message_id for t in threads])
        channels = await SyncChannel.support_by_ids({t.channel_id for t in threads})
        owners = {c.channel_id: c for c in channels}
        companies = await Company.directory_by_ids(list({t.company_id for t in threads}))
        addresses = [(t, WorkItemService.source_id(SYSTEM_COMPANY_ID, SupportRegistration.source(t))) for t in threads]
        items = await WorkItem.get_many([key for _, key in addresses])
        for thread, key in addresses:
            channel = owners.get(thread.channel_id)
            root = roots.get(thread.root_message_id)
            if (
                thread.company_id not in companies or not channel or channel.company_id != thread.company_id
                or channel.support_requester_id not in (None, thread.created_by_user_id)
                or not root or root.channel_id != thread.channel_id or root.company_id != thread.company_id
                or root.sender_user_id != thread.created_by_user_id or root.thread_id
                or (root.deleted_at and not root.thread_anchor)
            ):
                self.issues["invalid_root"] += 1
            self._check_question(thread, items.get(key))

    async def _check_sources(self, items: list[WorkItem]) -> None:
        sources: list[SyncMessageLink] = []
        for item in items:
            link = item.links[0] if item.links else None
            if isinstance(link, MailThreadLink):
                self.mail_items += 1
            elif isinstance(link, SyncMessageLink) and link.message_id:
                self.chat_items += 1
                sources.append(link)
            else:
                self.issues["invalid_source"] += 1
                continue
            if item.work_item_id != WorkItemService.source_id(SYSTEM_COMPANY_ID, link):
                self.issues["noncanonical_id"] += 1
        roots = await SyncThread.support_questions([s.message_id for s in sources if s.message_id])
        for source in sources:
            match = roots.get(source.message_id) if source.message_id else None
            if not match or match.channel_id != source.channel_id:
                self.issues["orphan_work_item"] += 1

    @classmethod
    async def inspect(cls, *, batch_size: int = 200) -> SupportAudit:
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        audit = cls(roots_without_question=await SyncMessage.count_unregistered_support_roots())
        for database in SUPPORT_LANE_DATABASES:
            if await LaneCommit.list_unpublished_by_lane_id_and_lane_seq_asc(
                using=database, created_before=relay_cutoff(), limit=1,
            ):
                audit.issues[f"{database}_publication_pending"] += 1
        after = ""
        while threads := await SyncThread.list_questions_by_thread_id_asc(after=after, limit=batch_size):
            await audit._check_roots(threads)
            after = threads[-1].thread_id
        after = ""
        while items := await WorkItem.list_sources_by_work_item_id_asc(
            SYSTEM_COMPANY_ID, WorkQueue.SUPPORT_ID, after=after, limit=batch_size,
        ):
            await audit._check_sources(items)
            after = items[-1].work_item_id
        return audit
