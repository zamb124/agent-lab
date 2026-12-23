"""Private, single-process inference service."""

from fastapi import FastAPI, Request, Response, WebSocket

from apps.inference.config import InferenceServiceSettings
from apps.inference.di import Di, InferenceDi
from apps.inference.http import execute as dispatch
from apps.inference.model_ops import execution
from apps.inference.vad.stream import serve_vad
from core.app import create_service_app
from core.di import recipe


async def execute(method: str, request: Request, di: Di) -> Response:
    return await dispatch(method, request, di.runtime)


async def vad_stream(socket: WebSocket, di: Di) -> None:
    await serve_vad(socket, di.runtime)


def build_app() -> FastAPI:
    app = create_service_app(
        "inference", InferenceServiceSettings, InferenceDi, database="shared_url",
        lifecycle=(recipe(execution),), api_version=None, openapi_url=None, include_auth_middleware=False,
        mount_repo_documentation=False, include_platform_routers=False,
        include_platform_lifecycle=False, include_tracing_lifecycle=True,
    )
    app.add_api_route("/v1/{method:path}", execute, methods=["POST"], include_in_schema=False)
    app.add_api_websocket_route("/v1/audio/vad/stream", vad_stream)
    return app


app = build_app()
