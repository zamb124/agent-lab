"""E2E кросс-компанейских вложений канала: parent-first authorize_file (files.mdc).

Файл с source_ref.channel_id наследует доступ родителя: FGA-член канала читает
байты из чужой компании, посторонний — deny. Upload в чужой канал идёт tenant'ом
канала через tenant-resolver hook синка (не компанией загружающего).
"""

from __future__ import annotations

import json

import pytest

from apps.sync.models.channel_invite import SyncChannelInvite
from core.files.create_spec import FileCreateSpec, FileSourceKind, FileSourceRef
from core.files.registry import default_retention_for_source
from core.utils.tokens import get_token_service
from core.worktracker.models import UserActor
from tests.core.files.golden.bytes import png_with_text
from tests.files.chunked_upload_helpers import chunked_upload_file
from tests.sync.api._helpers import create_topic_channel_via_http, make_company_user
from tests.sync.conftest import require_sync_di

pytestmark = [pytest.mark.timeout(180)]


def _sync_message_spec_json(channel_id: str) -> str:
    spec = FileCreateSpec(
        source_kind=FileSourceKind.SYNC_MESSAGE,
        source_ref=FileSourceRef(channel_id=channel_id),
        retention=default_retention_for_source(FileSourceKind.SYNC_MESSAGE),
    )
    return spec.model_dump_json()


async def _join_via_invite(sync_client, owner_headers, guest_headers, channel_id: str) -> None:
    ir = await sync_client.put(
        f"/sync/api/v1/channels/{channel_id}/invite",
        headers=owner_headers,
        json={"invite_enabled": True, "rotate": True, "allowed_subdomains": []},
    )
    assert ir.status_code == 200, ir.text
    invite = await SyncChannelInvite.for_channel(channel_id)
    assert invite is not None
    jr = await sync_client.post(
        f"/sync/api/v1/channel-invites/{invite.link_token}/join",
        headers=guest_headers,
    )
    assert jr.status_code == 200, jr.text


async def _send_file_message(sync_client, headers, channel_id: str, file: dict[str, object]) -> None:
    sr = await sync_client.post(
        f"/sync/api/v1/channels/{channel_id}/messages",
        headers=headers,
        json={
            "thread_id": None,
            "parent_message_id": None,
            "contents": [
                {
                    "type": "file/image" if file["content_type"] == "image/png" else "file/document",
                    "order": 0,
                    "data": {
                        "file_id": file["file_id"],
                        "original_name": file["original_name"],
                        "content_type": file["content_type"],
                        "file_size": file["file_size"],
                    },
                }
            ],
        },
    )
    assert sr.status_code == 201, sr.text


@pytest.mark.asyncio
async def test_cross_company_member_reads_and_writes_channel_attachments(
    sync_client,
    frontend_client,
    sync_auth_headers,
    stranger_headers,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    """Owner компании A грузит файл в канал; гость компании B после join по invite
    читает байты и метаданные; посторонний компании C — deny на обоих."""
    channel_id = await create_topic_channel_via_http(
        sync_client, sync_auth_headers,
        company_id=company_id, unique_id=unique_id, suffix="xatt", channel_name="xattach",
    )
    _guest_company, _guest_user, guest_headers = await make_company_user(unique_id, "xguest")
    await _join_via_invite(sync_client, sync_auth_headers, guest_headers, channel_id)
    _stranger_user_id, stranger_h = stranger_headers

    owner_up = await chunked_upload_file(
        sync_client,
        sync_auth_headers,
        content=b"%PDF-1.4 owner bytes",
        original_name="owner-doc.pdf",
        content_type="application/pdf",
        spec_json=_sync_message_spec_json(channel_id),
        files_api_prefix="/sync/api/v1/files",
    )
    assert owner_up.status_code == 200, owner_up.text
    owner_file = owner_up.json()
    await _send_file_message(sync_client, sync_auth_headers, channel_id, owner_file)
    file_id = owner_file["file_id"]

    # Позитив: кросс-компанейский член читает метаданные и байты чужого tenant'а.
    gm = await sync_client.get(
        f"/sync/api/v1/files/{file_id}", headers=guest_headers
    )
    assert gm.status_code == 200, gm.text
    dl = await sync_client.get(
        f"/sync/api/v1/files/download/{file_id}", headers=guest_headers
    )
    assert dl.status_code == 200, dl.text

    # Негатив: посторонний — deny на метаданные и байты.
    sm = await sync_client.get(
        f"/sync/api/v1/files/{file_id}", headers=stranger_h
    )
    assert sm.status_code in (403, 404), sm.text
    sd = await sync_client.get(
        f"/sync/api/v1/files/download/{file_id}", headers=stranger_h
    )
    assert sd.status_code in (403, 404), sd.text


@pytest.mark.asyncio
async def test_cross_company_guest_upload_lands_in_channel_tenant(
    sync_client,
    frontend_client,
    sync_auth_headers,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    """Гость компании B загружает в канал компании A: tenant-resolver hook кладёт
    файл tenant'ом канала; owner компании A читает файл гостя."""
    channel_id = await create_topic_channel_via_http(
        sync_client, sync_auth_headers,
        company_id=company_id, unique_id=unique_id, suffix="xup", channel_name="xupload",
    )
    _gc, _gu, guest_headers = await make_company_user(unique_id, "xupguest")
    await _join_via_invite(sync_client, sync_auth_headers, guest_headers, channel_id)

    guest_up = await chunked_upload_file(
        sync_client,
        guest_headers,
        content=b"guest voice in foreign channel",
        original_name="guest-note.txt",
        content_type="text/plain",
        spec_json=_sync_message_spec_json(channel_id),
        files_api_prefix="/sync/api/v1/files",
    )
    assert guest_up.status_code == 200, guest_up.text
    guest_file = guest_up.json()
    await _send_file_message(sync_client, guest_headers, channel_id, guest_file)

    # Owner читает файл, загруженный кросс-компанейским гостем в его канал.
    om = await sync_client.get(
        f"/sync/api/v1/files/{guest_file['file_id']}", headers=sync_auth_headers
    )
    assert om.status_code == 200, om.text
    od = await sync_client.get(
        f"/sync/api/v1/files/download/{guest_file['file_id']}", headers=sync_auth_headers
    )
    assert od.status_code == 200, od.text


@pytest.mark.asyncio
async def test_stranger_cannot_upload_into_foreign_channel(
    sync_client,
    frontend_client,
    sync_auth_headers,
    stranger_headers,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    """Посторонний без гранта не может даже инициировать upload с чужим channel_id."""
    channel_id = await create_topic_channel_via_http(
        sync_client, sync_auth_headers,
        company_id=company_id, unique_id=unique_id, suffix="xdeny", channel_name="xdeny",
    )
    _su, stranger_h = stranger_headers
    up = await chunked_upload_file(
        sync_client,
        stranger_h,
        content=b"intrusion attempt",
        original_name="evil.txt",
        content_type="text/plain",
        spec_json=_sync_message_spec_json(channel_id),
        files_api_prefix="/sync/api/v1/files",
    )
    assert up.status_code in (403, 404), up.text



@pytest.mark.asyncio
@pytest.mark.parametrize("photo", [True, False], ids=["photo-only", "document-only"])
async def test_private_question_file_follows_the_personal_channel_only(
    sync_client, sync_auth_headers, sync_auth_headers_user2, auth_headers_system_user2, photo: bool,
):
    author = sync_auth_headers_user2
    private = await sync_client.post("/sync/api/v1/support/resolve", headers=author, json={"private": True})
    channel_id = private.raise_for_status().json()["channel_id"]
    queue = await require_sync_di().support_registration.ensure_queue()
    token = get_token_service().create_token(queue.owner_user_id, company_id="system")
    operator = {"Authorization": f"Bearer {token}"}
    content = png_with_text("Question") if photo else b"%PDF-1.4 personal support attachment"
    uploaded = await chunked_upload_file(
        sync_client, author, content=content, original_name="question.png" if photo else "question.pdf",
        content_type="image/png" if photo else "application/pdf",
        spec_json=_sync_message_spec_json(channel_id), files_api_prefix="/sync/api/v1/files",
    )
    document = uploaded.raise_for_status().json()
    await _send_file_message(sync_client, author, channel_id, document)
    page = await sync_client.get(f"/sync/api/v1/channels/{channel_id}/messages", headers=operator)
    message = page.raise_for_status().json()["items"][0]
    assert message["support_thread_id"]
    assert [block["type"] for block in message["contents"]] == ["file/image" if photo else "file/document"]
    desk = await sync_client.post(
        "/sync/api/v1/support/desk", headers=operator, json={"thread_id": message["support_thread_id"]},
    )
    assert desk.raise_for_status().json()["work_item_id"]
    for prefix in ("", "download/"):
        path = f"/sync/api/v1/files/{prefix}{document['file_id']}"
        for headers in (author, operator):
            result = await sync_client.get(path, headers=headers)
            assert result.status_code == 200
            if prefix:
                assert result.content == content
        for headers in (sync_auth_headers, auth_headers_system_user2):
            denied = await sync_client.get(path, headers=headers)
            assert denied.status_code in {403, 404}
            assert content not in denied.content


@pytest.mark.asyncio
async def test_personal_attachment_keeps_channel_visibility_at_upload(sync_client, sync_auth_headers_user2):
    author = sync_auth_headers_user2
    private = await sync_client.post("/sync/api/v1/support/resolve", headers=author, json={"private": True})
    spec = json.loads(_sync_message_spec_json(private.raise_for_status().json()["channel_id"]))
    for extra in (
        {"placement": {"catalog_path": ["Shared"]}},
        {"post_create": {"is_public": True}},
        {"post_create": {"rag_index_namespace": "company"}},
    ):
        result = await sync_client.post("/sync/api/v1/files/uploads", headers=author, json={
            "spec": {**spec, **extra}, "original_name": "question.pdf", "content_type": "application/pdf", "file_size": 1024,
        })
        assert result.status_code == 422, result.text
        assert "upload_id" not in result.text


@pytest.mark.asyncio
@pytest.mark.parametrize(("extension", "mime", "handler"), [
    ("png", "image/png", "image"), ("json", "application/json", "text"), ("pdf", "application/pdf", "onlyoffice"),
])
async def test_office_preview_follows_personal_channel_membership(
    sync_client, office_client, sync_auth_headers_user2, sync_auth_headers, auth_headers_system_user2, system_user2_id,
    worktracker_di, extension: str, mime: str, handler: str,
):
    author = sync_auth_headers_user2
    private = await sync_client.post("/sync/api/v1/support/resolve", headers=author, json={"private": True})
    channel = private.raise_for_status().json()["channel_id"]
    content = {"png": png_with_text("Question"), "json": b'{"question": true}', "pdf": b"%PDF-1.4 personal attachment"}[extension]
    uploaded = await chunked_upload_file(
        sync_client, author, content=content, original_name=f"question.{extension}", content_type=mime,
        spec_json=_sync_message_spec_json(channel), files_api_prefix="/sync/api/v1/files",
    )
    document = uploaded.raise_for_status().json()
    await _send_file_message(sync_client, author, channel, document)
    path = f"/documents/api/v1/files/{document['file_id']}"
    config = f"{path}/editor-config"
    operator = auth_headers_system_user2
    for headers in (sync_auth_headers, operator):
        hidden = await office_client.get(config, headers=headers)
        assert hidden.status_code == 403
        assert document["file_id"] not in hidden.text
    own = (await office_client.get(config, headers=author)).raise_for_status().json()
    assert own["handler"] == handler and not own["capabilities"]["edit"]
    assert (await office_client.post(f"{path}/sync", headers=author, json={})).status_code == 403

    service = worktracker_di.work_item_service
    queue = await service.ensure_support_queue()
    actor = UserActor(user_id=system_user2_id)
    await service.add_queue_member(
        company_id="system", work_queue_id=queue.work_queue_id, member=actor, actor_user_id=queue.owner_user_id,
    )
    try:
        shown = (await office_client.get(config, headers=operator)).raise_for_status().json()
        assert shown["handler"] == handler
        assert all(not shown["capabilities"][key] for key in ("edit", "server_mutations", "sync_on_close"))
        urls = [shown["download_url"]]
        if handler != "onlyoffice":
            urls.append(shown[handler]["stream_url"])
        if handler == "text":
            assert not shown["text"]["edit_mode"] and not shown["text"].get("save_url")
        for url in urls:
            response = await office_client.get(url)
            assert response.status_code == 200 and response.content == content
    finally:
        assert await service.remove_queue_member(
            company_id="system", work_queue_id=queue.work_queue_id, member=actor, actor_user_id=queue.owner_user_id,
        )
    assert (await office_client.get(config, headers=operator)).status_code == 403
    for url in urls:
        denied = await office_client.get(url)
        assert denied.status_code == 403 and content not in denied.content
    assert (await office_client.get(own["download_url"])).content == content
