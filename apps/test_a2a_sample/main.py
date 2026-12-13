"""
Тестовый A2A агент для интеграционных тестов (Protocol 1.0).
Полностью автономный агент без зависимостей от core/agents.
"""

import os
from typing import override

from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes.agent_card_routes import create_agent_card_routes
from a2a.server.routes.fastapi_routes import add_a2a_routes_to_fastapi
from a2a.server.routes.jsonrpc_routes import create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill
from fastapi import FastAPI
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from apps.test_a2a_sample.simple_agent import SimpleTestAgent

API_KEY = os.environ["API_KEY"]
AGENT_URL = os.environ["AGENT_URL"]


class APIKeyMiddleware(BaseHTTPMiddleware):
    """Middleware для проверки API ключа."""

    @override
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.url.path != "/health":
            api_key = request.headers.get("X-API-Key")
            if api_key != API_KEY:
                return JSONResponse({"error": "Invalid API key"}, status_code=401)
        return await call_next(request)


def health(_request: Request) -> JSONResponse:
    return JSONResponse({"status": "healthy"})


def create_app() -> FastAPI:
    """Создает FastAPI приложение с A2A Protocol 1.0."""
    executor = SimpleTestAgent()

    skills = [
        AgentSkill(
            id="default",
            name="Echo",
            description="Возвращает текст сообщения",
            tags=["test", "echo"],
        )
    ]

    card = AgentCard(
        name="Test Echo Agent",
        description="Тестовый агент для интеграционных тестов",
        version="1.0.0",
        capabilities=AgentCapabilities(streaming=True, push_notifications=False),
        skills=skills,
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
    )
    card.supported_interfaces.append(
        AgentInterface(
            url=AGENT_URL,
            protocol_binding="JSONRPC",
            protocol_version="1.0",
        )
    )

    handler = DefaultRequestHandler(executor, InMemoryTaskStore(), card)
    app = FastAPI(title="Test A2A Agent")
    add_a2a_routes_to_fastapi(
        app,
        agent_card_routes=create_agent_card_routes(card),
        jsonrpc_routes=create_jsonrpc_routes(
            handler,
            rpc_url="/",
            enable_v0_3_compat=False,
        ),
    )
    app.add_middleware(APIKeyMiddleware)
    app.add_api_route("/health", health, methods=["GET"])
    return app


app = create_app()


if __name__ == "__main__":
    from granian import Granian
    from granian.constants import Interfaces

    port = int(os.environ["PORT"])
    Granian(
        target="apps.test_a2a_sample.main:app",
        address="0.0.0.0",
        port=port,
        interface=Interfaces.ASGI,
        workers=1,
    ).serve()
