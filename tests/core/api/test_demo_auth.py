"""
Тесты демо-входа (auth.demo): статус, отказ GET /login/demo, POST при выключенном демо, успешный сценарий.
"""

import pytest

from apps.networkle.models.company_mapping import CompanyMapping
from core.config import get_settings, set_settings
from core.config.models import DemoAuthConfig
from core.identity.demo_bootstrap import ensure_demo_company_and_user


@pytest.mark.asyncio
class TestDemoAuth:
    async def test_get_login_demo_rejected(self, frontend_client):
        response = await frontend_client.get("/frontend/api/auth/login/demo")
        assert response.status_code == 400
        detail = response.json().get("detail", "")
        assert "POST" in detail or "password" in detail.lower()

    async def test_demo_status_when_disabled(self, frontend_client):
        original_settings = get_settings()
        demo_off = original_settings.auth.model_copy(
            update={"demo": original_settings.auth.demo.model_copy(update={"login_enabled": False})}
        )
        patched_settings = original_settings.model_copy(update={"auth": demo_off})
        set_settings(patched_settings)
        try:
            response = await frontend_client.get("/frontend/api/auth/demo/status")
            assert response.status_code == 200
            data = response.json()
            assert data.get("enabled") is False
            assert "email" not in data
        finally:
            set_settings(original_settings)

    async def test_auth_providers_public_without_session(self, frontend_client):
        response = await frontend_client.get("/frontend/api/auth/providers")
        assert response.status_code == 200
        payload = response.json()
        assert isinstance(payload.get("providers"), list)
        assert len(payload["providers"]) > 0
        for item in payload["providers"]:
            assert isinstance(item.get("name"), str) and item["name"]
            assert isinstance(item.get("display_name"), str)
            assert isinstance(item.get("auth_url"), str)

    async def test_login_demo_when_disabled_returns_401(self, frontend_client):
        original_settings = get_settings()
        demo_off = original_settings.auth.model_copy(
            update={"demo": original_settings.auth.demo.model_copy(update={"login_enabled": False})}
        )
        patched_settings = original_settings.model_copy(update={"auth": demo_off})
        set_settings(patched_settings)
        try:
            response = await frontend_client.post(
                "/frontend/api/auth/login/demo",
                json={"email": "demo@demo.ru", "password": "any"},
            )
            assert response.status_code == 401
        finally:
            set_settings(original_settings)

    async def test_demo_login_success(self, unique_id, frontend_client, frontend_di):
        original_settings = get_settings()
        subdomain = f"d{unique_id}"
        demo_cfg = DemoAuthConfig(
            login_enabled=True,
            password="integration_demo_pw_9xK",
            email=f"demoint_{unique_id}@demo.ru",
            company_id=f"demo_co_{unique_id}",
            subdomain=subdomain,
            company_name="Demo Integration",
        )
        patched_auth = original_settings.auth.model_copy(update={"demo": demo_cfg})
        patched_settings = original_settings.model_copy(update={"auth": patched_auth})
        set_settings(patched_settings)
        try:
            await ensure_demo_company_and_user(
                authz=frontend_di.authz_service,
            )

            assert await CompanyMapping.get(demo_cfg.company_id) is not None
            response = await frontend_client.post(
                "/frontend/api/auth/login/demo",
                json={
                    "email": demo_cfg.email,
                    "password": demo_cfg.password,
                },
            )
            assert response.status_code == 200
            payload = response.json()
            assert payload.get("success") is True
            assert "redirect_url" in payload
            assert subdomain in payload["redirect_url"]
            cookie_headers = [
                v
                for k, v in response.headers.multi_items()
                if k.lower() == "set-cookie"
            ]
            assert any("session_id=" in c for c in cookie_headers)
            assert any("auth_token=" in c for c in cookie_headers)
        finally:
            set_settings(original_settings)
