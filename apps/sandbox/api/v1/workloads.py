"""Каталог дочерних процессов sandbox."""

from fastapi import APIRouter

from apps.sandbox.di import Di
from core.pagination import ListResponse
from core.sandbox.template import WorkloadView

router = APIRouter(prefix="/workloads", tags=["workloads"])


@router.get("", response_model=ListResponse[WorkloadView])
async def list_workloads(di: Di) -> ListResponse[WorkloadView]:
    specs = di.supervisor.catalog()
    return ListResponse(
        items=[
            WorkloadView(template_class=spec.template_class, name=spec.name, port=spec.port)
            for spec in specs
        ]
    )
