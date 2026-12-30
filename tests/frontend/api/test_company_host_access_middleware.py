"""
Субдомен Host задаёт активную компанию: 403 при несовпадении membership;
HTML для document/json для API; anonymous-страницы без 403.
"""


from urllib.parse import parse_qs, urlsplit

import pytest

from core.authz.company_sync import sync_company_member_roles
from core.models.identity_models import Company, User
from core.utils.tokens import get_token_service

pytestmark = [pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch]


@pytest.mark.asyncio
@pytest.mark.parametrize("target", [
    "/ai-router/providers?capability=llm_chat&builtin=openai",
    "/ai-router/providers?provider=one%2Btwo%26three",
    "/settings/account?tab=a&tab=b",
    "/networkle/namespaces/notes?view=grid",
])
async def test_apex_link_keeps_company_and_destination(frontend_client, auth_token, target: str) -> None:
    session = get_token_service().validate_token(auth_token)
    assert session is not None
    company = await Company.get(session.company_id)
    assert company and company.subdomain
    frontend_client.cookies.set("auth_token", auth_token)
    response = await frontend_client.get(
        target, headers={"Host": "lvh.me:8002", "Accept": "text/html"}, follow_redirects=False,
    )
    assert response.status_code == 307
    assert response.headers["location"] == f"http://{company.subdomain}.lvh.me:8002{target}"
    assert "no-store" in response.headers["cache-control"]


@pytest.mark.asyncio
async def test_provider_link_before_login_keeps_company_and_filter(frontend_client) -> None:
    target = "/ai-router/providers?capability=llm_chat&builtin=anthropic"
    response = await frontend_client.get(
        target, headers={"Host": "team.lvh.me:8002", "Accept": "text/html"}, follow_redirects=False,
    )
    assert response.status_code == 302
    login = urlsplit(response.headers["location"])
    assert login.path == "/login"
    assert parse_qs(login.query) == {"redirect_uri": [f"http://team.lvh.me:8002{target}"]}


@pytest.mark.asyncio
async def test_unresolved_session_keeps_target_for_explicit_choice(
    frontend_client, auth_token, unique_id: str,
) -> None:
    service = get_token_service()
    session = service.validate_token(auth_token)
    assert session is not None
    user = await User.get(session.user_id)
    assert user is not None
    second = f"co_alternative_{unique_id}"
    user.companies[second] = ["member"]
    await User.set(user)
    try:
        target = "/ai-router/providers?provider=one%2Btwo%26three"
        headers = {"Host": "lvh.me:8002", "Accept": "text/html"}
        frontend_client.cookies.set("auth_token", service.create_token(user.user_id, "removed", roles=[]))
        response = await frontend_client.get(target, headers=headers, follow_redirects=False)
        assert response.status_code == 307
        picker = urlsplit(response.headers["location"])
        assert picker.path == "/select-company"
        assert parse_qs(picker.query) == {"return_path": [target]}
    finally:
        del user.companies[second]
        await User.set(user)


@pytest.mark.asyncio
async def test_company_host_mismatch_403_json(
    frontend_client, auth_token, frontend_di, unique_id: str
) -> None:
    """Чужой субдомен + Accept: application/json — JSON с detail."""
    other_slug = f"other-{unique_id}"
    other_cid = f"co_other_{unique_id}"
    other = Company(
        company_id=other_cid,
        name="Other company",
        owner_user_id="u_foreign",
        members={"u_foreign": ["owner"]},
        subdomain=other_slug,
    )
    await Company.set(other)
    try:
        frontend_client.cookies.set("auth_token", auth_token)
        response = await frontend_client.get(
            "/frontend/api/settings/company",
            headers={
                "Host": f"{other_slug}.localhost:8002",
                "Accept": "application/json",
            },
        )
        assert response.status_code == 403
        body = response.json()
        assert "detail" in body
    finally:
        await Company.delete_by_id(other_cid)


@pytest.mark.asyncio
async def test_company_host_mismatch_403_html(
    frontend_client, auth_token, frontend_di, unique_id: str
) -> None:
    """Тот же сценарий, браузерный Accept — HTML-страница ошибки."""
    other_slug = f"ohtml-{unique_id}"
    other_cid = f"co_oh_{unique_id}"
    other = Company(
        company_id=other_cid,
        name="Other company h",
        owner_user_id="u_foreign2",
        members={"u_foreign2": ["owner"]},
        subdomain=other_slug,
    )
    await Company.set(other)
    try:
        frontend_client.cookies.set("auth_token", auth_token)
        response = await frontend_client.get(
            "/frontend/api/settings/company",
            headers={
                "Host": f"{other_slug}.localhost:8002",
                "Accept": "text/html,application/json;q=0.8",
            },
        )
        assert response.status_code == 403
        text = response.text
        assert "<!DOCTYPE html>" in text
        assert "HTTP 403" in text
        assert "localStorage" in text and "platform:core:theme" in text
    finally:
        await Company.delete_by_id(other_cid)


@pytest.mark.asyncio
async def test_x_company_id_conflicts_with_subdomain_403(
    frontend_client, auth_token, frontend_di, unique_id: str
) -> None:
    """X-Company-Id не равен компании субдомена — 403 при поддомене в Host."""
    token_service = get_token_service()
    td = token_service.validate_token(auth_token)
    if td is None or not td.company_id:
        raise AssertionError("ожидается company_id в токене")
    company = await Company.get(td.company_id)
    if company is None or not company.subdomain:
        raise AssertionError("компания с subdomain")
    other_slug = f"oxc-{unique_id}"
    other_cid = f"co_oxc_{unique_id}"
    other = Company(
        company_id=other_cid,
        name="XCo",
        owner_user_id="u_oxc",
        members={"u_oxc": ["owner"]},
        subdomain=other_slug,
    )
    await Company.set(other)
    try:
        frontend_client.cookies.set("auth_token", auth_token)
        r = await frontend_client.get(
            "/frontend/api/auth/me",
            headers={
                "Host": f"{company.subdomain}.localhost:8002",
                "X-Company-Id": other_cid,
                "Accept": "application/json",
            },
        )
        assert r.status_code == 403
        assert r.json()["detail"]
    finally:
        await Company.delete_by_id(other_cid)


@pytest.mark.asyncio
async def test_policy_anonymous_200_on_foreign_company_subdomain(
    frontend_client, auth_token, frontend_di, unique_id: str
) -> None:
    """Anonymous /policy: не 403, даже если сессия с другой компанией, Host — чужая компания."""
    other_slug = f"pol-{unique_id}"
    other_cid = f"co_pol_{unique_id}"
    other = Company(
        company_id=other_cid,
        name="Policy company",
        owner_user_id="u_pol",
        members={"u_pol": ["owner"]},
        subdomain=other_slug,
    )
    await Company.set(other)
    try:
        frontend_client.cookies.set("auth_token", auth_token)
        response = await frontend_client.get(
            "/policy",
            headers={"Host": f"{other_slug}.localhost:8002"},
        )
        assert response.status_code == 200
        assert "<!DOCTYPE html>" in response.text
    finally:
        await Company.delete_by_id(other_cid)


@pytest.mark.asyncio
async def test_flows_path_wrong_company_host_403(
    flows_client, auth_token, frontend_di, unique_id: str
) -> None:
    """GET /flows/... (a2a) с Host чужого субдомена — 403 в middleware, не 200."""
    other_slug = f"flw-{unique_id}"
    other_cid = f"co_flw_{unique_id}"
    other = Company(
        company_id=other_cid,
        name="Flows foreign",
        owner_user_id="u_flw",
        members={"u_flw": ["owner"]},
        subdomain=other_slug,
    )
    await Company.set(other)
    try:
        flows_client.cookies.set("auth_token", auth_token)
        response = await flows_client.get(
            f"/flows/flow_mw_{unique_id}",
            headers={
                "Host": f"{other_slug}.localhost:8001",
                "Accept": "application/json",
            },
        )
        assert response.status_code == 403
        assert "detail" in response.json()
    finally:
        await Company.delete_by_id(other_cid)


@pytest.mark.asyncio
async def test_session_host_mismatch_rebinds_200_and_set_cookie(
    frontend_client, auth_token, frontend_di, authz_service, unique_id: str
) -> None:
    """JWT с компанией A, Host — субдомен B; пользователь в обеих — перевыпуск сессии под B (без 307)."""
    token_service = get_token_service()
    td = token_service.validate_token(auth_token)
    if td is None:
        raise AssertionError("token")
    home = await Company.get(td.company_id)
    if home is None or not home.subdomain:
        raise AssertionError("home company subdomain")

    other_slug = f"dual-{unique_id}"
    other_cid = f"co_dual_{unique_id}"
    other = Company(
        company_id=other_cid,
        name="Dual company",
        owner_user_id=td.user_id,
        members={td.user_id: ["member"]},
        subdomain=other_slug,
    )
    await Company.set(other)
    try:
        await sync_company_member_roles(authz_service, company_id=other_cid, user_id=td.user_id, roles=["member"])
        user = await User.get(td.user_id)
        if user is None:
            raise AssertionError("user")
        user.companies[other_cid] = ["member"]
        await User.set(user)

        frontend_client.cookies.set("auth_token", auth_token)
        response = await frontend_client.get(
            "/frontend/api/auth/me",
            headers={
                "Host": f"{other_slug}.localhost:8002",
                "Accept": "application/json",
            },
            follow_redirects=False,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["company_id"] == other_cid
        set_cookie_vals = [
            v for k, v in response.headers.multi_items() if k.lower() == "set-cookie"
        ]
        assert any("auth_token=" in v for v in set_cookie_vals)
    finally:
        await sync_company_member_roles(authz_service, company_id=other_cid, user_id=td.user_id, roles=[])
        restored = await User.get(td.user_id)
        if restored is not None and other_cid in restored.companies:
            del restored.companies[other_cid]
            await User.set(restored)
        await Company.delete_by_id(other_cid)


@pytest.mark.asyncio
async def test_stale_session_company_rebinds_to_host(
    frontend_client, frontend_di, authz_service, unique_id: str
) -> None:
    """JWT с company_id вне user.companies; Host — компания из membership — rebind на Host company."""

    user_id = f"u_stale_{unique_id}"
    other_slug = f"stalehost-{unique_id}"
    other_cid = f"co_stale_{unique_id}"
    stale_cid = f"co_removed_{unique_id}"

    other = Company(
        company_id=other_cid,
        name="Host company",
        owner_user_id=user_id,
        members={user_id: ["member"]},
        subdomain=other_slug,
    )
    await Company.set(other)

    user = User(
        user_id=user_id,
        name="Stale Session User",
        companies={other_cid: ["member"]},
        active_company_id=stale_cid,
    )
    await User.set(user)

    token_service = get_token_service()
    bad_token = token_service.create_token(user_id, stale_cid, roles=["member"])

    try:
        await sync_company_member_roles(authz_service, company_id=other_cid, user_id=user_id, roles=["member"])
        frontend_client.cookies.set("auth_token", bad_token)
        link = await frontend_client.get(
            "/ai-router/providers?capability=llm_chat",
            headers={"Host": "lvh.me:8002", "Accept": "text/html"},
            follow_redirects=False,
        )
        assert link.headers["location"] == f"http://{other_slug}.lvh.me:8002/ai-router/providers?capability=llm_chat"
        response = await frontend_client.get(
            "/frontend/api/auth/me",
            headers={
                "Host": f"{other_slug}.localhost:8002",
                "Accept": "application/json",
            },
            follow_redirects=False,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["company_id"] == other_cid
        set_cookie_vals = [
            v for k, v in response.headers.multi_items() if k.lower() == "set-cookie"
        ]
        assert any("auth_token=" in v for v in set_cookie_vals)
    finally:
        await sync_company_member_roles(authz_service, company_id=other_cid, user_id=user_id, roles=[])
        await User.delete_by_id(user_id)
        await Company.delete_by_id(other_cid)
