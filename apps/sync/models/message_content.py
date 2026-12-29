"""Таблица sync."""

from __future__ import annotations

from typing import ClassVar

from oxyde import Field as DbField
from oxyde import Index

from apps.sync.models.messages import MessageContentModel
from core.models.platform_model import PlatformModel
from core.types import JsonObject, parse_json_object, require_json_object


class SyncMessageContent(PlatformModel):
    """Строка ``sync_message_contents``, алиас ``sync``, ``__global_model__``.

    Первичный ключ — ``content_id``. Порядок строки — ``order_index``.
    Тип блока — ``content_type``, тело — ``payload``.
    Ответ API — ``MessageContentModel``, не эта строка.
    """

    __database_alias__: ClassVar[str | None] = "sync"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "sync_message_contents"
        indexes: list[Index] = [
            Index(["message_id"]),
        ]

    message_id: str = DbField(max_length=64)
    content_type: str = DbField(max_length=64)
    order_index: int = DbField(db_type="INTEGER")
    payload: JsonObject = DbField(db_type="JSONB")
    content_id: int | None = DbField(default=None, db_pk=True)

    @classmethod
    async def content_models_by_order_index_and_content_id_asc(
        cls, message_id: str
    ) -> list[MessageContentModel]:
        """Модели содержимого сообщения, не строки таблицы, ORDER BY order_index, content_id ASC. Предела нет. Пустой message_id не проверяется."""
        page = await cls.content_models_by_message_id_order_index_and_content_id_asc([message_id])
        return page[message_id]

    @classmethod
    async def content_models_by_message_id_order_index_and_content_id_asc(cls, message_ids: list[str]) -> dict[str, list[MessageContentModel]]:
        """One ordered query per history page, including empty messages."""
        contents: dict[str, list[MessageContentModel]] = {key: [] for key in message_ids}
        if not contents:
            return contents
        rows = (
            await cls.objects.filter(message_id__in=message_ids)
            .order_by("message_id", "order_index", "content_id")
            .all()
        )
        for row in rows:
            contents[row.message_id].append(_content_model(row))
        return contents


def _content_model(row: SyncMessageContent) -> MessageContentModel:
    raw_body = row.payload
    if isinstance(raw_body, str):
        body = parse_json_object(raw_body, "message content")
    else:
        body = require_json_object(raw_body, "message content")
    return MessageContentModel.model_validate(
        {"type": row.content_type, "data": body, "order": row.order_index}
    )
