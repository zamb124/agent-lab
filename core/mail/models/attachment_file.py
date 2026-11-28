"""Файл вложения письма. Таблица ``mail_attachment_files`` в ``platform_shared``."""

from __future__ import annotations

from typing import ClassVar, Self
from uuid import uuid4

from oxyde import Field as DbField
from oxyde import Index
from oxyde.exceptions import UniqueViolationError

from core.models.platform_model import PlatformModel


class MailAttachmentFile(PlatformModel):
    """Один file_id на вложение ящика. Повтор того же file_id — та же строка."""

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    attachment_file_id: str = DbField(db_pk=True, max_length=36)

    class Meta:
        is_table: bool = True
        table_name: str = "mail_attachment_files"
        indexes: list[Index] = [
            Index(
                ["mailbox_binding_id", "mail_uid", "attachment_index"],
                unique=True,
                name="mail_attachment_lookup_uidx",
            ),
        ]

    mailbox_binding_id: str = DbField(max_length=64)
    mail_uid: str = DbField(max_length=512)
    attachment_index: int = DbField()
    file_id: str = DbField(max_length=64)

    @classmethod
    async def for_attachment(
        cls,
        *,
        mailbox_binding_id: str,
        mail_uid: str,
        attachment_index: int,
    ) -> Self | None:
        rows = await cls.objects.filter(
            mailbox_binding_id=mailbox_binding_id,
            mail_uid=mail_uid,
            attachment_index=attachment_index,
        ).limit(2).all()
        if len(rows) > 1:
            raise RuntimeError(
                f"duplicate mail attachment file for {mailbox_binding_id}/{mail_uid}/{attachment_index}"
            )
        if not rows:
            return None
        return rows[0]

    @classmethod
    async def remember(
        cls,
        *,
        mailbox_binding_id: str,
        mail_uid: str,
        attachment_index: int,
        file_id: str,
    ) -> Self:
        if file_id.strip() == "":
            raise ValueError("file_id required for mail attachment index")
        if attachment_index < 0:
            raise ValueError("attachment_index must be >= 0")
        current = await cls.for_attachment(
            mailbox_binding_id=mailbox_binding_id,
            mail_uid=mail_uid,
            attachment_index=attachment_index,
        )
        if current is not None:
            if current.file_id != file_id:
                raise ValueError(
                    f"mail attachment already indexed to a different file: {mailbox_binding_id}/{mail_uid}/{attachment_index}"
                )
            return current
        row = cls(
            attachment_file_id=str(uuid4()),
            mailbox_binding_id=mailbox_binding_id,
            mail_uid=mail_uid,
            attachment_index=attachment_index,
            file_id=file_id,
        )
        try:
            _ = await cls.set(row)
        except UniqueViolationError:
            raced = await cls.for_attachment(
                mailbox_binding_id=mailbox_binding_id,
                mail_uid=mail_uid,
                attachment_index=attachment_index,
            )
            if raced is None or raced.file_id != file_id:
                raise ValueError(
                    f"mail attachment already indexed to a different file: {mailbox_binding_id}/{mail_uid}/{attachment_index}"
                ) from None
            return raced
        return row
