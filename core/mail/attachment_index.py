"""Идемпотентный file_id вложения входящего письма."""

from __future__ import annotations

from core.mail.models.attachment_file import MailAttachmentFile


class MailAttachmentFileIndex:
    async def get(
        self,
        *,
        mailbox_binding_id: str,
        mail_uid: str,
        attachment_index: int,
    ) -> str | None:
        row = await MailAttachmentFile.for_attachment(
            mailbox_binding_id=mailbox_binding_id,
            mail_uid=mail_uid,
            attachment_index=attachment_index,
        )
        if row is None:
            return None
        if row.file_id.strip() == "":
            raise ValueError("empty mail attachment file_id index value")
        return row.file_id

    async def set(
        self,
        *,
        mailbox_binding_id: str,
        mail_uid: str,
        attachment_index: int,
        file_id: str,
    ) -> None:
        _ = await MailAttachmentFile.remember(
            mailbox_binding_id=mailbox_binding_id,
            mail_uid=mail_uid,
            attachment_index=attachment_index,
            file_id=file_id,
        )
