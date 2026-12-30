"""REST-зеркала команд support."""

from fastapi import APIRouter

from apps.sync.di import Di
from apps.sync.events import SupportChangedPayload
from apps.sync.models.channels import ChannelRead
from apps.sync.models.thread_read import SupportPreviewsRead
from apps.sync.models.threads import QuestionResults
from apps.sync.realtime.operations import (
    SupportConfirmPayload,
    SupportDeskPayload,
    SupportDeskRead,
    SupportPreviewsPayload,
    SupportResolvePayload,
    SupportSearchPayload,
    op_support_confirm,
    op_support_desk,
    op_support_previews,
    op_support_resolve,
    op_support_search,
)
from core.context import require_context

router = APIRouter()


@router.post("/resolve", response_model=ChannelRead)
async def resolve_support_channel(di: Di, body: SupportResolvePayload | None = None) -> ChannelRead:
    user = require_context().user
    return await op_support_resolve(body if body is not None else SupportResolvePayload(), user=user, di=di)


@router.post("/previews", response_model=SupportPreviewsRead)
async def support_previews(di: Di, body: SupportPreviewsPayload) -> SupportPreviewsRead:
    return await op_support_previews(body, user=require_context().user, di=di)


@router.post("/confirm", response_model=SupportChangedPayload)
async def confirm_solution(di: Di, body: SupportConfirmPayload) -> SupportChangedPayload:
    return await op_support_confirm(body, user=require_context().user, di=di)


@router.post("/desk", response_model=SupportDeskRead)
async def support_desk(di: Di, body: SupportDeskPayload) -> SupportDeskRead:
    return await op_support_desk(body, user=require_context().user, di=di)


@router.post("/search", response_model=QuestionResults)
async def search_questions(di: Di, body: SupportSearchPayload) -> QuestionResults:
    return await op_support_search(body, user=require_context().user, di=di)
