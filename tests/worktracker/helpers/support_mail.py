"""Ролевой ящик локального тестового стенда без подключения к внешней почте."""

from apps.worktracker.di import WorktrackerDi
from core.mail.authz.tuples import mailbox_binding_owner_tuple
from core.mail.models import INBOX_FOLDER, MailboxBinding, MailboxBindingKind, StoredMailMessage
from core.utils.time import utcnow
from core.worktracker.models import UserActor


async def seed_mail(di: WorktrackerDi, owner: str, unique_id: str) -> str:
    queue = await di.work_item_service.ensure_support_queue()
    if queue.work_queue_id not in await di.work_item_service.operator_queue_ids(owner):
        await di.work_item_service.add_queue_member(
            company_id="system", work_queue_id=queue.work_queue_id,
            member=UserActor(user_id=owner), actor_user_id=queue.owner_user_id,
        )
    binding_id = f"mb_{unique_id}"
    _ = await MailboxBinding.upsert_by_company_and_email(MailboxBinding(
        mailbox_binding_id=binding_id, company_id="system", company_mail_connection_id=unique_id,
        email_address=f"{unique_id}@example.test", local_part=unique_id,
        kind=MailboxBindingKind.ROLE, sync_enabled=False,
    ))
    await di.authz_service.write([mailbox_binding_owner_tuple(binding_id, owner)])
    now = utcnow()
    for uid in (1, 2, 3):
        _ = await StoredMailMessage.upsert_by_binding_folder_uid(StoredMailMessage(
            mail_message_id=f"{binding_id}_{uid}", company_id="system", mailbox_binding_id=binding_id,
            uid=uid, folder=INBOX_FOLDER, thread_id=f"<{unique_id}@example.test>" if uid < 3 else "subject:hello",
            subject="Private subject", body_text="Private conversation", synced_at=now, created_at=now,
            message_id=f"<{unique_id}_{uid}@example.test>" if uid < 3 else None,
        ))
    return binding_id
