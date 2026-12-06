"""v1 API фермы code_agent."""

from fastapi import APIRouter

from apps.sandbox.guest.api.v1.farm import router as farm_router

router = APIRouter()
router.include_router(farm_router)
