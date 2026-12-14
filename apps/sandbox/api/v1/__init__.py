"""Публичный контракт Sandbox."""

from fastapi import APIRouter

from apps.sandbox.api.v1.capabilities import router as capabilities
from apps.sandbox.api.v1.dispatch import router as code
from apps.sandbox.api.v1.farm import router as guest
from apps.sandbox.api.v1.lsp import router as lsp

router = APIRouter()
router.include_router(code)
router.include_router(lsp)
router.include_router(capabilities)
router.include_router(guest, prefix="/guest")
