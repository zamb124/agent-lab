"""
End-to-End тест: создание и выполнение flow исключительно через API.

Сценарии:
1. Создание flow с variables в промптах через API
2. External API с @var в авторизации
3. Граф с условиями (роутер через edges)
4. Interrupt в функциональной ноде -> resume возвращает к ней
5. Interrupt в tool реакт агента -> resume возвращает к нему
6. Внешний агент с interrupt -> resume возвращает к нему
7. Внешний агент без interrupt -> граф продолжает

Тест работает СНАРУЖИ - только HTTP запросы к API.
Использует фикстуры client и app из conftest.py.
API возвращает A2A Task формат.
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import pytest
from httpx2 import AsyncClient

from tests.fixtures.variables_helpers import upsert_static_variable_via_secrets_http
from tests.flows._a2a_v1 import a2a_task_state
from tests.flows._flow_ui_session import a2a_send, status_text, text_message
from tests.flows.a2a_conformance.helpers.flows import delete_flow

type CreateFlow = Callable[[dict[str, Any]], Awaitable[str]]


@pytest.fixture
async def create_flow(client: AsyncClient, unique_id: str) -> AsyncIterator[CreateFlow]:
    """Each graph belongs to the current test. Only remove flows we created."""
    created: list[str] = []

    async def create(graph: dict[str, Any]) -> str:
        flow_id = f"e2e_{unique_id}_{len(created)}"
        response = await client.post("/flows/api/v1/flows/", json={**graph, "flow_id": flow_id})
        assert response.status_code == 200, response.text
        created.append(flow_id)
        assert response.json()["flow_id"] == flow_id
        return flow_id

    try:
        yield create
    finally:
        for flow_id in reversed(created):
            await delete_flow(client, flow_id)


@pytest.fixture
async def router_flow(create_flow: CreateFlow) -> str:
    return await create_flow({
        "name": "E2E Router Agent",
        "entry": "classifier",
        "nodes": {
            "classifier": {
                "node_type": "code",
                "code": "\nasync def run(args, state):\n    content = state.get('content', '')\n    if 'urgent' in content.lower():\n        state['route'] = 'urgent'\n    else:\n        state['route'] = 'normal'\n    return state\n",
            },
            "urgent_handler": {
                "node_type": "code",
                "code": "async def run(args, state):\n    state['response'] = 'URGENT: Processing immediately!'\n    return state",
            },
            "normal_handler": {
                "node_type": "code",
                "code": "async def run(args, state):\n    state['response'] = 'Normal: Added to queue'\n    return state",
            },
        },
        "edges": [
            {
                "from_node": "classifier",
                "to_node": "urgent_handler",
                "condition": {
                    "type": "simple",
                    "variable": "route",
                    "operator": "==",
                    "value": "urgent",
                },
            },
            {
                "from_node": "classifier",
                "to_node": "normal_handler",
                "condition": {
                    "type": "simple",
                    "variable": "route",
                    "operator": "==",
                    "value": "normal",
                },
            },
            {"from_node": "urgent_handler", "to_node": None},
            {"from_node": "normal_handler", "to_node": None},
        ],
    })


@pytest.fixture
async def company_name_key(secrets_client: AsyncClient, unique_id: str) -> str:
    key = f"company_name_{unique_id}"
    data = await upsert_static_variable_via_secrets_http(secrets_client, key, "E2E Test Company")
    assert data["variable_key"] == key
    return key


class TestE2EFlowCreationViaAPI:
    """E2E: Создание flow полностью через API."""

    async def test_create_variable_via_secrets_api(self, company_name_key: str) -> None:
        assert company_name_key

    async def test_create_tool_via_api(self, client, auth_headers_system, unique_id: str):
        """2. Создаём inline tool через API."""
        response = await client.post(
            "/flows/api/v1/tools/",
            json={
                "tool_id": f"e2e_calculator_{unique_id}",
                "title": "E2E Calculator",
                "description": "Калькулятор для E2E теста",
                "code": "\nasync def run(args, state):\n    a = args.get('a', 0)\n    b = args.get('b', 0)\n    return a + b\n",
                "parameters_schema": {
                    "type": "object",
                    "properties": {
                        "a": {"type": "number", "description": "First number"},
                        "b": {"type": "number", "description": "Second number"},
                    },
                    "required": ["a", "b"],
                },
            },
            headers=auth_headers_system,
        )
        assert response.status_code == 200
        data = response.json()
        assert data["tool_id"] == f"e2e_calculator_{unique_id}"

    @pytest.mark.sandbox_vm
    async def test_create_and_execute_simple_flow_via_api(
        self, client, company_name_key: str, create_flow: CreateFlow, unique_id: str,
    ) -> None:
        flow_id = await create_flow({
            "name": "E2E Simple Agent",
            "description": "Простой flow для E2E теста",
            "entry": "init",
            "nodes": {
                "init": {
                    "node_type": "code",
                    "code": "async def run(args, state):\n    return state",
                },
                "process": {
                    "node_type": "code",
                    "code": "async def run(args, state):\n    company = state['variables']['e2e_company_name']\n    state['response'] = f'Hello from {company}!'\n    return state",
                },
            },
            "edges": [
                {"from_node": "init", "to_node": "process"},
                {"from_node": "process", "to_node": None},
            ],
            "variables": {"e2e_company_name": f"@var:{company_name_key}"},
        })
        exec_data = await a2a_send(
            client,
            flow_id=flow_id,
            message=text_message(context_id=f'e2e-session-{unique_id}', text='Hello'),
        )
        assert a2a_task_state(exec_data) == "TASK_STATE_COMPLETED"
        assert "E2E Test Company" in status_text(exec_data)


class TestE2EFlowWithConditions:
    """E2E: Agent с условиями (роутер через edges)."""

    async def test_create_flow_with_router(self, router_flow: str) -> None:
        assert router_flow

    @pytest.mark.sandbox_vm
    @pytest.mark.parametrize(("message", "expected"), [
        pytest.param("This is URGENT!", "URGENT", id="urgent"),
        pytest.param("Regular request", "Normal", id="normal"),
    ])
    async def test_router_flow(self, client, router_flow: str, unique_id: str, message: str, expected: str) -> None:
        data = await a2a_send(
            client,
            flow_id=router_flow,
            message=text_message(context_id=f"e2e-router-{unique_id}", text=message),
        )
        assert expected in status_text(data)


@pytest.fixture
async def interrupt_flow(create_flow: CreateFlow) -> str:
    return await create_flow({
        "name": "E2E Interrupt Function Agent",
        "entry": "ask_name",
        "nodes": {
            "ask_name": {
                "node_type": "code",
                "code": "\nasync def run(args, state):\n    if state.get('user_name'):\n        return state\n    if state.get('asked_name'):\n        state['user_name'] = state.get('content', '')\n        return state\n    state['asked_name'] = True\n    raise FlowInterrupt(question='Как вас зовут?')\n",
            },
            "greet": {
                "node_type": "code",
                "code": "\nasync def run(args, state):\n    name = state.get('user_name', 'Guest')\n    state['response'] = f'Привет, {name}!'\n    return state\n",
            },
        },
        "edges": [
            {"from_node": "ask_name", "to_node": "greet"},
            {"from_node": "greet", "to_node": None},
        ],
    })


class TestE2EInterruptInCodeNode:
    async def test_create_flow_with_interrupt_function(self, interrupt_flow: str) -> None:
        assert interrupt_flow

    @pytest.mark.sandbox_vm
    async def test_interrupt_and_resume_function_node(self, client, unique_id, interrupt_flow: str) -> None:
        data = await a2a_send(
            client,
            flow_id=interrupt_flow,
            message=text_message(context_id=f'e2e-interrupt-func-{unique_id}', text='Начать'),
        )
        assert a2a_task_state(data) == "TASK_STATE_INPUT_REQUIRED"
        assert "Как вас зовут" in status_text(data)


    @pytest.mark.sandbox_vm
    async def test_interrupt_resume_full_cycle(self, client, create_flow: CreateFlow, unique_id: str) -> None:
        context_id = f"session_{unique_id}"
        flow_id = await create_flow({
            "name": "E2E Interrupt Function V2",
            "entry": "ask_name",
            "nodes": {
                "ask_name": {
                    "node_type": "code",
                    "code": "\nasync def run(args, state):\n    # Не используем ключ user_name: в state['variables'] уже есть user_name из JWT\n    # (flow_variables_from_request_context), иначе interrupt никогда не сработает.\n    variables = state['variables']\n    if 'interrupt_demo_name' in variables:\n        return state\n\n    content = state['content']\n    if content != 'Start':\n        variables['interrupt_demo_name'] = content\n        return state\n\n    raise FlowInterrupt(question='Как вас зовут?')\n",
                },
                "greet": {
                    "node_type": "code",
                    "code": "\nasync def run(args, state):\n    name = state['variables']['interrupt_demo_name']\n    state['response'] = f'Привет, {name}!'\n    return state\n",
                },
            },
            "edges": [
                {"from_node": "ask_name", "to_node": "greet"},
                {"from_node": "greet", "to_node": None},
            ],
            "variables": {},
        })
        d1 = await a2a_send(
            client,
            flow_id=flow_id,
            message=text_message(context_id=context_id, text='Start'),
        )
        assert a2a_task_state(d1) == "TASK_STATE_INPUT_REQUIRED", f"Expected input-required, got: {d1}"
        assert "Как вас зовут" in status_text(d1)
        d2 = await a2a_send(
            client,
            flow_id=flow_id,
            message=text_message(context_id=context_id, text='Иван'),
        )
        assert a2a_task_state(d2) == "TASK_STATE_COMPLETED", f"Expected completed, got: {d2}"
        assert "Привет, Иван" in status_text(d2)


class TestE2EExternalAPIWithVarAuth:
    """E2E: External API с @var в авторизации."""

    async def test_create_var_for_auth(self, secrets_client, unique_id: str):
        """Создаём переменную для токена авторизации."""
        _ = await upsert_static_variable_via_secrets_http(
            secrets_client,
            f"e2e_api_token_{unique_id}",
            "Bearer secret-e2e-token",
            secret=True,
            scope="agent",
        )

    async def test_create_flow_with_external_api_var_auth(self, create_flow: CreateFlow) -> None:
        _ = await create_flow({
            "name": "E2E External API with @var",
            "entry": "call_api",
            "nodes": {
                "call_api": {
                    "node_type": "external_api",
                    "url": "http://example.com/api/data",
                    "method": "GET",
                    "headers": {"Authorization": "@var:e2e_api_token"},
                    "state_mapping": {"api_result": "response.data"},
                },
                "format_result": {
                    "node_type": "code",
                    "code": "\nasync def run(args, state):\n    result = state.get('api_result', 'No data')\n    state['response'] = f'API returned: {result}'\n    return state\n",
                },
            },
            "edges": [
                {"from_node": "call_api", "to_node": "format_result"},
                {"from_node": "format_result", "to_node": None},
            ],
            "variables": {"e2e_api_token": "test-api-key"},
        })


@pytest.fixture
async def complex_flow(create_flow: CreateFlow) -> str:
    return await create_flow({
        "name": "E2E Complex Agent",
        "entry": "classifier",
        "nodes": {
            "classifier": {
                "node_type": "code",
                "code": "\nasync def run(args, state):\n    content = state.get('content', '').lower()\n    if 'order' in content:\n        state['route'] = 'order'\n    elif 'support' in content:\n        state['route'] = 'support'\n    else:\n        state['route'] = 'general'\n    return state\n",
            },
            "order_handler": {
                "node_type": "code",
                "code": "\nasync def run(args, state):\n    if 'order_id' in state:\n        state['response'] = f\"Заказ {state['order_id']} найден!\"\n        return state\n    if state.get('was_interrupted_order'):\n        state['order_id'] = state.get('content', '')\n        state['response'] = f\"Заказ {state['order_id']} найден!\"\n        return state\n    state['was_interrupted_order'] = True\n    raise FlowInterrupt(question='Введите номер заказа:')\n",
            },
            "support_handler": {
                "node_type": "code",
                "code": "\nasync def run(args, state):\n    if 'problem' in state:\n        state['response'] = f\"Создан тикет по проблеме: {state['problem']}\"\n        return state\n    if state.get('was_interrupted_support'):\n        state['problem'] = state.get('content', '')\n        state['response'] = f\"Создан тикет по проблеме: {state['problem']}\"\n        return state\n    state['was_interrupted_support'] = True\n    raise FlowInterrupt(question='Опишите вашу проблему:')\n",
            },
            "general_handler": {
                "node_type": "code",
                "code": "\nasync def run(args, state):\n    state['response'] = 'Добро пожаловать! Напишите \"order\" или \"support\".'\n    return state\n",
            },
        },
        "edges": [
            {
                "from_node": "classifier",
                "to_node": "order_handler",
                "condition": {
                    "type": "simple",
                    "variable": "route",
                    "operator": "==",
                    "value": "order",
                },
            },
            {
                "from_node": "classifier",
                "to_node": "support_handler",
                "condition": {
                    "type": "simple",
                    "variable": "route",
                    "operator": "==",
                    "value": "support",
                },
            },
            {
                "from_node": "classifier",
                "to_node": "general_handler",
                "condition": {
                    "type": "simple",
                    "variable": "route",
                    "operator": "==",
                    "value": "general",
                },
            },
            {"from_node": "order_handler", "to_node": None},
            {"from_node": "support_handler", "to_node": None},
            {"from_node": "general_handler", "to_node": None},
        ],
    })


class TestE2EMultipleInterruptScenarios:
    async def test_read_complex_flow(self, client, complex_flow: str) -> None:
        response = await client.get(f"/flows/api/v1/{complex_flow}")
        assert response.status_code == 200, response.text

    async def test_create_complex_flow(self, complex_flow: str) -> None:
        assert complex_flow

    @pytest.mark.sandbox_vm
    async def test_order_path_with_interrupt(self, client, unique_id, complex_flow: str):
        """Order путь с interrupt."""
        context_id = f"e2e-complex-order-{unique_id}"
        d1 = await a2a_send(
            client,
            flow_id=complex_flow,
            message=text_message(context_id=context_id, text='Check my order'),
        )
        assert a2a_task_state(d1) == "TASK_STATE_INPUT_REQUIRED"
        assert "номер заказа" in status_text(d1)
        d2 = await a2a_send(
            client,
            flow_id=complex_flow,
            message=text_message(context_id=context_id, text='ORD-12345'),
        )
        assert a2a_task_state(d2) == "TASK_STATE_COMPLETED"
        assert "ORD-12345" in status_text(d2)

    @pytest.mark.sandbox_vm
    async def test_support_path_with_interrupt(self, client, unique_id, complex_flow: str):
        """Support путь с interrupt."""
        context_id = f"e2e-complex-support-{unique_id}"
        d1 = await a2a_send(
            client,
            flow_id=complex_flow,
            message=text_message(context_id=context_id, text='I need support'),
        )
        assert a2a_task_state(d1) == "TASK_STATE_INPUT_REQUIRED"
        assert "проблему" in status_text(d1)
        d2 = await a2a_send(
            client,
            flow_id=complex_flow,
            message=text_message(context_id=context_id, text='Не работает кнопка'),
        )
        assert a2a_task_state(d2) == "TASK_STATE_COMPLETED"
        assert "Не работает кнопка" in status_text(d2)

    @pytest.mark.sandbox_vm
    async def test_general_path_no_interrupt(self, client, unique_id, complex_flow: str):
        """General путь без interrupt."""
        data = await a2a_send(
            client,
            flow_id=complex_flow,
            message=text_message(context_id=f'e2e-complex-general-{unique_id}', text='Hello'),
        )
        assert a2a_task_state(data) == "TASK_STATE_COMPLETED"
        assert "Добро пожаловать" in status_text(data)


class TestE2EExternalA2AInFlow:
    """E2E: внешний A2A endpoint внутри flow."""

    async def test_create_flow_with_remote_flow_node(self, create_flow: CreateFlow) -> None:
        _ = await create_flow({
            "name": "E2E Remote A2A",
            "entry": "call_remote",
            "nodes": {
                "call_remote": {
                    "node_type": "remote_flow",
                    "url": "http://external-agent:8080",
                    "branch_id": "default",
                },
                "process_result": {
                    "node_type": "code",
                    "code": "\nasync def run(args, state):\n    agent_response = state.get('response', '')\n    state['response'] = f'Agent said: {agent_response}'\n    return state\n",
                },
            },
            "edges": [
                {"from_node": "call_remote", "to_node": "process_result"},
                {"from_node": "process_result", "to_node": None},
            ],
        })


class TestE2EFullScenario:
    """E2E: Полный сценарий с созданием всего через API."""

    @pytest.mark.sandbox_vm
    async def test_full_e2e_scenario(self, client, secrets_client, unique_id, auth_headers_system, create_flow: CreateFlow):
        """
        Полный E2E сценарий:
        1. Создаём переменные
        2. Создаём tools
        3. Создаём flow
        4. Выполняем с interrupt/resume
        """
        _ = await upsert_static_variable_via_secrets_http(
            secrets_client,
            f"e2e_full_greeting_{unique_id}",
            "Добро пожаловать в E2E тест!",
        )
        tool = await client.post(
            "/flows/api/v1/tools/",
            json={
                "tool_id": f"e2e_full_formatter_{unique_id}",
                "title": "E2E Formatter",
                "description": "Форматирует текст",
                "code": "\nasync def run(args, state):\n    text = args.get('text', '')\n    return f'[FORMATTED] {text}'\n",
                "parameters_schema": {
                    "type": "object",
                    "properties": {"text": {"type": "string", "description": "Text to format"}},
                    "required": ["text"],
                },
            },
            headers=auth_headers_system,
        )
        assert tool.status_code == 200, tool.text
        flow_id = await create_flow({
            "name": "E2E Full Scenario",
            "entry": "welcome",
            "nodes": {
                "welcome": {
                    "node_type": "code",
                    "code": "\nasync def run(args, state):\n    greeting = state.get('variables', {}).get('greeting', 'Hello')\n    state['welcome_msg'] = greeting\n    return state\n",
                },
                "ask_action": {
                    "node_type": "code",
                    "code": "\nasync def run(args, state):\n    if 'action' in state:\n        return state\n    if state.get('asked_action'):\n        state['action'] = state.get('content', '').lower()\n        return state\n    state['asked_action'] = True\n    raise FlowInterrupt(question=state['welcome_msg'] + ' Что вы хотите сделать?')\n",
                },
                "process_action": {
                    "node_type": "code",
                    "code": "\nasync def run(args, state):\n    action = state.get('action', '')\n    if 'calc' in action:\n        state['response'] = 'Калькулятор: 2+2=4'\n    elif 'help' in action:\n        state['response'] = 'Помощь: напишите calc или help'\n    else:\n        state['response'] = f'Неизвестное действие: {action}'\n    return state\n",
                },
            },
            "edges": [
                {"from_node": "welcome", "to_node": "ask_action"},
                {"from_node": "ask_action", "to_node": "process_action"},
                {"from_node": "process_action", "to_node": None},
            ],
            "variables": {
                "greeting": f"@var:e2e_full_greeting_{unique_id}",
                "e2e_full_greeting": "Добро пожаловать в E2E тест!",
            },
        })
        context_id = f"e2e-full-{unique_id}"
        d1 = await a2a_send(
            client,
            flow_id=flow_id,
            message=text_message(context_id=context_id, text='Start'),
        )
        assert a2a_task_state(d1) == "TASK_STATE_INPUT_REQUIRED"
        assert "E2E тест" in status_text(d1)
        assert "Что вы хотите" in status_text(d1)
        d2 = await a2a_send(
            client,
            flow_id=flow_id,
            message=text_message(context_id=context_id, text='calc'),
        )
        assert a2a_task_state(d2) == "TASK_STATE_COMPLETED"
        assert "2+2=4" in status_text(d2)
