"""
Integration тесты для API управления API ключами.

Тесты БЕЗ моков - проверяем реальные HTTP запросы с реальной БД.
Проверяем создание, управление и отзыв API ключей.
"""


from datetime import timedelta
from uuid import uuid4

import pytest
from httpx2 import AsyncClient

from core.models.api_key import ApiKeyRecord
from core.models.router_key import ROUTER_SCOPE, RouterKeyPolicy
from core.models.router_key_change import RouterKeyChange
from core.utils.time import format_instant, utcnow
from tests.fixtures.agreements import business_workspace
from tests.fixtures.auth import set_test_company_member_roles  # noqa: F401
from tests.fixtures.router_identity import active_router_key


@pytest.mark.asyncio
class TestApiKeysAPI:
    """Тесты для API управления API ключами"""

    async def test_list_api_keys_success(self, frontend_client: AsyncClient, auth_headers):
        """Получение списка API ключей"""
        response = await frontend_client.get(
            "/frontend/api/api-keys",
            headers=auth_headers
        )

        assert response.status_code == 200
        keys = response.json()["items"]
        assert isinstance(keys, list)

    async def test_list_api_keys_unauthorized(self, frontend_client: AsyncClient):
        """Попытка получить ключи без авторизации"""
        response = await frontend_client.get("/frontend/api/api-keys")

        assert response.status_code == 401

    async def test_create_api_key_success(self, frontend_client: AsyncClient, auth_headers):
        """Создание нового API ключа"""
        response = await frontend_client.post(
            "/frontend/api/api-keys",
            headers=auth_headers,
            json={
                "name": "Test API Key",
                "scopes": ["agents:read", "agents:write"]
            }
        )

        assert response.status_code == 200
        data = response.json()
        assert "key_id" in data
        assert "secret" in data
        assert data["name"] == "Test API Key"
        assert "agents:read" in data["scopes"]
        assert "agents:write" in data["scopes"]

        # Проверяем что секрет начинается с "hum_"
        assert data["secret"].startswith("hum_")

        # Проверяем наличие предупреждения
        assert "больше не будет показан" in data["message"].lower()

    async def test_create_api_key_invalid_scope(
        self,
        frontend_client: AsyncClient,
        auth_headers
    ):
        """Создание ключа с недопустимым scope"""
        response = await frontend_client.post(
            "/frontend/api/api-keys",
            headers=auth_headers,
            json={
                "name": "Invalid Key",
                "scopes": ["invalid:scope"]
            }
        )

        assert response.status_code == 400
        assert "invalid scope" in response.json()["detail"]

    async def test_create_api_key_multiple_scopes(
        self,
        frontend_client: AsyncClient,
        auth_headers
    ):
        """Создание ключа с несколькими scopes"""
        response = await frontend_client.post(
            "/frontend/api/api-keys",
            headers=auth_headers,
            json={
                "name": "Multi Scope Key",
                "scopes": [
                    "agents:read",
                    "agents:write",
                    "networkle:read",
                    "rag:read"
                ]
            }
        )

        assert response.status_code == 200
        data = response.json()
        assert len(data["scopes"]) == 4

    async def test_create_api_key_as_viewer_forbidden(
        self,
        frontend_client: AsyncClient,
        frontend_di
    ):
        """Попытка создать ключ с ролью viewer (нет прав)"""
        import uuid

        from core.models.identity_models import Company, User
        from core.utils.tokens import get_token_service

        company_id = f"test_company_{uuid.uuid4().hex[:8]}"
        company = Company(
            company_id=company_id,
            name="Test Company",
            owner_user_id="owner_user",
            members={"viewer_user": ["viewer"]}
        )
        await Company.set(company)

        user = User(
            user_id="viewer_user",
            name="Viewer User",
            companies={company_id: ["viewer"]},
            active_company_id=company_id
        )
        await User.set(user)

        token_service = get_token_service()
        token = token_service.create_token("viewer_user", company_id=company_id)

        response = await frontend_client.post(
            "/frontend/api/api-keys",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "name": "Test Key",
                "scopes": ["agents:read"]
            }
        )

        assert response.status_code == 403

    @pytest.mark.no_test_doubles
    @pytest.mark.no_service_client_patch
    async def test_update_api_key_name(
        self,
        frontend_client_http: AsyncClient,
        auth_headers
    ):
        """Обновление названия API ключа"""
        # Сначала создаем ключ
        create_response = await frontend_client_http.post(
            "/frontend/api/api-keys",
            headers=auth_headers,
            json={
                "name": "Original Name",
                "scopes": ["agents:read"]
            }
        )

        assert create_response.status_code == 200
        key_id = create_response.json()["key_id"]

        # Обновляем название
        update_response = await frontend_client_http.patch(
            f"/frontend/api/api-keys/{key_id}",
            headers=auth_headers,
            json={"name": "Updated Name"}
        )

        assert update_response.status_code == 200
        data = update_response.json()
        assert data["success"] is True
        assert data["name"] == "Updated Name"
        row = await ApiKeyRecord.get(key_id)
        assert row is not None
        published = create_response.json()
        listed = await frontend_client_http.get("/frontend/api/api-keys", headers=auth_headers)
        assert listed.status_code == 200
        (item,) = [entry for entry in listed.json()["items"] if entry["key_id"] == key_id]
        assert data == {**item, "success": True}
        assert published["created_at"] == item["created_at"] == format_instant(row.created_at)
        assert published["last_used"] is None and item["last_used"] is None
        assert "key_hash" not in published and "key_hash" not in item and "secret" not in item

    async def test_revoke_api_key_success(
        self,
        frontend_client: AsyncClient,
        auth_headers
    ):
        """Отзыв API ключа"""
        # Создаем ключ
        create_response = await frontend_client.post(
            "/frontend/api/api-keys",
            headers=auth_headers,
            json={
                "name": "Key To Revoke",
                "scopes": ["agents:read"]
            }
        )

        assert create_response.status_code == 200
        key_id = create_response.json()["key_id"]

        # Отзываем ключ
        revoke_response = await frontend_client.delete(
            f"/frontend/api/api-keys/{key_id}",
            headers=auth_headers
        )

        assert revoke_response.status_code == 200
        data = revoke_response.json()
        assert data["success"] is True
        assert "отозван" in data["message"].lower()

    async def test_api_key_uniqueness(
        self,
        frontend_client: AsyncClient,
        auth_headers
    ):
        """Проверка уникальности сгенерированных ключей"""
        # Создаем несколько ключей
        secrets = []

        for i in range(3):
            response = await frontend_client.post(
                "/frontend/api/api-keys",
                headers=auth_headers,
                json={
                    "name": f"Key {i}",
                    "scopes": ["agents:read"]
                }
            )

            assert response.status_code == 200
            secret = response.json()["secret"]
            secrets.append(secret)

        # Все ключи должны быть уникальными
        assert len(secrets) == len(set(secrets))

        # Все должны иметь правильный префикс
        for secret in secrets:
            assert secret.startswith("hum_")
            assert len(secret) > 40  # Достаточная длина для безопасности

    async def test_api_key_scopes_validation(
        self,
        frontend_client: AsyncClient,
        auth_headers
    ):
        """Проверка валидации всех допустимых scopes"""
        valid_scopes = [
            "agents:read",
            "agents:write",
            "networkle:read",
            "networkle:write",
            "rag:read",
            "rag:write",
            "billing:read"
        ]

        response = await frontend_client.post(
            "/frontend/api/api-keys",
            headers=auth_headers,
            json={
                "name": "Full Scope Key",
                "scopes": valid_scopes
            }
        )

        assert response.status_code == 200
        data = response.json()
        assert len(data["scopes"]) == len(valid_scopes)

        for scope in valid_scopes:
            assert scope in data["scopes"]

    async def test_api_key_empty_scopes(
        self,
        frontend_client: AsyncClient,
        auth_headers
    ):
        """Создание ключа с пустым списком scopes"""
        response = await frontend_client.post(
            "/frontend/api/api-keys",
            headers=auth_headers,
            json={
                "name": "No Scope Key",
                "scopes": []
            }
        )

        # Должен успешно создаться с пустыми правами
        assert response.status_code == 200
        data = response.json()
        assert data["scopes"] == []

    async def test_api_key_isolation_between_companies(
        self,
        frontend_client: AsyncClient,
        frontend_di
    ):
        """Проверка изоляции API ключей между компаниями"""
        import uuid

        from core.models.identity_models import Company, User
        from core.utils.tokens import get_token_service

        # Создаем две компании
        company1_id = f"company1_{uuid.uuid4().hex[:8]}"
        company2_id = f"company2_{uuid.uuid4().hex[:8]}"

        company1 = Company(
            company_id=company1_id,
            name="Company 1",
            owner_user_id="user1",
            members={"user1": ["owner"]}
        )
        company2 = Company(
            company_id=company2_id,
            name="Company 2",
            owner_user_id="user2",
            members={"user2": ["owner"]}
        )

        await Company.set(company1)
        await Company.set(company2)

        user1 = User(
            user_id="user1",
            name="User 1",
            companies={company1_id: ["owner"]},
            active_company_id=company1_id
        )
        user2 = User(
            user_id="user2",
            name="User 2",
            companies={company2_id: ["owner"]},
            active_company_id=company2_id
        )

        await User.set(user1)
        await User.set(user2)
        await set_test_company_member_roles(
            frontend_di.authz_service,
            company_id=company1_id,
            user_id="user1",
            roles=["owner"],
        )
        await set_test_company_member_roles(
            frontend_di.authz_service,
            company_id=company2_id,
            user_id="user2",
            roles=["owner"],
        )

        token_service = get_token_service()
        token1 = token_service.create_token("user1", company_id=company1_id)
        token2 = token_service.create_token("user2", company_id=company2_id)

        # Company1 создает ключ
        response1 = await frontend_client.post(
            "/frontend/api/api-keys",
            headers={"Authorization": f"Bearer {token1}"},
            json={
                "name": "Company 1 Key",
                "scopes": ["agents:read"]
            }
        )
        assert response1.status_code == 200

        # Company2 не должна видеть ключи Company1
        response2 = await frontend_client.get(
            "/frontend/api/api-keys",
            headers={"Authorization": f"Bearer {token2}"}
        )

        assert response2.status_code == 200
        keys = response2.json()["items"]

        # Список ключей company2 должен быть пустым
        assert len(keys) == 0



@pytest.mark.asyncio
async def test_incident_hold_revokes_paused_router_key_and_both_generations(
    frontend_client: AsyncClient, auth_headers: dict[str, str], auth_headers_system: dict[str, str],
    system_user_id: str, unique_id: str,
) -> None:
    workspace = await business_workspace(frontend_client, auth_headers, unique_id)
    company_id, owner = workspace.company.company_id, workspace.company.owner_user_id
    assert owner
    with workspace.as_owner():
        key, first = await ApiKeyRecord.issue(
            company_id=company_id, name="Router", scopes=[ROUTER_SCOPE], created_by=owner,
            router_policy=RouterKeyPolicy(
                project_id="test", billing_mode="byok", grants={"example": ["responses"]},
                expires_at=utcnow() + timedelta(days=1),
            ),
            router_issuance_id=uuid4(),
        )
        rotated = await ApiKeyRecord.rotate(key.key_id, company_id, owner, mode="hour", revision=key.revision)
        assert rotated
        replacement, second = rotated
        assert second
        assert await active_router_key(first) and await active_router_key(second)
        paused = await ApiKeyRecord.change_access(key.key_id, company_id, owner, "paused", revision=replacement.revision)
        assert paused and paused.paused
    await workspace.hold(True, actor_id=system_user_id)
    await workspace.hold(False, actor_id=system_user_id)
    with workspace.as_owner():
        assert await active_router_key(first) is None
        assert await active_router_key(second) is None
        assert await ApiKeyRecord.change_access(key.key_id, company_id, owner, "resumed", revision=paused.revision) is None
        last, = await RouterKeyChange.page_by_revision_desc(company_id, key.key_id, None, limit=1)
        assert last.action == "revoked" and last.actor_id == system_user_id
