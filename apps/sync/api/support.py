"""REST-зеркала команд support."""

from fastapi import APIRouter

from apps.sync.di import Di
from apps.sync.models.channels import ChannelRead
from apps.sync.realtime.operations import op_support_resolve
from core.context import require_context
from core.websocket import EmptyPayload

router = APIRouter()


@router.post("/resolve", response_model=ChannelRead)
async def resolve_support_channel(di: Di) -> ChannelRead:
    user = require_context().user
    return await op_support_resolve(EmptyPayload(), user=user, di=di)
