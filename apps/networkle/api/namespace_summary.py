"""
Сводки namespace для встраиваемого ассистента Lara.
"""

from typing import Annotated

from fastapi import APIRouter, Query

from apps.networkle.di import Di
from apps.networkle.models.api import LaraNamespaceSummaryResponse
from apps.networkle.realtime.operations import (
    NetworkleLaraSummaryPayload,
    op_namespaces_lara_summary,
)
from core.context import require_context

router = APIRouter(prefix="/namespaces", tags=["NetWorkle Namespaces"])


@router.get("/lara-summary", response_model=LaraNamespaceSummaryResponse)
async def get_lara_namespace_summary(
    di: Di,
    namespace: Annotated[str, Query(description="NetWorkle namespace")],
) -> LaraNamespaceSummaryResponse:
    return await op_namespaces_lara_summary(
        NetworkleLaraSummaryPayload(namespace=namespace),
        user=require_context().user,
        di=di,
    )
