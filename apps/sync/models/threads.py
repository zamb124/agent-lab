"""Тред Sync: таблица и ответы API."""

from __future__ import annotations

import json
from datetime import datetime
from typing import ClassVar, Literal, Self

from oxyde import Field as DbField
from oxyde import Index, atomic, execute_raw
from pydantic import BaseModel, Field

from apps.sync.models.common import UserBrief
from core.models.platform_model import PlatformModel, instant_field
from core.types import require_json_object
from core.utils.time import Instant, utcnow
from core.worktracker.models import TERMINAL_WORK_ITEM_STATES, WorkItemState

QuestionScope = Literal["desk", "mine", "company"]


class QuestionMatch(BaseModel):
    channel_id: str
    root_message_id: str
    created_at: Instant
    support_state: WorkItemState | None
    preview: str | None = None


class QuestionResults(BaseModel):
    items: list[QuestionMatch]
    has_more: bool


class SyncThread(PlatformModel):
    """Строка ``sync_threads``, алиас ``sync``, ``__global_model__``.

    ``channel_id`` ссылается на ``sync_channels.channel_id`` (ON DELETE CASCADE).
    Канал ещё SQLAlchemy, поэтому внешний ключ в модели не объявлен.
    Ответ списка — ``ThreadRow`` без ``company_id``. Карточка — ``ThreadRead``.
    """

    __database_alias__: ClassVar[str | None] = "sync"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "sync_threads"
        indexes: list[Index] = [
            Index(["company_id"]),
            Index(["activity_at", "thread_id"], where="response_pending", name="ix_sync_response_pending"),
            Index(["channel_id"]),
            Index(["root_message_id"], unique=True, where="is_support_question", name="uq_support_question_root"),
            Index(["created_at"], where="is_support_question AND registered_at IS NULL", name="ix_support_pending"),
        ]

    thread_id: str = DbField(db_pk=True, max_length=64)
    company_id: str = DbField(max_length=100)
    channel_id: str = DbField(max_length=64)
    root_message_id: str = DbField(max_length=64)
    created_by_user_id: str = DbField(max_length=64)
    created_at: datetime = instant_field(default_factory=utcnow)
    title: str | None = DbField(default=None, max_length=255)
    is_support_question: bool = DbField(default=False)
    activity_at: datetime | None = instant_field(default=None)
    waiting_since: datetime | None = instant_field(default=None)
    first_answered_at: datetime | None = instant_field(default=None)
    response_pending: bool = DbField(default=False)
    registered_at: datetime | None = instant_field(default=None)
    support_state: WorkItemState | None = DbField(default=None, db_type="TEXT")
    support_updated_at: datetime | None = instant_field(default=None)

    @classmethod
    async def open_for_root(
        cls, candidate: Self, *, author_id: str, register: bool,
    ) -> tuple[Self, bool]:
        """Открытие и явная регистрация сериализуются на одном корне. Старые ответы сохраняют свой адрес."""
        async with atomic(using="sync"):
            rows = await execute_raw(
                """
                SELECT message_id FROM sync_messages
                 WHERE message_id=$1 AND channel_id=$2 AND company_id=$3 AND sender_user_id=$4
                   AND deleted_at IS NULL AND thread_id IS NULL FOR UPDATE
                """, [candidate.root_message_id, candidate.channel_id, candidate.company_id, author_id], using="sync",
            )
            if not rows:
                raise ValueError("Invalid question root")
            threads = await cls.objects.filter(root_message_id=candidate.root_message_id).limit(2).all()
            if len(threads) > 1:
                raise ValueError("Several conversations refer to this message")
            thread = threads[0] if threads else candidate
            if thread.company_id != candidate.company_id or thread.channel_id != candidate.channel_id:
                raise ValueError("Invalid question destination")
            if register and not thread.is_support_question:
                thread.is_support_question = True
                thread.created_by_user_id = author_id
                thread.activity_at = thread.waiting_since = utcnow()
                thread.response_pending = True
                if threads:
                    _ = await cls.set(thread)
            if threads:
                return thread, False
            return await cls.create(thread), True

    @classmethod
    async def record_response(cls, thread_id: str, sent_at: datetime, *, team: bool) -> None:
        """В транзакции сообщения. Порядок задаёт блокировка строки вопроса."""
        rows = await execute_raw(
            """
            UPDATE sync_threads
               SET response_pending = TRUE, activity_at = GREATEST($2, activity_at + interval '1 microsecond'),
                   waiting_since = CASE WHEN $3 THEN NULL ELSE COALESCE(waiting_since, $2) END,
                   first_answered_at = CASE WHEN $3 THEN COALESCE(first_answered_at, $2) ELSE first_answered_at END
             WHERE thread_id = $1 AND is_support_question
               AND (support_state IS NULL OR support_state NOT IN (SELECT jsonb_array_elements_text($4::jsonb)))
            RETURNING thread_id
            """,
            [thread_id, sent_at, team, [state.value for state in TERMINAL_WORK_ITEM_STATES]], using="sync",
        )
        if not rows:
            raise ValueError("This question is closed")

    @classmethod
    async def acknowledge_response(cls, thread_id: str, activity_at: datetime) -> None:
        _ = await cls.objects.filter(thread_id=thread_id, activity_at=activity_at).update(response_pending=False)

    @classmethod
    async def search_questions_by_created_at_and_thread_id_desc(
        cls, query: str, *, visible: dict[str, str], matching: set[str], participant: str | None, limit: int, offset: int,
    ) -> QuestionResults:
        """Пагинация после ACL. Подстрока, а не шаблон LIKE. В результат не попадает текст удалённых корней."""
        rows = await execute_raw(
            """
            SELECT t.channel_id, t.root_message_id, t.created_at, t.support_state
              FROM sync_threads t
              JOIN jsonb_each_text($1::jsonb) AS allowed(channel_id, company_id)
                ON t.channel_id=allowed.channel_id AND t.company_id=allowed.company_id
              JOIN sync_messages m ON m.message_id=t.root_message_id AND m.channel_id=t.channel_id
                 AND m.company_id=t.company_id AND m.thread_id IS NULL
             WHERE t.is_support_question AND (m.deleted_at IS NULL OR m.thread_anchor)
               AND ($6::text IS NULL OR m.sender_user_id=$6 OR EXISTS (
                       SELECT 1 FROM sync_messages reply
                        WHERE reply.thread_id=t.thread_id AND reply.company_id=t.company_id
                          AND reply.channel_id=t.channel_id AND reply.sender_user_id=$6
                          AND reply.deleted_at IS NULL AND reply.support_team_reply IS FALSE
                   ))
               AND ($3='' OR t.channel_id IN (SELECT jsonb_array_elements_text($2::jsonb))
                    OR strpos(lower(t.root_message_id),lower($3))>0
                    OR EXISTS (
                        SELECT 1 FROM sync_message_contents b
                        WHERE b.message_id=t.root_message_id AND b.content_type='text/plain'
                          AND m.deleted_at IS NULL AND strpos(lower(b.payload->>'body'),lower($3))>0
                    ))
             ORDER BY t.created_at DESC,t.thread_id DESC LIMIT $4 OFFSET $5
            """,
            [json.dumps(visible), json.dumps(sorted(matching)), query, limit + 1, offset, participant], using="sync",
        )
        return QuestionResults(
            items=[QuestionMatch.model_validate(require_json_object(row)) for row in rows[:limit]],
            has_more=len(rows) > limit,
        )

    @classmethod
    async def by_roots(cls, channel_id: str, root_ids: list[str]) -> dict[str, Self]:
        if not root_ids:
            return {}
        rows = await cls.objects.filter(channel_id=channel_id, root_message_id__in=root_ids).all()
        return {row.root_message_id: row for row in rows}

    @classmethod
    async def support_questions(cls, root_ids: list[str]) -> dict[str, Self]:
        if not root_ids:
            return {}
        rows = await cls.objects.filter(is_support_question=True, root_message_id__in=root_ids).all()
        return {row.root_message_id: row for row in rows}

    @classmethod
    async def list_questions_by_thread_id_asc(
        cls, *, after: str, limit: int, pending_through: datetime | None = None,
    ) -> list[Self]:
        """Один проход по неизменным ключам. Регистрация и ответ подтверждаются вместе."""
        query = "SELECT * FROM sync_threads WHERE is_support_question AND thread_id > $1"
        params: list[str | int | datetime] = [after, limit]
        if pending_through is not None:
            query += " AND created_at <= $3 AND (registered_at IS NULL OR response_pending)"
            params.append(pending_through)
        rows = await execute_raw(query + " ORDER BY thread_id LIMIT $2", params, using="sync")
        return [cls.model_validate(row) for row in rows]

    @classmethod
    async def apply_support_state(cls, thread_id: str, state: WorkItemState, updated_at: datetime) -> bool:
        """Старое событие или повтор регистрации не могут откатить более свежий статус."""
        rows = await execute_raw(
            """
            UPDATE sync_threads
               SET registered_at = COALESCE(registered_at, NOW()), support_state = $2, support_updated_at = $3
             WHERE thread_id = $1 AND is_support_question
               AND (support_updated_at IS NULL OR support_updated_at < $3)
            RETURNING thread_id
            """,
            [thread_id, state.value, updated_at], using="sync",
        )
        return bool(rows)

    @classmethod
    async def count_in_channel(cls, channel_id: str) -> int:
        return await cls.objects.filter(channel_id=channel_id).count()

    @classmethod
    async def list_in_channel_by_created_at_desc(
        cls,
        channel_id: str,
        *,
        limit: int,
        offset: int,
    ) -> list[Self]:
        """Треды канала, ORDER BY created_at DESC. Окно limit и offset. limit и offset в теле не проверяются."""
        return (
            await cls.objects.filter(
                channel_id=channel_id,
            )
            .order_by("-created_at", "-thread_id")
            .limit(limit)
            .offset(offset)
            .all()
        )

    @classmethod
    async def create(cls, thread: Self) -> Self:
        """Вставляет строку. Повтор того же PK — ошибка хранилища."""
        return await cls.objects.create(instance=thread)


class ThreadRow(BaseModel):
    """Тред в списке и карточке без автора."""

    thread_id: str = Field(description="Идентификатор треда.")
    channel_id: str = Field(description="Канал, в котором находится тред.")
    root_message_id: str = Field(description="Корневое сообщение треда.")
    title: str | None = Field(default=None, description="Опциональный заголовок треда.")
    created_at: Instant = Field(description="Время создания треда.")
    created_by_user_id: str = Field(description="Создатель треда.")


class ThreadRead(BaseModel):
    """Полная информация о треде."""

    thread_id: str = Field(description="Идентификатор треда.")
    channel_id: str = Field(description="Канал, в котором находится тред.")
    root_message_id: str = Field(description="Корневое сообщение треда.")
    title: str | None = Field(
        default=None,
        description="Опциональный заголовок треда.",
    )
    created_at: Instant = Field(description="Время создания треда.")
    created_by: UserBrief = Field(description="Пользователь, создавший тред.")


class ThreadCreate(BaseModel):
    """Создание треда от корневого сообщения."""

    root_message_id: str = Field(description="Корневое сообщение для треда.")
    register_question: bool = Field(default=False, description="Зарегистрировать существующий корень поддержки.")
    title: str | None = Field(
        default=None,
        description="Опциональный заголовок треда.",
    )


class ThreadSummary(BaseModel):
    """Краткое представление треда для списков."""

    thread_id: str = Field(description="Идентификатор треда.")
    channel_id: str = Field(description="Канал треда.")
    root_message_preview: str = Field(
        description="Краткий текстовый превью корневого сообщения.",
    )
    replies_count: int = Field(description="Количество ответов в треде.")
    last_reply_at: Instant | None = Field(
        default=None,
        description="Время последнего ответа.",
    )
