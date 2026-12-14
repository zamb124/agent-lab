"""Единые HTTP и WebSocket сессии редактора."""

from uuid import UUID

from fastapi import APIRouter, Response, WebSocket

from apps.sandbox.di import Di, SandboxDi
from apps.sandbox.lsp import language_server
from core.capabilities import (
    CapabilityLanguage,
    CodeLspSession,
    CodeLspSessionCreateRequest,
    build_lsp_workspace,
)
from core.di import require_di
from core.websocket import WsCommandError

router = APIRouter(prefix="/lsp", tags=["code-lsp"])


@router.post("/session")
async def create_lsp_session(di: Di, request: CodeLspSessionCreateRequest) -> CodeLspSession:
    documentation = await di.capability_registry.documentation(language=request.language)
    workspace = build_lsp_workspace(documentation, request)
    return await di.lsp_manager.create(workspace, language_server(request.language))


@router.get("/{language}/session/{session_id}", status_code=204)
async def get_lsp_session(di: Di, language: CapabilityLanguage, session_id: UUID) -> Response:
    if not di.lsp_manager.exists(str(session_id), language):
        raise WsCommandError("not_found", "language server session not found", error_code="not_found")
    return Response(status_code=204)


@router.delete("/{language}/session/{session_id}", status_code=204)
async def delete_lsp_session(di: Di, language: CapabilityLanguage, session_id: UUID) -> None:
    if di.lsp_manager.exists(str(session_id), language):
        await di.lsp_manager.close(str(session_id))


@router.websocket("/{language}/ws/{session_id}")
async def lsp_websocket(websocket: WebSocket, language: CapabilityLanguage, session_id: UUID) -> None:
    di = require_di(websocket, SandboxDi)
    if not di.lsp_manager.exists(str(session_id), language):
        await websocket.accept()
        await websocket.close(code=1008)
        return
    await di.lsp_manager.attach_websocket(websocket, str(session_id))
