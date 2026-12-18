"""
Публичный сайт: анонимный доступ к разделу по одной ссылке.

Инварианты: токен живёт на корне, сайт — его опубликованное поддерево, а файл
отдаётся только если встречается в содержимом страницы этого сайта.
"""

from __future__ import annotations

from io import BytesIO

import pytest
from httpx2 import AsyncClient
from PIL import Image

from apps.wiki.content.public_media import public_media_id
from core.config import get_settings
from core.files.create_spec import (
    FileCreateSpec,
    FilePostCreate,
    FileSourceKind,
    FileSourceRef,
)
from core.files.models import FileRecord
from core.files.purge import FilePurgeService
from core.files.registry import default_retention_for_source
from core.files.retention import FileRetentionKind, FileRetentionSpec
from tests.files.chunked_upload_helpers import chunked_upload_file
from tests.fixtures.auth import service_client_asgi_auth_context
from tests.fixtures.s3 import require_s3_configured
from tests.wiki.conftest import API_PREFIX, PAGES_URL

PUBLIC_URL = "/wiki/api/v1/public/pages"

pytestmark = pytest.mark.no_test_doubles


async def _issue_link(wiki_client: AsyncClient, wiki_page_id: str) -> str:
    response = await wiki_client.post(
        f"{PAGES_URL}/{wiki_page_id}/access/link", json={"enabled": True, "permission": "viewer"}
    )
    assert response.status_code == 200, response.text
    return response.json()["url"].rsplit("/", 1)[-1]


async def test_child_page_opens_by_root_token(wiki_client, wiki_client_anonymous, create_page, unique_id):
    root = await create_page(f"Раздел {unique_id}")
    child = await create_page(f"Глава {unique_id}", parent_page_id=root["wiki_page_id"])
    token = await _issue_link(wiki_client, root["wiki_page_id"])

    response = await wiki_client_anonymous.get(f"{PUBLIC_URL}/{token}/pages/{child['wiki_page_id']}")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["wiki_page_id"] == child["wiki_page_id"]
    assert body["parent_page_id"] == root["wiki_page_id"]
    assert body["is_full_width"] is False


async def test_site_tree_lists_published_subtree(
    wiki_client, wiki_client_anonymous, create_page, unique_id
):
    root = await create_page(f"Раздел {unique_id}")
    child = await create_page(f"Глава {unique_id}", parent_page_id=root["wiki_page_id"])
    grandchild = await create_page(f"Пункт {unique_id}", parent_page_id=child["wiki_page_id"])
    token = await _issue_link(wiki_client, root["wiki_page_id"])

    response = await wiki_client_anonymous.get(f"{PUBLIC_URL}/{token}/tree")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["root_page_id"] == root["wiki_page_id"]
    assert [item["wiki_page_id"] for item in body["items"]] == [
        root["wiki_page_id"],
        child["wiki_page_id"],
        grandchild["wiki_page_id"],
    ]
    assert body["items"][0]["has_children"] is True
    assert body["items"][2]["has_children"] is False


async def test_draft_page_hides_its_whole_branch(
    wiki_client, wiki_client_anonymous, create_page, unique_id
):
    root = await create_page(f"Раздел {unique_id}")
    child = await create_page(f"Глава {unique_id}", parent_page_id=root["wiki_page_id"])
    grandchild = await create_page(f"Пункт {unique_id}", parent_page_id=child["wiki_page_id"])
    token = await _issue_link(wiki_client, root["wiki_page_id"])

    unpublished = await wiki_client.patch(
        f"{PAGES_URL}/{child['wiki_page_id']}", json={"is_published": False}
    )

    assert unpublished.status_code == 200, unpublished.text
    tree = await wiki_client_anonymous.get(f"{PUBLIC_URL}/{token}/tree")
    assert [item["wiki_page_id"] for item in tree.json()["items"]] == [root["wiki_page_id"]]
    assert (
        await wiki_client_anonymous.get(f"{PUBLIC_URL}/{token}/pages/{child['wiki_page_id']}")
    ).status_code == 404
    assert (
        await wiki_client_anonymous.get(f"{PUBLIC_URL}/{token}/pages/{grandchild['wiki_page_id']}")
    ).status_code == 404


async def test_page_outside_site_is_not_available(
    wiki_client, wiki_client_anonymous, create_page, unique_id
):
    root = await create_page(f"Раздел {unique_id}")
    stranger = await create_page(f"Другая {unique_id}")
    token = await _issue_link(wiki_client, root["wiki_page_id"])

    response = await wiki_client_anonymous.get(
        f"{PUBLIC_URL}/{token}/pages/{stranger['wiki_page_id']}"
    )

    assert response.status_code == 404


async def test_deleted_child_leaves_the_site(
    wiki_client, wiki_client_anonymous, create_page, unique_id
):
    root = await create_page(f"Раздел {unique_id}")
    child = await create_page(f"Глава {unique_id}", parent_page_id=root["wiki_page_id"])
    token = await _issue_link(wiki_client, root["wiki_page_id"])

    assert (await wiki_client.delete(f"{PAGES_URL}/{child['wiki_page_id']}")).status_code == 204

    assert (
        await wiki_client_anonymous.get(f"{PUBLIC_URL}/{token}/pages/{child['wiki_page_id']}")
    ).status_code == 404
    tree = await wiki_client_anonymous.get(f"{PUBLIC_URL}/{token}/tree")
    assert [item["wiki_page_id"] for item in tree.json()["items"]] == [root["wiki_page_id"]]


async def test_child_markdown_is_available_by_root_token(
    wiki_client, wiki_client_anonymous, create_page, unique_id
):
    root = await create_page(f"Раздел {unique_id}")
    child = await create_page(
        f"Глава {unique_id}",
        markdown="# Глава\n\nТекст главы.",
        parent_page_id=root["wiki_page_id"],
    )
    token = await _issue_link(wiki_client, root["wiki_page_id"])

    response = await wiki_client_anonymous.get(
        f"{PUBLIC_URL}/{token}/pages/{child['wiki_page_id']}/markdown"
    )

    assert response.status_code == 200, response.text
    assert response.json()["markdown"].startswith("# Глава")


async def test_site_tree_for_unknown_token_returns_404(wiki_client_anonymous):
    response = await wiki_client_anonymous.get(f"{PUBLIC_URL}/not-a-real-token/tree")

    assert response.status_code == 404


def _wiki_image_spec() -> FileCreateSpec:
    return FileCreateSpec(
        source_kind=FileSourceKind.PLATFORM_AUXILIARY,
        source_ref=FileSourceRef(),
        retention=FileRetentionSpec(kind=FileRetentionKind.PLATFORM_DEFAULT),
        post_create=FilePostCreate(is_public=False),
    )


async def _upload_private_image(
    wiki_di, payload: bytes, name: str, *, spec: FileCreateSpec | None = None
) -> str:
    record = await wiki_di.files_service.create(
        spec or _wiki_image_spec(),
        payload,
        original_name=name,
        content_type="image/png",
    )
    assert record.is_public is False
    return record.file_id


async def _put_image_content(wiki_client: AsyncClient, wiki_page_id: str, *file_ids: str) -> None:
    response = await wiki_client.put(
        f"{PAGES_URL}/{wiki_page_id}/content",
        json={
            "content": {
                "type": "doc",
                "content": [
                    {
                        "type": "image",
                        "attrs": {
                            "src": f"/wiki/api/v1/files/download/{file_id}",
                            "file_id": file_id,
                        },
                    }
                    for file_id in file_ids
                ],
            }
        },
    )
    assert response.status_code == 200, response.text


def _cover_png() -> bytes:
    png_buf = BytesIO()
    Image.new("RGB", (800, 600), (200, 60, 60)).save(png_buf, format="PNG")
    return png_buf.getvalue()


async def test_shared_image_survives_removal_purge_and_restore(
    wiki_client, wiki_client_anonymous, wiki_di, wiki_domain_context, wiki_namespace, create_page, unique_id
):
    _ = wiki_domain_context
    require_s3_configured()
    first = (await create_page(f"Смета {unique_id}"))["wiki_page_id"]
    second = (await create_page(f"Отчёт {unique_id}"))["wiki_page_id"]
    payload = _cover_png()
    spec = FileCreateSpec(
        source_kind=FileSourceKind.WIKI_PAGE,
        source_ref=FileSourceRef(namespace_id=wiki_namespace, wiki_page_id=first),
        retention=FileRetentionSpec(kind=FileRetentionKind.WIKI_PAGE),
        post_create=FilePostCreate(is_public=False),
    )
    image = await _upload_private_image(wiki_di, payload, f"chart-{unique_id}.png", spec=spec)
    await _put_image_content(wiki_client, first, image, image)
    await _put_image_content(wiki_client, second, image)
    first_link = await _issue_link(wiki_client, first)
    second_link = await _issue_link(wiki_client, second)

    async def check_occurrences(token: str, count: int) -> None:
        url = f"{PUBLIC_URL}/{token}"
        page = await wiki_client_anonymous.get(url)
        assert page.status_code == 200, page.text
        assert image not in page.text
        blocks = page.json()["content"]["content"]
        alias = public_media_id(token, image)
        assert [node["attrs"]["src"] for node in blocks] == [f"{url}/files/{alias}?v=lg"] * count
        original = await wiki_client_anonymous.get(f"{url}/files/{alias}")
        assert original.status_code == 200
        assert original.content == payload

    await check_occurrences(first_link, 2)
    await _put_image_content(wiki_client, first, image)
    versions = await wiki_client.get(f"{PAGES_URL}/{first}/revisions")
    revision_id = versions.json()["items"][0]["wiki_revision_id"]
    settings = get_settings().files
    assert settings.retention.purge_enabled
    result = await FilePurgeService(settings).purge_expired_batch()
    assert not result.failed_file_ids
    await check_occurrences(first_link, 1)
    await check_occurrences(second_link, 1)
    restored = await wiki_client.post(f"{API_PREFIX}/revisions/{revision_id}/restore")
    assert restored.status_code == 200, restored.text
    await check_occurrences(first_link, 2)
    await check_occurrences(second_link, 1)


async def test_image_of_published_page_is_served_by_token(
    wiki_client, wiki_client_anonymous, wiki_di, wiki_domain_context, create_page, unique_id
):
    _ = wiki_domain_context
    require_s3_configured()
    page = await create_page(f"Раздел {unique_id}")
    payload = _cover_png()
    file_id = await _upload_private_image(wiki_di, payload, f"cover-{unique_id}.png")
    await _put_image_content(wiki_client, page["wiki_page_id"], file_id)
    token = await _issue_link(wiki_client, page["wiki_page_id"])

    public_page = await wiki_client_anonymous.get(f"{PUBLIC_URL}/{token}")
    assert public_page.status_code == 200, public_page.text
    image = public_page.json()["content"]["content"][0]
    alias = image["attrs"]["file_id"]
    assert alias and file_id not in public_page.text
    assert (await wiki_client_anonymous.get(f"{PUBLIC_URL}/{token}/files/{file_id}")).status_code == 404
    markdown = await wiki_client_anonymous.get(f"{PUBLIC_URL}/{token}/markdown")
    assert markdown.status_code == 200 and file_id not in markdown.text
    assert image["attrs"]["src"] in markdown.json()["markdown"]
    assert image["attrs"]["src"] == f"{PUBLIC_URL}/{token}/files/{alias}?v=lg"

    file_response = await wiki_client_anonymous.get(f"{PUBLIC_URL}/{token}/files/{alias}")

    assert file_response.status_code == 200, file_response.text
    assert file_response.content == payload

    variant_response = await wiki_client_anonymous.get(
        f"{PUBLIC_URL}/{token}/files/{alias}?v=sm!sq"
    )
    assert variant_response.status_code == 200, variant_response.text
    assert variant_response.headers["content-type"] == "image/webp"
    assert variant_response.content != payload
    assert "no-store" in file_response.headers["cache-control"]
    assert "no-store" in variant_response.headers["cache-control"]
    url = f"{PUBLIC_URL}/{token}/files/{alias}"
    part = await wiki_client_anonymous.get(url, headers={"Range": "bytes=0-7"})
    assert part.status_code == 206 and part.content == payload[:8]
    assert "no-store" in part.headers["cache-control"]

    cleared = await wiki_client.put(
        f"{PAGES_URL}/{page['wiki_page_id']}/content",
        json={"content": {"type": "doc", "content": [{"type": "paragraph"}]}},
    )
    assert cleared.status_code == 200, cleared.text
    assert (await wiki_client_anonymous.get(f"{PUBLIC_URL}/{token}")).status_code == 200
    for target in (url, url + "?v=sm!sq", image["attrs"]["src"]):
        assert (await wiki_client_anonymous.get(target)).status_code == 404
    assert (await wiki_client_anonymous.get(url, headers={"Range": "bytes=0-7"})).status_code == 404


async def test_file_outside_site_content_is_not_served(
    wiki_client, wiki_client_anonymous, wiki_di, wiki_domain_context, create_page, unique_id
):
    _ = wiki_domain_context
    require_s3_configured()
    page = await create_page(f"Раздел {unique_id}")
    stranger_file_id = await _upload_private_image(
        wiki_di, f"stranger-{unique_id}".encode("utf-8"), f"stranger-{unique_id}.png"
    )
    token = await _issue_link(wiki_client, page["wiki_page_id"])

    response = await wiki_client_anonymous.get(f"{PUBLIC_URL}/{token}/files/{stranger_file_id}")

    assert response.status_code == 404


async def test_image_becomes_unavailable_when_page_is_unpublished(
    wiki_client, wiki_client_anonymous, wiki_di, wiki_domain_context, create_page, unique_id
):
    _ = wiki_domain_context
    require_s3_configured()
    root = await create_page(f"Раздел {unique_id}")
    child = await create_page(f"Глава {unique_id}", parent_page_id=root["wiki_page_id"])
    file_id = await _upload_private_image(
        wiki_di, f"child-image-{unique_id}".encode("utf-8"), f"child-{unique_id}.png"
    )
    await _put_image_content(wiki_client, child["wiki_page_id"], file_id)
    token = await _issue_link(wiki_client, root["wiki_page_id"])
    alias = public_media_id(token, file_id)
    assert (
        await wiki_client_anonymous.get(f"{PUBLIC_URL}/{token}/files/{alias}")
    ).status_code == 200

    unpublished = await wiki_client.patch(
        f"{PAGES_URL}/{child['wiki_page_id']}", json={"is_published": False}
    )

    assert unpublished.status_code == 200, unpublished.text
    assert (
        await wiki_client_anonymous.get(f"{PUBLIC_URL}/{token}/files/{alias}")
    ).status_code == 404


async def test_full_width_page_reports_width_publicly(
    wiki_client, wiki_client_anonymous, create_page, unique_id
):
    page = await create_page(f"Раздел {unique_id}")
    token = await _issue_link(wiki_client, page["wiki_page_id"])

    patched = await wiki_client.patch(
        f"{PAGES_URL}/{page['wiki_page_id']}", json={"is_full_width": True}
    )

    assert patched.status_code == 200, patched.text
    response = await wiki_client_anonymous.get(f"{PUBLIC_URL}/{token}")
    assert response.json()["is_full_width"] is True


async def test_sync_screenshot_publication_is_scoped_and_revocable(
    wiki_client, wiki_client_anonymous, create_page, sync_client, auth_headers_system, wiki_namespace, unique_id,
):
    channel = await sync_client.post(
        "/sync/api/v1/channels/", headers=auth_headers_system,
        json={"namespace": wiki_namespace, "type": "topic", "name": unique_id, "is_private": True},
    )
    assert channel.status_code == 201, channel.text
    channel_id = channel.json()["channel_id"]
    spec = FileCreateSpec(
        source_kind=FileSourceKind.SYNC_MESSAGE,
        source_ref=FileSourceRef(channel_id=channel_id),
        retention=default_retention_for_source(FileSourceKind.SYNC_MESSAGE),
    )
    payload = _cover_png()
    ids: list[str] = []
    for name in ("selected", "private"):
        upload = await chunked_upload_file(
            sync_client, auth_headers_system, content=payload, original_name=f"{name}.png",
            content_type="image/png", spec_json=spec.model_dump_json(), files_api_prefix="/sync/api/v1/files",
        )
        assert upload.status_code == 200, upload.text
        ids.append(upload.json()["file_id"])
    selected, sibling = ids
    page_id = (await create_page(unique_id))["wiki_page_id"]
    await _put_image_content(wiki_client, page_id, sibling)
    await _put_image_content(wiki_client, page_id, selected)
    token = await _issue_link(wiki_client, page_id)
    url = f"{PUBLIC_URL}/{token}"
    for endpoint in (url, url + "/markdown"):
        page = await wiki_client_anonymous.get(endpoint)
        assert page.status_code == 200
        assert all(value not in page.text for value in (channel_id, selected, sibling, "private.png"))
    target = f"{url}/files/{public_media_id(token, selected)}"
    original = await wiki_client_anonymous.get(target)
    assert original.status_code == 200 and original.content == payload
    assert (await wiki_client_anonymous.get(f"{url}/files/{public_media_id(token, sibling)}")).status_code == 404
    renewed = await _issue_link(wiki_client, page_id)
    assert public_media_id(token, selected) != public_media_id(renewed, selected)
    for suffix in ("", "?v=lg"):
        assert (await wiki_client_anonymous.get(target + suffix)).status_code == 404


async def test_editor_cannot_publish_another_users_private_image(
    wiki_client, wiki_client_anonymous, wiki_di, create_page, auth_headers_system_user2, unique_id,
):
    name = f"private-{unique_id}.png"
    with service_client_asgi_auth_context(auth_headers_system_user2):
        image = await _upload_private_image(wiki_di, _cover_png(), name)
    page = await create_page(unique_id)
    await _put_image_content(wiki_client, page["wiki_page_id"], image)
    token = await _issue_link(wiki_client, page["wiki_page_id"])
    url = f"{PUBLIC_URL}/{token}"
    for key in (image, public_media_id(token, image)):
        for suffix in ("", "?v=lg"):
            assert (await wiki_client_anonymous.get(f"{url}/files/{key}{suffix}")).status_code == 404
    stored, = await FileRecord.list_alive_by_original_name_by_created_at_desc("system", name, limit=2)
    assert stored.file_id == image and not stored.is_public
