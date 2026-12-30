"""Integration тесты входа устройства через браузер: PKCE-handoff, loopback redirect, одноразовость, ключ устройства. Без моков."""

import base64
import hashlib
import secrets
from urllib.parse import parse_qs, urlsplit

import pytest
from httpx2 import AsyncClient, Response

from apps.frontend.di import FrontendDi
from core.models.api_key import ApiKeyRecord
from core.models.identity_models import Company, User
from core.types import (
    JsonObject,
    JsonValue,
    parse_json_object,
    require_json_array,
    require_json_object,
)
from core.utils.tokens import get_token_service
from tests.fixtures.agreements import business_workspace, workspace_request
from tests.fixtures.auth import set_test_company_member_roles

_APPROVE = "/frontend/api/desktop-auth/approve"
_EXCHANGE = "/frontend/api/desktop-auth/exchange"
_CALLBACK_PORT = 18432


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _approve_body(challenge: str, *, device_name: str) -> JsonObject:
    return {
        "handoff_state": secrets.token_urlsafe(24),
        "code_challenge": challenge,
        "device_name": device_name,
        "callback_port": _CALLBACK_PORT,
    }


def _body(response: Response) -> JsonObject:
    return parse_json_object(response.text, f"{response.request.url.path} body")


def _str_field(body: JsonObject, field: str) -> str:
    value = body[field]
    assert isinstance(value, str), f"{field} must be a string: {body}"
    return value


def _error_locations(response: Response) -> list[JsonValue]:
    errors = require_json_array(_body(response)["detail"], "validation detail")
    return [require_json_object(error, "validation error")["loc"] for error in errors]


async def _approve(client: AsyncClient, headers: dict[str, str], body: JsonObject) -> str:
    approved = await client.post(_APPROVE, headers=headers, json=body)
    assert approved.status_code == 200, approved.text
    return _str_field(_body(approved), "handoff_code")


@pytest.mark.asyncio
class TestDesktopAuthApi:
    async def test_first_login_uses_company_session_issued_on_creation(
        self, frontend_client: AsyncClient, unique_id: str
    ) -> None:
        """Первая компания и подтверждение Desktop используют одну сессию без повторного входа."""
        user_id = f"desktop-first-{unique_id}"
        _ = await User.set(User(user_id=user_id, name="Desktop", companies={}, active_company_id=""))
        token = get_token_service().create_token(user_id, company_id="")
        headers = {"Authorization": f"Bearer {token}"}
        verifier, challenge = _pkce_pair()
        body = _approve_body(challenge, device_name=f"desktop-{unique_id}")

        companies = await frontend_client.get("/frontend/api/companies/me", headers=headers)
        assert companies.status_code == 200, companies.text
        assert _body(companies)["items"] == []
        denied = await frontend_client.post(_APPROVE, headers=headers, json=body)
        assert denied.status_code == 403, denied.text
        assert _body(denied)["error_code"] == "company_not_selected"

        created = await frontend_client.post(
            "/frontend/api/companies",
            headers=headers,
            json=await workspace_request(frontend_client, headers, "Desktop", f"desktop-{secrets.token_hex(6)}"),
        )
        assert created.status_code == 200, created.text
        assert "auth_token" in created.cookies
        code = await _approve(frontend_client, {}, body)
        exchanged = await frontend_client.post(
            _EXCHANGE, json={"handoff_code": code, "code_verifier": verifier}
        )
        assert exchanged.status_code == 200, exchanged.text
        assert _body(exchanged)["company_id"] == _str_field(_body(created), "company_id")
        assert _body(exchanged)["user_id"] == user_id

    async def test_old_approval_cannot_issue_device_key_after_access_is_restored(
        self, frontend_client: AsyncClient, auth_headers: dict[str, str], auth_headers_system: dict[str, str],
        unique_id: str,
    ) -> None:
        workspace = await business_workspace(frontend_client, auth_headers, unique_id)
        headers = {"Authorization": f"Bearer {workspace.token}"}
        verifier, challenge = _pkce_pair()
        body = _approve_body(challenge, device_name=f"old-{unique_id}")
        code = await _approve(frontend_client, headers, body)
        await workspace.hold(True)
        assert (await frontend_client.post(_APPROVE, headers=headers, json=body)).status_code == 403
        await workspace.hold(False)
        blocked = await frontend_client.post(_EXCHANGE, json={"handoff_code": code, "code_verifier": verifier})
        assert blocked.status_code == 403, blocked.text
        assert _body(blocked)["error_code"] == "workspace_suspended"
        renewed_code = await _approve(frontend_client, headers, body)
        exchanged = await frontend_client.post(_EXCHANGE, json={"handoff_code": renewed_code, "code_verifier": verifier})
        assert exchanged.status_code == 200 and _body(exchanged)["company_id"] == workspace.company.company_id

    async def test_approve_then_exchange_issues_device_key_named_by_client(
        self, frontend_client: AsyncClient, auth_headers: dict[str, str], auth_token: str, unique_id: str
    ) -> None:
        """approve отдаёт loopback redirect с кодом и state; exchange выдаёт hum_ ключ с именем устройства клиента."""
        token_data = get_token_service().validate_token(auth_token)
        assert token_data is not None
        verifier, challenge = _pkce_pair()
        body = _approve_body(challenge, device_name=f"pytest-device-{unique_id}")

        approved = await frontend_client.post(_APPROVE, headers=auth_headers, json=body)
        assert approved.status_code == 200, approved.text
        approved_body = _body(approved)
        handoff_code = _str_field(approved_body, "handoff_code")
        redirect = urlsplit(_str_field(approved_body, "redirect_url"))
        assert (redirect.scheme, redirect.netloc, redirect.path) == (
            "http",
            f"127.0.0.1:{_CALLBACK_PORT}",
            "/auth/callback",
        )
        assert parse_qs(redirect.query) == {"code": [handoff_code], "state": [_str_field(body, "handoff_state")]}
        assert approved_body["expires_in_seconds"] == 60

        exchanged = await frontend_client.post(
            _EXCHANGE, json={"handoff_code": handoff_code, "code_verifier": verifier}
        )
        assert exchanged.status_code == 200, exchanged.text
        key_body = _body(exchanged)
        api_key = _str_field(key_body, "api_key")
        assert api_key.startswith("hum_")
        company = await Company.get(token_data.company_id)
        user = await User.get(token_data.user_id)
        assert company is not None
        assert user is not None
        assert {field: value for field, value in key_body.items() if field != "api_key"} == {
            "company_id": company.company_id,
            "company_name": company.name,
            "company_subdomain": company.subdomain,
            "user_id": user.user_id,
            "user_name": user.name,
        }
        record = await ApiKeyRecord.active_by_hash(hashlib.sha256(api_key.encode()).hexdigest())
        assert record is not None
        assert (record.name, record.company_id, record.created_by, record.scopes) == (
            body["device_name"],
            company.company_id,
            user.user_id,
            ["agents:read", "agents:write"],
        )

    async def test_exchange_when_company_has_no_subdomain_then_fields_are_returned_as_stored(
        self, frontend_client: AsyncClient, frontend_di: FrontendDi, unique_id: str
    ) -> None:
        """Компания без поддомена и пользователь без имени: ответ несёт null и пустое имя, без подстановок."""
        company_id = f"desktop-auth-co-{unique_id}"
        user_id = f"desktop-auth-user-{unique_id}"
        _ = await Company.set(
            Company(company_id=company_id, name=f"Desktop auth {unique_id}", members={user_id: ["owner"]})
        )
        _ = await User.set(
            User(user_id=user_id, name="", companies={company_id: ["owner"]}, active_company_id=company_id)
        )
        await set_test_company_member_roles(
            frontend_di.authz_service, company_id=company_id, user_id=user_id, roles=["owner"]
        )
        token = get_token_service().create_token(user_id, company_id=company_id)
        verifier, challenge = _pkce_pair()
        handoff_code = await _approve(
            frontend_client,
            {"Authorization": f"Bearer {token}"},
            _approve_body(challenge, device_name=f"pytest-device-{unique_id}"),
        )

        exchanged = await frontend_client.post(
            _EXCHANGE, json={"handoff_code": handoff_code, "code_verifier": verifier}
        )

        assert exchanged.status_code == 200, exchanged.text
        key_body = _body(exchanged)
        assert (key_body["company_id"], key_body["company_subdomain"], key_body["user_id"], key_body["user_name"]) == (
            company_id,
            None,
            user_id,
            "",
        )

    async def test_exchange_when_code_reused_then_forbidden(
        self, frontend_client: AsyncClient, auth_headers: dict[str, str], unique_id: str
    ) -> None:
        """Код одноразовый: второй обмен того же кода отклоняется."""
        verifier, challenge = _pkce_pair()
        handoff_code = await _approve(
            frontend_client, auth_headers, _approve_body(challenge, device_name=f"pytest-device-{unique_id}")
        )
        first = await frontend_client.post(_EXCHANGE, json={"handoff_code": handoff_code, "code_verifier": verifier})
        assert first.status_code == 200, first.text

        second = await frontend_client.post(_EXCHANGE, json={"handoff_code": handoff_code, "code_verifier": verifier})

        assert second.status_code == 403, second.text
        assert _body(second)["error_code"] == "forbidden"

    async def test_exchange_when_verifier_mismatch_then_forbidden_and_code_burned(
        self, frontend_client: AsyncClient, auth_headers: dict[str, str], unique_id: str
    ) -> None:
        """Чужой verifier не проходит PKCE, а неудачная попытка сжигает код и для верного verifier."""
        verifier, challenge = _pkce_pair()
        wrong_verifier, _ = _pkce_pair()
        handoff_code = await _approve(
            frontend_client, auth_headers, _approve_body(challenge, device_name=f"pytest-device-{unique_id}")
        )

        wrong = await frontend_client.post(
            _EXCHANGE, json={"handoff_code": handoff_code, "code_verifier": wrong_verifier}
        )
        retry = await frontend_client.post(_EXCHANGE, json={"handoff_code": handoff_code, "code_verifier": verifier})

        assert wrong.status_code == 403, wrong.text
        assert _body(wrong)["error_code"] == "forbidden"
        assert retry.status_code == 403, retry.text

    async def test_exchange_when_code_unknown_then_forbidden(self, frontend_client: AsyncClient) -> None:
        """Неизвестный код — тот же отказ, что и истёкший: наличие кода наружу не раскрывается."""
        verifier, _ = _pkce_pair()

        exchanged = await frontend_client.post(
            _EXCHANGE, json={"handoff_code": secrets.token_urlsafe(32), "code_verifier": verifier}
        )

        assert exchanged.status_code == 403, exchanged.text
        assert _body(exchanged)["error_code"] == "forbidden"

    async def test_approve_when_anonymous_then_unauthorized(self, frontend_client: AsyncClient, unique_id: str) -> None:
        """Подтверждать вход может только залогиненный сотрудник."""
        _, challenge = _pkce_pair()

        approved = await frontend_client.post(
            _APPROVE, json=_approve_body(challenge, device_name=f"pytest-device-{unique_id}")
        )

        assert approved.status_code == 401, approved.text

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("callback_port", None),
            ("callback_port", 0),
            ("callback_port", 65536),
            ("device_name", None),
            ("device_name", ""),
            ("device_name", "x" * 121),
            ("code_challenge", "short"),
        ],
    )
    async def test_approve_when_field_missing_or_invalid_then_rejected(
        self,
        frontend_client: AsyncClient,
        auth_headers: dict[str, str],
        unique_id: str,
        field: str,
        value: str | int | None,
    ) -> None:
        """callback_port и device_name обязательны, порт в 1..65535, challenge — base64url S256 (None — поля нет)."""
        _, challenge = _pkce_pair()
        body = _approve_body(challenge, device_name=f"pytest-device-{unique_id}")
        if value is None:
            del body[field]
        else:
            body[field] = value

        approved = await frontend_client.post(_APPROVE, headers=auth_headers, json=body)

        assert approved.status_code == 422, approved.text
        assert _error_locations(approved) == [["body", field]]

    async def test_exchange_when_verifier_not_rfc7636_then_rejected(self, frontend_client: AsyncClient) -> None:
        """verifier вне алфавита RFC 7636 отклоняется валидацией, а не падает внутри PKCE."""
        exchanged = await frontend_client.post(
            _EXCHANGE, json={"handoff_code": secrets.token_urlsafe(32), "code_verifier": "ж" * 43}
        )

        assert exchanged.status_code == 422, exchanged.text
        assert _error_locations(exchanged) == [["body", "code_verifier"]]
