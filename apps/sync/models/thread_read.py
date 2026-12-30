"""Позиция чтения и состояние входящих реплик для текущего участника Sync."""

from __future__ import annotations

import json
from datetime import datetime
from typing import ClassVar

from oxyde import Field as DbField
from oxyde import execute_raw
from pydantic import BaseModel

from core.models.platform_model import PlatformModel, instant_field
from core.types import require_json_object
from core.utils.time import Instant


class ThreadActivity(BaseModel):
    thread_id: str
    message_id: str
    sent_at: Instant
    unread: bool


class SupportPreviewsRead(BaseModel):
    previews: dict[str, str]
    activity: dict[str, ThreadActivity]


class SyncThreadRead(PlatformModel):
    """Персональная позиция внутри ветки. Составной ключ в БД — (thread_id, user_id)."""

    __database_alias__: ClassVar[str | None] = "sync"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "sync_thread_reads"
        unique_together: list[tuple[str, str]] = [("thread_id", "user_id")]

    thread_id: str = DbField(db_pk=True, max_length=64)
    user_id: str = DbField(max_length=200)
    message_id: str = DbField(max_length=64)
    sent_at: datetime = instant_field()

    @classmethod
    async def advance(cls, thread_id: str, user_id: str, message_id: str, sent_at: datetime) -> bool:
        rows = await execute_raw(
            """
            INSERT INTO sync_thread_reads (thread_id, user_id, message_id, sent_at)
            VALUES ($1, $2, $3, $4)
            ON CONFLICT (thread_id, user_id) DO UPDATE SET message_id=excluded.message_id, sent_at=excluded.sent_at
            WHERE (sync_thread_reads.sent_at, sync_thread_reads.message_id)<(excluded.sent_at, excluded.message_id)
            RETURNING thread_id
            """, [thread_id, user_id, message_id, sent_at], using="sync",
        )
        return bool(rows)

    @classmethod
    async def latest_by_sent_at_and_message_id_desc(
        cls, thread_ids: list[str], user_id: str,
    ) -> dict[str, ThreadActivity]:
        if not thread_ids:
            return {}
        rows = await execute_raw(
            """
            SELECT t.thread_id, m.message_id, m.sent_at,
                   r.message_id IS NULL OR (m.sent_at,m.message_id)>(r.sent_at,r.message_id) AS unread
              FROM sync_threads t
              JOIN LATERAL (
                 SELECT message_id,sent_at FROM sync_messages
                  WHERE thread_id=t.thread_id AND channel_id=t.channel_id AND company_id=t.company_id
                    AND deleted_at IS NULL AND sender_user_id<>$1
                  ORDER BY sent_at DESC, message_id DESC LIMIT 1
              ) m ON TRUE
              LEFT JOIN sync_thread_reads r ON r.thread_id=t.thread_id AND r.user_id=$1
             WHERE t.thread_id IN (SELECT jsonb_array_elements_text($2::jsonb))
            """, [user_id, json.dumps(thread_ids)], using="sync",
        )
        items = [ThreadActivity.model_validate(require_json_object(row)) for row in rows]
        return {item.thread_id: item for item in items}
