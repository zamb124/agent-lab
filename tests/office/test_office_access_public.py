"""Office unified access and public preview — anonymous public API."""

from __future__ import annotations

import pytest

from tests.office.access_helpers import (
    create_private_catalog,
    enable_catalog_link,
    enable_document_link,
    extract_public_token,
    upload_txt_document,
)

pytestmark = [pytest.mark.timeout(120)]


@pytest.mark.asyncio
async def test_patch_binding_access_enables_public_link(
    office_client,
    frontend_client,
    auth_headers_system,
    unique_id,
):
    catalog_id = await create_private_catalog(office_client, auth_headers_system, unique_id)
    file_id = await upload_txt_document(
        office_client,
        auth_headers_system,
        catalog_id=catalog_id,
        title=f"access-binding-{unique_id}",
    )
    patch = await office_client.patch(
        f"/documents/api/v1/documents/{file_id}/access",
        headers=auth_headers_system,
        json={"link_enabled": True, "link_permission": "viewer"},
    )
    assert patch.status_code == 200, patch.text
    body = patch.json()
    assert body["link_enabled"] is True
    assert body["link_permission"] == "viewer"
    assert isinstance(body["public_url"], str)
    assert "/documents/p/" in body["public_url"]


@pytest.mark.asyncio
async def test_public_file_open_without_session(
    office_client,
    frontend_client,
    auth_headers_system,
    unique_id,
):
    catalog_id = await create_private_catalog(office_client, auth_headers_system, unique_id)
    file_id = await upload_txt_document(
        office_client,
        auth_headers_system,
        catalog_id=catalog_id,
        title=f"public-open-{unique_id}",
    )
    token, _body = await enable_document_link(office_client, auth_headers_system, file_id)

    resolve = await office_client.get(f"/documents/api/v1/public/resolve/{token}")
    assert resolve.status_code == 200
    resolve_body = resolve.json()
    assert resolve_body["resource_kind"] == "binding"
    assert resolve_body["file_id"] == file_id

    open_response = await office_client.get(f"/documents/api/v1/public/open/{token}")
    assert open_response.status_code == 200, open_response.text
    open_body = open_response.json()
    assert open_body["file_id"] == file_id
    assert isinstance(open_body.get("download_url"), str)
    assert open_body["download_url"].startswith("http")


@pytest.mark.asyncio
async def test_rotate_link_invalidates_old_token(
    office_client,
    frontend_client,
    auth_headers_system,
    unique_id,
):
    catalog_id = await create_private_catalog(office_client, auth_headers_system, unique_id)
    file_id = await upload_txt_document(
        office_client,
        auth_headers_system,
        catalog_id=catalog_id,
        title=f"rotate-link-{unique_id}",
    )
    first_token, _body = await enable_document_link(office_client, auth_headers_system, file_id)

    rotate = await office_client.post(
        f"/documents/api/v1/documents/{file_id}/access/link/rotate",
        headers=auth_headers_system,
    )
    assert rotate.status_code == 200, rotate.text
    rotated_token = extract_public_token(rotate.json()["public_url"])
    assert rotated_token != first_token

    first_resolve = await office_client.get(f"/documents/api/v1/public/resolve/{first_token}")
    assert first_resolve.status_code == 404

    rotated_open = await office_client.get(f"/documents/api/v1/public/open/{rotated_token}")
    assert rotated_open.status_code == 200


@pytest.mark.asyncio
async def test_public_catalog_hides_binding_without_own_link(
    office_client,
    frontend_client,
    auth_headers_system,
    unique_id,
):
    catalog_id = await create_private_catalog(office_client, auth_headers_system, unique_id)
    visible_file_id = await upload_txt_document(
        office_client,
        auth_headers_system,
        catalog_id=catalog_id,
        title=f"visible-{unique_id}",
    )
    hidden_file_id = await upload_txt_document(
        office_client,
        auth_headers_system,
        catalog_id=catalog_id,
        title=f"hidden-{unique_id}",
    )
    await enable_document_link(office_client, auth_headers_system, visible_file_id)
    catalog_token, _body = await enable_catalog_link(office_client, auth_headers_system, catalog_id)

    items = await office_client.get(f"/documents/api/v1/public/catalog/{catalog_token}/items")
    assert items.status_code == 200
    listed_ids = {row["file_id"] for row in items.json()["items"]}
    assert visible_file_id in listed_ids
    assert hidden_file_id not in listed_ids


@pytest.mark.asyncio
async def test_public_catalog_binding_open_without_session(
    office_client,
    frontend_client,
    auth_headers_system,
    unique_id,
):
    catalog_id = await create_private_catalog(office_client, auth_headers_system, unique_id)
    file_id = await upload_txt_document(
        office_client,
        auth_headers_system,
        catalog_id=catalog_id,
        title=f"catalog-open-{unique_id}",
    )
    await enable_document_link(office_client, auth_headers_system, file_id)
    catalog_token, _body = await enable_catalog_link(office_client, auth_headers_system, catalog_id)

    open_response = await office_client.get(
        f"/documents/api/v1/public/catalog/{catalog_token}/files/{file_id}/open",
    )
    assert open_response.status_code == 200, open_response.text
    open_body = open_response.json()
    assert open_body["file_id"] == file_id
    assert isinstance(open_body.get("download_url"), str)


@pytest.mark.asyncio
async def test_get_binding_access_reflects_catalog_company_visibility(
    office_client,
    frontend_client,
    auth_headers_system,
    unique_id,
):
    catalog_id = await create_private_catalog(office_client, auth_headers_system, unique_id)
    file_id = await upload_txt_document(
        office_client,
        auth_headers_system,
        catalog_id=catalog_id,
        title=f"member-access-{unique_id}",
    )
    get_access = await office_client.get(
        f"/documents/api/v1/documents/{file_id}/access",
        headers=auth_headers_system,
    )
    assert get_access.status_code == 200
    assert get_access.json()["company_visible"] is False


@pytest.mark.asyncio
async def test_public_resolve_catalog_token_returns_catalog_kind(
    office_client,
    frontend_client,
    auth_headers_system,
    unique_id,
):
    catalog_id = await create_private_catalog(office_client, auth_headers_system, unique_id)
    token, _body = await enable_catalog_link(office_client, auth_headers_system, catalog_id)

    resolve = await office_client.get(f"/documents/api/v1/public/resolve/{token}")
    assert resolve.status_code == 200
    body = resolve.json()
    assert body["resource_kind"] == "catalog"
    assert body["file_id"] is None
    assert body["catalog_id"] == catalog_id


@pytest.mark.asyncio
async def test_public_resolve_garbage_token_not_found(
    office_client,
    frontend_client,
    unique_id,
):
    response = await office_client.get(f"/documents/api/v1/public/resolve/not-a-valid-token-{unique_id}")
    assert response.status_code == 404
    assert "link not found" in (response.json().get("detail") or "").lower()


@pytest.mark.asyncio
async def test_public_open_catalog_token_rejected(
    office_client,
    frontend_client,
    auth_headers_system,
    unique_id,
):
    catalog_id = await create_private_catalog(office_client, auth_headers_system, unique_id)
    token, _body = await enable_catalog_link(office_client, auth_headers_system, catalog_id)

    open_response = await office_client.get(f"/documents/api/v1/public/open/{token}")
    assert open_response.status_code == 400
    assert "direct link" in (open_response.json().get("detail") or "").lower()


@pytest.mark.asyncio
async def test_public_catalog_items_with_binding_token_rejected(
    office_client,
    frontend_client,
    auth_headers_system,
    unique_id,
):
    catalog_id = await create_private_catalog(office_client, auth_headers_system, unique_id)
    file_id = await upload_txt_document(
        office_client,
        auth_headers_system,
        catalog_id=catalog_id,
        title=f"wrong-token-{unique_id}",
    )
    binding_token, _body = await enable_document_link(office_client, auth_headers_system, file_id)

    items = await office_client.get(f"/documents/api/v1/public/catalog/{binding_token}/items")
    assert items.status_code == 400
    assert "catalog" in (items.json().get("detail") or "").lower()


@pytest.mark.asyncio
async def test_public_catalog_binding_open_wrong_file_id_not_found(
    office_client,
    frontend_client,
    auth_headers_system,
    unique_id,
):
    catalog_id = await create_private_catalog(office_client, auth_headers_system, unique_id)
    file_id = await upload_txt_document(
        office_client,
        auth_headers_system,
        catalog_id=catalog_id,
        title=f"wrong-bind-{unique_id}",
    )
    await enable_document_link(office_client, auth_headers_system, file_id)
    catalog_token, _body = await enable_catalog_link(office_client, auth_headers_system, catalog_id)

    fake_file_id = f"missing_binding_{unique_id}"
    open_response = await office_client.get(
        f"/documents/api/v1/public/catalog/{catalog_token}/files/{fake_file_id}/open",
    )
    assert open_response.status_code == 404


@pytest.mark.asyncio
async def test_public_catalog_binding_open_without_binding_link_not_found(
    office_client,
    frontend_client,
    auth_headers_system,
    unique_id,
):
    catalog_id = await create_private_catalog(office_client, auth_headers_system, unique_id)
    file_id = await upload_txt_document(
        office_client,
        auth_headers_system,
        catalog_id=catalog_id,
        title=f"no-bind-link-{unique_id}",
    )
    catalog_token, _body = await enable_catalog_link(office_client, auth_headers_system, catalog_id)

    open_response = await office_client.get(
        f"/documents/api/v1/public/catalog/{catalog_token}/files/{file_id}/open",
    )
    assert open_response.status_code == 404


@pytest.mark.asyncio
async def test_public_catalog_binding_open_binding_from_other_catalog_not_found(
    office_client,
    frontend_client,
    auth_headers_system,
    unique_id,
):
    catalog_a = await create_private_catalog(
        office_client,
        auth_headers_system,
        unique_id,
        title_prefix="cat-a",
    )
    catalog_b = await create_private_catalog(
        office_client,
        auth_headers_system,
        unique_id,
        title_prefix="cat-b",
    )
    binding_in_b = await upload_txt_document(
        office_client,
        auth_headers_system,
        catalog_id=catalog_b,
        title=f"other-cat-{unique_id}",
    )
    await enable_document_link(office_client, auth_headers_system, binding_in_b)
    catalog_a_token, _body = await enable_catalog_link(office_client, auth_headers_system, catalog_a)

    open_response = await office_client.get(
        f"/documents/api/v1/public/catalog/{catalog_a_token}/files/{binding_in_b}/open",
    )
    assert open_response.status_code == 404


@pytest.mark.asyncio
async def test_public_open_soft_deleted_binding_not_found(
    office_client,
    frontend_client,
    auth_headers_system,
    unique_id,
):
    catalog_id = await create_private_catalog(office_client, auth_headers_system, unique_id)
    file_id = await upload_txt_document(
        office_client,
        auth_headers_system,
        catalog_id=catalog_id,
        title=f"deleted-open-{unique_id}",
    )
    token, _body = await enable_document_link(office_client, auth_headers_system, file_id)

    delete_response = await office_client.delete(
        f"/documents/api/v1/documents/{file_id}",
        headers=auth_headers_system,
    )
    assert delete_response.status_code == 204

    open_response = await office_client.get(f"/documents/api/v1/public/open/{token}")
    assert open_response.status_code == 404


@pytest.mark.asyncio
async def test_public_routes_work_without_authorization_header(
    office_client,
    frontend_client,
    auth_headers_system,
    unique_id,
):
    catalog_id = await create_private_catalog(office_client, auth_headers_system, unique_id)
    file_id = await upload_txt_document(
        office_client,
        auth_headers_system,
        catalog_id=catalog_id,
        title=f"anon-{unique_id}",
    )
    binding_token, _body = await enable_document_link(office_client, auth_headers_system, file_id)
    catalog_token, _body2 = await enable_catalog_link(office_client, auth_headers_system, catalog_id)

    resolve = await office_client.get(f"/documents/api/v1/public/resolve/{binding_token}")
    assert resolve.status_code == 200

    open_binding = await office_client.get(f"/documents/api/v1/public/open/{binding_token}")
    assert open_binding.status_code == 200

    items = await office_client.get(f"/documents/api/v1/public/catalog/{catalog_token}/items")
    assert items.status_code == 200

    catalog_open = await office_client.get(
        f"/documents/api/v1/public/catalog/{catalog_token}/files/{file_id}/open",
    )
    assert catalog_open.status_code == 200


@pytest.mark.asyncio
async def test_access_routes_require_authentication(
    office_client,
    frontend_client,
    auth_headers_system,
    unique_id,
):
    catalog_id = await create_private_catalog(office_client, auth_headers_system, unique_id)
    file_id = await upload_txt_document(
        office_client,
        auth_headers_system,
        catalog_id=catalog_id,
        title=f"auth-req-{unique_id}",
    )

    catalog_get = await office_client.get(f"/documents/api/v1/catalogs/{catalog_id}/access")
    assert catalog_get.status_code == 401

    binding_get = await office_client.get(f"/documents/api/v1/documents/{file_id}/access")
    assert binding_get.status_code == 401


@pytest.mark.asyncio
async def test_public_open_after_disable_link_not_found(
    office_client,
    frontend_client,
    auth_headers_system,
    unique_id,
):
    catalog_id = await create_private_catalog(office_client, auth_headers_system, unique_id)
    file_id = await upload_txt_document(
        office_client,
        auth_headers_system,
        catalog_id=catalog_id,
        title=f"disabled-open-{unique_id}",
    )
    token, _body = await enable_document_link(office_client, auth_headers_system, file_id)

    disable = await office_client.patch(
        f"/documents/api/v1/documents/{file_id}/access",
        headers=auth_headers_system,
        json={"link_enabled": False},
    )
    assert disable.status_code == 200

    resolve = await office_client.get(f"/documents/api/v1/public/resolve/{token}")
    assert resolve.status_code == 404

    open_response = await office_client.get(f"/documents/api/v1/public/open/{token}")
    assert open_response.status_code == 404


@pytest.mark.asyncio
async def test_catalog_access_peer_patch_forbidden(
    office_client,
    frontend_client,
    auth_headers_system,
    auth_headers_system_user2,
    unique_id,
):
    catalog_id = await create_private_catalog(office_client, auth_headers_system, unique_id)
    patch = await office_client.patch(
        f"/documents/api/v1/catalogs/{catalog_id}/access",
        headers=auth_headers_system_user2,
        json={"link_enabled": True},
    )
    assert patch.status_code == 403
