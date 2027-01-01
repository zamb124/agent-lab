"""Public search guest JWT → chunked Files API (без base64 / single-shot)."""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from apps.frontend.di import FrontendDi
from core.utils.tokens import TokenType, get_token_service
from tests.files.chunked_upload_helpers import (
    chunked_upload_file,
    platform_auxiliary_upload_spec_json,
)
from tests.fixtures.auth import seed_principal


def _session_headers() -> dict[str, str]:
    return {
        "origin": "http://testserver",
        "referer": "http://testserver/search",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("signed_in", [False, True], ids=("guest", "same-user-new-session"))
async def test_public_search_guest_chunked_upload_and_download(
    public_search_client: AsyncClient,
    frontend_di: FrontendDi,
    signed_in: bool,
    unique_id: str,
):
    owner = await seed_principal(frontend_di, unique_id=unique_id, roles=["owner"]) if signed_in else None
    if owner:
        public_search_client.cookies.set("auth_token", owner.token)
    session_response = await public_search_client.post(
        "/frontend/api/public/search/session",
        headers=_session_headers(),
        json={
            "mode": "quick",
            "origin": "http://testserver",
            "expires_in_seconds": 300,
            "action": "run",
        },
    )
    assert session_response.status_code == 200, session_response.text
    session = session_response.json()
    token = session["token"]
    assert session["token_type"] == "Bearer"
    token_data = get_token_service().validate_token(token)
    assert token_data is not None
    assert token_data.token_type == TokenType.EMBED_SESSION
    if owner:
        assert token_data.user_id == owner.user_id
    else:
        assert token_data.user_id.startswith("search_guest_")

    payload = f"public-search-chunked-{unique_id}\n".encode("utf-8")
    auth_headers = {"Authorization": f"Bearer {token}"}
    upload = await chunked_upload_file(
        public_search_client,
        auth_headers,
        content=payload,
        original_name=f"search-{unique_id}.txt",
        content_type="text/plain",
        spec_json=platform_auxiliary_upload_spec_json(is_public=False),
        files_api_prefix="/frontend/api/v1/files",
    )
    assert upload.status_code == 200, upload.text
    body = upload.json()
    file_id = body["file_id"]
    assert isinstance(file_id, str) and file_id != ""
    download_url = body["url"]
    assert isinstance(download_url, str)
    assert "/api/v1/files/download/" in download_url
    assert file_id in download_url

    downloaded = await public_search_client.get(
        f"/frontend/api/v1/files/download/{file_id}",
        headers=auth_headers,
    )
    assert downloaded.status_code == 200, downloaded.text
    assert downloaded.content == payload

    other = await public_search_client.post(
        "/frontend/api/public/search/session", headers=_session_headers(),
        json={"mode": "quick", "origin": "http://testserver", "action": "run"},
    )
    assert other.status_code == 200
    if owner:
        other_token = get_token_service().validate_token(other.json()["token"])
        assert other_token and other_token.user_id == token_data.user_id
    rejected = await public_search_client.get(
        f"/frontend/api/v1/files/download/{file_id}",
        headers={"Authorization": f"Bearer {other.json()['token']}"},
    )
    assert rejected.status_code == 403
    forbidden = await chunked_upload_file(
        public_search_client, auth_headers, content=payload, original_name="public.txt", content_type="text/plain",
        spec_json=platform_auxiliary_upload_spec_json(is_public=True),
    )
    assert forbidden.status_code == 403


@pytest.mark.asyncio
async def test_public_search_guest_cannot_use_single_shot_files_post(
    public_search_client: AsyncClient,
):
    session_response = await public_search_client.post(
        "/frontend/api/public/search/session",
        headers=_session_headers(),
        json={
            "mode": "quick",
            "origin": "http://testserver",
            "expires_in_seconds": 300,
            "action": "serp",
        },
    )
    assert session_response.status_code == 200, session_response.text
    token = session_response.json()["token"]

    response = await public_search_client.post(
        "/frontend/api/v1/files/",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": ("x.txt", b"no-single-shot", "text/plain")},
        data={"spec": platform_auxiliary_upload_spec_json()},
    )
    assert response.status_code == 403
    assert "Action not permitted" in response.text, response.text
