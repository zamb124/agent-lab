"""HTTP v1 sandbox."""

from fastapi import APIRouter

from apps.sandbox.api.v1.dispatch import router as dispatch_router
from apps.sandbox.api.v1.workloads import router as workloads_router

router = APIRouter()
router.include_router(dispatch_router)
router.include_router(workloads_router)

__all__ = ["router"]
