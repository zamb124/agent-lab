"""Сообщение Sync, блоки контента и связь с файлом."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from json import dumps
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index, Q, atomic, execute_raw
from oxyde.queries.select import Query

from apps.sync.models.lane_preview import ChannelLaneSummary, lane_preview
from apps.sync.models.message_content import SyncMessageContent
from apps.sync.models.messages import MessageContentModel, MessageRead, ReactionEntry
from apps.sync.models.threads import SyncThread
from core.events import PlatformEvent
from core.lanes import LaneOutcome, LaneRun, LaneScope, lane_id_for, run_in_lanes
from core.models.platform_model import PlatformModel, instant_field
from core.types import JsonObject, JsonValue, parse_json_object, require_json_object
from core.utils.time import parse_instant
from core.worktracker.models.response import ReplyDecision


class MessageEditConflict(ValueError):
    """The version displayed to the editor has been superseded."""


class SyncMessage(PlatformModel):
    """Строка ``sync_messages``, алиас ``sync``, ``__global_model__``.

    Первичный ключ ``message_id``. Ответ API — ``MessageRead``: там отправитель,
    блоки контента и упоминания. ``reactions`` — JSON этой строки.
    В ``0001`` внешние ключи ``channel_id`` и ``thread_id`` и ``parent_message_id``
    и ``call_id`` остаются.
    """

    __database_alias__: ClassVar[str | None] = "sync"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "sync_messages"
        indexes: list[Index] = [
            Index(["company_id"]),
            Index(["channel_id"]),
            Index(["thread_id"]),
            Index(["thread_id", "sent_at", "message_id"], where="thread_id IS NOT NULL AND deleted_at IS NULL",
                  name="ix_sync_messages_thread_position"),
            Index(["sent_at"]),
            Index(["call_id"]),
            Index(["channel_id", "call_id"]),
        ]

    message_id: str = DbField(db_pk=True, max_length=64)
    support_team_reply: bool | None = DbField(default=None)
    reply_decision: ReplyDecision | None = DbField(default=None, db_type="JSONB")
    local_id: str | None = DbField(default=None, max_length=128)
    company_id: str = DbField(max_length=100)
    channel_id: str = DbField(max_length=64)
    sender_user_id: str = DbField(max_length=200)
    status: str = DbField(max_length=32)
    sent_at: datetime = instant_field()
    thread_id: str | None = DbField(default=None, max_length=64)
    parent_message_id: str | None = DbField(default=None, max_length=64)
    call_id: str | None = DbField(default=None, max_length=64)
    edited_at: datetime | None = instant_field(default=None)
    reactions: list[JsonObject] = DbField(default_factory=list, db_type="JSONB")
    deleted_at: datetime | None = instant_field(default=None)
    thread_anchor: bool = DbField(default=False)
    forwarded_from_channel_id: str | None = DbField(default=None, max_length=64)
    forwarded_from_channel_name: str | None = DbField(default=None, max_length=255)

    @classmethod
    async def by_message_id(cls, message_id: str) -> SyncMessage | None:
        """Строка по message_id. Нет строки — None. Пустой message_id — ValueError."""
        if message_id == "":
            raise ValueError("message_id cannot be empty.")
        return await cls.objects.filter(message_id=message_id).get_or_none()

    @classmethod
    async def count_unregistered_support_roots(cls) -> int:
        """История, для которой оператор не запрашивал постановку в очередь."""
        rows = await execute_raw(
            """
            SELECT count(*)::int AS total FROM sync_messages m
              JOIN sync_channels c ON c.channel_id=m.channel_id AND c.company_id=m.company_id
             WHERE c.channel_type='support' AND m.thread_id IS NULL AND m.call_id IS NULL AND m.deleted_at IS NULL
               AND NOT EXISTS (SELECT 1 FROM sync_threads t WHERE t.root_message_id=m.message_id AND t.is_support_question)
            """, [], using="sync",
        )
        total = require_json_object(rows[0])["total"]
        if not isinstance(total, int):
            raise ValueError("Invalid root count")
        return total

    @classmethod
    async def root_previews(cls, channels_by_root: dict[str, str]) -> dict[str, str]:
        if not channels_by_root:
            return {}
        rows = await cls.objects.filter(
            message_id__in=list(channels_by_root), thread_id=None, deleted_at=None,
        ).all()
        ids = [row.message_id for row in rows if channels_by_root[row.message_id] == row.channel_id]
        blocks = await SyncMessageContent.content_models_by_message_id_order_index_and_content_id_asc(ids)
        return {key: preview for key, contents in blocks.items() if (preview := lane_preview(contents))}

    @classmethod
    async def list_root_lane_by_sent_at_and_message_id_desc(
        cls,
        channel_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Self]:
        return (
            await cls.objects.filter(
                channel_id=channel_id,
                thread_id=None,
                deleted_at=None,
            )
            .order_by("-sent_at", "-message_id")
            .limit(limit)
            .offset(offset)
            .all()
        )

    @classmethod
    async def list_root_lane_by_call_sent_at_and_message_id_asc(
        cls,
        *,
        channel_id: str,
        call_id: str,
    ) -> list[Self]:
        return (
            await cls.objects.filter(
                channel_id=channel_id,
                call_id=call_id,
                thread_id=None,
                deleted_at=None,
            )
            .order_by("sent_at", "message_id")
            .all()
        )

    async def previous_customer_ids(self) -> set[str]:
        """Участники на момент ответа. Поздняя доставка события не расширяет аудиторию."""
        if not self.thread_id or not self.support_team_reply:
            return set()
        rows = await execute_raw(
            """
            SELECT DISTINCT sender_user_id
              FROM sync_messages
             WHERE thread_id=$1 AND channel_id=$2 AND company_id=$3 AND deleted_at IS NULL
               AND support_team_reply IS FALSE AND (sent_at, message_id)<($4, $5)
            """, [self.thread_id, self.channel_id, self.company_id, self.sent_at, self.message_id], using="sync",
        )
        return {str(require_json_object(row)["sender_user_id"]) for row in rows}

    @classmethod
    async def response_trigger(cls, question: SyncThread) -> tuple[str, set[str]]:
        """Адрес начала ожидания, отправитель и адресаты персонального сигнала."""
        rows = await execute_raw(
            """
            SELECT m.message_id, m.sender_user_id, c.payload->'mentions' AS mentions
              FROM sync_messages m
              LEFT JOIN sync_message_contents c ON c.message_id=m.message_id AND c.content_type='text/plain'
             WHERE m.company_id=$1 AND m.channel_id=$2 AND m.deleted_at IS NULL
               AND m.sent_at=$3 AND (m.message_id=$4 OR (m.thread_id=$5 AND m.support_team_reply IS FALSE))
            """, [question.company_id, question.channel_id, question.waiting_since,
                  question.root_message_id, question.thread_id], using="sync",
        )
        target = question.root_message_id
        excluded: set[str] = {question.created_by_user_id}
        for row in rows:
            data = require_json_object(row)
            target = str(data["message_id"])
            excluded.add(str(data["sender_user_id"]))
            mentions = data["mentions"]
            if isinstance(mentions, list):
                excluded.update(uid for uid in mentions if isinstance(uid, str))
        return target, excluded

    @classmethod
    async def count_thread_messages(cls, channel_id: str, thread_id: str) -> int:
        return await cls.objects.filter(channel_id=channel_id, thread_id=thread_id, deleted_at=None).count()

    @classmethod
    async def list_alive_by_sent_at_and_message_id_asc(
        cls,
        thread_id: str,
        *,
        channel_id: str,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Self]:
        """Живые сообщения треда, deleted_at пустой, ORDER BY sent_at. limit по умолчанию 50, offset по умолчанию 0."""
        return (
            await cls.objects.filter(
                channel_id=channel_id,
                thread_id=thread_id,
                deleted_at=None,
            )
            .order_by("sent_at", "message_id")
            .limit(limit)
            .offset(offset)
            .all()
        )

    @classmethod
    async def list_root_lane_cursor(
        cls,
        *,
        channel_id: str,
        limit: int,
        before_sent_at: datetime | None,
        before_message_id: str | None,
        after_sent_at: datetime | None,
        after_message_id: str | None,
    ) -> MessageCursorWindow[Self]:
        if limit < 1:
            raise ValueError("limit must be >= 1.")
        if before_sent_at is not None and before_message_id is None:
            raise ValueError("before_message_id is required when before_sent_at is set.")
        if before_sent_at is None and before_message_id is not None:
            raise ValueError("before_sent_at is required when before_message_id is set.")
        if after_sent_at is not None and after_message_id is None:
            raise ValueError("after_message_id is required when after_sent_at is set.")
        if after_sent_at is None and after_message_id is not None:
            raise ValueError("after_sent_at is required when after_message_id is set.")
        if before_sent_at is not None and after_sent_at is not None:
            raise ValueError("Cannot pass before and after at the same time.")
        query = cls.objects.filter(
            Q(deleted_at=None) | Q(thread_anchor=True), channel_id=channel_id, thread_id=None,
        )
        fetch_limit = limit + 1
        if before_sent_at is not None:
            if before_message_id is None:
                raise ValueError("before_message_id is required when before_sent_at is set.")
            older = await _root_lane_before(
                query,
                before_sent_at=before_sent_at,
                before_message_id=before_message_id,
                fetch_limit=fetch_limit,
            )
            has_more_older = len(older) > limit
            return MessageCursorWindow(
                rows=older[:limit],
                has_more_older=has_more_older,
                has_more_newer=True,
            )
        if after_sent_at is not None:
            if after_message_id is None:
                raise ValueError("after_message_id is required when after_sent_at is set.")
            newer = await _root_lane_after(
                query,
                after_sent_at=after_sent_at,
                after_message_id=after_message_id,
                fetch_limit=fetch_limit,
            )
            has_more_newer = len(newer) > limit
            page = newer[:limit]
            page.reverse()
            return MessageCursorWindow(
                rows=page,
                has_more_older=True,
                has_more_newer=has_more_newer,
            )
        latest = await _latest_root_lane_by_sent_at_and_message_id_desc(
            query, fetch_limit=fetch_limit
        )
        has_more_older = len(latest) > limit
        return MessageCursorWindow(
            rows=latest[:limit],
            has_more_older=has_more_older,
            has_more_newer=False,
        )

    @classmethod
    async def thread_root(cls, message_id: str) -> SyncMessage | None:
        fetched = await execute_raw(
            """WITH RECURSIVE thread_path AS (
                SELECT message_id, parent_message_id FROM sync_messages WHERE message_id = $1
                UNION ALL
                SELECT m.message_id, m.parent_message_id FROM sync_messages m
                JOIN thread_path tp ON m.message_id = tp.parent_message_id
            ) SELECT message_id FROM thread_path WHERE parent_message_id IS NULL LIMIT 1""",
            [message_id],
            using="sync",
        )
        if len(fetched) == 0:
            return None
        parsed = require_json_object(fetched[0], "sync message thread root")
        root_id = parsed.get("message_id")
        if not isinstance(root_id, str) or root_id == "":
            raise ValueError("thread root query returned non-string message_id.")
        return await cls.objects.filter(message_id=root_id).get_or_none()

    @classmethod
    async def first_visible_reply_by_sent_at_and_message_id_desc(cls, thread_id: str) -> Self | None:
        return await cls.objects.filter(
            thread_id=thread_id, deleted_at=None,
        ).order_by("-sent_at", "-message_id").first()

    @classmethod
    async def submit_support_message(
        cls, *, company_id: str, channel_id: str, sender_id: str, message_id: str,
        start_question: bool, persist: Callable[[], Awaitable[MessageRead]],
        build_event: Callable[[MessageRead], PlatformEvent],
    ) -> LaneRun[MessageRead]:
        """В одной транзакции Sync сохраняем сообщение, изменения ветки, квитанцию и событие."""
        async def submit(_scope: LaneScope) -> LaneOutcome[MessageRead]:
            message = await persist()
            if start_question:
                thread = await SyncThread.create(SyncThread(
                    thread_id=message_id,
                    company_id=company_id,
                    channel_id=channel_id,
                    root_message_id=message.message_id,
                    created_by_user_id=sender_id,
                    created_at=message.sent_at,
                    waiting_since=message.sent_at,
                    activity_at=message.sent_at,
                    response_pending=True,
                    is_support_question=True,
                ))
                message.support_thread_id = thread.thread_id
            return LaneOutcome(result=message, events=[build_event(message)])

        return await run_in_lanes(
            [lane_id_for("support", company_id, channel_id)],
            company_id=company_id, using="sync",
            idempotency_key=f"support:{message_id}",
            command_type="sync/support/message",
            actor_user_id=sender_id, result_type=MessageRead, body=submit,
        )

    @classmethod
    async def create_with_contents(
        cls,
        *,
        message_id: str,
        company_id: str,
        channel_id: str,
        thread_id: str | None,
        parent_message_id: str | None,
        call_id: str | None = None,
        sender_user_id: str,
        local_id: str | None = None,
        status: str,
        sent_at: datetime,
        contents: list[MessageContentModel],
        team_response: bool | None = None,
        reply_decision: ReplyDecision | None = None,
        forwarded_from_channel_id: str | None = None,
        forwarded_from_channel_name: str | None = None,
    ) -> SyncMessage:
        message = cls(
            message_id=message_id,
            company_id=company_id,
            channel_id=channel_id,
            thread_id=thread_id,
            parent_message_id=parent_message_id,
            call_id=call_id,
            sender_user_id=sender_user_id,
            local_id=local_id,
            support_team_reply=team_response,
            reply_decision=reply_decision,
            status=status,
            sent_at=sent_at,
            forwarded_from_channel_id=forwarded_from_channel_id,
            forwarded_from_channel_name=forwarded_from_channel_name,
        )
        async with atomic(using="sync"):
            if team_response is not None and thread_id:
                await SyncThread.record_response(thread_id, sent_at, team=team_response)
            created = await cls.objects.create(instance=message)
            for block in contents:
                _ = await SyncMessageContent.objects.create(
                    instance=SyncMessageContent(
                        message_id=message_id,
                        content_type=block.type.value,
                        order_index=block.order,
                        payload=_content_data(block),
                    )
                )
        return created

    @classmethod
    async def replace_contents(
        cls,
        message_id: str,
        contents: list[MessageContentModel],
        edited_at: datetime,
        *,
        expected_edited_at: datetime | None = None,
    ) -> None:
        async with atomic(using="sync"):
            current = await cls._lock_live(message_id)
            if expected_edited_at is not None and current.edited_at != expected_edited_at:
                raise MessageEditConflict("Message changed")
            _ = await SyncMessageContent.objects.filter(message_id=message_id).delete()
            for block in contents:
                _ = await SyncMessageContent.objects.create(
                    instance=SyncMessageContent(
                        message_id=message_id,
                        content_type=block.type.value,
                        order_index=block.order,
                        payload=_content_data(block),
                    )
                )
            _ = await cls.objects.filter(message_id=message_id).update(
                using="sync", edited_at=edited_at
            )

    @classmethod
    async def _lock_live(cls, message_id: str) -> Self:
        current = await cls.objects.filter(message_id=message_id, deleted_at__isnull=True).for_update().get_or_none()
        if current is None:
            raise ValueError("Message is no longer available")
        return current

    @classmethod
    async def set_reaction(
        cls, message_id: str, user_id: str, emoji: str | None, now: datetime,
    ) -> list[ReactionEntry]:
        # Serialize the whole read-modify-write so simultaneous votes cannot erase each other.
        async with atomic(using="sync"):
            current = await cls._lock_live(message_id)
            reactions = [ReactionEntry.model_validate(r) for r in current.reactions if r.get("user_id") != user_id]
            if emoji is not None:
                reactions.append(ReactionEntry(user_id=user_id, emoji=emoji, created_at=now))
            await cls.update_reactions(message_id, reactions)
            return reactions

    @classmethod
    async def soft_delete(cls, message_id: str, deleted_at: datetime, *, support: bool = False) -> str | None:
        """Удалённый вопрос оставляет пустую точку входа в ответы, без контента и превью."""
        async with atomic(using="sync"):
            _ = await cls.objects.filter(message_id=message_id).update(using="sync", deleted_at=deleted_at)
            if not support:
                return None
            thread = (await SyncThread.support_questions([message_id])).get(message_id)
            if thread is None:
                return None
            _ = await SyncMessageContent.objects.filter(message_id=message_id).delete()
            _ = await cls.objects.filter(message_id=message_id).update(
                using="sync", thread_anchor=True, reactions=[], forwarded_from_channel_id=None,
                forwarded_from_channel_name=None, parent_message_id=None,
            )
            return thread.thread_id

    @classmethod
    async def update_reactions(cls, message_id: str, reactions: list[ReactionEntry]) -> None:
        """Пишет reactions сообщения целиком. Нет message_id — ничего не меняет."""
        payload = [
            parse_json_object(reaction.model_dump_json(), "ReactionEntry") for reaction in reactions
        ]
        _ = await cls.objects.filter(message_id=message_id).update(using="sync", reactions=payload)

    @classmethod
    async def channel_lane_summaries_by_channel_id_asc_and_sent_at_desc(
        cls,
        *,
        channel_ids: list[str],
        viewer_user_id: str,
    ) -> dict[str, ChannelLaneSummary]:
        if len(channel_ids) == 0:
            return {}
        id_sql = ", ".join(f"${index}" for index in range(2, 2 + len(channel_ids)))
        mention_param = 2 + len(channel_ids)
        last_id_sql = ", ".join(f"${index}" for index in range(1, 1 + len(channel_ids)))
        base = {
            channel_id: ChannelLaneSummary(
                unread_count=0,
                last_message_preview=None,
                last_message_at=None,
                mention_unread_count=0,
            )
            for channel_id in channel_ids
        }
        unread_rows = await execute_raw(
            """SELECT m.channel_id, count(*)::int AS unread_count,
                (count(*) FILTER (WHERE EXISTS (
                    SELECT 1 FROM sync_message_contents smc
                    WHERE smc.message_id = m.message_id AND smc.content_type = 'text/plain'
                    AND smc.payload->'mentions' @> $"""
            + str(mention_param)
            + """::jsonb
                )))::int AS mention_unread_count
            FROM sync_messages m
            JOIN sync_channel_members mem
            ON mem.channel_id = m.channel_id AND mem.user_id = $1
            WHERE m.channel_id IN ("""
            + id_sql
            + """)
            AND m.thread_id IS NULL AND m.deleted_at IS NULL
            AND m.sender_user_id <> $1
            AND (mem.last_read_at IS NULL OR
                (m.sent_at, m.message_id) > (mem.last_read_at, mem.last_read_message_id))
            GROUP BY m.channel_id""",
            [viewer_user_id, *channel_ids, dumps([viewer_user_id])],
            using="sync",
        )
        for row in unread_rows:
            parsed = require_json_object(row, "sync unread count")
            channel_id = _str_cell(parsed.get("channel_id"), "sync unread channel_id")
            base[channel_id] = ChannelLaneSummary(
                unread_count=_int_cell(parsed.get("unread_count"), "sync unread count"),
                mention_unread_count=_int_cell(parsed.get("mention_unread_count"), "sync mention unread"),
                last_message_preview=None,
                last_message_at=None,
            )
        last_rows = await execute_raw(
            """SELECT DISTINCT ON (m.channel_id) m.channel_id, m.message_id, m.sent_at
            FROM sync_messages m
            WHERE m.channel_id IN ("""
            + last_id_sql
            + """)
            AND m.thread_id IS NULL AND m.deleted_at IS NULL
            ORDER BY m.channel_id, m.sent_at DESC, m.message_id DESC""",
            [*channel_ids],
            using="sync",
        )
        latest: dict[str, tuple[str, datetime]] = {}
        for row in last_rows:
            parsed = require_json_object(row, "sync last message")
            channel_id = _str_cell(parsed.get("channel_id"), "sync last channel_id")
            latest[channel_id] = (
                _str_cell(parsed.get("message_id"), "sync last message_id"),
                _datetime_cell(parsed.get("sent_at"), "sync last sent_at"),
            )
        blocks = await SyncMessageContent.content_models_by_message_id_order_index_and_content_id_asc([key for key, _ in latest.values()])
        for channel_id, (message_id, sent_at) in latest.items():
            prev = base[channel_id]
            base[channel_id] = ChannelLaneSummary(
                unread_count=prev.unread_count,
                last_message_id=message_id,
                last_message_preview=lane_preview(blocks[message_id]),
                last_message_at=sent_at,
                mention_unread_count=prev.mention_unread_count,
            )
        return base


@dataclass(frozen=True)
class MessageCursorWindow[T]:
    """Окно сообщений основной ленты."""

    rows: list[T]
    has_more_older: bool
    has_more_newer: bool


def _content_data(block: MessageContentModel) -> JsonObject:
    return require_json_object(block.data.model_dump(mode="json"), "message content")


def _str_cell(value: JsonValue, label: str) -> str:
    if not isinstance(value, str) or value == "":
        raise ValueError(label)
    return value


async def _latest_root_lane_by_sent_at_and_message_id_desc[TMessage: SyncMessage](
    query: Query[TMessage],
    *,
    fetch_limit: int,
) -> list[TMessage]:
    """Последние сообщения ленты, ORDER BY sent_at DESC, message_id DESC, не больше fetch_limit."""
    return await query.order_by("-sent_at", "-message_id").limit(fetch_limit).all()


async def _root_lane_before[TMessage: SyncMessage](
    query: Query[TMessage],
    *,
    before_sent_at: datetime,
    before_message_id: str,
    fetch_limit: int,
) -> list[TMessage]:
    same_sent_at = await query.filter(sent_at=before_sent_at).order_by("-message_id").all()
    tied = [row for row in same_sent_at if row.message_id < before_message_id]
    if len(tied) >= fetch_limit:
        return tied[:fetch_limit]
    older_sent_at = (
        await query.filter(sent_at__lt=before_sent_at)
        .order_by("-sent_at", "-message_id")
        .limit(fetch_limit - len(tied))
        .all()
    )
    return [*tied, *older_sent_at]


async def _root_lane_after[TMessage: SyncMessage](
    query: Query[TMessage],
    *,
    after_sent_at: datetime,
    after_message_id: str,
    fetch_limit: int,
) -> list[TMessage]:
    same_sent_at = await query.filter(sent_at=after_sent_at).order_by("message_id").all()
    tied = [row for row in same_sent_at if row.message_id > after_message_id]
    if len(tied) >= fetch_limit:
        return tied[:fetch_limit]
    newer_sent_at = (
        await query.filter(sent_at__gt=after_sent_at)
        .order_by("sent_at", "message_id")
        .limit(fetch_limit - len(tied))
        .all()
    )
    return [*tied, *newer_sent_at]


def _int_cell(value: JsonValue, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(label)
    return value


def _datetime_cell(value: JsonValue | datetime, label: str) -> datetime:
    if not isinstance(value, str | datetime):
        raise ValueError(label)
    return parse_instant(value)
