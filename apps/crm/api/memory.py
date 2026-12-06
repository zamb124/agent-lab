"""REST-зеркало команд памяти агентов: тот же payload и op_*, что WS."""

from fastapi import APIRouter

from apps.crm.di import Di
from apps.crm.models.api import (
    MemoryRecallRequest,
    MemoryRecallResponse,
    MemoryRetainRequest,
    MemoryRetainResponse,
)
from apps.crm.realtime.operations import op_memory_recall, op_memory_retain
from core.context import require_context

router = APIRouter(prefix="/memory", tags=["CRM Agent Memory"])


@router.post("/retain", response_model=MemoryRetainResponse, status_code=202)
async def retain_memory(body: MemoryRetainRequest, di: Di) -> MemoryRetainResponse:
    return await op_memory_retain(body, user=require_context().user, di=di)


@router.post("/recall", response_model=MemoryRecallResponse)
async def recall_memory(body: MemoryRecallRequest, di: Di) -> MemoryRecallResponse:
    return await op_memory_recall(body, user=require_context().user, di=di)
