"""Публичная сессия редактора Flows."""

from typing import final
from uuid import UUID

from fastapi import WebSocket

from core.capabilities import CodeLspSession, CodeLspSessionCreateRequest, match_capability_language
from core.clients.sandbox_client import SandboxClient
from core.logging import get_logger
from core.websocket.auth import get_user_from_websocket

logger = get_logger(__name__)


@final
class CodeLspService:
    def __init__(self, sandbox_client: SandboxClient) -> None:
        self._sandbox: SandboxClient = sandbox_client

    async def create(self, request: CodeLspSessionCreateRequest) -> CodeLspSession:
        session = await self._sandbox.create_lsp_session(request)
        path = f"/flows/api/v1/code/lsp/ws/{session.language}/{session.session_id}"
        return session.model_copy(update={"ws_path": path})

    async def proxy_websocket(self, websocket: WebSocket, language: str, session_id: str) -> None:
        user = await get_user_from_websocket(websocket)
        known = match_capability_language(language)
        try:
            identity = UUID(session_id)
        except ValueError:
            identity = None
        if user is None or known is None or identity is None:
            logger.warning(
                "flows.lsp.attach_denied",
                reason="authentication" if user is None else "invalid_route",
                language=known,
            )
            await websocket.accept()
            await websocket.close(code=1008)
            return
        await self._sandbox.connect_lsp(websocket, known, identity)
