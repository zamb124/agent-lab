"""Почта. Единые описания операций Flows, Sandbox и внешних клиентов."""

from pydantic import BaseModel

from core.capabilities.domain import AccessTarget, CapabilityDomain
from core.clients.mail_client import MailClient
from core.mail.models.contracts import (
    InboundMailMessage,
    MailAttachment,
    MailMessageListResult,
    MailThreadResult,
)
from core.mail.operations import (
    MailAddMemberArgs,
    MailboxBindingArgs,
    MailboxMessageArgs,
    MailConnectPersonalArgs,
    MailCreateMailboxArgs,
    MailHealthcheckArgs,
    MailListBindingsArgs,
    MailListMessagesArgs,
    MailMoveMessageArgs,
    MailPatchBindingArgs,
    MailRemoveMemberArgs,
    MailSaveDraftArgs,
    MailSearchMessagesArgs,
    MailSendArgs,
    MailSetFlagsArgs,
)
from core.types import JsonObject


class MailboxBrief(BaseModel):
    mailbox_binding_id: str
    email_address: str
    is_default: bool
    kind: str


class VisibleMailboxes(BaseModel):
    items: list[MailboxBrief]


MAIL = CapabilityDomain[MailClient](
    "mail",
    target=AccessTarget("mailbox_binding_id"),
    tags=["mail"],
    tool_only=True,
    output={"type": "object"},
)


async def _list_bindings(client: MailClient, _payload: MailListBindingsArgs) -> JsonObject:
    return {"items": await client.list_accessible_bindings()}


MAIL.declare(
    "list_bindings",
    "Mail · list bindings",
    """Доступные почтовые ящики активной компании. Для чтения писем выберите mailbox_binding_id из items. Во внешнем клиенте доступны адрес, вид ящика, его идентификатор и признак основного ящика.""",
    MailListBindingsArgs,
    _list_bindings,
    effects=("read",),
    connected=True,
    public_schema=True,
    response=VisibleMailboxes,
)


async def _create_mailbox(client: MailClient, payload: MailCreateMailboxArgs) -> JsonObject:
    return await client.create_mailbox(
        kind=payload.kind,
        local_part=payload.local_part,
        user_id=payload.user_id,
        email_address=payload.email_address,
        password=payload.password,
        provision=payload.provision,
        sync_enabled=payload.sync_enabled,
        is_default=payload.is_default,
    )


MAIL.declare(
    "create_mailbox",
    "Mail · create mailbox",
    """Создать платформенный ящик на домене компании (только company admin —
MailPermissionError иначе). На сервере провижнится mailbox с паролем,
создаётся binding.

Параметры: `kind` (`role` — общий ящик типа sales/info/support;
`user` — личный ящик сотрудника, тогда `user_id` обязателен по смыслу),
`local_part` (часть до @; пусто → для `user` генерируется из slug),
`password` (опционально; иначе генерируется сервером),
`provision` (false → только binding без создания mailbox на сервере),
`is_default` (сделать дефолтным ящиком пользователя).

Ответ: публичная форма созданного MailboxBinding.""",
    MailCreateMailboxArgs,
    _create_mailbox,
    effects=("create",),
    confirmation_floor="preview",
)


async def _connect_personal(client: MailClient, payload: MailConnectPersonalArgs) -> JsonObject:
    return await client.connect_personal(
        email_address=payload.email_address,
        password=payload.password,
        imap_host=payload.imap_host,
        imap_port=payload.imap_port,
        smtp_host=payload.smtp_host,
        smtp_port=payload.smtp_port,
        use_ssl=payload.use_ssl,
        sync_enabled=payload.sync_enabled,
    )


MAIL.declare(
    "connect_personal",
    "Mail · connect personal",
    """Подключить произвольный внешний ящик по IMAP/SMTP (Gmail, Yandex, свой
сервер — любой провайдер): проверяет логин, создаёт personal connection +
binding, запускает первичный sync. После этого ящик доступен `mail_send`
и всем read-операциям.

Параметры: `email_address`, `password` (пароль приложения), `imap_host`,
`smtp_host`, `imap_port` (993), `smtp_port` (465), `use_ssl`,
`sync_enabled` (false → только отправка).

Ответ: публичная форма созданного MailboxBinding (`connection_scope=personal`).""",
    MailConnectPersonalArgs,
    _connect_personal,
    effects=("create",),
    confirmation_floor="preview",
)


async def _patch_binding(client: MailClient, payload: MailPatchBindingArgs) -> JsonObject:
    return await client.patch_binding(
        payload.mailbox_binding_id,
        sync_enabled=payload.sync_enabled,
        password=payload.password,
        imap_host=payload.imap_host,
        imap_port=payload.imap_port,
        smtp_host=payload.smtp_host,
        smtp_port=payload.smtp_port,
        use_ssl=payload.use_ssl,
        user_id=payload.user_id,
        calendar_color=payload.calendar_color,
    )


MAIL.declare(
    "patch_binding",
    "Mail · patch binding",
    """Обновить настройки существующего ящика: `sync_enabled`, `password`
(с проверкой логина), IMAP/SMTP хосты/порты, `user_id` (переназначение
владельца user-ящика, требует admin), `calendar_color`.

Ответ: публичная форма обновлённого MailboxBinding.""",
    MailPatchBindingArgs,
    _patch_binding,
    effects=("update",),
    confirmation_floor="preview",
)


async def _set_default_binding(client: MailClient, payload: MailboxBindingArgs) -> JsonObject:
    return await client.set_default_binding(payload.mailbox_binding_id)


MAIL.declare(
    "set_default_binding",
    "Mail · set default binding",
    """Сделать user-ящик дефолтным для его владельца (владелец ящика или admin).
Дефолтный ящик используется `mail_send`, когда отправитель не указан.

Ответ: публичная форма MailboxBinding.""",
    MailboxBindingArgs,
    _set_default_binding,
    effects=("update",),
    confirmation_floor="preview",
)


async def _healthcheck_binding(client: MailClient, payload: MailHealthcheckArgs) -> JsonObject:
    return await client.healthcheck_binding(
        payload.mailbox_binding_id,
        password=payload.password,
        imap_host=payload.imap_host,
        imap_port=payload.imap_port,
        smtp_host=payload.smtp_host,
        smtp_port=payload.smtp_port,
        use_ssl=payload.use_ssl,
    )


MAIL.declare(
    "healthcheck_binding",
    "Mail · healthcheck binding",
    """Проверить, что логин ящика работает (только personal-mailbox; владелец
или admin). Опционально — новые `password`/хосты вместо сохранённых.

Ответ: `MailServerHealth` — `provider`, `imap_ok`, `smtp_ok`,
`provision_ok`, `detail`.""",
    MailHealthcheckArgs,
    _healthcheck_binding,
    effects=("read",),
)


async def _list_members(client: MailClient, payload: MailboxBindingArgs) -> JsonObject:
    return {"items": await client.list_members(payload.mailbox_binding_id)}


MAIL.declare(
    "list_members",
    "Mail · list members",
    """Участники role-ящика (shared mailbox): кто имеет доступ помимо владельца.
Ответ: `items` — `user_id`, `role` (`member`/`manager`). Требует
admin-доступа к binding.""",
    MailboxBindingArgs,
    _list_members,
    effects=("read",),
)


async def _add_member(client: MailClient, payload: MailAddMemberArgs) -> JsonObject:
    return await client.add_member(
        payload.mailbox_binding_id, user_id=payload.user_id, role=payload.role
    )


MAIL.declare(
    "add_member",
    "Mail · add member",
    """Дать пользователю доступ к role-ящику: `user_id`, `role`
(`member` — чтение+отправка; `manager` — ещё и управление участниками).
Требует admin-доступа к binding. Ответ: созданный MailboxBindingMember.""",
    MailAddMemberArgs,
    _add_member,
    effects=("update",),
    confirmation_floor="preview",
)


async def _remove_member(client: MailClient, payload: MailRemoveMemberArgs) -> JsonObject:
    return await client.remove_member(payload.mailbox_binding_id, user_id=payload.user_id)


MAIL.declare(
    "remove_member",
    "Mail · remove member",
    """Убрать доступ пользователя к role-ящику. Требует admin-доступа к binding.
Ответ: `removed=true`.""",
    MailRemoveMemberArgs,
    _remove_member,
    effects=("update",),
    confirmation_floor="preview",
)


async def _list_folders(client: MailClient, payload: MailboxBindingArgs) -> JsonObject:
    return await client.list_folders(payload.mailbox_binding_id)


MAIL.declare(
    "list_folders",
    "Mail · list folders",
    """Папки ящика (local-first + IMAP): `folders[]` — `name`, `role`
(`inbox`/`sent`/`drafts`/`trash`/`junk`/`archive`/`other`), `delimiter`,
`unseen_count`, `message_count`; плюс `missing_standard_roles`, `needs_sync`.""",
    MailboxBindingArgs,
    _list_folders,
    effects=("read",),
)


async def _list_messages(client: MailClient, payload: MailListMessagesArgs) -> JsonObject:
    return await client.list_messages(
        mailbox_binding_id=payload.mailbox_binding_id,
        folder=payload.folder,
        limit=payload.limit,
        cursor=payload.cursor,
    )


MAIL.declare(
    "list_messages",
    "Mail · list messages",
    """Список писем в папке ящика (local-first из StoredMailMessage, быстро).
Параметры: `mailbox_binding_id`, `folder` (INBOX по умолчанию),
`limit` (1–200), `cursor` (пагинация).

Ответ: `items` — `uid`, `message_id`, `subject`, `from_address`, `snippet`,
`unread`, `flagged`, `date`, `attachment_count`; `next_cursor`, `has_more`,
`needs_sync` (true → вызови `mail_sync_now` и повтори).""",
    MailListMessagesArgs,
    _list_messages,
    effects=("read",),
    connected=True,
    public_schema=True,
    response=MailMessageListResult,
)


async def _search_messages(client: MailClient, payload: MailSearchMessagesArgs) -> JsonObject:
    return await client.search_messages(
        mailbox_binding_id=payload.mailbox_binding_id,
        q=payload.q,
        folder=payload.folder,
        limit=payload.limit,
        cursor=payload.cursor,
    )


MAIL.declare(
    "search_messages",
    "Mail · search messages",
    """Поиск писем по подстроке (тема/отправитель/тело): `q` обязателен,
опционально `folder`. Ответ — как у `mail_list_messages`.""",
    MailSearchMessagesArgs,
    _search_messages,
    effects=("read",),
    connected=True,
    public_schema=True,
    response=MailMessageListResult,
)


async def _get_message(client: MailClient, payload: MailboxMessageArgs) -> JsonObject:
    return await client.get_message(
        mailbox_binding_id=payload.mailbox_binding_id, uid=payload.uid, folder=payload.folder
    )


MAIL.declare(
    "get_message",
    "Mail · get message",
    """Чтение без изменения флага «прочитано». Открывает письмо по mailbox_binding_id, folder и uid.""",
    MailboxMessageArgs,
    _get_message,
    effects=("read",),
    connected=True,
    public_schema=True,
    response=InboundMailMessage,
)


async def _get_thread(client: MailClient, payload: MailboxMessageArgs) -> JsonObject:
    return await client.get_thread(
        mailbox_binding_id=payload.mailbox_binding_id, uid=payload.uid, folder=payload.folder
    )


MAIL.declare(
    "get_thread",
    "Mail · get thread",
    """Чтение без изменения флага «прочитано». Открывает переписку по mailbox_binding_id, folder и uid исходного письма.""",
    MailboxMessageArgs,
    _get_thread,
    effects=("read",),
    connected=True,
    public_schema=True,
    response=MailThreadResult,
)


async def _sync_now(client: MailClient, payload: MailboxBindingArgs) -> JsonObject:
    return await client.sync_now(payload.mailbox_binding_id)


MAIL.declare(
    "sync_now",
    "Mail · sync now",
    """Запустить синхронизацию ящика с IMAP прямо сейчас (refresh папок +
очередь sync). Ответ: `accepted=true`. Когда вызывать: после отправки,
перед проверкой ответов, при `needs_sync=true` у list/search.""",
    MailboxBindingArgs,
    _sync_now,
    effects=("update",),
    confirmation_floor="preview",
)


async def _send(client: MailClient, payload: MailSendArgs) -> JsonObject:
    return await client.send(
        to_addresses=payload.to_addresses,
        subject=payload.subject,
        body_text=payload.body_text,
        body_html=payload.body_html,
        mailbox_binding_id=payload.mailbox_binding_id,
        from_local_part=payload.from_local_part,
        sender_display_name=payload.sender_display_name,
        in_reply_to=payload.in_reply_to,
        references=payload.references,
        attachments=[
            MailAttachment.model_validate(item.model_dump()) for item in payload.attachments or []
        ],
    )


MAIL.declare(
    "send",
    "Mail · send",
    """Отправить письмо через SMTP ящика активной компании. Внешний эффект —
требует preview-approval; покажи пользователю получателей и тему заранее.

Отправитель резолвится только среди доступных ящиков: `mailbox_binding_id`
или `from_local_part` (local-part ящика компании — role или user); без
обоих — default-ящик пользователя. Отправка из чужого ящика — ошибка.

Параметры:
- `to_addresses` (1–5 валидных email), `subject`, `body_text`
  (обязательная текстовая версия), `body_html` (опционально).
- `sender_display_name` — имя в `From` (`From: Name <addr@dom.tld>`).
- `in_reply_to`, `references` — Message-ID треда для ответа.
- `attachments` — файлы платформы: `[{file_id, filename, content_type}]`.

Ответ: `message_id`, `accepted`, `mailbox_binding_id`, `from_address`.""",
    MailSendArgs,
    _send,
    effects=("external_send",),
    confirmation_floor="approval",
)


async def _save_draft(client: MailClient, payload: MailSaveDraftArgs) -> JsonObject:
    return await client.save_draft(
        mailbox_binding_id=payload.mailbox_binding_id,
        to_addresses=list(payload.to_addresses or []),
        subject=payload.subject,
        body_text=payload.body_text,
        body_html=payload.body_html,
        uid=payload.uid,
        in_reply_to=payload.in_reply_to,
        references=payload.references,
    )


MAIL.declare(
    "save_draft",
    "Mail · save draft",
    """Сохранить письмо в папку Черновики (Drafts) ящика — без отправки.
Подходит для «подготовь, человек проверит и отправит».
`uid` — заменить существующий черновик. Ответ: `uid`, `folder`, `message_id`.""",
    MailSaveDraftArgs,
    _save_draft,
    effects=("create",),
    confirmation_floor="preview",
)


async def _set_flags(client: MailClient, payload: MailSetFlagsArgs) -> JsonObject:
    return await client.set_flags(
        mailbox_binding_id=payload.mailbox_binding_id,
        uid=payload.uid,
        folder=payload.folder,
        seen=payload.seen,
        flagged=payload.flagged,
    )


MAIL.declare(
    "set_flags",
    "Mail · set flags",
    """Изменить флаги письма: `seen` (true/false → прочитано/непрочитано),
`flagged` (true/false → звёздочка). Хотя бы один обязателен.
Ответ: `uid`, `unread`, `flagged`.""",
    MailSetFlagsArgs,
    _set_flags,
    effects=("update",),
    confirmation_floor="preview",
)


async def _move_message(client: MailClient, payload: MailMoveMessageArgs) -> JsonObject:
    return await client.move_message(
        mailbox_binding_id=payload.mailbox_binding_id,
        uid=payload.uid,
        folder=payload.folder,
        destination_folder=payload.destination_folder,
        destination_role=payload.destination_role,
    )


MAIL.declare(
    "move_message",
    "Mail · move message",
    """Переместить письмо в другую папку: `destination_folder` (явное имя) или
`destination_role` (`trash`/`archive`/`junk`/`sent`/`drafts`/`inbox` —
имя резолвится под провайдера ящика). Ответ: `uid`, `folder`,
`destination_folder`, `destination_uid`.""",
    MailMoveMessageArgs,
    _move_message,
    effects=("update",),
    confirmation_floor="preview",
)
