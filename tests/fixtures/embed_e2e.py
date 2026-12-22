"""Fresh embed identities and graphs. Only streaming scenarios need a Kata slot."""

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from typing import TypedDict, Unpack
from uuid import NAMESPACE_URL, uuid5

import pytest_asyncio
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.models import FlowConfig
from apps.frontend.di import FrontendDi
from core.models.embed_models import EmbedPresentation
from core.types import JsonObject
from scripts.testing.sandbox_kata import warm_guest
from tests.fixtures.auth import Principal, seed_principal
from tests.fixtures.flow_graphs import dialog_graph
from tests.fixtures.shared_setup import SharedFixture, SharedSetup
from tests.flows._flow_versions import save_accessible_flow
from tests.flows.fixtures.code_flow import code_node
from tests.sandbox.evidence import FunctionRequest, guest_phase

EMBED_ORIGIN = "https://larashved.ru"


def embed_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Origin": EMBED_ORIGIN}


class EmbedOptions(TypedDict, total=False):
    name: str
    assistant_title: str
    conversation: JsonObject
    presentation: EmbedPresentation
    theme: str
    show_launcher: bool
    interface_locale: str


@dataclass(frozen=True, slots=True)
class EmbedFlow:
    actor: Principal
    flow_id: str

    @asynccontextmanager
    async def using(self, client: AsyncClient) -> AsyncIterator["EmbedFactory"]:
        async with AsyncExitStack() as cleanup:
            yield EmbedFactory(client, self, cleanup)


@dataclass(frozen=True, slots=True)
class EmbedFactory:
    client: AsyncClient
    flow: EmbedFlow
    cleanup: AsyncExitStack

    async def config(self, *, same_origin: bool = False, **options: Unpack[EmbedOptions]) -> JsonObject:
        response = await self.client.post(
            "/frontend/api/embed/configs", headers=self.flow.actor.headers,
            json={
                "name": "Embed E2E", **options, "flow_id": self.flow.flow_id,
                "allowed_origins": [] if same_origin else [EMBED_ORIGIN],
            },
        )
        assert response.status_code == 200, response.text
        created = response.json()
        assert isinstance(created, dict)
        embed_id = created["embed_id"]
        assert isinstance(embed_id, str) and embed_id
        self.cleanup.push_async_callback(self._delete, embed_id)
        return created

    async def create(self, *, same_origin: bool = False, **options: Unpack[EmbedOptions]) -> str:
        config = await self.config(same_origin=same_origin, **options)
        embed_id = config["embed_id"]
        assert isinstance(embed_id, str)
        return embed_id

    async def _delete(self, embed_id: str) -> None:
        response = await self.client.delete(
            f"/frontend/api/embed/configs/{embed_id}", headers=self.flow.actor.headers,
        )
        assert response.status_code == 200, response.text

    async def token(
        self, embed_id: str, *, origin: str | None = EMBED_ORIGIN, api_key: str | None = None,
    ) -> str:
        headers = self.flow.actor.headers if api_key is None else {"Authorization": f"Bearer {api_key}"}
        body: JsonObject = {"expires_in_seconds": 300}
        if origin is not None:
            body["origin"] = origin
        response = await self.client.post(
            f"/frontend/api/embed/configs/{embed_id}/session-token", headers=headers, json=body,
        )
        assert response.status_code == 200, response.text
        return response.json()["token"]

    async def session(self, **options: Unpack[EmbedOptions]) -> tuple[str, str]:
        embed_id = await self.create(**options)
        return embed_id, await self.token(embed_id)


@pytest_asyncio.fixture
async def embeds(frontend_client: AsyncClient, embed_flow: EmbedFlow) -> AsyncIterator[EmbedFactory]:
    async with embed_flow.using(frontend_client) as factory:
        yield factory


@pytest_asyncio.fixture
async def stream_embeds(frontend_client: AsyncClient, embed_stream: EmbedFlow) -> AsyncIterator[EmbedFactory]:
    async with embed_stream.using(frontend_client) as factory:
        yield factory


@asynccontextmanager
async def _published(di: FlowsDi, actor: Principal, graph: FlowConfig) -> AsyncIterator[EmbedFlow]:
    async with actor.context():
        await save_accessible_flow(di, graph)
    try:
        yield EmbedFlow(actor, graph.flow_id)
    finally:
        async with actor.context():
            await di.flow_access_service.sync_flow_deleted(
                graph.flow_id, company_id=actor.company_id, branch_ids=[]
            )
            await FlowConfig.delete_by_flow_id(graph.flow_id)


@pytest_asyncio.fixture
async def embed_flow(
    frontend_di: FrontendDi, di: FlowsDi, unique_id: str,
) -> AsyncIterator[EmbedFlow]:
    """Interface, access, configuration and rejection cases execute no user code."""
    actor = await seed_principal(frontend_di, unique_id=unique_id, roles=["admin"])
    graph = dialog_graph(flow_id=f"test_agent_{unique_id}", name="Test Agent")
    async with _published(di, actor, FlowConfig.model_validate(graph)) as flow:
        yield flow


@pytest_asyncio.fixture
async def embed_stream(
    frontend_di: FrontendDi, di: FlowsDi, unique_id: str, shared_setup: SharedSetup,
    request: FunctionRequest,
) -> AsyncIterator[EmbedFlow]:
    tenant = f"embed-{uuid5(NAMESPACE_URL, str(shared_setup.directory)).hex}"
    actor = await seed_principal(frontend_di, unique_id=unique_id, company_id=tenant, roles=["admin"])
    graph = FlowConfig.model_validate({
        "flow_id": f"test_agent_{unique_id}",
        "name": "Test Agent",
        "entry": "main",
        "nodes": {"main": code_node("state['response'] = 'embed-ok:' + state.get('content', '')")},
        "edges": [{"from_node": "main", "to_node": None}],
    })
    assert graph.nodes is not None
    node = graph.nodes["main"]

    async def publish() -> str:
        with guest_phase(request, "validate"):
            await di.flow_write_service.pin_programs(graph)
        program_id = node["program_id"]
        assert isinstance(program_id, str) and program_id
        return program_id

    async with actor.context():
        with guest_phase(request, "resolve"):
            program_id = await shared_setup.program_id(SharedFixture.embed_stream, publish)
        node["program_id"] = program_id
    async with _published(di, actor, graph) as flow:
        # Controller standbys are interchangeable within a tenant and image.
        # Each consumer (including API) must supply one before submitting work.
        with guest_phase(request, "warm"):
            await warm_guest(tenant, program_id)
        yield flow
