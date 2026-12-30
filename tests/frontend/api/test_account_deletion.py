"""Обращения не раскрывают наличие аккаунта и не дают доступ к очереди."""

import pytest
from httpx2 import AsyncClient

from apps.frontend.models.account_deletion_request import AccountDeletionRequest
from core.models.identity_models import LegalRecord

PUBLIC = "/frontend/api/public/account-deletion"
QUEUE = "/frontend/api/deletion-requests"


@pytest.mark.asyncio
async def test_request_and_admin_processing(
    frontend_client: AsyncClient,
    frontend_client_with_auth: AsyncClient,
    auth_token_system: str,
    unique_id: str,
) -> None:
    email = f"Delete-{unique_id}@example.com"
    for address in (email, email.lower()):
        response = await frontend_client.post(PUBLIC, json={"email": address, "confirm": True})
        assert response.status_code == 202
        assert response.json() == {"accepted": True}
    assert (await frontend_client.get(QUEUE)).status_code in {401, 403}
    assert (await frontend_client_with_auth.get(QUEUE)).status_code == 403
    frontend_client.cookies.set("auth_token", auth_token_system)
    queue = await frontend_client.get(QUEUE)
    assert queue.status_code == 200
    (entry,) = [row for row in queue.json()["items"] if row["email"] == email.lower()]
    assert "no-store" in queue.headers["cache-control"]
    bare = {"request_id": entry["request_id"]}
    assert (await frontend_client.post(f"{QUEUE}/close", json=bare)).status_code == 422
    body = {
        **bare, "identity_verified": True, "resolution": "erased",
        "evidence_sha256": "a" * 64, "response_sha256": "b" * 64,
    }
    for change in [{"resolution": "partially_retained"}, {"identity_verified": False}, {"response_sha256": ""}]:
        invalid = await frontend_client.post(f"{QUEUE}/close", json={**body, **change})
        assert invalid.status_code == 422
    denied = await frontend_client_with_auth.post(f"{QUEUE}/close", json=body)
    assert denied.status_code == 403
    assert await AccountDeletionRequest.get(entry["request_id"]) is not None
    closed = await frontend_client.post(f"{QUEUE}/close", json=body)
    assert closed.status_code == 204
    assert await AccountDeletionRequest.get(entry["request_id"]) is None
    assert (await frontend_client.post(f"{QUEUE}/close", json=body)).status_code == 204
    conflict = await frontend_client.post(f"{QUEUE}/close", json={**body, "evidence_sha256": "c" * 64})
    assert conflict.status_code == 409
    receipt = await LegalRecord.get(f"request-closed:{entry['request_id']}")
    assert receipt is not None and email.lower() not in receipt.body.lower()
    assert receipt.verified_data()["decision"] == {k: v for k, v in body.items() if k != "request_id"} | {
        "retention_basis_sha256": None,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        {"email": "broken", "confirm": True},
        {"email": "example@example.org"},
        {"email": "example@example.org", "confirm": 1},
        {"email": "example@example.org", "confirm": False},
        {"email": "example@example.org", "confirm": True, "user_id": "someone"},
    ],
)
async def test_request_requires_email_and_confirmation(
    frontend_client: AsyncClient, body: dict[str, str | bool | int]
) -> None:
    assert (await frontend_client.post(PUBLIC, json=body)).status_code == 422
