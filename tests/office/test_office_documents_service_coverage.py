"""
Полное интеграционное покрытие BFF documents (office): PostgreSQL platform_office, shared (company/user),
S3/SeaweedFS, Redis (callback dedupe), без моков внутренних компонентов платформы.
"""

from __future__ import annotations

import time
from urllib.parse import quote

import jwt
import pytest

from apps.office.config import get_office_settings
from apps.office.services.callback_token import encode_callback_context_token
from apps.office.services.minimal_ooxml import minimal_pptx_bytes, minimal_xlsx_bytes
from apps.office.services.onlyoffice_jwt import encode_download_token
from core.models.identity_models import Company, User
from tests.office.helpers import upload_office_file_bytes

pytestmark = [pytest.mark.timeout(120)]


def _decode_editor_config_token(body: dict[str, object]) -> dict[str, object]:
    onlyoffice = body.get("onlyoffice")
    if not isinstance(onlyoffice, dict):
        raise AssertionError("onlyoffice payload required")
    token = onlyoffice.get("token")
    if not isinstance(token, str):
        raise AssertionError("onlyoffice.token must be str")
    secret = get_office_settings().office.jwt_secret
    payload: dict[str, object] = jwt.decode(token, secret, algorithms=["HS256"])  # pyright: ignore[reportAssignmentType]
    return payload


def _editor_document_file_type(cfg: dict[str, object]) -> str:
    document_raw = cfg["document"]
    if not isinstance(document_raw, dict):
        raise AssertionError("document must be object")
    file_type = document_raw.get("fileType")
    if not isinstance(file_type, str):
        raise AssertionError("document.fileType must be str")
    return file_type


async def _first_accessible_catalog_id(office_client, headers: dict[str, str]) -> str:
    r = await office_client.get("/documents/api/v1/catalogs", headers=headers)
    assert r.status_code == 200
    items = r.json()["items"]
    if not items:
        cr = await office_client.post(
            "/documents/api/v1/catalogs",
            headers=headers,
            json={"title": "integration-catalog"},
        )
        assert cr.status_code == 200
        return cr.json()["catalog_id"]
    return items[0]["catalog_id"]


async def _dedicated_catalog_id(
    office_client,
    headers: dict[str, str],
    unique_id: str,
) -> str:
    cr = await office_client.post(
        "/documents/api/v1/catalogs",
        headers=headers,
        json={"title": f"coverage-{unique_id}"},
    )
    assert cr.status_code == 200
    return cr.json()["catalog_id"]


@pytest.mark.asyncio
async def test_documents_list_requires_catalog_id(office_client, auth_headers_system):
    r = await office_client.get(
        "/documents/api/v1/documents",
        headers=auth_headers_system,
    )
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_documents_list_multiple_catalog_ids(
    office_client, auth_headers_system, unique_id
):
    cr1 = await office_client.post(
        "/documents/api/v1/catalogs",
        headers=auth_headers_system,
        json={"title": f"M1 {unique_id}"},
    )
    cr2 = await office_client.post(
        "/documents/api/v1/catalogs",
        headers=auth_headers_system,
        json={"title": f"M2 {unique_id}"},
    )
    assert cr1.status_code == 200
    assert cr2.status_code == 200
    id1 = cr1.json()["catalog_id"]
    id2 = cr2.json()["catalog_id"]
    d1 = await office_client.post(
        "/documents/api/v1/documents/empty",
        headers=auth_headers_system,
        json={"title": f"D1 {unique_id}", "catalog_id": id1},
    )
    assert d1.status_code == 200
    bid1 = d1.json()["file_id"]

    r_both = await office_client.get(
        "/documents/api/v1/documents",
        headers=auth_headers_system,
        params=[("catalog_ids", id1), ("catalog_ids", id2)],
    )
    assert r_both.status_code == 200
    items_both = r_both.json()["items"]
    ids_both = {x["file_id"] for x in items_both}
    assert bid1 in ids_both

    r_second_only = await office_client.get(
        "/documents/api/v1/documents",
        headers=auth_headers_system,
        params=[("catalog_ids", id2)],
    )
    assert r_second_only.status_code == 200
    items_second = r_second_only.json()["items"]
    ids_second = {x["file_id"] for x in items_second}
    assert bid1 not in ids_second


@pytest.mark.asyncio
async def test_company_members_lists_company_from_shared_storage(
    office_client,
    auth_headers_system,
    system_user_id,
    frontend_di,
):
    company_id = "system"
    for _attempt in range(5):
        company = await Company.get(company_id)
        if company is None:
            raise AssertionError("system company must exist")
        if system_user_id not in company.members:
            from tests.fixtures.auth import set_test_company_member_roles

            await set_test_company_member_roles(
                frontend_di.authz_service,
                company_id=company_id,
                user_id=system_user_id,
                roles=["owner", "admin"],
            )

        user = await User.get(system_user_id)
        if user is None:
            raise AssertionError(f"system user must exist: {system_user_id}")

        # Roster system разрастается тестовыми пользователями: одна страница
        # не покрывает всех — собираем все страницы по контракту OffsetPage.
        rows = []
        offset = 0
        while True:
            response = await office_client.get(
                "/documents/api/v1/company-members",
                headers=auth_headers_system,
                params={"limit": 200, "offset": offset},
            )
            assert response.status_code == 200
            payload = response.json()
            rows.extend(payload["items"])
            offset += len(payload["items"])
            if offset >= payload["total"] or not payload["items"]:
                break
        assert isinstance(rows, list)
        member_ids = {row["user_id"] for row in rows}
        if system_user_id in member_ids:
            for row in rows:
                assert "name" in row
                assert "roles" in row
                assert isinstance(row["roles"], list)
            return

    assert system_user_id in member_ids


@pytest.mark.asyncio
async def test_catalogs_crud_and_list_contains_file_count(
    office_client, auth_headers_system, unique_id
):
    title = f"Cat {unique_id}"
    cr = await office_client.post(
        "/documents/api/v1/catalogs",
        headers=auth_headers_system,
        json={"title": title},
    )
    assert cr.status_code == 200
    body = cr.json()
    catalog_id = body["catalog_id"]
    assert body["title"] == title
    assert body["is_owner"] is True
    assert body["company_visible"] is True

    lr = await office_client.get(
        "/documents/api/v1/catalogs",
        headers=auth_headers_system,
    )
    assert lr.status_code == 200
    items = lr.json()["items"]
    found = next((x for x in items if x["catalog_id"] == catalog_id), None)
    assert found is not None
    assert found["file_count"] == 0
    assert found["owner_user_id"]
    assert found["company_visible"] is True

    gr = await office_client.get(
        f"/documents/api/v1/catalogs/{catalog_id}",
        headers=auth_headers_system,
    )
    assert gr.status_code == 200
    assert gr.json()["catalog_id"] == catalog_id

    renamed_title = f"CatRenamed {unique_id}"
    pr = await office_client.patch(
        f"/documents/api/v1/catalogs/{catalog_id}",
        headers=auth_headers_system,
        json={"title": renamed_title},
    )
    assert pr.status_code == 200
    assert pr.json()["title"] == renamed_title

    pr_vis = await office_client.patch(
        f"/documents/api/v1/catalogs/{catalog_id}",
        headers=auth_headers_system,
        json={"company_visible": False},
    )
    assert pr_vis.status_code == 200
    assert pr_vis.json()["company_visible"] is False

    pr_back = await office_client.patch(
        f"/documents/api/v1/catalogs/{catalog_id}",
        headers=auth_headers_system,
        json={"company_visible": True, "title": renamed_title},
    )
    assert pr_back.status_code == 200
    assert pr_back.json()["company_visible"] is True

    dr = await office_client.delete(
        f"/documents/api/v1/catalogs/{catalog_id}",
        headers=auth_headers_system,
    )
    assert dr.status_code == 204

    gr2 = await office_client.get(
        f"/documents/api/v1/catalogs/{catalog_id}",
        headers=auth_headers_system,
    )
    assert gr2.status_code == 404


@pytest.mark.asyncio
async def test_catalog_delete_409_when_contains_documents(
    office_client, auth_headers_system, unique_id
):
    cr_cat = await office_client.post(
        "/documents/api/v1/catalogs",
        headers=auth_headers_system,
        json={"title": f"WithFiles {unique_id}"},
    )
    assert cr_cat.status_code == 200
    catalog_id = cr_cat.json()["catalog_id"]

    doc = await office_client.post(
        "/documents/api/v1/documents/empty",
        headers=auth_headers_system,
        json={"title": f"InCat {unique_id}", "catalog_id": catalog_id},
    )
    assert doc.status_code == 200

    dr = await office_client.delete(
        f"/documents/api/v1/catalogs/{catalog_id}",
        headers=auth_headers_system,
    )
    assert dr.status_code == 409


@pytest.mark.asyncio
async def test_empty_document_requires_explicit_catalog_id(
    office_client, auth_headers_system, unique_id
):
    a = await office_client.post(
        "/documents/api/v1/catalogs",
        headers=auth_headers_system,
        json={"title": f"Only {unique_id}"},
    )
    assert a.status_code == 200

    r = await office_client.post(
        "/documents/api/v1/documents/empty",
        headers=auth_headers_system,
        json={"title": f"Amb {unique_id}"},
    )
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_catalog_access_member_can_view_after_patch(
    office_client,
    auth_headers_system,
    auth_headers_system_user2,
    system_user2_id,
    unique_id,
):
    cr_cat = await office_client.post(
        "/documents/api/v1/catalogs",
        headers=auth_headers_system,
        json={"title": f"Shared {unique_id}", "company_visible": False},
    )
    assert cr_cat.status_code == 200
    catalog_id = cr_cat.json()["catalog_id"]

    blocked = await office_client.get(
        "/documents/api/v1/documents",
        params={"catalog_id": catalog_id},
        headers=auth_headers_system_user2,
    )
    assert blocked.status_code == 403

    add = await office_client.patch(
        f"/documents/api/v1/catalogs/{catalog_id}/access",
        headers=auth_headers_system,
        json={"members": [{"user_id": system_user2_id, "relation": "viewer"}]},
    )
    assert add.status_code == 200
    members = add.json()["members"]
    ids = {m["user_id"] for m in members}
    assert system_user2_id in ids

    ok = await office_client.get(
        "/documents/api/v1/documents",
        params={"catalog_id": catalog_id},
        headers=auth_headers_system_user2,
    )
    assert ok.status_code == 200

    patch_denied = await office_client.patch(
        f"/documents/api/v1/catalogs/{catalog_id}",
        headers=auth_headers_system_user2,
        json={"title": f"Hacked {unique_id}"},
    )
    assert patch_denied.status_code == 403

    add_denied = await office_client.patch(
        f"/documents/api/v1/catalogs/{catalog_id}/access",
        headers=auth_headers_system_user2,
        json={"members": [{"user_id": system_user2_id, "relation": "viewer"}]},
    )
    assert add_denied.status_code == 403


@pytest.mark.asyncio
async def test_catalog_company_visible_default_allows_company_peer_documents(
    office_client,
    auth_headers_system,
    auth_headers_system_user2,
    unique_id,
):
    cr_cat = await office_client.post(
        "/documents/api/v1/catalogs",
        headers=auth_headers_system,
        json={"title": f"Pub {unique_id}"},
    )
    assert cr_cat.status_code == 200
    assert cr_cat.json()["company_visible"] is True
    catalog_id = cr_cat.json()["catalog_id"]
    ok = await office_client.get(
        "/documents/api/v1/documents",
        params={"catalog_id": catalog_id},
        headers=auth_headers_system_user2,
    )
    assert ok.status_code == 200


@pytest.mark.asyncio
async def test_catalog_access_members_forbidden_when_company_visible(
    office_client,
    auth_headers_system,
    system_user2_id,
    unique_id,
):
    cr_cat = await office_client.post(
        "/documents/api/v1/catalogs",
        headers=auth_headers_system,
        json={"title": f"PubMem {unique_id}", "company_visible": True},
    )
    assert cr_cat.status_code == 200
    catalog_id = cr_cat.json()["catalog_id"]
    add = await office_client.patch(
        f"/documents/api/v1/catalogs/{catalog_id}/access",
        headers=auth_headers_system,
        json={"members": [{"user_id": system_user2_id, "relation": "viewer"}]},
    )
    assert add.status_code == 400


@pytest.mark.asyncio
async def test_get_catalog_detail_includes_company_visible(
    office_client, auth_headers_system, unique_id
):
    cr = await office_client.post(
        "/documents/api/v1/catalogs",
        headers=auth_headers_system,
        json={"title": f"Detail {unique_id}", "company_visible": False},
    )
    assert cr.status_code == 200
    catalog_id = cr.json()["catalog_id"]
    assert cr.json()["company_visible"] is False
    gr = await office_client.get(
        f"/documents/api/v1/catalogs/{catalog_id}",
        headers=auth_headers_system,
    )
    assert gr.status_code == 200
    body = gr.json()
    assert body["catalog_id"] == catalog_id
    assert body["company_visible"] is False


@pytest.mark.asyncio
async def test_peer_sees_company_visible_catalog_in_list(
    office_client,
    auth_headers_system,
    auth_headers_system_user2,
    unique_id,
):
    title = f"PubPeer {unique_id}"
    cr1 = await office_client.post(
        "/documents/api/v1/catalogs",
        headers=auth_headers_system,
        json={"title": title, "company_visible": True},
    )
    assert cr1.status_code == 200
    catalog_id = cr1.json()["catalog_id"]
    lr = await office_client.get(
        "/documents/api/v1/catalogs",
        headers=auth_headers_system_user2,
    )
    assert lr.status_code == 200
    items = lr.json()["items"]
    ids = {x["catalog_id"] for x in items}
    assert catalog_id in ids
    found = next(x for x in items if x["catalog_id"] == catalog_id)
    assert found["company_visible"] is True
    assert found["title"] == title


@pytest.mark.asyncio
async def test_private_catalog_not_listed_for_peer(
    office_client,
    auth_headers_system,
    auth_headers_system_user2,
    unique_id,
):
    cr1 = await office_client.post(
        "/documents/api/v1/catalogs",
        headers=auth_headers_system,
        json={"title": f"PrivPeer {unique_id}", "company_visible": False},
    )
    assert cr1.status_code == 200
    catalog_id = cr1.json()["catalog_id"]
    lr = await office_client.get(
        "/documents/api/v1/catalogs",
        headers=auth_headers_system_user2,
    )
    assert lr.status_code == 200
    ids = {x["catalog_id"] for x in lr.json()["items"]}
    assert catalog_id not in ids


@pytest.mark.asyncio
async def test_patch_company_visible_forbidden_for_non_owner(
    office_client,
    auth_headers_system,
    auth_headers_system_user2,
    unique_id,
):
    cr = await office_client.post(
        "/documents/api/v1/catalogs",
        headers=auth_headers_system,
        json={"title": f"OwnPatch {unique_id}", "company_visible": True},
    )
    assert cr.status_code == 200
    catalog_id = cr.json()["catalog_id"]
    pr = await office_client.patch(
        f"/documents/api/v1/catalogs/{catalog_id}",
        headers=auth_headers_system_user2,
        json={"company_visible": False},
    )
    assert pr.status_code == 403


@pytest.mark.asyncio
async def test_catalog_access_patch_replaces_members(
    office_client,
    auth_headers_system,
    system_user2_id,
    unique_id,
):
    cr_cat = await office_client.post(
        "/documents/api/v1/catalogs",
        headers=auth_headers_system,
        json={"title": f"Members {unique_id}", "company_visible": False},
    )
    assert cr_cat.status_code == 200
    catalog_id = cr_cat.json()["catalog_id"]

    gr0 = await office_client.get(
        f"/documents/api/v1/catalogs/{catalog_id}/access",
        headers=auth_headers_system,
    )
    assert gr0.status_code == 200
    assert gr0.json()["company_visible"] is False
    assert gr0.json()["members"] == []

    add = await office_client.patch(
        f"/documents/api/v1/catalogs/{catalog_id}/access",
        headers=auth_headers_system,
        json={"members": [{"user_id": system_user2_id, "relation": "viewer"}]},
    )
    assert add.status_code == 200
    gr1 = await office_client.get(
        f"/documents/api/v1/catalogs/{catalog_id}/access",
        headers=auth_headers_system,
    )
    assert gr1.status_code == 200
    members = gr1.json()["members"]
    ids = {m["user_id"] for m in members}
    assert system_user2_id in ids
    assert any(m["user_id"] == system_user2_id and m["relation"] == "viewer" for m in members)

    rm = await office_client.patch(
        f"/documents/api/v1/catalogs/{catalog_id}/access",
        headers=auth_headers_system,
        json={"members": []},
    )
    assert rm.status_code == 200

    gr2 = await office_client.get(
        f"/documents/api/v1/catalogs/{catalog_id}/access",
        headers=auth_headers_system,
    )
    assert gr2.status_code == 200
    ids2 = {m["user_id"] for m in gr2.json()["members"]}
    assert system_user2_id not in ids2


@pytest.mark.asyncio
async def test_delete_catalog_forbidden_for_non_owner(
    office_client, auth_headers_system, auth_headers_system_user2, unique_id
):
    cr = await office_client.post(
        "/documents/api/v1/catalogs",
        headers=auth_headers_system,
        json={"title": f"NoDel {unique_id}"},
    )
    assert cr.status_code == 200
    catalog_id = cr.json()["catalog_id"]
    dr = await office_client.delete(
        f"/documents/api/v1/catalogs/{catalog_id}",
        headers=auth_headers_system_user2,
    )
    assert dr.status_code == 403


@pytest.mark.asyncio
async def test_catalog_access_patch_does_not_remove_owner(
    office_client, auth_headers_system, unique_id
):
    cr_cat = await office_client.post(
        "/documents/api/v1/catalogs",
        headers=auth_headers_system,
        json={"title": f"Own {unique_id}"},
    )
    catalog_id = cr_cat.json()["catalog_id"]
    owner_user_id = cr_cat.json()["owner_user_id"]
    rm = await office_client.patch(
        f"/documents/api/v1/catalogs/{catalog_id}/access",
        headers=auth_headers_system,
        json={"members": []},
    )
    assert rm.status_code == 200
    detail = await office_client.get(
        f"/documents/api/v1/catalogs/{catalog_id}",
        headers=auth_headers_system,
    )
    assert detail.status_code == 200
    assert detail.json()["owner_user_id"] == owner_user_id
    assert detail.json()["is_owner"] is True
    assert all(m["user_id"] != owner_user_id for m in rm.json()["members"])


@pytest.mark.asyncio
async def test_office_download_rejects_invalid_and_mismatched_tokens(office_client):
    secret = get_office_settings().office.jwt_secret
    r0 = await office_client.get(
        "/documents/api/v1/office-download?token=not-a-jwt",
    )
    assert r0.status_code == 401

    now = int(time.time())
    no_binding = jwt.encode(
        {
            "typ": "office_dl",
            "file_id": "file_x",
            "company_id": "system",
            "iat": now,
            "exp": now + 120,
        },
        secret,
        algorithm="HS256",
    )
    r1 = await office_client.get(
        f"/documents/api/v1/office-download?token={quote(no_binding, safe='')}",
    )
    assert r1.status_code == 401

    wrong_file = encode_download_token(
        file_id="a" * 64,
        company_id="system",
        secret=secret,
        ttl_seconds=120,
    )
    r2 = await office_client.get(
        f"/documents/api/v1/office-download?token={quote(wrong_file, safe='')}",
    )
    assert r2.status_code == 403


@pytest.mark.asyncio
async def test_upload_rejects_empty_file(office_client, auth_headers_system, unique_id):
    with pytest.raises(ValueError, match="empty content"):
        await upload_office_file_bytes(
            office_client,
            auth_headers_system,
            filename=f"empty-{unique_id}.txt",
            content=b"",
            content_type="text/plain",
        )


@pytest.mark.asyncio
async def test_onlyoffice_callback_invalid_context_token_401(office_client):
    r = await office_client.post(
        "/documents/api/v1/onlyoffice/callback?token=not-a-valid-jwt",
        json={"status": 1},
    )
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_onlyoffice_callback_requires_bearer_and_accepts_status_without_save(
    office_client, office_di, auth_headers_system, unique_id
):
    catalog_id = await _first_accessible_catalog_id(office_client, auth_headers_system)
    cr = await office_client.post(
        "/documents/api/v1/documents/empty",
        headers=auth_headers_system,
        json={"title": f"Cb meta {unique_id}", "catalog_id": catalog_id},
    )
    assert cr.status_code == 200
    file_id = cr.json()["file_id"]

    integ = get_office_settings().office
    ctx_tok = encode_callback_context_token(
        file_id=file_id,
        company_id="system",
        namespace="default",
        secret=integ.jwt_secret,
        ttl_seconds=3600,
    )

    no_auth = await office_client.post(
        f"/documents/api/v1/onlyoffice/callback?token={quote(ctx_tok, safe='')}",
        json={"status": 1},
    )
    assert no_auth.status_code == 401

    record = await office_di.files_service.get(file_id)
    assert record is not None
    key = await office_di.onlyoffice_sessions.join(file_id, record.checksum)
    payload = {"status": 1, "key": key}
    bearer = jwt.encode({"payload": payload}, integ.jwt_secret, algorithm="HS256")
    ok = await office_client.post(
        f"/documents/api/v1/onlyoffice/callback?token={quote(ctx_tok, safe='')}",
        headers={"Authorization": f"Bearer {bearer}"},
        json=payload,
    )
    assert ok.status_code == 200
    assert ok.json()["error"] == 0

    body_token = jwt.encode(payload, integ.jwt_secret, algorithm="HS256")
    ok_body_token = await office_client.post(
        f"/documents/api/v1/onlyoffice/callback?token={quote(ctx_tok, safe='')}",
        json={"token": body_token},
    )
    assert ok_body_token.status_code == 200
    assert ok_body_token.json()["error"] == 0


@pytest.mark.asyncio
async def test_editor_and_rename_404_unknown_binding(
    office_client, auth_headers_system, unique_id
):
    fake_id = "deadbeef" * 8
    er = await office_client.get(
        f"/documents/api/v1/documents/{fake_id}/editor-config",
        headers=auth_headers_system,
    )
    assert er.status_code == 404

    pr = await office_client.patch(
        f"/documents/api/v1/documents/{fake_id}",
        headers=auth_headers_system,
        json={"title": f"Nope {unique_id}"},
    )
    assert pr.status_code == 404


@pytest.mark.asyncio
async def test_get_catalog_unknown_returns_404(office_client, auth_headers_system):
    r = await office_client.get(
        "/documents/api/v1/catalogs/" + ("c" * 64),
        headers=auth_headers_system,
    )
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_office_download_token_mismatch_file_id(
    office_client, auth_headers_system, unique_id
):
    catalog_id = await _first_accessible_catalog_id(office_client, auth_headers_system)
    cr = await office_client.post(
        "/documents/api/v1/documents/empty",
        headers=auth_headers_system,
        json={"title": f"Tok {unique_id}", "catalog_id": catalog_id},
    )
    assert cr.status_code == 200
    _created_file_id = cr.json()["file_id"]
    assert isinstance(_created_file_id, str) and len(_created_file_id) > 0
    secret = get_office_settings().office.jwt_secret
    bad = encode_download_token(
        file_id="file_wrong_id_on_purpose",
        company_id="system",
        secret=secret,
        ttl_seconds=120,
    )
    r = await office_client.get(
        f"/documents/api/v1/office-download?token={quote(bad, safe='')}",
    )
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_editor_config_jwt_matches_uploaded_xlsx(
    office_client, auth_headers_system, unique_id
):
    catalog_id = await _dedicated_catalog_id(office_client, auth_headers_system, unique_id)
    uploaded = await upload_office_file_bytes(
        office_client,
        auth_headers_system,
        filename=f"upload-{unique_id}.xlsx",
        content=minimal_xlsx_bytes(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    file_id = str(uploaded["file_id"])
    up = await office_client.post(
        "/documents/api/v1/documents",
        headers=auth_headers_system,
        json={"file_id": file_id, "title": f"X {unique_id}", "catalog_id": catalog_id},
    )
    assert up.status_code == 200
    file_id = up.json()["file_id"]

    lr = await office_client.get(
        "/documents/api/v1/documents",
        params={"catalog_id": catalog_id},
        headers=auth_headers_system,
    )
    assert lr.status_code == 200
    row = next(i for i in lr.json()["items"] if i["file_id"] == file_id)
    assert row["file_category"] == "spreadsheet"
    assert row["onlyoffice_document_type"] == "cell"

    er = await office_client.get(
        f"/documents/api/v1/documents/{file_id}/editor-config",
        headers=auth_headers_system,
    )
    assert er.status_code == 200
    cfg = _decode_editor_config_token(er.json())
    assert cfg["documentType"] == "cell"
    assert _editor_document_file_type(cfg) == "xlsx"


@pytest.mark.asyncio
async def test_editor_config_jwt_matches_uploaded_pptx(
    office_client, auth_headers_system, unique_id
):
    catalog_id = await _dedicated_catalog_id(office_client, auth_headers_system, unique_id)
    uploaded = await upload_office_file_bytes(
        office_client,
        auth_headers_system,
        filename=f"deck-{unique_id}.pptx",
        content=minimal_pptx_bytes(),
        content_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
    )
    file_id = str(uploaded["file_id"])
    up = await office_client.post(
        "/documents/api/v1/documents",
        headers=auth_headers_system,
        json={"file_id": file_id, "title": f"P {unique_id}", "catalog_id": catalog_id},
    )
    assert up.status_code == 200
    file_id = up.json()["file_id"]

    lr = await office_client.get(
        "/documents/api/v1/documents",
        params={"catalog_id": catalog_id},
        headers=auth_headers_system,
    )
    row = next(i for i in lr.json()["items"] if i["file_id"] == file_id)
    assert row["file_category"] == "presentation"
    assert row["onlyoffice_document_type"] == "slide"

    er = await office_client.get(
        f"/documents/api/v1/documents/{file_id}/editor-config",
        headers=auth_headers_system,
    )
    assert er.status_code == 200
    cfg = _decode_editor_config_token(er.json())
    assert cfg["documentType"] == "slide"
    assert _editor_document_file_type(cfg) == "pptx"


@pytest.mark.asyncio
async def test_editor_config_jwt_matches_uploaded_csv(
    office_client, auth_headers_system, unique_id
):
    catalog_id = await _first_accessible_catalog_id(office_client, auth_headers_system)
    csv_body = b"a,b\n1,2\n"
    uploaded = await upload_office_file_bytes(
        office_client,
        auth_headers_system,
        filename=f"grid-{unique_id}.csv",
        content=csv_body,
        content_type="text/csv",
    )
    file_id = str(uploaded["file_id"])
    up = await office_client.post(
        "/documents/api/v1/documents",
        headers=auth_headers_system,
        json={"file_id": file_id, "catalog_id": catalog_id},
    )
    assert up.status_code == 200
    file_id = up.json()["file_id"]

    er = await office_client.get(
        f"/documents/api/v1/documents/{file_id}/editor-config",
        headers=auth_headers_system,
    )
    assert er.status_code == 200
    cfg = _decode_editor_config_token(er.json())
    assert cfg["documentType"] == "cell"
    assert _editor_document_file_type(cfg) == "csv"


@pytest.mark.asyncio
async def test_upload_filename_blob_spreadsheet_mime_stores_cell_and_editor_cell(
    office_client, auth_headers_system, unique_id
):
    catalog_id = await _dedicated_catalog_id(office_client, auth_headers_system, unique_id)
    uploaded = await upload_office_file_bytes(
        office_client,
        auth_headers_system,
        filename="blob",
        content=minimal_xlsx_bytes(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    file_id = str(uploaded["file_id"])
    up = await office_client.post(
        "/documents/api/v1/documents",
        headers=auth_headers_system,
        json={"file_id": file_id, "title": f"Blob {unique_id}", "catalog_id": catalog_id},
    )
    assert up.status_code == 200
    file_id = up.json()["file_id"]

    lr = await office_client.get(
        "/documents/api/v1/documents",
        params={"catalog_id": catalog_id},
        headers=auth_headers_system,
    )
    row = next(i for i in lr.json()["items"] if i["file_id"] == file_id)
    assert row["file_category"] == "spreadsheet"
    assert row["onlyoffice_document_type"] == "cell"

    er = await office_client.get(
        f"/documents/api/v1/documents/{file_id}/editor-config",
        headers=auth_headers_system,
    )
    cfg = _decode_editor_config_token(er.json())
    assert cfg["documentType"] == "cell"
    assert _editor_document_file_type(cfg) == "xlsx"
