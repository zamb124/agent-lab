"""Shared fixtures for tests under tests/flows/."""

from __future__ import annotations

import asyncio
import socket
from collections.abc import AsyncIterator, Iterator
from contextvars import ContextVar, Token

import pytest
from aiohttp import web
from granian.constants import Interfaces
from granian.server.embed import Server as GranianEmbedServer

from apps.flows.di import FlowsDi
from apps.flows.src.models import BranchConfig, Edge, FlowConfig
from core.context import get_context, reset_context, set_context
from core.models.context_models import Context
from core.models.identity_models import User
from tests.fixtures.ai_provider_defaults import make_test_company
from tests.fixtures.aiohttp_ephemeral import ephemeral_web_server
from tests.flows.fixtures.external_api.main import external_api_app

_owned_flow_owner: ContextVar[str] = ContextVar("owned_flow_owner")


@pytest.fixture(autouse=True)
def bind_owned_flow_owner(system_user_id: str) -> Iterator[None]:
    token = _owned_flow_owner.set(system_user_id)
    try:
        yield
    finally:
        _owned_flow_owner.reset(token)


async def persist_owned_flow(
    di: FlowsDi,
    config: FlowConfig,
    *,
    company_id: str = "system",
    owner_user_id: str | None = None,
) -> None:
    """repository.set + FGA tuples. По умолчанию — HTTP-пользователь `client` (system)."""
    owner = owner_user_id if owner_user_id is not None else _owned_flow_owner.get()
    _ = await FlowConfig.create_version(config)
    await di.flow_access_service.sync_flow_saved(
        config,
        company_id=company_id,
        owner_user_id=owner,
    )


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
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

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
    received: list[dict] = []
    submitted = asyncio.Event()
    received_headers: list[dict] = []
    terminal: dict = {}
    immediate = asyncio.Event()
    lookups: list[dict] = []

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
            lookups.append(dict(request.headers))
            return web.json_response({"jsonrpc": "2.0", "id": data["id"], "result": terminal})
        assert data["method"] == "SendMessage"
        assert "taskId" not in data["params"]["message"]
        received.append(data)
        submitted.set()
        received_headers.append(dict(request.headers))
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
