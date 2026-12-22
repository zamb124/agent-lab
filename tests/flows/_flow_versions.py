"""Версии графа для HTTP, сценариев с владельцем и прямого запуска через DI."""

from contextvars import ContextVar

from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.models import FlowConfig
from apps.flows.src.models.flow_api import FlowResponse
from core.context import require_active_company, require_context
from core.types import JsonObject
from tests.fixtures.auth import Principal

owned_flow_owner: ContextVar[str] = ContextVar("owned_flow_owner")
FLOWS = "/flows/api/v1/flows/"


async def publish_flow(
    client: AsyncClient, actor: Principal, graph: JsonObject, *, base_version: str | None = None
) -> str:
    if base_version is None:
        saved = await client.post(FLOWS, headers=actor.headers, json=graph)
    else:
        saved = await client.put(
            f"{FLOWS}{graph['flow_id']}",
            headers=actor.headers,
            json={**graph, "base_version": base_version},
        )
    assert saved.status_code == 200
    card = FlowResponse.model_validate_json(saved.content)
    assert card.flow_id == graph["flow_id"]
    assert card.version
    return card.version


async def save_flow_version(graph: JsonObject | FlowConfig) -> FlowConfig:
    config = graph if isinstance(graph, FlowConfig) else FlowConfig.model_validate(graph)
    _ = await FlowConfig.create_version(config)
    return config


async def persist_owned_flow(
    di: FlowsDi,
    config: FlowConfig | JsonObject,
    *,
    company_id: str = "system",
    owner_user_id: str | None = None,
) -> None:
    """repository.set + FGA tuples. По умолчанию — HTTP-пользователь `client` (system)."""
    owner = owner_user_id if owner_user_id is not None else owned_flow_owner.get()
    config = await save_flow_version(config)
    await di.flow_access_service.sync_flow_saved(
        config,
        company_id=company_id,
        owner_user_id=owner,
    )


async def save_accessible_flow(di: FlowsDi, graph: JsonObject | FlowConfig) -> None:
    """Grant access to the real actor bound to the current tenant."""
    await persist_owned_flow(
        di, graph, company_id=require_active_company().company_id,
        owner_user_id=require_context().user.user_id,
    )
