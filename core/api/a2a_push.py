"""``POST /{service}/api/v1/internal/a2a/push`` — приём A2A push webhook'ов.

Anonymous-маршрут (RouteRule в `route_config.py`): авторизация — bearer-токен
строки `PlatformA2APendingCall` (sha256-хеш в базе, провод — `Bearer <token>`).
Тело — ``StreamResponse`` ProtoJSON (``task`` | ``statusUpdate``); терминал —
consume + enqueue continuation; не-терминал — ACK без consume; повтор —
идемпотентный ACK.
"""

from __future__ import annotations

import hmac

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from google.protobuf.json_format import ParseError

from core.a2a.codec import stream_response_from_json_dict
from core.a2a.continuation import consume_outcome
from core.a2a.pending_call import PendingCallStatus, PlatformA2APendingCall
from core.a2a.push_callback import hash_callback_token
from core.a2a.task_states import A2A_OPEN_TASK_STATES, a2a_task_state_to_platform
from core.logging import get_logger
from core.types import JsonObject, parse_json_object

logger = get_logger(__name__)

a2a_push_router = APIRouter(tags=["a2a-push"])


def _bearer_token(request: Request) -> str | None:
    authorization = request.headers.get("authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def _task_id_and_state(body: JsonObject) -> tuple[str, str]:
    stream = stream_response_from_json_dict(body)
    if stream.HasField("status_update"):
        task_id, status = stream.status_update.task_id, stream.status_update.status
    elif stream.HasField("task"):
        task_id, status = stream.task.id, stream.task.status
    else:
        raise ValueError("A2A push requires task or statusUpdate")
    if not task_id.strip():
        raise ValueError("StreamResponse statusUpdate.taskId or task.id required")
    return task_id, a2a_task_state_to_platform(status.state)


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": message})


@a2a_push_router.post("/internal/a2a/push")
async def a2a_push(request: Request) -> Response:
    token = _bearer_token(request)
    if token is None:
        return _error(401, "bearer token required")

    try:
        body = parse_json_object(await request.body(), "a2a.push")
        task_id, platform_state = _task_id_and_state(body)
    except (ParseError, ValueError) as exc:
        return _error(400, str(exc))

    # Не-терминальные кадры (submitted/working) — liveness, consume не нужен.
    if platform_state in A2A_OPEN_TASK_STATES:
        return Response(status_code=200)

    token_hash = hash_callback_token(token)
    row = await PlatformA2APendingCall.pending_by_id(task_id)
    if row is None:
        # A server-assigned task can finish before the SendMessage response arrives.
        row = await PlatformA2APendingCall.relink_task_id(
            PlatformA2APendingCall.registration_id(token_hash), task_id, token_hash=token_hash
        )
        if row is None:
            return _error(404, "unknown a2a task")
    if not hmac.compare_digest(token_hash, row.callback_token_hash):
        return _error(403, "invalid callback token")

    consumed = await consume_outcome(task_id, platform_state, body)
    if consumed is None:
        # Дубль webhook'а / sweeper уже добил — continuation поставлен, чистый ACK.
        return Response(status_code=200)

    logger.info(
        "a2a.push.consumed",
        a2a_task_id=task_id,
        service=consumed.service,
        a2a_state=platform_state,
        continuation=consumed.continuation_task,
    )
    return Response(status_code=200)


__all__ = ["a2a_push_router", "PendingCallStatus"]
