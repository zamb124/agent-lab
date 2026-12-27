"""A task receives only the selected attachment via a private Documents copy."""

from base64 import b64decode

import pytest

from core.clients.service_client import ServiceClientError
from core.files.file_ref import FileRef, stored_file_ref
from core.files.models import FileRecord
from core.mail.authz.tuples import mailbox_binding_owner_tuple
from core.mail.exceptions import MailPermissionError
from core.mail.models.contracts import InboundMailMessage, MailAttachment, MailboxBindingKind
from core.mail.models.mailbox_binding import MailboxBinding
from core.worktracker.models import UserActor, UsersAssignment, WorkItemComment, WorkItemCommentRole
from tests.core.files.corpus.e2e_helpers import capability_files_read_request, file_caller
from tests.fixtures.auth import service_client_asgi_auth_context
from tests.office.access_helpers import create_private_catalog, patch_access_members


@pytest.mark.asyncio
async def test_comment_shares_one_attachment_without_the_mailbox(
    worktracker_di, worktracker_service, office_client, sandbox_client, auth_headers_system,
    auth_headers_system_user2, system_user_id, system_user2_id, unique_id,
) -> None:
    binding_id = f"mb-{unique_id}"
    mailbox = await MailboxBinding.upsert_by_company_and_email(MailboxBinding(
        mailbox_binding_id=binding_id, company_id="system", company_mail_connection_id=unique_id,
        email_address=f"{unique_id}@example.test", local_part=unique_id,
        kind=MailboxBindingKind.USER, user_id=system_user_id,
    ))
    actor = UserActor(user_id=system_user_id)
    task = await worktracker_service.create(
        company_id="system", title=unique_id, created_by=actor,
        assignment=UsersAssignment(user_ids=[system_user2_id]),
    )
    mail = worktracker_di.mail_service
    await worktracker_di.authz_service.write([mailbox_binding_owner_tuple(binding_id, system_user_id)])
    message = InboundMailMessage(
        uid="73", body_text="Confidential conversation", subject="Private subject",
        attachments=[MailAttachment(filename=name, content_type="text/plain", content=data, size=len(data))
                     for name, data in [("schedule.txt", b"Delivery by Friday"), ("budget.txt", b"Secret budget")]],
    )
    with service_client_asgi_auth_context(auth_headers_system):
        ids = await mail._materialize_attachments(
            message, mailbox_binding_id=binding_id, mailbox_email=mailbox.email_address,
        )
    assert len(ids) == 2
    catalog = await create_private_catalog(office_client, auth_headers_system, unique_id)
    copied = await office_client.post(
        f"/documents/api/v1/documents/{ids[0]}/copy", headers=auth_headers_system,
        json={"catalog_id": catalog, "title": "schedule.txt"},
    )
    assert copied.status_code == 200, copied.text
    selected = await FileRecord.get(copied.json()["file_id"])
    assert selected and selected.file_id not in ids.values() and not selected.is_public
    assert selected.catalog_id == catalog
    read = file_caller(sandbox_client.call, capability_files_read_request(
        user_id=system_user2_id, file_ids=[selected.file_id], context_id=unique_id,
    ))
    async def assert_unreadable(file_id: str) -> None:
        with pytest.raises(ServiceClientError) as denied:
            _ = await read("get_bytes", {"file_id": file_id})
        assert denied.value.status_code == 403
        assert "authz_denied" in (denied.value.response_text or "")

    await assert_unreadable(selected.file_id)
    target = f"/documents/api/v1/documents/{selected.file_id}/access"
    await patch_access_members(
        office_client, auth_headers_system, resource_path=target,
        members=[{"user_id": system_user2_id, "relation": "viewer"}],
    )
    await worktracker_service.add_comment(
        company_id="system", work_item_id=task.work_item_id, author=actor, role=WorkItemCommentRole.OPERATOR,
        text="Delivery schedule", files=[stored_file_ref(selected, route_segment="worktracker")],
    )
    comments = await WorkItemComment.list_for_work_item_by_created_at_asc("system", task.work_item_id)
    attachment, = comments[-1].files
    assert attachment.file_id == selected.file_id
    assert all(secret not in comments[-1].model_dump_json() for secret in [
        binding_id, *ids.values(), "Private subject", "Confidential conversation", "budget.txt",
    ])
    with service_client_asgi_auth_context(auth_headers_system_user2):
        with pytest.raises(MailPermissionError):
            await mail.get_message(company_id="system", mailbox_binding_id=binding_id, uid=message.uid, mark_seen=True)
    for original in ids.values():
        await assert_unreadable(original)
    report = FileRef.model_validate(await read("create", {
        "parts": ["# Report", {"file_id": attachment.file_id, "checksum": selected.checksum}],
        "original_name": f"report-{unique_id}.md",
    }))
    assert report.file_id
    document = await FileRecord.get(report.file_id)
    assert document and document.catalog_id and not document.is_public
    encoded = (await read("get_bytes", {"file_id": report.file_id}))["content_base64"]
    assert isinstance(encoded, str)
    text = b64decode(encoded).decode()
    assert "Delivery by Friday" in text and "Secret budget" not in text
    await patch_access_members(office_client, auth_headers_system, resource_path=target, members=[])
    await assert_unreadable(selected.file_id)
