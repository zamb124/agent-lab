"""Общая активность ветки и персональная позиция чтения участника Sync."""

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
    sent_at: Instant
    reply_count: int
    unread_count: int
    mention_count: int
    unread_message_id: str | None


class SupportPreviewsRead(BaseModel):
    previews: dict[str, str]
    activity: dict[str, ThreadActivity]


class SupportDeskRead(BaseModel):
    thread_id: str
    work_item_id: str | None = None
    claimed_by_user_id: str | None = None
    confirming: bool = False
    contact_user_id: str | None = None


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
    async def activity_by_priority_desc_sent_at_asc(
        cls, thread_ids: list[str], user_id: str,
    ) -> dict[str, ThreadActivity]:
        if not thread_ids:
            return {}
        rows = await execute_raw(
            """
            SELECT t.thread_id, activity.*
              FROM sync_threads t
              LEFT JOIN sync_thread_reads r ON r.thread_id=t.thread_id AND r.user_id=$1
              JOIN LATERAL (
                 WITH replies AS (
                    SELECT m.message_id, m.sent_at, m.sender_user_id <> $1 AND
                           (r.message_id IS NULL OR (m.sent_at,m.message_id)>(r.sent_at,r.message_id)) AS unread
                      FROM sync_messages m
                     WHERE m.thread_id=t.thread_id AND m.channel_id=t.channel_id AND m.company_id=t.company_id
                       AND m.deleted_at IS NULL
                 ), marked AS (
                    SELECT *, CASE WHEN unread THEN EXISTS (
                        SELECT 1 FROM sync_message_contents c
                         WHERE c.message_id=replies.message_id AND c.content_type='text/plain'
                           AND c.payload->'mentions' @> $3::jsonb
                    ) ELSE FALSE END AS mentioned FROM replies
                 )
                 SELECT max(sent_at) OVER () AS sent_at, count(*) OVER () AS reply_count,
                        count(*) FILTER (WHERE unread) OVER () AS unread_count,
                        count(*) FILTER (WHERE mentioned) OVER () AS mention_count,
                        CASE WHEN unread THEN message_id END AS unread_message_id
                   FROM marked
                  ORDER BY mentioned DESC, unread DESC, marked.sent_at, marked.message_id LIMIT 1
              ) activity ON TRUE
             WHERE t.thread_id IN (SELECT jsonb_array_elements_text($2::jsonb))
            """, [user_id, json.dumps(thread_ids), json.dumps([user_id])], using="sync",
        )
        items = [ThreadActivity.model_validate(require_json_object(row)) for row in rows]
        return {item.thread_id: item for item in items}
