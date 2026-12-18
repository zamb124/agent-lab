"""Инициализация Wiki при создании компании."""

from fastapi import APIRouter

from apps.wiki.di import Di
from apps.wiki.realtime.operations import WikiCompanyInitPayload, op_wiki_company_init
from core.context import require_context

router = APIRouter(prefix="/internal/company", tags=["wiki-internal"])


@router.post("/init", status_code=204)
async def init_company(body: WikiCompanyInitPayload, di: Di) -> None:
    await op_wiki_company_init(body, user=require_context().user, di=di)
