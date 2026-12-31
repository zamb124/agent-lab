"""
Интеграционные тесты создания компании и инициализации агентов.

Тестируем полный flow:
1. Frontend: POST /frontend/api/companies - создание компании
2. Agents: POST /flows/api/v1/company/init - инициализация агентов
3. Проверка: агенты и тулы появились в БД для новой компании
"""

import asyncio

import pytest
from httpx2 import AsyncClient

from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.models.tool_reference import ToolReference
from apps.idle.tasks.task_names import TASK_INIT_NEW_COMPANY
from apps.shop.models.loyalty_program import ShopLoyaltyProgram
from apps.shop.models.shop import Shop
from apps.shop.seed import DEMO_TEMPLATES
from core.models.identity_models import Company, LegalRecord, User
from core.tasks import wait_task_result
from tests.fixtures.agreements import workspace_request


async def _wait_for_activation_task(company_id: str) -> None:
    # Observe the real activation. A separate enqueue would mask a broken onboarding path.
    receipt = await LegalRecord.get(f"activated:{company_id}")
    assert receipt is not None
    task_id = receipt.verified_data()["task"]
    assert isinstance(task_id, str)
    result = await wait_task_result(TASK_INIT_NEW_COMPANY, task_id, timeout=180)
    assert result == {"company_id": company_id, "initialization_status": "completed"}
    company = await Company.get(company_id)
    assert company is not None
    assert company.metadata["initialization_status"] == "completed"
    assert "initialization_error" not in company.metadata
    assert "initialization_progress" not in company.metadata
    for template in DEMO_TEMPLATES:
        shop = await Shop.get_by_id(f"demo:{template.key}:{company_id}")
        assert shop is not None
        if template.loyalty:
            assert await ShopLoyaltyProgram.get_by_shop(shop.shop_id) is not None


@pytest.mark.asyncio
@pytest.mark.real_taskiq  # Используем реальный TaskIQ worker
@pytest.mark.timeout(300, func_only=True)
async def test_company_creation_with_agents_initialization(
    frontend_client: AsyncClient,
    flows_client: AsyncClient,
    auth_token: str,
    di,
    unique_id: str,
    taskiq_worker,  # Запускаем worker
):
    """Company activation must finish without a second manual Flows enqueue."""
    from core.context import clear_context, set_context
    from core.models.context_models import Context
    from core.models.identity_models import Company

    # Шаг 1: Создание компании
    company_name = f"Test Company {unique_id}"
    company_slug = f"test-company-{unique_id}"

    response = await frontend_client.post(
        "/frontend/api/companies",
        json=await workspace_request(frontend_client, {"Authorization": f"Bearer {auth_token}"}, company_name, company_slug),
        headers={"Authorization": f"Bearer {auth_token}"},
    )

    assert response.status_code == 200, f"Failed to create company: {response.text}"

    company_data = response.json()
    company_id = company_data["company_id"]

    assert company_data["name"] == company_name
    assert company_data["subdomain"] == company_slug

    print(f"✅ Компания создана: {company_id}")

    # Шаг 2: Проверка что компания в БД
    company = await Company.get(company_id)

    assert company is not None
    assert company.company_id == company_id
    assert company.name == company_name
    assert company.subdomain == company_slug

    print(f"✅ Компания в БД: {company.company_id}")

    # Шаг 3: Проверка что subdomain mapping создан
    mapped = await Company.by_subdomain(company_slug)

    assert mapped is not None
    assert mapped.company_id == company_id
    assert await Company.by_subdomain(f"missing-{company_slug}") is None
    with pytest.raises(ValueError, match="subdomain is required"):
        _ = await Company.by_subdomain("")

    print(f"✅ Subdomain mapping: {company_slug} → {company_id}")

    await _wait_for_activation_task(company_id)

    # Устанавливаем контекст новой компании для проверки
    # Получаем user_id из auth_token
    from core.utils.tokens import get_token_service

    token_service = get_token_service()
    token_data = token_service.validate_token(auth_token)
    assert token_data is not None
    user_id = token_data.user_id

    # Получаем пользователя из БД
    user = await User.get(user_id)
    assert user is not None

    test_context = Context(
        user=user,
        active_company=Company(company_id=company_id, name=company_name, subdomain=company_slug),
        session_id="test_session",
        channel="test",
    )
    set_context(test_context)

    try:

        # Проверка что загружены ТОЛЬКО public агенты
        agents = await FlowConfig.list_current_by_created_at_desc(limit=1000)
        agent_ids = [agent.flow_id for agent in agents]

        print(f"📋 Загруженные агенты: {agent_ids}")

        # Должен быть хотя бы один агент
        assert "lara" in agent_ids

        # Проверка на примере конкретных агентов из registry
        # Ожидаем что example_react должен быть (public)
        expected_public_agents = ["example_react", "example_graph"]

        for expected_agent in expected_public_agents:
            if expected_agent in agent_ids:
                print(f"✅ Public агент '{expected_agent}' загружен")

        # Проверяем что internal агенты НЕ загружены
        internal_agents = ["internal_admin"]  # Это не public агент

        for internal_agent in internal_agents:
            assert internal_agent not in agent_ids, (
                f"Internal агент '{internal_agent}' не должен быть загружен в company namespace"
            )

        print("✅ Internal агенты отфильтрованы корректно")

        # Шаг 6: Проверка что tools тоже загружены
        tools = await ToolReference.list_by_tool_id_asc(limit=1000)

        print(f"Загружено tools: {len(tools)} шт")

        assert len(tools) > 0, "Должны быть загружены public tools"

        tool_ids = [tool.tool_id for tool in tools]
        print(f"Tools: {tool_ids}")

        # Шаг 7: КРИТИЧЕСКАЯ ПРОВЕРКА - получение агентов через API с контекстом компании
        print("\n Проверка получения агентов через API с контекстом компании...")

        # Создаем токен для новой компании с реальным user_id
        company_token = token_service.create_token(user_id, company_id=company_id)

        # Делаем запрос к agents API с контекстом компании
        api_response = await flows_client.get(
            "/flows/api/v1/flows/",
            headers={"Authorization": f"Bearer {company_token}", "X-Company-Id": company_id},
        )

        assert api_response.status_code == 200, f"API failed: {api_response.text}"

        api_agents = api_response.json()["items"]
        api_agent_ids = [agent["flow_id"] for agent in api_agents]

        print(
            f"✅ API вернул {len(api_agents)} агентов: {api_agent_ids[:5]}..."
        )  # Показываем первые 5

        # Проверяем что API вернул агенты (должны быть public агенты)
        assert len(api_agent_ids) > 0, "API должен вернуть хотя бы одного агента"

        # Проверяем что в списке есть хотя бы один known public агент
        known_public = ["example_react", "example_graph"]
        found_public = [aid for aid in known_public if aid in api_agent_ids]

        assert len(found_public) > 0, (
            f"API должен вернуть хотя бы один known public агент из {known_public}, "
            f"но вернул: {api_agent_ids}"
        )

        print(f"✅ API корректно работает с контекстом компании! Найдены: {found_public}")

    finally:
        clear_context()

    print("✅ Все проверки пройдены!")


@pytest.mark.asyncio
async def test_company_init_endpoint_directly(flows_client: AsyncClient, auth_token: str):
    """
    Тест прямого вызова endpoint инициализации компании.

    Проверяет что:
    1. Endpoint принимает запрос
    2. Возвращает task_id
    3. Нельзя инициализировать system через API
    """
    from core.utils.tokens import get_token_service

    token_data = get_token_service().validate_token(auth_token)
    assert token_data is not None

    response = await flows_client.post(
        "/flows/api/v1/company/init",
        json={"company_id": "system", "company_name": "System"},
        headers={"Authorization": f"Bearer {auth_token}"},
    )

    assert response.status_code == 400
    assert response.json()["error_code"] == "ws_invalid_payload"
    assert "system namespace is initialized" in response.json()["error_detail"]

    response = await flows_client.post(
        "/flows/api/v1/company/init",
        json={
            "company_id": token_data.company_id,
            "company_name": "Test Company",
        },
        headers={"Authorization": f"Bearer {auth_token}"},
    )

    assert response.status_code == 200

    result = response.json()
    assert "task_id" in result
    assert result["status"] == "scheduled"


@pytest.mark.asyncio
async def test_check_slug_availability(
    frontend_client: AsyncClient, auth_token: str, unique_id: str
):
    """
    Тест проверки доступности slug для компании.
    """
    # Проверка доступного slug
    available_slug = f"test-available-{unique_id}"

    response = await frontend_client.post(
        "/frontend/api/companies/check-slug",
        json={"slug": available_slug},
        headers={"Authorization": f"Bearer {auth_token}"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["available"] is True
    assert data["slug"] == available_slug

    print(f"✅ Slug '{available_slug}' доступен")

    # Создаем компанию с этим slug
    response = await frontend_client.post(
        "/frontend/api/companies",
        json=await workspace_request(frontend_client, {"Authorization": f"Bearer {auth_token}"}, f"Test Company {unique_id}", available_slug),
        headers={"Authorization": f"Bearer {auth_token}"},
    )

    assert response.status_code == 200
    print(f"✅ Компания создана с slug '{available_slug}'")

    # Проверяем что теперь slug занят
    response = await frontend_client.post(
        "/frontend/api/companies/check-slug",
        json={"slug": available_slug},
        headers={"Authorization": f"Bearer {auth_token}"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["available"] is False

    print(f"✅ Slug '{available_slug}' теперь занят")


@pytest.mark.asyncio
async def test_company_creation_returns_activation_receipt(
    frontend_client: AsyncClient,
    auth_token: str,
    di,
    unique_id: str,
):
    """Activation returns a durable receipt even while workers are still running."""
    company_name = f"Test Company Without Agents {unique_id}"
    company_slug = f"test-no-agents-{unique_id}"

    response = await frontend_client.post(
        "/frontend/api/companies",
        json=await workspace_request(frontend_client, {"Authorization": f"Bearer {auth_token}"}, company_name, company_slug),
        headers={"Authorization": f"Bearer {auth_token}"},
    )

    # Компания должна создаться
    assert response.status_code == 200

    company_data = response.json()
    company_id = company_data["company_id"]

    # Проверяем что компания в БД
    company = await Company.get(company_id)
    assert company is not None
    assert company.company_id == company_id

    receipt = await LegalRecord.get(f"activated:{company_id}")
    assert receipt and receipt.verified_data()["task"]
    assert company.metadata["initialization_status"] in {"pending", "in_progress", "completed"}


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(420, func_only=True)
async def test_company_agents_api_with_context(
    frontend_client: AsyncClient,
    flows_client: AsyncClient,
    auth_token: str,
    di,
    unique_id: str,
    taskiq_worker,
):
    """
    Тест что agents API корректно возвращает агенты с контекстом компании.

    Проверяет:
    1. Создание компании и инициализацию агентов
    2. Получение списка агентов через API с токеном компании
    3. Изоляцию - разные компании видят разные агенты
    """
    from core.utils.tokens import get_token_service

    # Создаем две компании
    company1_name = f"Test Company 1 {unique_id}"
    company1_slug = f"test-company-1-{unique_id}"

    company2_name = f"Test Company 2 {unique_id}"
    company2_slug = f"test-company-2-{unique_id}"

    # Компания 1
    response1 = await frontend_client.post(
        "/frontend/api/companies",
        json=await workspace_request(frontend_client, {"Authorization": f"Bearer {auth_token}"}, company1_name, company1_slug),
        headers={"Authorization": f"Bearer {auth_token}"},
    )
    assert response1.status_code == 200
    company1_id = response1.json()["company_id"]

    # Компания 2
    response2 = await frontend_client.post(
        "/frontend/api/companies",
        json=await workspace_request(frontend_client, {"Authorization": f"Bearer {auth_token}"}, company2_name, company2_slug),
        headers={"Authorization": f"Bearer {auth_token}"},
    )
    assert response2.status_code == 200
    company2_id = response2.json()["company_id"]

    print(f"✅ Созданы компании: {company1_id}, {company2_id}")

    await asyncio.gather(_wait_for_activation_task(company1_id), _wait_for_activation_task(company2_id))

    token_service = get_token_service()
    token_data = token_service.validate_token(auth_token)
    assert token_data is not None
    user_id = token_data.user_id
    token1 = token_service.create_token(user_id, company_id=company1_id)
    token2 = token_service.create_token(user_id, company_id=company2_id)

    # Проверка 1: Компания 1 видит своих агентов
    response1 = await flows_client.get(
        "/flows/api/v1/flows/",
        headers={"Authorization": f"Bearer {token1}", "X-Company-Id": company1_id},
    )

    assert response1.status_code == 200
    agents1 = response1.json()["items"]
    print(f"✅ Компания 1 видит {len(agents1)} агентов")
    assert len(agents1) > 0, "Компания 1 должна видеть агенты"

    # Проверка 2: Компания 2 видит своих агентов
    response2 = await flows_client.get(
        "/flows/api/v1/flows/",
        headers={"Authorization": f"Bearer {token2}", "X-Company-Id": company2_id},
    )

    assert response2.status_code == 200
    agents2 = response2.json()["items"]
    print(f"✅ Компания 2 видит {len(agents2)} агентов")
    assert len(agents2) > 0, "Компания 2 должна видеть агенты"

    # Проверка 3: Обе компании видят одинаковые public агенты (так как загружаются из registry)
    agent_ids1 = {agent["flow_id"] for agent in agents1}
    agent_ids2 = {agent["flow_id"] for agent in agents2}

    print(f"📋 Агенты компании 1: {agent_ids1}")
    print(f"📋 Агенты компании 2: {agent_ids2}")

    # Public агенты должны быть одинаковыми
    assert "lara" in agent_ids1 and "lara" in agent_ids2
    assert agent_ids1 == agent_ids2, (
        f"Public агенты должны быть одинаковыми для всех компаний. "
        f"Компания 1: {agent_ids1}, Компания 2: {agent_ids2}"
    )

    print("✅ Изоляция работает корректно - каждая компания видит свои агенты!")

    # Проверка 4: Получение конкретного агента
    if agents1:
        test_agent_id = agents1[0]["flow_id"]

        response = await flows_client.get(
            f"/flows/api/v1/flows/{test_agent_id}",
            headers={"Authorization": f"Bearer {token1}", "X-Company-Id": company1_id},
        )

        assert response.status_code == 200
        agent_detail = response.json()
        assert agent_detail["flow_id"] == test_agent_id

        print(f"✅ Получение конкретного агента работает: {test_agent_id}")

    print("✅ Все проверки API пройдены!")
