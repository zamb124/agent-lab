"""
Тесты для эндпоинта /frontend/api/auth/login/{provider_name}
"""
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlparse

import pytest
from httpx2 import AsyncClient

from core.config import get_settings
from tests.fixtures.emulators import EmulatorServer
from tests.fixtures.login_policy import regional_login
from tests.fixtures.phone_verification_emulator.app import create_phone_verification_emulator_app
from tests.fixtures.phone_verification_emulator.store import ProviderEmulatorStore

if TYPE_CHECKING:
    from apps.frontend.di import FrontendDi


def _state_from_auth_url(auth_url: str) -> str:
    return parse_qs(urlparse(auth_url).query)["state"][0]


@pytest.mark.asyncio
class TestAuthLogin:
    """Тесты для /frontend/api/auth/login/{provider} - проверяем что возвращается JSON, а не редирект"""

    async def test_login_returns_json_not_redirect(self, frontend_client):
        """Проверяем что login возвращает JSON с auth_url, а не редирект"""
        response = await frontend_client.get("/frontend/api/auth/login/yandex")

        assert response.status_code == 200
        data = response.json()
        assert "auth_url" in data
        assert "provider" in data
        assert data["provider"] == "yandex"
        assert "oauth.yandex.ru" in data["auth_url"]

        print(f"✅ /frontend/api/auth/login/yandex возвращает JSON с auth_url: {data['auth_url'][:80]}...")

    async def test_login_linnex_redirect_uri(self, frontend_client):
        """OAuth redirect_uri на linnex.io для Host linnex.io."""
        response = await frontend_client.get(
            "/frontend/api/auth/login/yandex",
            headers={"host": "linnex.io"},
        )

        assert response.status_code == 200
        data = response.json()
        assert "auth_url" in data
        assert "redirect_uri=https%3A%2F%2Flinnex.io" in data["auth_url"]

    async def test_login_unknown_host_rejected(self, frontend_client):
        """Неизвестный Host не должен получать OAuth redirect_uri."""
        response = await frontend_client.get(
            "/frontend/api/auth/login/yandex",
            headers={"host": "custom.domain.com"},
        )

        assert response.status_code == 400
        data = response.json()
        assert "detail" in data
        assert "unsupported host domain" in data["detail"]

    async def test_login_invalid_provider(self, frontend_client):
        """Проверяем обработку невалидного провайдера"""
        response = await frontend_client.get("/frontend/api/auth/login/invalid_provider")

        assert response.status_code == 400
        data = response.json()
        assert "detail" in data
        assert "Unsupported provider" in data["detail"]

        print("✅ Невалидный провайдер корректно возвращает 400")

    async def test_login_protocol_detection(self, frontend_client):
        """Проверяем определение протокола (http/https) из запроса"""
        # По умолчанию для не-localhost хостов — https
        response = await frontend_client.get("/frontend/api/auth/login/yandex")
        assert response.status_code == 200
        data = response.json()
        # redirect_uri должен использовать https (testserver — не localhost)
        assert "https%3A%2F%2F" in data["auth_url"] or "redirect_uri=https" in data["auth_url"]

        print("✅ Протокол по умолчанию: https")

        # С X-Forwarded-Proto=http должен использовать http
        response = await frontend_client.get(
            "/frontend/api/auth/login/yandex",
            headers={"x-forwarded-proto": "http"}
        )
        assert response.status_code == 200
        data = response.json()
        assert "http%3A%2F%2F" in data["auth_url"] or "redirect_uri=http" in data["auth_url"]

        print("✅ X-Forwarded-Proto=http корректно переключает на http")

    async def test_login_apple_returns_appleid_when_configured(self, frontend_client, tmp_path):
        """При настроенном Apple в конфиге — JSON с auth_url на appleid.apple.com."""
        with regional_login(tmp_path):
            response = await frontend_client.get("/frontend/api/auth/login/apple", headers={"X-Forwarded-For": "8.8.8.8"})
        assert response.status_code == 200, (
            "Ожидался JSON Apple login (200); при 400 проверьте конфиг Apple OAuth в тестовом окружении. "
            f"Ответ: {response.text}"
        )
        data = response.json()
        assert data.get("provider") == "apple"
        assert "appleid.apple.com" in data["auth_url"]
        assert "response_mode=form_post" in data["auth_url"] or "response_mode%3Dform_post" in data["auth_url"]

    async def test_login_apple_linnex_client_id(self, frontend_client, tmp_path):
        """Apple OAuth client_id per-brand для Host linnex.io."""
        with regional_login(tmp_path):
            response = await frontend_client.get(
                "/frontend/api/auth/login/apple",
                headers={"host": "linnex.io", "X-Forwarded-For": "8.8.8.8"},
            )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data.get("provider") == "apple"
        assert "client_id=app.linnex.io" in data["auth_url"] or "client_id%3Dapp.linnex.io" in data["auth_url"]

    async def test_callback_state_peek_does_not_consume(self, frontend_client, frontend_di):
        """peek_auth_state не должен удалять state — одноразовое getdel остаётся в complete_auth."""
        response = await frontend_client.get("/frontend/api/auth/login/yandex")
        assert response.status_code == 200
        state = _state_from_auth_url(response.json()["auth_url"])

        auth_service = frontend_di.auth_service
        assert await auth_service.peek_auth_state(state) is not None
        assert await auth_service.peek_auth_state(state) is not None
        assert await auth_service.get_auth_state(state) is not None
        assert await auth_service.get_auth_state(state) is None

    async def test_callback_with_live_state_passes_state_check(
        self, frontend_client: AsyncClient, frontend_di: "FrontendDi", emulator_server: EmulatorServer, unique_id: str,
    ) -> None:
        """Регрессия: callback читал state через getdel и complete_auth падал на втором getdel.

        С живым state ошибка должна быть уже не «Invalid state», а дальше —
        при обмене кода у провайдера.
        """
        response = await frontend_client.get("/frontend/api/auth/login/yandex")
        assert response.status_code == 200
        state = _state_from_auth_url(response.json()["auth_url"])

        store = ProviderEmulatorStore()
        providers = get_settings().auth.providers
        original = providers["yandex"]
        with emulator_server.serve(create_phone_verification_emulator_app(store)) as origin:
            providers["yandex"] = original.model_copy(update={
                "token_url": f"{origin}/yandex/token",
                "client_id": "test-client",
                "client_secret": "test-secret",
            })
            try:
                frontend_di.auth_service.reinitialize_providers()
                callback = await frontend_client.get(
                    "/auth/callback/yandex",
                    params={"state": state, "code": unique_id},
                    follow_redirects=False,
                )
            finally:
                providers["yandex"] = original
                frontend_di.auth_service.reinitialize_providers()
        assert [request["code"] for request in store.token_requests["yandex"]] == [unique_id]
        assert await frontend_di.auth_service.peek_auth_state(state) is None
        assert callback.status_code == 400
        assert "Yandex returned an error: 400" in callback.text

    async def test_add_user_provider_upsert(self, frontend_di):
        """_add_user_provider — upsert: первая запись создаётся, повторная обновляется.

        Регрессия: save() на свежей записи делал UPDATE → NotFoundError → 500 на callback.
        """
        from core.models.identity_models import AuthProvider, ProviderUserInfo

        auth_service = frontend_di.auth_service
        info = ProviderUserInfo(
            provider_user_id="test_upsert_uid_1",
            email="upsert-test@example.com",
            name="Upsert Test",
        )
        await auth_service._add_user_provider("user_test_upsert", AuthProvider.YANDEX, info)
        info2 = info.model_copy(update={"email": "upsert-test2@example.com"})
        await auth_service._add_user_provider("user_test_upsert", AuthProvider.YANDEX, info2)

        from core.models.identity_models import UserProviderRecord

        row = await UserProviderRecord.by_provider_and_provider_user_id(AuthProvider.YANDEX, "test_upsert_uid_1")
        assert row is not None
        assert row.email == "upsert-test2@example.com"


