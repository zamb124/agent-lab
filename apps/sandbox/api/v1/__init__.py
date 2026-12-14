"""Публичный контракт Sandbox."""

from fastapi import APIRouter

from apps.sandbox.api.v1.capabilities import router as capabilities
from apps.sandbox.api.v1.dispatch import router as code
from apps.sandbox.api.v1.lsp import router as lsp
from apps.sandbox.api.v1.projects import router as guest

router = APIRouter()
router.include_router(code)
router.include_router(lsp)
router.include_router(capabilities)
router.include_router(guest, prefix="/guest")
