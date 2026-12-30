"""Точный переход, дедупликация и отзыв доступа для письма в поддержке."""

import asyncio

import pytest

from core.mail.authz.tuples import mailbox_binding_owner_tuple
from core.mail.models import INBOX_FOLDER, StoredMailMessage
from core.worktracker.models import WorkItem
from tests.worktracker.helpers.support_mail import seed_mail


@pytest.mark.asyncio
async def test_mail_queue_dedup_and_revoke(
    worktracker_di, worktracker_client, system_user_id, auth_headers_system, auth_headers_system_user2, unique_id,
):
    binding = await seed_mail(worktracker_di, system_user_id, unique_id)
    api = "/worktracker/api/v1/work-items"

    async def register(uid, headers):
        return await worktracker_client.post(
            f"{api}/register-mail", headers=headers, json={"mailbox_binding_id": binding, "uid": uid}
        )

    assert (await register(1, auth_headers_system_user2)).status_code == 403
    assert (await register(3, auth_headers_system)).status_code in (400, 422)
    rows = await asyncio.gather(*(register(uid, auth_headers_system) for uid in (1, 1, 2)))
    ids = {row.raise_for_status().json()["work_item_id"] for row in rows}
    assert len(ids) == 1
    work_id = ids.pop()
    item = await WorkItem.require_in_company("system", work_id)
    assert item.queue_only and len(item.links) == 1
    assert "Private" not in item.model_dump_json() and "@example.test" not in item.model_dump_json()

    async def resolve():
        return await worktracker_client.get(f"{api}/{work_id}/mail", headers=auth_headers_system)

    assert (await resolve()).raise_for_status().json()["uid"] == 2
    await worktracker_di.authz_service.delete([mailbox_binding_owner_tuple(binding, system_user_id)])
    assert (await resolve()).status_code == 403
    assert (await register(1, auth_headers_system)).status_code == 403
    await worktracker_di.authz_service.write([mailbox_binding_owner_tuple(binding, system_user_id)])
    await StoredMailMessage.delete_by_binding_and_folder(binding, folder=INBOX_FOLDER)
    assert (await resolve()).status_code == 404
