"""A2A Client — HTTP client for external agents (A2A Protocol 1.0 JSON-RPC + SSE)."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

import httpx2
from pydantic import Field

from core.a2a.methods import CANCEL_TASK, GET_TASK, SEND_MESSAGE
from core.a2a.task_json import extract_text_from_parts_json, task_response_text
from core.a2a.task_states import wire_task_state_to_platform
from core.context import get_context
from core.http import ProxyStrategy, get_httpx_client
from core.internal_context_headers import build_internal_context_headers
from core.models import StrictBaseModel
from core.test_scope import TEST_SCOPE_HEADER, resolve_test_scope
from core.types import JsonObject, parse_json_object, require_json_object

A2A_PROTOCOL_VERSION = "1.0"
A2A_VERSION_HEADER = "A2A-Version"
_SEND_TASK_ENQUEUE_HTTP_TIMEOUT_SECONDS = 30.0


class A2ATaskResult(StrictBaseModel):
    """Structured SendMessage result: exact Task JSON plus derived text convenience."""

    task: JsonObject = Field(..., description="Exact A2A Task ProtoJSON from result")
    artifacts: list[JsonObject] = Field(
        ...,
        description="Lossless Task.artifacts list (artifactId required per item)",
    )
    status: str = Field(..., description="Platform kebab task status (from TASK_STATE_*)")
    response: str = Field(..., description="Derived text convenience from Task/history/artifacts")
    raw: JsonObject = Field(..., description="Full JSON-RPC response envelope")


class A2AClientError(Exception):
    """A2A client protocol or transport error."""


class A2ATaskFailed(A2AClientError):
    """The peer returned a valid task in a failed terminal state."""

    def __init__(self, task: JsonObject) -> None:
        self.task: JsonObject = task
        status = require_json_object(task["status"], "A2A result.status")
        super().__init__(f"A2A task failed: {_extract_task_status_message(status) or 'unknown error'}")


def _extract_task_status_message(status_obj: JsonObject) -> str | None:
    message_value = status_obj.get("message")
    if not isinstance(message_value, dict):
        return None
    message = require_json_object(message_value, "A2A result.status.message")
    return extract_text_from_parts_json(message.get("parts"))


def _require_artifacts(task_result: JsonObject) -> list[JsonObject]:
    artifacts_raw = task_result.get("artifacts")
    if artifacts_raw is None:
        return []
    if not isinstance(artifacts_raw, list):
        raise A2AClientError("A2A result.artifacts must be a list")
    artifacts: list[JsonObject] = []
    for index, item in enumerate(artifacts_raw):
        artifact = require_json_object(item, f"A2A result.artifacts[{index}]")
        artifact_id = artifact.get("artifactId")
        if not isinstance(artifact_id, str) or artifact_id.strip() == "":
            raise A2AClientError(
                f"A2A result.artifacts[{index}].artifactId is required"
            )
        artifacts.append(artifact)
    return artifacts



class A2AClient:
    """HTTP client for A2A Protocol 1.0 SendMessage/GetTask/CancelTask/AgentCard."""

    def __init__(self, timeout: float = 30.0) -> None:
        self.timeout: float = timeout

    async def get_agent_card(
        self,
        base_url: str,
        headers: dict[str, str] | None = None,
    ) -> JsonObject:
        url = f"{base_url.rstrip('/')}/.well-known/agent-card.json"
        merged_headers = self.build_request_headers(headers, external=True)
        try:
            async with get_httpx_client(timeout=self.timeout) as client:
                response = await client.get(url, headers=merged_headers)
                if response.status_code != 200:
                    raise A2AClientError(
                        f"Failed to get agent-card from {url}: {response.status_code}"
                    )
                return parse_json_object(response.content, "A2A agent-card")
        except httpx2.HTTPError as exc:
            raise A2AClientError(f"HTTP error getting agent card from {url}: {exc}") from exc
        except ValueError as exc:
            raise A2AClientError(f"Invalid JSON response from {url}: {exc}") from exc

    async def send_message(
        self,
        base_url: str,
        *,
        parts: Sequence[JsonObject],
        context_id: str,
        task_id: str | None = None,
        message_id: str | None = None,
        role: str = "ROLE_USER",
        metadata: JsonObject | None = None,
        headers: dict[str, str] | None = None,
        external: bool = False,
        accepted_output_modes: Sequence[str] | None = None,
        timeout: float | None = None,
        return_immediately: bool = False,
        push_config: JsonObject | None = None,
    ) -> A2ATaskResult:
        """Send a structured A2A Message (Parts preserved, no text collapse on wire)."""
        if not parts:
            raise A2AClientError("SendMessage parts must be non-empty")
        for index, part in enumerate(parts):
            _ = require_json_object(part, f"SendMessage.parts[{index}]")

        message_payload: JsonObject = {
            "role": role,
            "parts": list(parts),
            "messageId": message_id or str(uuid.uuid4()),
            "contextId": context_id,
        }
        if task_id is not None:
            message_payload["taskId"] = task_id
        modes = (
            list(accepted_output_modes)
            if accepted_output_modes is not None
            else ["text", "application/json", "*/*"]
        )
        configuration: JsonObject = {
            "acceptedOutputModes": modes,
            "returnImmediately": return_immediately,
        }
        if push_config is not None:
            configuration["taskPushNotificationConfig"] = dict(push_config)
        params_payload: JsonObject = {
            "message": message_payload,
            "configuration": configuration,
        }
        if metadata:
            params_payload["metadata"] = dict(metadata)

        return await self._post_rpc(
            base_url,
            method=SEND_MESSAGE,
            params=params_payload,
            headers=headers,
            timeout=timeout,
            external=external,
        )

    async def submit_task(
        self,
        base_url: str,
        content: str,
        session_id: str | None = None,
        branch_id: str = "default",
        metadata: JsonObject | None = None,
        headers: dict[str, str] | None = None,
        *,
        external: bool = False,
        task_id: str | None = None,
        parts: Sequence[JsonObject] | None = None,
        push_config: JsonObject | None = None,
        timeout: float | None = None,
    ) -> A2ATaskResult:
        """Поставить A2A-задачу: SendMessage(returnImmediately=true), без ожидания terminal.

        Возвращает субмитнутый `Task` (обычно SUBMITTED/WORKING). Доставка
        результата — только `push_config` (webhook в pending-реестр);
        синхронного ожидания и опроса `GetTask` в клиенте нет.

        `parts` заменяет одиночный text-Part целиком — для вызовов с файлами
        (`{"raw": <base64>, "mediaType": ..., "filename": ...}`).
        """
        context_id = session_id or str(uuid.uuid4())
        final_metadata: JsonObject = dict(metadata) if metadata is not None else {}
        if branch_id and branch_id != "default":
            final_metadata["branch"] = branch_id

        submit_timeout = min(
            _SEND_TASK_ENQUEUE_HTTP_TIMEOUT_SECONDS,
            self.timeout if timeout is None else timeout,
        )
        return await self.send_message(
            base_url,
            parts=list(parts) if parts is not None else [{"text": content}],
            context_id=context_id,
            task_id=task_id,
            metadata=final_metadata or None,
            headers=headers,
            timeout=submit_timeout,
            external=external,
            return_immediately=True,
            push_config=push_config,
        )

    async def get_task(
        self,
        base_url: str,
        task_id: str,
        headers: dict[str, str] | None = None,
        *,
        external: bool = False,
        timeout: float | None = None,
    ) -> A2ATaskResult:
        stripped_task_id = task_id.strip()
        if not stripped_task_id:
            raise A2AClientError("GetTask task_id is required")
        params: JsonObject = {"id": stripped_task_id, "historyLength": 0}
        return await self._post_rpc(
            base_url,
            method=GET_TASK,
            params=params,
            headers=headers,
            timeout=timeout,
            external=external,
        )

    async def cancel_task(
        self,
        base_url: str,
        task_id: str,
        headers: dict[str, str] | None = None,
        *,
        external: bool = False,
        timeout: float | None = None,
    ) -> A2ATaskResult:
        stripped_task_id = task_id.strip()
        if not stripped_task_id:
            raise A2AClientError("CancelTask task_id is required")
        params: JsonObject = {"id": stripped_task_id}
        return await self._post_rpc(
            base_url,
            method=CANCEL_TASK,
            params=params,
            headers=headers,
            timeout=timeout,
            external=external,
        )

    async def _post_rpc(
        self,
        base_url: str,
        *,
        method: str,
        params: JsonObject,
        headers: dict[str, str] | None,
        timeout: float | None,
        external: bool,
    ) -> A2ATaskResult:
        url = base_url.rstrip("/")
        request_id = str(uuid.uuid4())
        payload: JsonObject = {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": method,
            "params": params,
        }
        request_headers = self.build_request_headers(headers, external=external)
        effective_timeout = self.timeout if timeout is None else timeout
        try:
            async with get_httpx_client(
                timeout=effective_timeout,
                strategy=ProxyStrategy.DIRECT_ONLY,
                direct_attempts=1,
                follow_redirects=False,
            ) as client:
                response = await client.post(url, json=payload, headers=request_headers)
                if response.status_code != 200:
                    raise A2AClientError(
                        f"Failed {method} to {url}: {response.status_code} - {response.text}"
                    )
                result = parse_json_object(response.content, f"A2A {method} response")
                return self._parse_a2a_response(result, method=method, request_id=request_id)
        except httpx2.HTTPError as exc:
            error_str = str(exc) or type(exc).__name__
            raise A2AClientError(
                f"HTTP error {method} to {url}: {error_str}"
            ) from exc
        except ValueError as exc:
            raise A2AClientError(f"Invalid JSON response from {url}: {exc}") from exc

    def build_request_headers(self, headers: dict[str, str] | None, *, external: bool = False) -> dict[str, str]:
        """Заголовки платформенного вызова: Bearer/внутренний контекст компании, trace, test scope, A2A-Version."""
        request_headers = dict(headers or {})
        has_explicit_auth = any(key.lower() == "authorization" for key in request_headers)
        context = None if external else get_context()
        if context:
            if context.auth_token and not has_explicit_auth:
                request_headers["Authorization"] = f"Bearer {context.auth_token}"
            # Подписанный internal-контекст — только при отсутствии чужой авторизации,
            # иначе peer примет контекстного пользователя за автора запроса.
            if context.active_company is not None and not has_explicit_auth:
                request_headers.update(
                    build_internal_context_headers(
                        company_id=context.active_company.company_id,
                        user_id=context.user.user_id,
                    )
                )
            if context.active_company and "X-Company-Id" not in request_headers:
                request_headers["X-Company-Id"] = context.active_company.company_id
            if context.user and "X-User-Id" not in request_headers:
                request_headers["X-User-Id"] = context.user.user_id
            if context.trace_id and "X-Trace-Id" not in request_headers:
                request_headers["X-Trace-Id"] = context.trace_id
            if context.language and "Accept-Language" not in request_headers:
                request_headers["Accept-Language"] = context.language.value

        test_scope = None if external else resolve_test_scope()
        if test_scope is not None and TEST_SCOPE_HEADER not in request_headers:
            request_headers[TEST_SCOPE_HEADER] = test_scope

        request_headers["Content-Type"] = "application/json"
        request_headers[A2A_VERSION_HEADER] = A2A_PROTOCOL_VERSION
        return request_headers

    def _parse_a2a_response(
        self, raw_response: JsonObject, *, method: str, request_id: str
    ) -> A2ATaskResult:
        if raw_response.get("jsonrpc") != "2.0" or raw_response.get("id") != request_id:
            raise A2AClientError("Invalid JSON-RPC version or response id")
        if ("error" in raw_response) == ("result" in raw_response):
            raise A2AClientError("A2A response requires exactly one of result or error")
        if "error" in raw_response:
            raise A2AClientError(f"A2A error: {raw_response['error']}")
        payload = require_json_object(raw_response["result"], "A2A result")
        if method == SEND_MESSAGE:
            if "message" in payload or "task" not in payload:
                raise A2AClientError("SendMessage requires result.task")
            payload = require_json_object(payload["task"], "SendMessage.result.task")
        task_result = payload
        for field in ("id", "contextId"):
            value = task_result.get(field)
            if not isinstance(value, str) or not value.strip():
                raise A2AClientError(f"A2A Task requires {field}")

        status_value = task_result.get("status")
        if status_value is None:
            raise A2AClientError("A2A response missing result.status")
        status_obj = require_json_object(status_value, "A2A result.status")
        state_value = status_obj.get("state")
        if not isinstance(state_value, str) or not state_value:
            raise A2AClientError("A2A response missing result.status.state")
        try:
            status = wire_task_state_to_platform(state_value)
        except ValueError as exc:
            raise A2AClientError(
                f"A2A response unknown result.status.state: {state_value!r}"
            ) from exc

        if status == "failed":
            raise A2ATaskFailed(task_result)

        artifacts = _require_artifacts(task_result)
        response_text = task_response_text(task_result) or ""

        return A2ATaskResult(
            task=task_result,
            artifacts=artifacts,
            status=status,
            response=response_text,
            raw=raw_response,
        )

    async def check_health(
        self,
        base_url: str,
        headers: dict[str, str] | None = None,
    ) -> bool:
        try:
            _ = await self.get_agent_card(base_url, headers)
            return True
        except (A2AClientError, httpx2.HTTPError, ValueError):
            return False
