"""REST-зеркало client-tools dispatch: pending-индекс и claim устройствами.

Приложение Linnex Agent поллит эти endpoint'ы с device API-ключом пользователя:
pending → claim → исполнение в workspace jail устройства → результаты обычным
A2A client_tool_results путём в ту же durable-сессию.
"""

from fastapi import APIRouter

from apps.flows.di import Di
from apps.flows.realtime.client_tool_operations import (
    op_flows_client_tools_claim,
    op_flows_client_tools_heartbeat,
    op_flows_client_tools_pending,
    op_flows_client_tools_refresh,
    op_flows_client_tools_release,
)
from apps.flows.src.models.client_tool_dispatch import (
    ClientToolClaimPayload,
    ClientToolClaimResponse,
    ClientToolHeartbeatPayload,
    ClientToolHeartbeatResponse,
    ClientToolPendingItem,
    ClientToolPendingPayload,
    ClientToolRefreshResponse,
    ClientToolReleasePayload,
    ClientToolReleaseResponse,
)
from core.context import require_context
from core.pagination import ListResponse

router = APIRouter(tags=["client-tools"])


@router.get("/pending", response_model=ListResponse[ClientToolPendingItem])
async def list_pending(di: Di, device_name: str | None = None) -> ListResponse[ClientToolPendingItem]:
    return await op_flows_client_tools_pending(
        ClientToolPendingPayload(device_name=device_name),
        user=require_context().user,
        di=di,
    )


@router.post("/claim", response_model=ClientToolClaimResponse)
async def claim_task(payload: ClientToolClaimPayload, di: Di) -> ClientToolClaimResponse:
    return await op_flows_client_tools_claim(
        payload,
        user=require_context().user,
        di=di,
    )


@router.post("/release", response_model=ClientToolReleaseResponse)
async def release_task(payload: ClientToolReleasePayload, di: Di) -> ClientToolReleaseResponse:
    return await op_flows_client_tools_release(
        payload,
        user=require_context().user,
        di=di,
    )


@router.post("/refresh", response_model=ClientToolRefreshResponse)
async def refresh_task(payload: ClientToolReleasePayload, di: Di) -> ClientToolRefreshResponse:
    return await op_flows_client_tools_refresh(
        payload,
        user=require_context().user,
        di=di,
    )


@router.post("/heartbeat", response_model=ClientToolHeartbeatResponse)
async def heartbeat(payload: ClientToolHeartbeatPayload, di: Di) -> ClientToolHeartbeatResponse:
    return await op_flows_client_tools_heartbeat(
        payload,
        user=require_context().user,
        di=di,
    )
