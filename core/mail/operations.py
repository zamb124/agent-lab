"""Типизированные команды почтового сервиса."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import Field, field_validator

from core.models import StrictBaseModel
from core.types import JsonValue

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def _validate_addresses(value: JsonValue, field_name: str) -> list[str]:
    if not isinstance(value, list):
        raise TypeError(f"{field_name} must be an array of strings")
    out: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str):
            raise TypeError(f"{field_name}[{index}] must be a string")
        address = item.strip().lower()
        if not _EMAIL_RE.match(address):
            raise ValueError(f"{field_name}[{index}] invalid email: {item!r}")
        out.append(address)
    return out


class MailboxBindingArgs(StrictBaseModel):
    mailbox_binding_id: str = Field(
        ..., min_length=1, description="ID ящика из mail_list_bindings."
    )


class MailListBindingsArgs(StrictBaseModel):
    """Accessible mailboxes — no args."""


class MailCreateMailboxArgs(StrictBaseModel):
    kind: Literal["role", "user"] = Field(
        default="role",
        description="role — общий ящик компании (sales/info/support); user — ящик сотрудника.",
    )
    local_part: str | None = Field(
        default=None,
        description="Часть до @ (например `sales`); для user пусто → slug пользователя.",
    )
    user_id: str | None = Field(default=None, description="Владелец user-ящика.")
    email_address: str | None = Field(
        default=None,
        description="Полный адрес (редко — иначе local_part@домен компании).",
    )
    password: str | None = Field(
        default=None, description="Пароль ящика; пусто → генерируется сервером."
    )
    provision: bool = Field(
        default=True, description="Создать mailbox на почтовом сервере (иначе только binding)."
    )
    sync_enabled: bool = Field(default=True, description="Включить IMAP-sync писем.")
    is_default: bool | None = Field(default=None, description="Сделать дефолтным ящиком владельца.")


class MailConnectPersonalArgs(StrictBaseModel):
    email_address: str = Field(..., min_length=3, description="Адрес внешнего ящика.")
    password: str = Field(..., min_length=1, description="Пароль/пароль приложения.")
    imap_host: str = Field(..., min_length=1, description="IMAP-сервер (imap.gmail.com).")
    smtp_host: str = Field(..., min_length=1, description="SMTP-сервер (smtp.gmail.com).")
    imap_port: int = Field(default=993, ge=1, le=65535, description="IMAP-порт.")
    smtp_port: int = Field(default=465, ge=1, le=65535, description="SMTP-порт.")
    use_ssl: bool = Field(default=True, description="SSL для IMAP/SMTP.")
    sync_enabled: bool = Field(default=True, description="Синхронизировать входящие.")

    @field_validator("email_address", mode="before")
    @classmethod
    def _check_email(cls, value: JsonValue) -> str:
        return _validate_addresses([value], "email_address")[0]


class MailPatchBindingArgs(MailboxBindingArgs):
    sync_enabled: bool | None = Field(default=None, description="Вкл/выкл IMAP-sync.")
    password: str | None = Field(default=None, description="Новый пароль (проверяется логин).")
    imap_host: str | None = Field(default=None, description="Новый IMAP-сервер.")
    imap_port: int | None = Field(default=None, ge=1, le=65535, description="IMAP-порт.")
    smtp_host: str | None = Field(default=None, description="Новый SMTP-сервер.")
    smtp_port: int | None = Field(default=None, ge=1, le=65535, description="SMTP-порт.")
    use_ssl: bool | None = Field(default=None, description="SSL вкл/выкл.")
    user_id: str | None = Field(
        default=None, description="Переназначить владельца user-ящика (admin)."
    )
    calendar_color: str | None = Field(default=None, description="Цвет привязанного календаря.")


class MailHealthcheckArgs(MailboxBindingArgs):
    password: str | None = Field(default=None, description="Новый пароль вместо сохранённого.")
    imap_host: str | None = Field(default=None, description="IMAP-сервер override.")
    imap_port: int | None = Field(default=None, ge=1, le=65535, description="IMAP-порт override.")
    smtp_host: str | None = Field(default=None, description="SMTP-сервер override.")
    smtp_port: int | None = Field(default=None, ge=1, le=65535, description="SMTP-порт override.")
    use_ssl: bool | None = Field(default=None, description="SSL override для IMAP и SMTP.")


class MailAddMemberArgs(MailboxBindingArgs):
    user_id: str = Field(..., min_length=1, description="Пользователь компании.")
    role: Literal["member", "manager"] = Field(
        default="member",
        description="member — чтение+отправка; manager — ещё и управление участниками.",
    )


class MailRemoveMemberArgs(MailboxBindingArgs):
    user_id: str = Field(..., min_length=1, description="Пользователь компании.")


class _FolderArgs(MailboxBindingArgs):
    folder: str = Field(default="INBOX", description="Папка (INBOX, Sent, Trash...).")


class MailboxMessageArgs(_FolderArgs):
    uid: str = Field(..., min_length=1, description="UID письма в folder.")


class MailListMessagesArgs(_FolderArgs):
    limit: int = Field(default=50, ge=1, le=200, description="Размер страницы.")
    cursor: str | None = Field(default=None, description="Курсор пагинации из next_cursor.")


class MailSearchMessagesArgs(MailboxBindingArgs):
    q: str = Field(..., min_length=1, description="Подстрока поиска (тема/отправитель/тело).")
    folder: str | None = Field(default=None, description="Ограничить папкой; пусто — по всем.")
    limit: int = Field(default=50, ge=1, le=200, description="Размер страницы.")
    cursor: str | None = Field(default=None, description="Курсор пагинации из next_cursor.")


class MailAttachmentArgs(StrictBaseModel):
    file_id: str = Field(..., min_length=1, description="ID файла в Files платформы.")
    filename: str = Field(..., min_length=1, description="Имя файла в письме.")
    content_type: str = Field(..., min_length=1, description="MIME-тип (application/pdf).")


class MailSendArgs(StrictBaseModel):
    to_addresses: list[str] = Field(
        ...,
        min_length=1,
        max_length=5,
        description="Получатели — валидные email, 1–5 штук.",
    )
    subject: str = Field(..., min_length=1, description="Тема письма.")
    body_text: str = Field(..., min_length=1, description="Текстовая версия (обязательна).")
    body_html: str | None = Field(default=None, description="HTML-версия письма.")
    mailbox_binding_id: str | None = Field(
        default=None,
        description="Явный mailbox_binding_id отправителя; приоритет над from_local_part.",
    )
    from_local_part: str | None = Field(
        default=None,
        description="local_part ящика отправителя; role-матч предпочтителен.",
    )
    sender_display_name: str | None = Field(
        default=None,
        description="Имя отправителя в заголовке From.",
    )
    in_reply_to: str | None = Field(default=None, description="In-Reply-To Message-ID.")
    references: str | None = Field(default=None, description="References header.")
    attachments: list[MailAttachmentArgs] = Field(
        default_factory=list,
        description="Вложения из файлов платформы: file_id + filename + content_type.",
    )

    @field_validator("to_addresses", mode="before")
    @classmethod
    def _normalize_to_addresses(cls, value: JsonValue) -> list[str]:
        return _validate_addresses(value, "to_addresses")


class MailSaveDraftArgs(MailboxBindingArgs):
    to_addresses: list[str] = Field(
        default_factory=list,
        max_length=5,
        description="Получатели; пусто → черновик на свой адрес.",
    )
    subject: str = Field(default="", description="Тема.")
    body_text: str = Field(default="", description="Текстовая версия.")
    body_html: str | None = Field(default=None, description="HTML-версия.")
    uid: str | None = Field(default=None, description="UID черновика для замены.")
    in_reply_to: str | None = Field(default=None, description="In-Reply-To Message-ID.")
    references: str | None = Field(default=None, description="References header.")

    @field_validator("to_addresses", mode="before")
    @classmethod
    def _normalize_to_addresses(cls, value: JsonValue) -> list[str]:
        return _validate_addresses(value, "to_addresses")


class MailSetFlagsArgs(MailboxMessageArgs):
    seen: bool | None = Field(default=None, description="true → прочитано, false → непрочитано.")
    flagged: bool | None = Field(default=None, description="true/false → звёздочка.")


class MailMoveMessageArgs(MailboxMessageArgs):
    destination_folder: str | None = Field(default=None, description="Явное имя целевой папки.")
    destination_role: Literal["trash", "archive", "junk", "sent", "drafts", "inbox"] | None = Field(
        default=None,
        description="Стандартная роль папки — имя резолвится под провайдера ящика.",
    )
