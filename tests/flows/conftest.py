"""Shared fixtures for tests under tests/flows/."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator, Mapping
from contextvars import Token
from functools import partial

import pytest
from aiohttp import web
from granian.constants import Interfaces
from granian.server.embed import Server as GranianEmbedServer
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.models import BranchConfig, Edge, FlowConfig
from apps.flows.src.state import ExecutionState
from apps.frontend.di import FrontendDi
from apps.networkle.di import NetworkleDi
from core.clients.llm.mock import MockLLMQueuedResponse
from core.context import get_context, reset_context, set_context
from core.identity.flow_employee import ensure_flow_employee, flow_employee_user_id
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.types import JsonObject
from scripts.testing.ports import local_ports
from tests.fixtures.ai_provider_defaults import make_test_company
from tests.fixtures.aiohttp_ephemeral import ephemeral_web_server
from tests.fixtures.auth import Principal, seed_principal, service_client_asgi_auth_context
from tests.fixtures.networkle_test_setup import wait_for_networkle_semantic_search_hit
from tests.flows._flow_ui_session import start_text_session
from tests.flows._flow_versions import owned_flow_owner
from tests.flows.a2a_conformance.helpers.flows import create_echo_flow, delete_flow
from tests.flows.agent_skills_harness import (
    LaraTurn,
    MockLLMQueue,
    employee_context,
    load_skills,
    seed_lara_skills,
    text_response,
    tool_call,
)
from tests.flows.fixtures.bundles import install_lara
from tests.flows.fixtures.external_api.main import external_api_app
from tests.flows.fixtures.shares import ShareFlow
from tests.flows.fixtures.state import workflow_state
from tests.sync.api._helpers import seed_namespace_via_repo


@pytest.fixture
async def lara_owner(
    di: FlowsDi, frontend_di: FrontendDi, networkle_di: NetworkleDi, unique_id: str,
) -> Principal:
    """Isolated owner with a real workspace and the Lara bundle."""
    owner = await seed_principal(frontend_di, unique_id=unique_id, roles=["owner"])
    async with owner.context():
        await install_lara(di, networkle_di)
    return owner


@pytest.fixture
async def lara_workspace(lara_owner: Principal, di: FlowsDi) -> Principal:
    """Each conversation suite writes real, quota-metered company memory."""
    async with lara_owner.context():
        await seed_lara_skills(di, lara_owner.company_id)
    return lara_owner


@pytest.fixture
async def lara_networkle_search(
    lara_workspace: Principal, networkle_client: AsyncClient, networkle_service: None, unique_id: str,
) -> tuple[str, list[MockLLMQueuedResponse]]:
    """Same searchable entity and tool sequence for HTTP and runtime contracts."""
    marker = f"lara_networkle_marker_{unique_id}"
    created = await networkle_client.post(
        "/networkle/api/v1/entities",
        json={
            "entity_type": "organization", "name": f"Lara Org {unique_id}",
            "description": f"NETWORKLE semantic marker {marker} " + ("context " * 40),
            "namespace": "default",
        },
        headers=lara_workspace.headers,
    )
    assert created.status_code in (200, 201), created.text
    await wait_for_networkle_semantic_search_hit(
        networkle_client, lara_workspace.headers, query=marker, entity_type="organization", namespace="default",
    )
    return marker, [
        *load_skills("networkle", "networkle-entities"),
        tool_call("networkle_search_entities", query=marker, entity_type="organization", namespace="default", limit=5),
        text_response(f"Found NETWORKLE marker {marker}"),
    ]


@pytest.fixture
def lara_as_owner(
    lara_workspace: Principal, di: FlowsDi, mock_llm_with_queue: MockLLMQueue, unique_id: str,
    request: pytest.FixtureRequest,
) -> LaraTurn:
    return LaraTurn(
        di, mock_llm_with_queue, request, unique_id, lara_workspace.user_id,
        context=partial(service_client_asgi_auth_context, lara_workspace.headers),
    )


@pytest.fixture
async def lara_employee(
    lara_workspace: Principal, frontend_di: FrontendDi, unique_id: str,
    di: FlowsDi, mock_llm_with_queue: MockLLMQueue, request: pytest.FixtureRequest,
) -> LaraTurn:
    company_id = lara_workspace.company_id
    company = await Company.get(company_id)
    assert company is not None
    flow_id = f"lara_{unique_id}"
    employee = await ensure_flow_employee(
        frontend_di.authz_service, flow_id=flow_id, company_id=company_id,
        name="Lara", roles=["member"], curator_user_ids=[lara_workspace.user_id],
    )
    assert employee.user_id == flow_employee_user_id(flow_id)
    namespace = await seed_namespace_via_repo(frontend_di, company_id, flow_id)
    return LaraTurn(
        di, mock_llm_with_queue, request, unique_id, employee.user_id,
        context=partial(employee_context, employee, company, namespace=namespace),
        namespace=namespace,
    )


@pytest.fixture
async def lara_channel(
    lara_workspace: Principal, lara_employee: LaraTurn, sync_client_http: AsyncClient,
) -> str:
    created = await sync_client_http.post(
        "/sync/api/v1/channels/", headers=lara_workspace.headers,
        json={"namespace": lara_employee.namespace, "type": "topic", "name": "Lara", "is_private": False},
    )
    assert created.status_code == 201, created.text
    channel_id = created.json()["channel_id"]
    member = await sync_client_http.post(
        f"/sync/api/v1/channels/{channel_id}/members", headers=lara_workspace.headers,
        json={"user_id": lara_employee.user_id, "role": "member"},
    )
    assert member.status_code in (200, 201), member.text
    return channel_id


@pytest.fixture
def signed_workflow(signed_tool_actor: str) -> partial[ExecutionState]:
    return partial(workflow_state, user_id=signed_tool_actor)


@pytest.fixture(autouse=True)
def bind_owned_flow_owner(system_user_id: str) -> Iterator[None]:
    token = owned_flow_owner.set(system_user_id)
    try:
        yield
    finally:
        owned_flow_owner.reset(token)


def _bind_flow_company_context(company_id: str) -> Token[Context | None]:
    previous = get_context()
    user = (
        previous.user
        if previous is not None
        else User(user_id="test_user", name="Test User")
    )
    metadata = dict(previous.metadata) if previous is not None else {}
    return set_context(
        Context(
            user=user,
            active_company=make_test_company(company_id=company_id, name="Perm"),
            session_id="test_session",
            channel="test",
            metadata=metadata,
        )
    )


@pytest.fixture
async def flow_with_permission(di, unique_id) -> AsyncIterator[str]:
    """Flow с permission=managers + OpenFGA tuples в той же company, что Check."""
    flow_id = f"perm_flow_{unique_id}"
    company_id = f"perm_co_{unique_id}"
    token = _bind_flow_company_context(company_id)

    config = FlowConfig(
        flow_id=flow_id,
        name="Permission Test Agent",
        entry="main",
        permission=["managers"],
        nodes={
            "main": {
                "node_type": "code",
                "code": "async def run(args, state): state['response'] = 'Agent executed'; return state",
            }
        },
        edges=[Edge(from_node="main", to_node=None)],
    )

    try:
        await FlowConfig.create_version(config)
        await di.flow_access_service.sync_flow_saved(
            config,
            company_id=company_id,
            owner_user_id=f"owner_{unique_id}",
        )
        yield flow_id
        await di.flow_access_service.sync_flow_deleted(
            flow_id, company_id=company_id, branch_ids=[]
        )
        await FlowConfig.delete_by_flow_id(flow_id)
    finally:
        reset_context(token)


@pytest.fixture
async def flow_with_skill_permission(di, unique_id) -> AsyncIterator[str]:
    """Flow с branch vip (permission=vip) + OpenFGA tuples в той же company, что Check."""
    flow_id = f"skill_perm_flow_{unique_id}"
    company_id = f"skill_co_{unique_id}"
    token = _bind_flow_company_context(company_id)

    config = FlowConfig(
        flow_id=flow_id,
        name="Skill Permission Test Agent",
        entry="main",
        permission=["users", "vip"],
        nodes={
            "main": {
                "node_type": "code",
                "code": "async def run(args, state): state['response'] = 'Default skill'; return state",
            },
            "vip_main": {
                "node_type": "code",
                "code": "async def run(args, state): state['response'] = 'VIP skill'; return state",
            },
        },
        edges=[
            Edge(from_node="main", to_node=None),
            Edge(from_node="vip_main", to_node=None),
        ],
        branches={
            "default": BranchConfig(name="Default"),
            "vip": BranchConfig(
                name="VIP Skill",
                entry="vip_main",
                permission=["vip"],
            ),
        },
    )

    try:
        await FlowConfig.create_version(config)
        await di.flow_access_service.sync_flow_saved(
            config,
            company_id=company_id,
            owner_user_id=f"owner_{unique_id}",
        )
        yield flow_id
        await di.flow_access_service.sync_flow_deleted(
            flow_id, company_id=company_id, branch_ids=list(config.branches.keys())
        )
        await FlowConfig.delete_by_flow_id(flow_id)
    finally:
        reset_context(token)


@pytest.fixture
async def external_api_server():
    """Запускает реальный HTTP сервер для external API (granian embed)."""
    (port,) = local_ports(1)

    server = GranianEmbedServer(
        external_api_app, interface=Interfaces.ASGI, address="127.0.0.1", port=port
    )
    server_task = asyncio.create_task(server.serve())

    try:
        async with asyncio.timeout(5):
            while not server_task.done():
                try:
                    _, writer = await asyncio.open_connection("127.0.0.1", port)
                except ConnectionRefusedError:
                    await asyncio.sleep(0.05)
                    continue
                writer.close()
                await writer.wait_closed()
                break
            else:
                await server_task
                raise RuntimeError("External API server stopped before startup")
        yield f"http://127.0.0.1:{port}"
    finally:
        server.stop()
        await asyncio.wait_for(server_task, timeout=5)


@pytest.fixture
async def remote_flow_server():
    """A2A 1.0 сервер с назначением id, push и чтением Task."""
    public = {"base": "http://127.0.0.1:0"}
    received: list[JsonObject] = []
    submitted = asyncio.Event()
    # Retain HTTP's case-insensitive lookup, including checks for prohibited headers.
    received_headers: list[Mapping[str, str]] = []
    terminal: JsonObject = {}
    immediate = asyncio.Event()
    lookups: list[Mapping[str, str]] = []

    async def handle_agent_card(request):
        return web.json_response({
            "name": "Test Remote Agent",
            "description": "Test remote A2A 1.0 agent",
            "supportedInterfaces": [
                {
                    "url": public["base"],
                    "protocolBinding": "JSONRPC",
                    "protocolVersion": "1.0",
                }
            ],
            "capabilities": {"streaming": False, "pushNotifications": True},
            "defaultInputModes": ["text"],
            "defaultOutputModes": ["text"],
            "skills": [],
            "branches": [{"id": "default", "name": "Default"}],
        })

    async def handle_send_task(request):
        data = await request.json()
        assert request.headers["A2A-Version"] == "1.0"
        if data["method"] == "GetTask":
            assert data["params"]["id"] == terminal["id"]
            lookups.append(request.headers.copy())
            return web.json_response({"jsonrpc": "2.0", "id": data["id"], "result": terminal})
        assert data["method"] == "SendMessage"
        assert "taskId" not in data["params"]["message"]
        received.append(data)
        submitted.set()
        received_headers.append(request.headers.copy())
        if immediate.is_set():
            return web.json_response({
                "jsonrpc": "2.0", "id": data["id"],
                "result": {"task": {
                    **terminal,
                    "id": "remote-" + data["params"]["message"]["messageId"],
                    "contextId": data["params"]["message"]["contextId"],
                }},
            })
        return web.json_response({
            "jsonrpc": "2.0",
            "id": data["id"],
            "result": {
                "task": {
                    "id": "remote-" + data["params"]["message"]["messageId"],
                    "contextId": data["params"]["message"]["contextId"],
                    "status": {"state": "TASK_STATE_SUBMITTED"},
                    "artifacts": [],
                },
            },
        })

    app = web.Application()
    app.router.add_get("/.well-known/agent-card.json", handle_agent_card)
    app.router.add_post("/", handle_send_task)

    async with ephemeral_web_server(app) as base_url:
        public["base"] = base_url
        yield {
            "url": base_url,
            "received": received,
            "headers": received_headers,
            "submitted": submitted,
            "terminal": terminal,
            "immediate": immediate,
            "lookups": lookups,
        }


@pytest.fixture
async def echo_flow(client: AsyncClient, unique_id: str) -> AsyncIterator[str]:
    """Один изолированный маршрут A2A. Отправка в кодовую ноду требует слота Sandbox."""
    flow_id = f"echo_{unique_id}"
    await create_echo_flow(client, flow_id)
    try:
        yield flow_id
    finally:
        await delete_flow(client, flow_id)


@pytest.fixture
def share_flow(echo_flow: str, unique_id: str) -> ShareFlow:
    return ShareFlow(echo_flow, f"ctx-{unique_id}")


@pytest.fixture
async def share_session(client: AsyncClient, share_flow: ShareFlow) -> ShareFlow:
    """Первый ход в Sandbox завершён, сессия доступна для выдачи ссылки."""
    flow_id, context_id = share_flow
    await start_text_session(client, flow_id=flow_id, context_id=context_id)
    return share_flow
