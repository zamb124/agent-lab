"""Сообщения с вложениями file/image и file/document: загрузка в S3, TaskIQ, лента."""

from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest

from tests.sync.api._helpers import create_topic_channel_via_http, upload_platform_file
from tests.sync.api._realtime_helpers import add_member_via_http, http_owner


async def _create_topic_channel(
    sync_client, sync_auth_headers, company_id: str, unique_id: str
) -> str:
    return await create_topic_channel_via_http(
        sync_client,
        sync_auth_headers,
        company_id=company_id,
        unique_id=unique_id,
        suffix="attach",
        channel_name="attach_chan",
    )


@pytest.mark.asyncio
async def test_lost_confirmation_and_parallel_retries_deliver_once(
    sync_client, sync_auth_headers, sync_database: None, company_id: str, unique_id: str,
) -> None:
    channel = await _create_topic_channel(sync_client, sync_auth_headers, company_id, unique_id)
    path = f"/sync/api/v1/channels/{channel}/messages"
    body = {"local_id": str(uuid4()), "contents": [{"type": "text/plain", "data": {"body": "Один раз"}, "order": 0}]}

    async def send(payload):
        return await sync_client.post(path, headers=sync_auth_headers, json=payload)

    attempts = await asyncio.gather(*(send(body) for _ in range(5)))
    original = attempts[0].raise_for_status().json()
    assert all(r.raise_for_status().json() == original for r in attempts)
    assert (await send(body)).raise_for_status().json() == original
    changed = {**body, "contents": [{"type": "text/plain", "data": {"body": "Подмена"}, "order": 0}]}
    assert (await send(changed)).status_code == 409
    assert (await send({**body, "request_id": str(uuid4())})).status_code == 409
    second = (await send({**body, "local_id": str(uuid4())})).raise_for_status().json()
    assert second["message_id"] != original["message_id"]
    feed = (await sync_client.get(path, headers=sync_auth_headers)).raise_for_status().json()
    assert [row["message_id"] for row in feed["items"]] == [original["message_id"], second["message_id"]]
    newest = (await sync_client.get(path, headers=sync_auth_headers, params={"limit": 1})).raise_for_status().json()
    assert newest["next_cursor"] and newest["prev_cursor"] is None
    older = (await sync_client.get(
        path, headers=sync_auth_headers, params={"limit": 1, "before": newest["next_cursor"]},
    )).raise_for_status().json()
    assert older["items"][0]["message_id"] == original["message_id"]
    assert older["prev_cursor"] and older["next_cursor"] is None
    assert older["items"][0]["local_id"] == body["local_id"]
    assert newest["items"][0]["local_id"] not in (body["local_id"], None)


@pytest.mark.asyncio
async def test_history_reconciles_only_the_authors_receipts_across_pages(
    sync_client, sync_auth_headers, sync_database: None, sync_user2_id: str,
    sync_auth_token: str, sync_auth_token_user2: str, company_id: str, unique_id: str,
) -> None:
    channel = await _create_topic_channel(sync_client, sync_auth_headers, company_id, unique_id)
    path = f"/sync/api/v1/channels/{channel}/messages"
    async with http_owner(sync_auth_token) as owner, http_owner(sync_auth_token_user2) as member:
        await add_member_via_http(owner, channel_id=channel, user_id=sync_user2_id)
        receipts = [str(uuid4()) for _ in range(3)]
        expected = {}
        for index, key in enumerate(receipts):
            for actor in (owner, member):
                blocks = [
                    {"type": "text/plain", "data": {"body": f"{index} · {pos}"}, "order": pos}
                    for pos in (0, 1)
                ]
                row = (await actor.post(path, json={"local_id": key, "contents": blocks})).raise_for_status().json()
                assert row["message_id"] not in expected
                expected[row["message_id"]] = (actor, key, row["contents"])
        for reader in (owner, member):
            cursor = None
            seen = set()
            for _ in range(3):
                params = {"limit": 2}
                if cursor:
                    params["before"] = cursor
                page = (await reader.get(path, params=params)).raise_for_status().json()
                assert len(page["items"]) == 2
                for item in page["items"]:
                    message_id = item["message_id"]
                    assert message_id not in seen
                    seen.add(message_id)
                    author, local_id, contents = expected[message_id]
                    assert item.get("local_id") == (local_id if author is reader else None)
                    assert item["contents"] == contents
                    assert [block["order"] for block in item["contents"]] == [0, 1]
                cursor = page["next_cursor"]
            assert cursor is None
            assert seen == set(expected)


@pytest.mark.asyncio
async def test_http_send_message_file_document_list_round_trip(
    sync_client,
    frontend_client,
    sync_auth_headers,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    channel_id = await _create_topic_channel(sync_client, sync_auth_headers, company_id, unique_id)

    pdf_bytes = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
    up = await upload_platform_file(
        frontend_client,
        sync_auth_headers,
        filename="report.pdf",
        content=pdf_bytes,
        content_type="application/pdf",
    )
    assert up.status_code == 200, up.text
    f = up.json()
    file_id = f["file_id"]

    sr = await sync_client.post(
        f"/sync/api/v1/channels/{channel_id}/messages",
        headers=sync_auth_headers,
        json={
            "thread_id": None,
            "parent_message_id": None,
            "contents": [
                {
                    "type": "file/document",
                    "order": 0,
                    "data": {
                        "file_id": file_id,
                        "original_name": "report.pdf",
                        "content_type": "application/pdf",
                        "file_size": f["file_size"],
                    },
                },
            ],
        },
    )
    assert sr.status_code == 201, sr.text

    lr = await sync_client.get(
        f"/sync/api/v1/channels/{channel_id}/messages",
        headers=sync_auth_headers,
    )
    assert lr.status_code == 200
    msgs = lr.json()["items"]
    assert len(msgs) == 1
    assert len(msgs[0]["contents"]) == 1
    c0 = msgs[0]["contents"][0]
    assert c0["type"] == "file/document"
    assert c0["order"] == 0
    assert c0["data"]["file_id"] == file_id
    assert c0["data"]["original_name"] == "report.pdf"
    assert c0["data"]["content_type"] == "application/pdf"
    assert c0["data"]["file_size"] == f["file_size"]


@pytest.mark.asyncio
async def test_http_send_message_file_image_with_text_plain(
    sync_client,
    frontend_client,
    sync_auth_headers,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    channel_id = await _create_topic_channel(sync_client, sync_auth_headers, company_id, unique_id)

    jpeg_bytes = (
        b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
        b"\xff\xdb\x00C\x00"
        b"\xff\xd9"
    )
    up = await upload_platform_file(
        frontend_client,
        sync_auth_headers,
        filename="photo.jpg",
        content=jpeg_bytes,
        content_type="image/jpeg",
    )
    assert up.status_code == 200, up.text
    f = up.json()
    file_id = f["file_id"]

    sr = await sync_client.post(
        f"/sync/api/v1/channels/{channel_id}/messages",
        headers=sync_auth_headers,
        json={
            "thread_id": None,
            "parent_message_id": None,
            "contents": [
                {
                    "type": "text/plain",
                    "order": 0,
                    "data": {"body": "смотри фото"},
                },
                {
                    "type": "file/image",
                    "order": 1,
                    "data": {
                        "file_id": file_id,
                        "original_name": "photo.jpg",
                        "content_type": "image/jpeg",
                        "file_size": f["file_size"],
                    },
                },
            ],
        },
    )
    assert sr.status_code == 201, sr.text

    lr = await sync_client.get(
        f"/sync/api/v1/channels/{channel_id}/messages",
        headers=sync_auth_headers,
    )
    assert lr.status_code == 200
    msgs = lr.json()["items"]
    assert len(msgs) == 1
    contents = msgs[0]["contents"]
    assert len(contents) == 2
    assert contents[0]["type"] == "text/plain"
    assert contents[0]["data"]["body"] == "смотри фото"
    assert contents[1]["type"] == "file/image"
    assert contents[1]["data"]["file_id"] == file_id
    assert contents[1]["data"]["original_name"] == "photo.jpg"
    assert contents[1]["data"]["content_type"] == "image/jpeg"
    assert contents[1]["data"]["file_size"] == f["file_size"]


@pytest.mark.asyncio
async def test_http_send_message_two_file_attachments_one_message(
    sync_client,
    frontend_client,
    sync_auth_headers,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    channel_id = await _create_topic_channel(sync_client, sync_auth_headers, company_id, unique_id)

    up1 = await upload_platform_file(
        frontend_client,
        sync_auth_headers,
        filename="a.txt",
        content=b"alpha",
        content_type="text/plain",
    )
    assert up1.status_code == 200, up1.text
    fa = up1.json()

    up2 = await upload_platform_file(
        frontend_client,
        sync_auth_headers,
        filename="b.txt",
        content=b"beta-longer",
        content_type="text/plain",
    )
    assert up2.status_code == 200, up2.text
    fb = up2.json()

    sr = await sync_client.post(
        f"/sync/api/v1/channels/{channel_id}/messages",
        headers=sync_auth_headers,
        json={
            "thread_id": None,
            "parent_message_id": None,
            "contents": [
                {
                    "type": "file/document",
                    "order": 0,
                    "data": {
                        "file_id": fa["file_id"],
                        "original_name": "a.txt",
                        "content_type": "text/plain",
                        "file_size": fa["file_size"],
                    },
                },
                {
                    "type": "file/document",
                    "order": 1,
                    "data": {
                        "file_id": fb["file_id"],
                        "original_name": "b.txt",
                        "content_type": "text/plain",
                        "file_size": fb["file_size"],
                    },
                },
            ],
        },
    )
    assert sr.status_code == 201, sr.text

    lr = await sync_client.get(
        f"/sync/api/v1/channels/{channel_id}/messages",
        headers=sync_auth_headers,
    )
    assert lr.status_code == 200
    msgs = lr.json()["items"]
    assert len(msgs) == 1
    contents = msgs[0]["contents"]
    assert len(contents) == 2
    assert contents[0]["data"]["file_id"] == fa["file_id"]
    assert contents[1]["data"]["file_id"] == fb["file_id"]
