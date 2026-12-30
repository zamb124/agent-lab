"""
Интеграционные тесты инвайтов по ссылке (JWT + Redis SET NX + API).

Без моков: реальная БД (shared), реальный Redis из DATABASE__REDIS_URL,
ASGI-клиент frontend. Единственная «синтетика» — построение просроченного JWT
тем же секретом, что и прод (проверка ветки истечения), без подмены сервисов.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
import pytest
from httpx2 import ASGITransport, AsyncClient
from redis.asyncio import Redis

from core.config import get_settings
from core.models.identity_models import Company, User
from core.short_links.kinds import SHORT_LINK_KIND_COMPANY_INVITE
from core.short_links.models import PlatformShortLink
from core.short_links.payloads import CompanyInvitePayload
from core.short_links.service import ShortLinkService
from core.utils.invite_tokens import (
    INVITE_REDIS_KEY_PREFIX,
    INVITE_TOKEN_AUDIENCE,
    INVITE_TOKEN_TYPE,
    get_invite_token_service,
)
from core.utils.tokens import get_token_service
from tests.fixtures.agreements import join_request
from tests.frontend.api.invites import invite_code, resolve_invite_jwt


def _invalid_invite_request(short_code: str) -> dict[str, object]:
    """The short link must be rejected before attempting to resolve the offer."""
    return {
        "short_code": short_code,
        "confirmation": {
            "offer_id": "1" * 32, "digest": "2" * 64, "adult": True, "accepted": True, "authorized": False,
        },
    }


async def _insert_invite_short_link_row(jwt_str: str, expires_at: datetime) -> str:
    """Строка в platform_short_links для произвольного JWT (интеграционные ветки ошибок)."""
    settings = get_settings()
    url = settings.database.shared_url
    if not url:
        raise RuntimeError("database.shared_url не задан")
    code = f"i{uuid.uuid4().hex[:15]}"
    ok = await PlatformShortLink.insert_try(
        code,
        SHORT_LINK_KIND_COMPANY_INVITE,
        CompanyInvitePayload(jwt=jwt_str),
        expires_at,
    )
    if not ok:
        raise RuntimeError("Не удалось вставить тестовую короткую ссылку инвайта")
    return code


def _invite_redis() -> Redis:
    settings = get_settings()
    return Redis.from_url(
        settings.database.redis_url,
        decode_responses=True,
        socket_connect_timeout=5,
        socket_timeout=5,
    )


async def _redis_get(key: str) -> str | None:
    async with _invite_redis() as client:
        value = await client.get(key)
        assert value is None or isinstance(value, str)
        return value


def _invite_secret() -> str:
    secret = get_settings().auth.jwt_secret_key
    if not secret:
        raise RuntimeError("auth.jwt_secret_key не задан")
    return secret


def _decode_invite(token: str) -> dict[str, Any]:
    return jwt.decode(token, _invite_secret(), algorithms=["HS256"], audience=INVITE_TOKEN_AUDIENCE)


def _build_expired_invite_jwt(company_id: str, role: str, jti: str, invited_by: str) -> str:
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "typ": INVITE_TOKEN_TYPE,
        "aud": INVITE_TOKEN_AUDIENCE,
        "company_id": company_id,
        "role": role,
        "invited_by": invited_by,
        "jti": jti,
        "iat": int((now - timedelta(days=2)).timestamp()),
        "exp": int((now - timedelta(hours=1)).timestamp()),
    }
    return jwt.encode(payload, _invite_secret(), algorithm="HS256")


def _build_wrong_signature_invite_jwt(company_id: str) -> str:
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "typ": INVITE_TOKEN_TYPE,
        "aud": INVITE_TOKEN_AUDIENCE,
        "company_id": company_id,
        "role": "developer",
        "invited_by": "user_inviter_placeholder",
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=1)).timestamp()),
    }
    return jwt.encode(payload, "wrong-secret-not-platform", algorithm="HS256")


async def _create_invitee_no_company(frontend_di, name: str = "Invitee") -> tuple[str, dict[str, str]]:
    """Пользователь без компаний — как новый после OAuth до выбора компании."""
    uid = f"invitee_nc_{uuid.uuid4().hex[:10]}"
    user = User(
        user_id=uid,
        name=name,
        emails=[f"{uid}@test.local"],
        companies={},
        active_company_id="",
    )
    await User.set(user)
    token = get_token_service().create_token(uid, company_id="", roles=[])
    return uid, {"Authorization": f"Bearer {token}"}


async def _create_invitee_other_company(
    frontend_di, foreign_company: Company
) -> tuple[str, dict[str, str]]:
    """Пользователь только в другой компании."""
    uid = f"invitee_oc_{uuid.uuid4().hex[:10]}"
    from tests.fixtures.auth import set_test_company_member_roles

    await set_test_company_member_roles(
        frontend_di.authz_service,
        company_id=foreign_company.company_id,
        user_id=uid,
        roles=["member"],
    )

    user = User(
        user_id=uid,
        name="Other Co User",
        emails=[f"{uid}@test.local"],
        companies={foreign_company.company_id: ["member"]},
        active_company_id=foreign_company.company_id,
    )
    await User.set(user)
    token = get_token_service().create_token(
        uid, company_id=foreign_company.company_id, roles=["member"]
    )
    return uid, {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
class TestInvitesGenerateAPI:
    async def test_generate_success_returns_url_and_role(
        self,
        frontend_client: AsyncClient,
        auth_headers: dict[str, str],
        auth_token: str,
        frontend_di,
    ):
        token_service = get_token_service()
        owner_data = token_service.validate_token(auth_token)
        assert owner_data is not None

        response = await frontend_client.post(
            "/frontend/api/invites/generate",
            headers=auth_headers,
            json={"role": "developer"},
        )
        assert response.status_code == 200
        data = response.json()
        assert "invite_url" in data
        assert data["role"] == "developer"
        assert "expires_in_seconds" in data
        assert data["expires_in_seconds"] > 0
        invite_url = data["invite_url"]
        assert "/l/" in invite_url
        jwt_str = await resolve_invite_jwt(frontend_di, invite_url)
        assert len(jwt_str) > 20
        decoded = _decode_invite(jwt_str)
        assert decoded.get("invited_by") == owner_data.user_id

    async def test_generate_unauthorized(self, frontend_client: AsyncClient):
        response = await frontend_client.post(
            "/frontend/api/invites/generate",
            json={"role": "developer"},
        )
        assert response.status_code == 401

    async def test_generate_invalid_role(
        self, frontend_client: AsyncClient, auth_headers: dict[str, str]
    ):
        response = await frontend_client.post(
            "/frontend/api/invites/generate",
            headers=auth_headers,
            json={"role": "not_a_role"},
        )
        assert response.status_code == 400
        assert "invalid role" in response.json()["detail"].lower()

    async def test_generate_forbidden_for_viewer(
        self, frontend_client: AsyncClient, frontend_di
    ):
        company_id = f"co_viewer_{uuid.uuid4().hex[:8]}"
        viewer_id = f"user_viewer_{uuid.uuid4().hex[:8]}"
        company = Company(
            company_id=company_id,
            name="Viewer Co",
            owner_user_id="someone_else",
            members={viewer_id: ["viewer"]},
        )
        await Company.set(company)
        user = User(
            user_id=viewer_id,
            name="Viewer",
            emails=[f"{viewer_id}@t.local"],
            companies={company_id: ["viewer"]},
            active_company_id=company_id,
        )
        await User.set(user)
        token = get_token_service().create_token(viewer_id, company_id=company_id, roles=["viewer"])
        headers = {"Authorization": f"Bearer {token}"}

        response = await frontend_client.post(
            "/frontend/api/invites/generate",
            headers=headers,
            json={"role": "developer"},
        )
        assert response.status_code == 403


@pytest.mark.asyncio
class TestInvitesAcceptAPI:
    async def test_accept_new_user_joins_target_company(
        self,
        frontend_client: AsyncClient,
        auth_headers: dict[str, str],
        auth_token: str,
        frontend_di,
    ):
        token_service = get_token_service()
        owner_data = token_service.validate_token(auth_token)
        assert owner_data is not None
        target_company_id = owner_data.company_id

        gen = await frontend_client.post(
            "/frontend/api/invites/generate",
            headers=auth_headers,
            json={"role": "developer"},
        )
        assert gen.status_code == 200
        invite_url = gen.json()["invite_url"]
        short_code = invite_code(invite_url)
        invite_jwt = await resolve_invite_jwt(frontend_di, invite_url)
        invite_payload = _decode_invite(invite_jwt)
        jti = invite_payload["jti"]

        _, invitee_headers = await _create_invitee_no_company(frontend_di)
        request = await join_request(frontend_client, invitee_headers, short_code)
        accept = await frontend_client.post("/frontend/api/invites/accept", headers=invitee_headers, json=request)
        assert accept.status_code == 200, accept.text
        confirmation = request["confirmation"]
        assert isinstance(confirmation, dict)
        url = f"/frontend/api/companies/documents/pdf?receipt=accepted:{confirmation['offer_id']}"
        printable = await frontend_client.get(url, headers=invitee_headers)
        assert printable.status_code == 200 and printable.content.startswith(b"%PDF")
        assert (await frontend_client.get(url, headers=auth_headers)).status_code == 404
        body = accept.json()
        assert body["company_id"] == target_company_id
        assert body["already_member"] is False
        assert "developer" in body["role"]
        target_company = await Company.get(target_company_id)
        assert target_company is not None
        assert body["subdomain"] == target_company.subdomain

        invitee_id = token_service.validate_token(
            invitee_headers["Authorization"].replace("Bearer ", "")
        )
        assert invitee_id is not None
        updated = await User.get(invitee_id.user_id)
        assert updated is not None
        assert target_company_id in updated.companies
        assert updated.active_company_id == target_company_id

        redis_val = await _redis_get(f"{INVITE_REDIS_KEY_PREFIX}{jti}")
        assert redis_val == "1"

        members_resp = await frontend_client.get(
            "/frontend/api/team/members",
            headers=auth_headers,
        )
        assert members_resp.status_code == 200, members_resp.text
        members = members_resp.json()["items"]
        member_ids = {m["user_id"] for m in members}
        assert owner_data.user_id in member_ids
        assert invitee_id.user_id in member_ids
        assert len(members) >= 2

    async def test_accept_second_user_same_short_code_returns_404(
        self,
        frontend_client: AsyncClient,
        auth_headers: dict[str, str],
        frontend_di,
    ):
        gen = await frontend_client.post(
            "/frontend/api/invites/generate",
            headers=auth_headers,
            json={"role": "viewer"},
        )
        assert gen.status_code == 200
        invite_url = gen.json()["invite_url"]
        short_code = invite_code(invite_url)

        _, h1 = await _create_invitee_no_company(frontend_di)
        _, h2 = await _create_invitee_no_company(frontend_di)

        second_request = await join_request(frontend_client, h2, short_code)
        wrong_user = await frontend_client.post(
            "/frontend/api/invites/accept", headers=h1, json=second_request,
        )
        assert wrong_user.status_code == 403, wrong_user.text
        r1 = await frontend_client.post(
            "/frontend/api/invites/accept",
            headers=h1,
            json=await join_request(frontend_client, h1, short_code),
        )
        assert r1.status_code == 200
        b1 = r1.json()
        co = await Company.get(b1["company_id"])
        assert co is not None
        assert b1["subdomain"] == co.subdomain

        r2 = await frontend_client.post(
            "/frontend/api/invites/accept",
            headers=h2,
            json=second_request,
        )
        assert r2.status_code == 404

    async def test_accept_already_member_idempotent_no_redis_burn(
        self,
        frontend_client: AsyncClient,
        auth_headers: dict[str, str],
        auth_token: str,
        frontend_di,
    ):
        token_service = get_token_service()
        owner_data = token_service.validate_token(auth_token)
        assert owner_data is not None

        gen = await frontend_client.post(
            "/frontend/api/invites/generate",
            headers=auth_headers,
            json={"role": "admin"},
        )
        assert gen.status_code == 200
        invite_url = gen.json()["invite_url"]
        short_code = invite_code(invite_url)
        invite_jwt = await resolve_invite_jwt(frontend_di, invite_url)
        invite_payload = _decode_invite(invite_jwt)
        jti = invite_payload["jti"]
        key = f"{INVITE_REDIS_KEY_PREFIX}{jti}"

        async with _invite_redis() as client:
            await client.delete(key)

        accept = await frontend_client.post(
            "/frontend/api/invites/accept",
            headers=auth_headers,
            json=await join_request(frontend_client, auth_headers, short_code),
        )
        assert accept.status_code == 200
        owner_co = await Company.get(owner_data.company_id)
        assert owner_co is not None
        body_accept = accept.json()
        assert body_accept["already_member"] is True
        assert body_accept["subdomain"] == owner_co.subdomain
        set_cookie_vals = [v for k, v in accept.headers.multi_items() if k.lower() == "set-cookie"]
        assert any(v.startswith("auth_token=") for v in set_cookie_vals)

        after = await _redis_get(key)
        assert after is None

    async def test_accept_expired_token_410(
        self,
        frontend_client: AsyncClient,
        auth_headers: dict[str, str],
        auth_token: str,
        frontend_di,
    ):
        token_service = get_token_service()
        owner_data = token_service.validate_token(auth_token)
        assert owner_data is not None
        cid = owner_data.company_id
        jti = f"exp_jti_{uuid.uuid4().hex[:12]}"
        expired = _build_expired_invite_jwt(cid, "developer", jti, owner_data.user_id)
        row_expires = datetime.now(timezone.utc) + timedelta(hours=24)
        short_code = await _insert_invite_short_link_row(expired, row_expires)

        _, invitee_headers = await _create_invitee_no_company(frontend_di)

        response = await frontend_client.post(
            "/frontend/api/invites/accept",
            headers=invitee_headers,
            json=_invalid_invite_request(short_code),
        )
        assert response.status_code == 410

    async def test_accept_invalid_signature_403(
        self, frontend_client: AsyncClient, auth_token: str, frontend_di
    ):
        token_service = get_token_service()
        owner_data = token_service.validate_token(auth_token)
        assert owner_data is not None

        bad = _build_wrong_signature_invite_jwt(owner_data.company_id)
        row_expires = datetime.now(timezone.utc) + timedelta(hours=24)
        short_code = await _insert_invite_short_link_row(bad, row_expires)
        _, invitee_headers = await _create_invitee_no_company(frontend_di)

        response = await frontend_client.post(
            "/frontend/api/invites/accept",
            headers=invitee_headers,
            json=_invalid_invite_request(short_code),
        )
        assert response.status_code == 403

    async def test_accept_company_missing_404(
        self,
        frontend_client: AsyncClient,
        auth_token: str,
        frontend_di,
    ):
        missing_id = f"missing_co_{uuid.uuid4().hex[:16]}"
        owner_data = get_token_service().validate_token(auth_token)
        assert owner_data is not None
        invite_jwt, _ = get_invite_token_service().create(missing_id, "developer", invited_by=owner_data.user_id)
        row_expires = datetime.now(timezone.utc) + timedelta(hours=24)
        short_code = await _insert_invite_short_link_row(invite_jwt, row_expires)

        _, invitee_headers = await _create_invitee_no_company(frontend_di)

        response = await frontend_client.post(
            "/frontend/api/invites/accept",
            headers=invitee_headers,
            json=_invalid_invite_request(short_code),
        )
        assert response.status_code == 404

    async def test_accept_unauthorized(self, frontend_client: AsyncClient):
        response = await frontend_client.post(
            "/frontend/api/invites/accept",
            json={"short_code": "any"},
        )
        assert response.status_code == 401

    async def test_accept_invitee_from_other_company_still_joins(
        self,
        frontend_client: AsyncClient,
        auth_headers: dict[str, str],
        auth_token: str,
        frontend_di,
    ):
        token_service = get_token_service()
        owner_data = token_service.validate_token(auth_token)
        assert owner_data is not None
        target_id = owner_data.company_id

        foreign_id = f"foreign_{uuid.uuid4().hex[:8]}"
        foreign = Company(
            company_id=foreign_id,
            name="Foreign",
            owner_user_id="owner_foreign_placeholder",
            members={},
        )
        await Company.set(foreign)

        gen = await frontend_client.post(
            "/frontend/api/invites/generate",
            headers=auth_headers,
            json={"role": "viewer"},
        )
        assert gen.status_code == 200
        invite_url = gen.json()["invite_url"]
        short_code = invite_code(invite_url)

        foreign_loaded = await Company.get(foreign_id)
        assert foreign_loaded is not None
        _, invitee_headers = await _create_invitee_other_company(
            frontend_di, foreign_loaded
        )

        accept = await frontend_client.post(
            "/frontend/api/invites/accept",
            headers=invitee_headers,
            json=await join_request(frontend_client, invitee_headers, short_code),
        )
        assert accept.status_code == 200
        body = accept.json()
        assert body["company_id"] == target_id
        assert "viewer" in body["role"]
        target_co = await Company.get(target_id)
        assert target_co is not None
        assert body["subdomain"] == target_co.subdomain

        uid = token_service.validate_token(
            invitee_headers["Authorization"].replace("Bearer ", "")
        )
        assert uid is not None
        user = await User.get(uid.user_id)
        assert user is not None
        assert target_id in user.companies
        assert foreign_loaded.company_id in user.companies


@pytest.mark.asyncio
class TestInvitesPreviewAPI:
    async def test_preview_success_without_auth(
        self,
        frontend_client: AsyncClient,
        auth_headers: dict[str, str],
        auth_token: str,
        frontend_di,
    ):
        token_service = get_token_service()
        owner_data = token_service.validate_token(auth_token)
        assert owner_data is not None
        owner_user = await User.get(owner_data.user_id)
        assert owner_user is not None

        gen = await frontend_client.post(
            "/frontend/api/invites/generate",
            headers=auth_headers,
            json={"role": "developer"},
        )
        assert gen.status_code == 200
        invite_url = gen.json()["invite_url"]
        short_code = invite_code(invite_url)

        preview = await frontend_client.post(
            "/frontend/api/invites/preview",
            json={"short_code": short_code},
        )
        assert preview.status_code == 200
        body = preview.json()
        assert body["company_id"] == owner_data.company_id
        assert body["role"] == "developer"
        assert body["invited_by_user_id"] == owner_data.user_id
        assert body["invited_by_name"] == owner_user.name
        assert len(body["company_name"]) > 0

    async def test_preview_unknown_short_code_404(self, frontend_client: AsyncClient):
        response = await frontend_client.post(
            "/frontend/api/invites/preview",
            json={"short_code": f"unknown_{uuid.uuid4().hex}"},
        )
        assert response.status_code == 404

    async def test_preview_expired_token_410(
        self,
        frontend_client: AsyncClient,
        auth_token: str,
        frontend_di,
    ):
        token_service = get_token_service()
        owner_data = token_service.validate_token(auth_token)
        assert owner_data is not None
        cid = owner_data.company_id
        jti = f"exp_prev_{uuid.uuid4().hex[:12]}"
        expired = _build_expired_invite_jwt(cid, "developer", jti, owner_data.user_id)
        row_expires = datetime.now(timezone.utc) + timedelta(hours=24)
        short_code = await _insert_invite_short_link_row(expired, row_expires)

        response = await frontend_client.post(
            "/frontend/api/invites/preview",
            json={"short_code": short_code},
        )
        assert response.status_code == 410

    async def test_preview_inviter_missing_404(
        self,
        frontend_client: AsyncClient,
        auth_token: str,
        frontend_di,
    ):
        token_service = get_token_service()
        owner_data = token_service.validate_token(auth_token)
        assert owner_data is not None
        cid = owner_data.company_id
        fake_inviter = f"no_such_user_{uuid.uuid4().hex[:12]}"
        raw, _ = get_invite_token_service().create(cid, "developer", invited_by=fake_inviter)
        row_expires = datetime.now(timezone.utc) + timedelta(hours=24)
        short_code = await _insert_invite_short_link_row(raw, row_expires)

        response = await frontend_client.post(
            "/frontend/api/invites/preview",
            json={"short_code": short_code},
        )
        assert response.status_code == 404

    async def test_preview_jti_already_used_410(
        self,
        frontend_client: AsyncClient,
        auth_headers: dict[str, str],
        frontend_di,
    ):
        gen = await frontend_client.post(
            "/frontend/api/invites/generate",
            headers=auth_headers,
            json={"role": "viewer"},
        )
        assert gen.status_code == 200
        invite_url = gen.json()["invite_url"]
        short_code = invite_code(invite_url)
        jwt_str = await resolve_invite_jwt(frontend_di, invite_url)
        invite_data = get_invite_token_service().validate(jwt_str)
        async with _invite_redis() as client:
            await client.set(
                f"{INVITE_REDIS_KEY_PREFIX}{invite_data.jti}",
                "1",
                ex=86400,
            )

        response = await frontend_client.post(
            "/frontend/api/invites/preview",
            json={"short_code": short_code},
        )
        assert response.status_code == 410


class TestShortLinkResolveInviteAPI:
    @pytest.mark.asyncio
    async def test_get_l_redirects_to_join_with_same_code(
        self, frontend_client: AsyncClient, auth_headers: dict[str, str], frontend_app
    ):
        gen = await frontend_client.post(
            "/frontend/api/invites/generate",
            headers=auth_headers,
            json={"role": "developer"},
        )
        assert gen.status_code == 200
        invite_url = gen.json()["invite_url"]
        code = invite_code(invite_url)
        transport = ASGITransport(app=frontend_app)
        async with AsyncClient(transport=transport, base_url="http://testserver", follow_redirects=False) as raw:
            r = await raw.get(f"/l/{code}")
        assert r.status_code == 303
        loc = r.headers.get("location")
        assert loc is not None
        assert loc.endswith(f"/join?c={code}")

    @pytest.mark.asyncio
    async def test_get_l_channel_invite_redirects_to_join_channel_page(self, frontend_app) -> None:
        """Канальный kind через живой HTTP: mint → GET /l/{code} → 303 на /sync/join-channel/{token}."""
        svc = ShortLinkService()
        link_token = uuid.uuid4().hex
        expires_at = datetime.now(timezone.utc) + timedelta(hours=2)
        url = await svc.mint_sync_channel_invite(link_token, expires_at, f"test_co_{uuid.uuid4().hex[:8]}")
        code = invite_code(url)
        try:
            transport = ASGITransport(app=frontend_app)
            async with AsyncClient(transport=transport, base_url="http://testserver", follow_redirects=False) as raw:
                r = await raw.get(f"/l/{code}")
            assert r.status_code == 303
            loc = r.headers.get("location")
            assert loc is not None
            assert loc.endswith(f"/sync/join-channel/{link_token}")
        finally:
            await PlatformShortLink.delete_by_id(code)

    @pytest.mark.asyncio
    async def test_get_l_unknown_code_404(self, frontend_app) -> None:
        transport = ASGITransport(app=frontend_app)
        async with AsyncClient(transport=transport, base_url="http://testserver", follow_redirects=False) as raw:
            r = await raw.get("/l/zzzzzzzzzzzzzzzz")
        assert r.status_code == 404


class TestInviteTokenServiceUnit:
    """Прямая проверка сервиса токенов (тот же код, что и в API)."""

    async def test_create_validate_roundtrip(self):
        from core.utils.invite_tokens import INVITE_EXPIRES_SECONDS, get_invite_token_service

        svc = get_invite_token_service()
        cid = f"co_{uuid.uuid4().hex[:8]}"
        inviter = f"user_{uuid.uuid4().hex[:10]}"
        jwt_str, jti = svc.create(cid, "admin", invited_by=inviter)
        data = svc.validate(jwt_str)
        assert data.company_id == cid
        assert data.role == "admin"
        assert data.invited_by == inviter
        assert data.jti == jti
        assert data.exp.utcoffset() == data.iat.utcoffset() == timedelta(0)
        assert data.exp - data.iat == timedelta(seconds=INVITE_EXPIRES_SECONDS)
        assert await svc.jti_already_used(jti) is False
        assert await svc.burn(jti, ttl_seconds=60) is True
        assert await svc.jti_already_used(jti) is True
        assert await svc.burn(jti, ttl_seconds=60) is False
