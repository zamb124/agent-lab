"""Подготовка функций SDK и назначение опубликованных программ."""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

from opentelemetry.trace import Span

from apps.sandbox.config import SandboxSettings
from apps.sandbox.services.pool import BuildPool
from apps.sandbox.services.programs import Gateway, ProgramInput, ProgramService
from apps.sandbox.services.project_logs import ProjectLogs
from apps.sandbox.services.sdk import function_project
from apps.sandbox.worker import KataClient
from core.billing.service import BillingService
from core.capabilities import (
    CapabilityExecutionContext,
    CodeExecutionRequest,
    CodeExecutionResponse,
    CodeValidationRequest,
    CodeValidationResponse,
    code_execution_failed_response,
    code_validation_failed_response,
    verify_execution_context,
)
from core.capabilities.debug import DebugChannel, Debugger
from core.clients.redis_client import RedisClient
from core.config.models import SandboxExecConfig
from core.context.scope import company_scope
from core.errors import ConfigError
from core.models.base import StrictBaseModel
from core.sandbox.build import ProgramBuild
from core.sandbox.guest.billing import (
    require_project_balance,
    trace_guest_session_usage,
    trace_guest_start,
)
from core.sandbox.guest.env import validate_guest_env
from core.sandbox.guest.models import GuestLogLine, sandbox_guest_id
from core.sandbox.program import ProgramStore
from core.sandbox.registry import SandboxProgram
from core.tracing.context import reset_current_trace_context, set_current_trace_context
from core.tracing.operation_span import traced_operation
from core.tracing.tracer import get_tracer


def _failure_stage(stage: str, error: Exception) -> str:
    if isinstance(error, TimeoutError):
        return "timeout"
    if isinstance(error, (ConfigError, OSError)):
        return "infrastructure"
    # The guest shim sends a single error string, prefixed by the step for builds.
    # Match the full protocol frame, never a substring of compiler or user output.
    if isinstance(error, RuntimeError) and stage in {"build", "runtime"}:
        if re.fullmatch(r"(?:step [1-9][0-9]*: )?context deadline exceeded", str(error)):
            return "timeout"
        if stage == "build" and not re.match(r"step [1-9][0-9]*: guest cli exited [0-9]+: ", str(error)):
            return "infrastructure"
    return stage


class _FunctionFailure(StrictBaseModel):
    message: str
    exception_type: str
    traceback: str | None = None


class CodeService:
    def __init__(
        self, settings: SandboxSettings, programs: ProgramService, logs: ProjectLogs, billing: BillingService, redis: RedisClient,
    ) -> None:
        self._redis: RedisClient = redis
        self._logs: ProjectLogs = logs
        self._billing: BillingService = billing
        self._config: SandboxExecConfig = settings.sandbox_exec
        self._programs: ProgramService = programs
        self._builds: BuildPool = BuildPool(self._config)

    def _resources(self, company_id: str) -> tuple[ProgramStore, KataClient]:
        if not self._config.programs_dir:
            raise ConfigError("sandbox program store is not configured")
        store = ProgramStore(Path(self._config.programs_dir), company_id=company_id, max_bytes=self._config.max_image_bytes)
        return store, KataClient(self._config.worker_command, scope=store.scope)

    async def check_budget(self, company_id: str, digests: set[str], budget: int) -> None:
        store, _ = self._resources(company_id)
        await asyncio.to_thread(store.check_budget, digests, budget)

    async def publish(
        self, company_id: str, environment: str, files: dict[str, bytes], *, is_function: bool,
    ) -> SandboxProgram:
        if not self._config.environments_dir:
            raise ConfigError("sandbox build environments are not configured")
        root = Path(self._config.environments_dir) / environment
        store, worker = self._resources(company_id)
        timeout = self._builds.timeout
        async with asyncio.timeout(timeout), self._builds.slots:
            job = await asyncio.to_thread(ProgramBuild.from_directory, root, store, files, is_function=is_function)
            async with self._builds.lock(job.build_key):
                program = await self._programs.publish(job, worker=worker, timeout=timeout)
                self._programs.pool.warm(program, store, worker)
                return program

    @asynccontextmanager
    async def _operation(
        self, context: CapabilityExecutionContext, operation: str,
    ) -> AsyncGenerator[Span]:
        _ = verify_execution_context(context)
        trace = get_tracer().create_trace_context(
            user_id=context.user_id, session_agent=context.session_id,
            task_id=context.task_id, context_id=context.context_id, flow_id=context.flow_id,
            branch_id=context.branch_id, channel=context.channel,
        )
        token = set_current_trace_context(trace.to_dict())
        try:
            with company_scope(context.company_id):
                async with traced_operation(
                    f"sandbox.exec.{operation}", event_type=f"sandbox.exec.{operation}",
                    operation_category="code_execution", trace_ctx=trace,
                ) as span:
                    yield span
        finally:
            reset_current_trace_context(token)

    async def prepare(self, request: CodeValidationRequest) -> CodeValidationResponse:
        stage = "security"
        try:
            async with self._operation(request.context, "publish"):
                stage = "build"
                files = await asyncio.to_thread(
                    function_project, request.language, request.code, request.entrypoint, request.capability_manifest, debug=request.debug,
                )
                limits = request.sandbox.limits
                files["sandbox.toml"] += (
                    f"cpu_seconds={limits.cpu_time_limit_seconds}\noutput_bytes={limits.stdout_stderr_limit_bytes}\n"
                ).encode()
                program = await self.publish(request.context.company_id, request.language, files, is_function=True)
                return CodeValidationResponse(valid=True, program_id=program.program_id)
        except Exception as exc:
            return code_validation_failed_response(
                request, stage=_failure_stage(stage, exc),
                message=str(exc) or type(exc).__name__, exception_type=type(exc).__name__,
            )

    @asynccontextmanager
    async def _project_run(self, context: CapabilityExecutionContext) -> AsyncGenerator[None]:
        node_id = context.source_node_id
        user_id = context.user_id
        if not node_id or not user_id:
            raise ValueError("project invocation requires node and user")
        await require_project_balance(self._billing, context.company_id, user_id)
        await trace_guest_start(
            company_id=context.company_id, user_id=user_id, flow_id=context.flow_id, node_id=node_id,
        )
        started = time.monotonic()
        event, message = "guest.invoke.completed", "completed"
        try:
            yield
        except BaseException as exc:
            event, message = "guest.invoke.failed", str(exc) or type(exc).__name__
            raise
        finally:
            await trace_guest_session_usage(
                company_id=context.company_id, user_id=user_id, flow_id=context.flow_id, node_id=node_id,
                lifetime_seconds=max(1, int(time.monotonic() - started)),
            )
            project_id = sandbox_guest_id(context.company_id, context.flow_id, context.branch_id, node_id)
            await self._logs.append_log(project_id, GuestLogLine(
                ts=datetime.now(UTC), event=event, line=message, request_id=context.request_id,
                trace_id=context.trace_id, task_id=context.task_id, session_id=context.session_id, context_id=context.context_id,
            ))

    async def execute(self, request: CodeExecutionRequest, *, gateway: Gateway) -> CodeExecutionResponse:
        stage = "security"
        try:
            async with self._operation(request.context, "execute") as span:
                stage = "runtime"
                start = time.monotonic()
                span.set_attribute("platform.sandbox_exec.program_id", request.program_id)
                store, worker = self._resources(request.context.company_id)
                async with self._programs.reserve(
                    request.program_id, store=store, worker=worker,
                    gateway=gateway, timeout=request.timeout_seconds,
                ) as ready:
                    span.set_attribute("platform.sandbox_exec.hot", ready.hot)
                    span.set_attribute("platform.sandbox_exec.reserve_ms", (time.monotonic() - start) * 1000)
                    data = ProgramInput(
                        args=request.args, state=request.state, metadata=request.metadata, env=validate_guest_env(request.env),
                    )
                    if ready.is_function:
                        debugger = None
                        if request.debug:
                            ctx = request.context
                            if not ctx.user_id:
                                raise ValueError("Debug session requires a user")
                            channel = DebugChannel(self._redis, ctx.company_id, ctx.user_id, request.debug.session_id)
                            debugger = Debugger(channel, request.debug)
                        result = await ready.execute(data, context=request.context, debugger=debugger)
                        if "failure" in result:
                            failure = _FunctionFailure.model_validate(result["failure"])
                            return code_execution_failed_response(
                                request, stage="user", message=failure.message[:4096],
                                exception_type=failure.exception_type[:256],
                                traceback_text=failure.traceback[-4096:] if failure.traceback else None,
                            )
                        response = CodeExecutionResponse.model_validate(result)
                        if response.error is not None or response.status == "failed":
                            raise ValueError("invalid SDK result")
                        return response
                    async with self._project_run(request.context):
                        result = await ready.execute(data, context=request.context)
                        effects = result.pop("platform_effects", [])
                        return CodeExecutionResponse.model_validate({
                            "status": "completed", "result": result, "platform_effects": effects,
                        })
        except Exception as exc:
            return code_execution_failed_response(
                request, stage=_failure_stage(stage, exc),
                message=str(exc) or type(exc).__name__, exception_type=type(exc).__name__,
            )
