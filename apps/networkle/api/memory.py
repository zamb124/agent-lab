"""REST-зеркало команд памяти агентов: тот же payload и op_*, что WS."""

from fastapi import APIRouter

from apps.networkle.di import Di
from apps.networkle.models.api import (
    MemoryImportResponse,
    MemoryRecallRequest,
    MemoryRetainRequest,
)
from apps.networkle.models.memory_contracts import MemoryPublishRequest
from apps.networkle.realtime.operations import (
    op_memory_catalog,
    op_memory_import,
    op_memory_policy,
    op_memory_policy_get,
    op_memory_publish,
    op_memory_read,
    op_memory_recall,
    op_memory_retain,
    op_memory_withdraw,
)
from core.clients.networkle_memory import (
    MemoryBankPolicy,
    MemoryBankRef,
    MemoryCatalog,
    MemoryPublication,
    MemoryPublicationRef,
    MemoryRecallResponse,
    MemoryRetainResponse,
    PublicationRecallRequest,
)
from core.clients.networkle_models import NetworkleMemoryImportArgs
from core.context import require_context
from core.websocket import EmptyPayload

router = APIRouter(prefix="/memory", tags=["NetWorkle Agent Memory"])


@router.post("/import", tags=["public"], response_model=MemoryImportResponse)
async def import_memory(body: NetworkleMemoryImportArgs, di: Di) -> MemoryImportResponse:
    return await op_memory_import(body, user=require_context().user, di=di)


@router.post("/retain", tags=["public"], response_model=MemoryRetainResponse, status_code=202)
async def retain_memory(body: MemoryRetainRequest, di: Di) -> MemoryRetainResponse:
    return await op_memory_retain(body, user=require_context().user, di=di)


@router.post("/recall", tags=["public"], response_model=MemoryRecallResponse)
async def recall_memory(body: MemoryRecallRequest, di: Di) -> MemoryRecallResponse:
    return await op_memory_recall(body, user=require_context().user, di=di)


@router.post("/catalog", tags=["public"], response_model=MemoryCatalog)
async def memory_catalog(body: EmptyPayload, di: Di) -> MemoryCatalog:
    return await op_memory_catalog(body, user=require_context().user, di=di)


@router.post("/policy/get", tags=["public"], response_model=MemoryBankPolicy)
async def memory_policy_get(body: MemoryBankRef, di: Di) -> MemoryBankPolicy:
    return await op_memory_policy_get(body, user=require_context().user, di=di)


@router.post("/policy", response_model=MemoryBankPolicy)
async def memory_policy(body: MemoryBankPolicy, di: Di) -> MemoryBankPolicy:
    return await op_memory_policy(body, user=require_context().user, di=di)


@router.post("/publish", response_model=MemoryPublication)
async def memory_publish(body: MemoryPublishRequest, di: Di) -> MemoryPublication:
    return await op_memory_publish(body, user=require_context().user, di=di)


@router.post("/withdraw", response_model=MemoryPublicationRef)
async def memory_withdraw(body: MemoryPublicationRef, di: Di) -> MemoryPublicationRef:
    return await op_memory_withdraw(body, user=require_context().user, di=di)


@router.post("/read", tags=["public"], response_model=MemoryRecallResponse)
async def memory_read(body: PublicationRecallRequest, di: Di) -> MemoryRecallResponse:
    return await op_memory_read(body, user=require_context().user, di=di)
