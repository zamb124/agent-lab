"""Private HTTP contract used only by the Router data plane."""

from hmac import compare_digest

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from core.ai.free_quota import FreeQuotaExceeded
from core.ai.inference_admission import admit_inference
from core.ai.router_access import (
    AdmissionTiming,
    InvalidRouterKey,
    RouterAccessDenied,
    RouterApplicationAccess,
)
from core.ai.router_control import RouterCall, UnsupportedImageParameter, UnsupportedRouteProfile
from core.api.router_protocol import (
    ROUTER_ADMISSION_ACTIONS,
    ROUTER_BEARER_ACTIONS,
    ROUTER_CONTROL_ACTIONS,
    ROUTER_INFERENCE_ACTION,
)
from core.billing.exceptions import BillingBalanceBlockedError
from core.billing.router import RouterConflictError, RouterProjectQuotaExceeded, RouterReceipt
from core.http.router_egress import NoRouterProxy
from core.models.router_operation import RouterOperation
from core.types import JsonObject, parse_json_object

_MAX_CONTROL_BYTES = 64 * 1024


def _response(status: int, payload: JsonObject) -> JSONResponse:
    return JSONResponse(payload, status_code=status, headers={"Cache-Control": "private, no-store"})


class RouterControlHttp:
    def __init__(self, access: RouterApplicationAccess | None) -> None:
        self.access: RouterApplicationAccess | None = access

    async def handle(self, request: Request, action: str) -> JSONResponse:
        access = self.access
        if access is None or action not in ROUTER_CONTROL_ACTIONS:
            return _response(404, {})
        service = request.headers.getlist("x-linnex-service")
        expected = access.deployment.service_token.get_secret_value().encode()
        if len(service) != 1 or not compare_digest(service[0].encode(), expected):
            return _response(404, {})
        if access.deployment.draining and action != "finish":
            return _response(503, {})
        auth = request.headers.getlist("authorization")
        token = ""
        if action in ROUTER_BEARER_ACTIONS:
            if len(auth) != 1 or not auth[0].startswith("Bearer "):
                return _response(401, {})
            token = auth[0][7:]
            if not token or not token.isascii() or any(c.isspace() for c in token):
                return _response(401, {})
        elif auth:
            return _response(400, {})
        if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            return _response(415, {})
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > _MAX_CONTROL_BYTES:
                return _response(413, {})
            body.extend(chunk)

        timing = AdmissionTiming()
        response = await self._dispatch(access, action, token, body, timing)
        if action == "admit" and (intervals := timing.server_timing()):
            response.headers["Server-Timing"] = intervals
        return response

    @staticmethod
    async def _dispatch(
        access: RouterApplicationAccess, action: str, token: str, body: bytearray, timing: AdmissionTiming,
    ) -> JSONResponse:
        try:
            if action == ROUTER_INFERENCE_ACTION:
                return _response(200, await admit_inference(access, token, parse_json_object(bytes(body))))
            if action in {"ready", "catalog"}:
                try:
                    empty = parse_json_object(bytes(body))
                except ValueError:
                    return _response(400, {})
                if empty:
                    return _response(400, {})
                if action == "ready":
                    await RouterOperation.check_storage()
                    return _response(200, {"ready": True})
                return _response(200, {"models": list(await access.catalog(token))})
            if action in ROUTER_ADMISSION_ACTIONS:
                call = RouterCall.model_validate_json(body)
                _, grant = await access.admit(token, call, timing, reconnect=action == "reconnect")
                return _response(200, grant)
            if action != "finish":
                return _response(404, {})
            receipt = RouterReceipt.model_validate_json(body)
            settled = await access.control.finish(receipt)
            return _response(200, {"recorded": True, "operation_id": settled.operation_id})
        except InvalidRouterKey:
            return _response(401, {})
        except RouterAccessDenied:
            return _response(403, {})
        except RouterConflictError as exc:
            return _response(409, {"code": str(exc)})
        except FreeQuotaExceeded as exc:
            response = _response(429, {"code": str(exc)})
            response.headers["Retry-After"] = str(exc.retry_after)
            return response
        except RouterProjectQuotaExceeded as exc:
            return _response(429, {"code": str(exc)})
        except BillingBalanceBlockedError as exc:
            public = {"project_daily_limit_exceeded", "company_budget_exceeded", "key_daily_limit_exceeded"}
            return _response(402, {"code": str(exc) if str(exc) in public else "insufficient_balance"})
        except NoRouterProxy:
            return _response(503, {"code": "egress_unavailable"})
        except UnsupportedImageParameter as exc:
            return _response(400, {"code": exc.code})
        except UnsupportedRouteProfile:
            return _response(400, {"code": "unsupported_route_profile"})
        except ValidationError:
            return _response(400, {})
        except ValueError:
            return _response(503, {})
