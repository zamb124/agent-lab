"""Единый вход для кода из Flows и генератора инструментов."""

from __future__ import annotations

import asyncio
import traceback
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import assert_never, overload

from apps.sandbox.csharp.services.executor import CsharpSandboxExecutor
from apps.sandbox.csharp.services.lsp import csharp_lsp_command, prepare_csharp_lsp_workspace
from apps.sandbox.go.services.executor import GoSandboxExecutor
from apps.sandbox.go.services.lsp import go_lsp_command
from apps.sandbox.node.services.executor import NodeSandboxExecutor
from apps.sandbox.node.services.lsp import node_lsp_command, prepare_node_lsp_workspace
from apps.sandbox.python.services.executor import PythonSandboxExecutor
from apps.sandbox.python.services.lsp import prepare_python_lsp_workspace, python_lsp_command
from core.capabilities import (
    CapabilityLanguage,
    CodeExecutionRequest,
    CodeExecutionResponse,
    CodeValidationRequest,
    CodeValidationResponse,
    code_execution_failed_response,
    code_validation_failed_response,
    verify_execution_context,
)
from core.capabilities.lsp_session import LspTools
from core.capabilities.runner_pool import BuildPool
from core.config.models import SandboxExecConfig, ServerConfig
from core.tracing.context import reset_current_trace_context, set_current_trace_context
from core.tracing.operation_span import traced_operation
from core.tracing.tracer import get_tracer


@dataclass(frozen=True, slots=True)
class LanguageTools:
    sdk: PythonSandboxExecutor | NodeSandboxExecutor | GoSandboxExecutor | CsharpSandboxExecutor
    lsp: LspTools


class CodeService:
    def __init__(self, server: ServerConfig, config: SandboxExecConfig) -> None:
        self._slots: asyncio.BoundedSemaphore = asyncio.BoundedSemaphore(config.max_concurrent)
        self._queue_timeout: float = config.queue_wait_timeout_seconds
        builds = BuildPool(config)
        self._python: PythonSandboxExecutor = PythonSandboxExecutor(server)
        self._node: NodeSandboxExecutor = NodeSandboxExecutor(server)
        self._go: GoSandboxExecutor = GoSandboxExecutor(server, builds)
        self._csharp: CsharpSandboxExecutor = CsharpSandboxExecutor(server, builds)

    def _tools(self, language: CapabilityLanguage) -> LanguageTools:
        match language:
            case "python":
                return LanguageTools(self._python, LspTools(python_lsp_command, prepare_python_lsp_workspace))
            case "javascript" | "typescript":
                return LanguageTools(self._node, LspTools(node_lsp_command, prepare_node_lsp_workspace))
            case "go":
                return LanguageTools(self._go, LspTools(go_lsp_command, env={"GOPROXY": "off", "GO111MODULE": "on"}))
            case "csharp":
                return LanguageTools(self._csharp, LspTools(csharp_lsp_command, prepare_csharp_lsp_workspace))
        assert_never(language)

    @asynccontextmanager
    async def _admit(
        self, request: CodeExecutionRequest | CodeValidationRequest
    ) -> AsyncGenerator[LanguageTools]:
        context = request.context
        operation = "execute" if isinstance(request, CodeExecutionRequest) else "validate"
        trace = get_tracer().create_trace_context(
            user_id=context.user_id,
            session_agent=context.session_id,
            task_id=context.task_id,
            context_id=context.context_id,
            flow_id=context.flow_id,
            branch_id=context.branch_id,
            channel=context.channel,
        )
        token = set_current_trace_context(trace.to_dict())
        try:
            async with traced_operation(
                f"sandbox.exec.{operation}",
                event_type=f"sandbox.exec.{operation}",
                operation_category="code_execution",
                trace_ctx=trace,
                extra_attributes={
                    "platform.sandbox_exec.language": request.language,
                    "platform.sandbox_exec.kind": request.kind,
                    "platform.sandbox_exec.entrypoint": request.entrypoint or "<first_function>",
                    "platform.sandbox_exec.sandbox_profile": request.sandbox.profile,
                    "platform.sandbox_exec.sandbox_memory_limit_mb": request.sandbox.limits.memory_limit_mb,
                    "platform.sandbox_exec.sandbox_network": request.sandbox.network.mode,
                    "platform.flow.branch_id": context.branch_id,
                    "platform.flow.session_id": context.session_id,
                    "platform.flow.task_id": context.task_id,
                    "platform.flow.context_id": context.context_id,
                },
            ):
                async with asyncio.timeout(self._queue_timeout):
                    _ = await self._slots.acquire()
                try:
                    yield self._tools(request.language)
                finally:
                    self._slots.release()
        finally:
            reset_current_trace_context(token)

    def lsp(self, language: CapabilityLanguage) -> LspTools:
        return self._tools(language).lsp

    @overload
    async def run(self, request: CodeExecutionRequest) -> CodeExecutionResponse: ...

    @overload
    async def run(self, request: CodeValidationRequest) -> CodeValidationResponse: ...

    async def run(
        self, request: CodeExecutionRequest | CodeValidationRequest
    ) -> CodeExecutionResponse | CodeValidationResponse:
        stage = "security"
        try:
            verify_execution_context(request.context)
            stage = "overload"
            async with self._admit(request) as tools:
                stage = "runtime"
                if isinstance(request, CodeExecutionRequest):
                    return await tools.sdk.execute(request)
                return await tools.sdk.validate(request)
        except Exception as exc:
            if isinstance(exc, TimeoutError) and stage == "overload":
                message = f"Sandbox queue wait exceeded {self._queue_timeout}s"
            else:
                if stage == "overload":
                    stage = "service"
                message = str(exc) or type(exc).__name__
            if isinstance(request, CodeExecutionRequest):
                return code_execution_failed_response(
                    request, stage=stage, message=message,
                    exception_type=type(exc).__name__, traceback_text=traceback.format_exc(),
                )
            return code_validation_failed_response(
                request, stage=stage, message=message,
                exception_type=type(exc).__name__, traceback_text=traceback.format_exc(),
            )

    async def aclose(self) -> None:
        async with asyncio.TaskGroup() as tasks:
            _ = tasks.create_task(self._node.aclose())
            _ = tasks.create_task(self._python.aclose())
            _ = tasks.create_task(self._go.aclose())
            _ = tasks.create_task(self._csharp.aclose())
