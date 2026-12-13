"""Python sandbox executor: одноразовые изолированные процессы (CoW Zygote на Linux, чистый subprocess на macOS)."""

from __future__ import annotations

import ast
import asyncio
import builtins
import contextlib
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import textwrap
import traceback
from pathlib import Path
from types import CodeType

from opentelemetry.propagate import inject as otel_inject

from core.capabilities import (
    CodeExecutionRequest,
    CodeExecutionResponse,
    CodeValidationRequest,
    CodeValidationResponse,
    code_execution_failed_response,
    code_validation_failed_response,
    verify_execution_context,
)
from core.capabilities.runner_cache import python_sandbox_site_root, sandbox_cache_lock
from core.capabilities.runner_pool import (
    sandbox_exec_max_concurrent,
    sandbox_exec_queue_wait_timeout_seconds,
)
from core.capabilities.sandbox_libraries import (
    PYTHON_ALLOWED_IMPORT_ROOTS,
    PYTHON_FORBIDDEN_ATTR_BUILTIN_NAMES,
    PYTHON_FORBIDDEN_BUILTIN_NAMES,
    PYTHON_FORBIDDEN_DUNDER_NAMES,
    PYTHON_FORBIDDEN_FRAME_ATTRIBUTES,
    PYTHON_FORBIDDEN_IMPORT_ROOTS,
    PYTHON_SANDBOX_BUILTINS,
    is_allowed_python_import,
)
from core.capabilities.sandbox_os import (
    build_rlimit_preexec,
    is_cpu_rlimit_exit_code,
    kill_process_group,
    monitor_process_rss,
)
from core.config.models import ServerConfig
from core.tracing.context import reset_current_trace_context, set_current_trace_context
from core.tracing.operation_span import traced_operation
from core.tracing.tracer import get_tracer
from core.utils.background import run_with_log_context
from core.utils.process_env import sandbox_process_env

CAPABILITY_CALL_PATH = "/sandbox/api/v1/capabilities/call"
SERVICE_NAME = "sandbox"
WORKER_IPC_STREAM_LIMIT_BYTES = 64 * 1024 * 1024
_SANDBOX_REQUIREMENTS = Path(__file__).resolve().parents[1] / "sandbox-requirements.txt"
_REQUIRED_SENTINEL_PACKAGES = (
    "pandas",
    "openpyxl",
    "pydantic",
    "jinja2",
    "rapidfuzz",
    "lxml",
    "PIL",
    "pypdf",
    "jwt",
    "cryptography",
    "phonenumbers",
    "docx",
    "pptx",
    "reportlab",
    "jsonschema",
    "markdown",
    "croniter",
    "segno",
)


def _sandbox_site_ready(cache_root: Path, expected_digest: str) -> bool:
    marker = cache_root / ".requirements.sha256"
    if not marker.is_file():
        return False
    if marker.read_text(encoding="utf-8").strip() != expected_digest:
        return False
    return all((cache_root / pkg).exists() for pkg in _REQUIRED_SENTINEL_PACKAGES)


def ensure_python_sandbox_site() -> Path:
    """Устанавливает изолированный набор библиотек Python sandbox вне venv платформы."""
    cache_root = python_sandbox_site_root()
    requirements_text = _SANDBOX_REQUIREMENTS.read_text(encoding="utf-8")
    digest = hashlib.sha256(requirements_text.encode("utf-8")).hexdigest()
    if _sandbox_site_ready(cache_root, digest):
        return cache_root
    with sandbox_cache_lock(cache_root):
        if _sandbox_site_ready(cache_root, digest):
            return cache_root
        if cache_root.exists():
            shutil.rmtree(cache_root)
        cache_root.mkdir(parents=True, exist_ok=True)
        uv_bin = shutil.which("uv")
        if uv_bin is None:
            raise RuntimeError("uv is required to install python sandbox site-packages")
        completed = subprocess.run(
            [
                uv_bin,
                "pip",
                "install",
                "--python",
                sys.executable,
                "--target",
                str(cache_root),
                "-r",
                str(_SANDBOX_REQUIREMENTS),
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        if completed.returncode != 0:
            raise RuntimeError(f"python sandbox site-packages install failed: {completed.stderr}")
        _ = (cache_root / ".requirements.sha256").write_text(digest, encoding="utf-8")
    return cache_root


class SandboxPolicyViolation(PermissionError):
    """Нарушение статической или runtime политики Python песочницы."""


def _sdk_namespace_names_from_manifest(request: CodeValidationRequest | CodeExecutionRequest) -> frozenset[str]:
    names: set[str] = set()
    for capability in request.capability_manifest.capabilities:
        if "." not in capability.name:
            continue
        namespace = capability.sdk_namespace or capability.name.split(".", 1)[0]
        if namespace:
            names.add(namespace)
    return frozenset(names)


def validate_python_sandbox_ast(tree: ast.AST, *, extra_roots: frozenset[str]) -> None:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if not is_allowed_python_import(alias.name, extra_roots):
                    raise SandboxPolicyViolation(
                        f"import is not allowed in code runner: {alias.name}"
                    )
        elif isinstance(node, ast.ImportFrom):
            if node.level != 0:
                raise SandboxPolicyViolation("relative imports are not allowed in code runner")
            module = node.module or ""
            if not is_allowed_python_import(module, extra_roots):
                raise SandboxPolicyViolation(
                    f"import is not allowed in code runner: {module}"
                )
        elif isinstance(node, ast.Name):
            if node.id in PYTHON_FORBIDDEN_BUILTIN_NAMES:
                raise SandboxPolicyViolation(
                    f"builtin is not allowed in code runner: {node.id}"
                )
            if node.id in PYTHON_FORBIDDEN_DUNDER_NAMES:
                raise SandboxPolicyViolation(
                    f"dunder name is not allowed in code runner: {node.id}"
                )
        elif isinstance(node, ast.Attribute):
            if node.attr in PYTHON_FORBIDDEN_ATTR_BUILTIN_NAMES:
                raise SandboxPolicyViolation(
                    f"attribute is not allowed in code runner: {node.attr}"
                )
            if node.attr in PYTHON_FORBIDDEN_DUNDER_NAMES or node.attr in PYTHON_FORBIDDEN_FRAME_ATTRIBUTES:
                raise SandboxPolicyViolation(
                    f"attribute is not allowed in code runner: {node.attr}"
                )


class _LinuxZygoteSupervisor:
    """Управляет однопоточным CoW Zygote процессом на Linux (fork ~2 мс на вызов)."""

    def __init__(
        self,
        *,
        worker_path: Path,
        gateway_url: str,
        sandbox_site: Path,
        runtime_dir: Path,
    ) -> None:
        self._worker_path: Path = worker_path
        self._gateway_url: str = gateway_url
        self._sandbox_site: Path = sandbox_site
        self._zygote_home: Path = runtime_dir / "zygote-home"
        self._socket_path: Path = runtime_dir / "zygote.sock"
        self._lock: asyncio.Lock = asyncio.Lock()
        self._process: asyncio.subprocess.Process | None = None

    async def ensure_socket(self) -> Path:
        async with self._lock:
            if (
                self._process is not None
                and self._process.returncode is None
                and self._socket_path.exists()
            ):
                return self._socket_path
            await self._stop_locked()
            self._zygote_home.mkdir(parents=True, exist_ok=True)
            if self._socket_path.exists():
                self._socket_path.unlink()
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-I",
                "-S",
                str(self._worker_path),
                "zygote",
                self._gateway_url,
                str(self._sandbox_site),
                str(self._socket_path),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=sandbox_process_env(self._zygote_home),
                start_new_session=True,
            )
            assert process.stdout is not None
            ready_line = await asyncio.wait_for(process.stdout.readline(), timeout=45.0)
            if ready_line.decode("utf-8", errors="replace").strip() != "ZYGOTE_READY":
                stderr_text = ""
                if process.stderr is not None:
                    raw_err = await asyncio.wait_for(process.stderr.read(), timeout=2.0)
                    stderr_text = raw_err.decode("utf-8", errors="replace")
                kill_process_group(process.pid)
                raise RuntimeError(f"python zygote failed to start: {stderr_text}")
            self._process = process
            return self._socket_path

    async def _stop_locked(self) -> None:
        proc = self._process
        self._process = None
        if proc is not None and proc.returncode is None:
            kill_process_group(proc.pid)
            with contextlib.suppress(TimeoutError):
                _ = await asyncio.wait_for(proc.wait(), timeout=2.0)
        if self._socket_path.exists():
            with contextlib.suppress(OSError):
                self._socket_path.unlink()

    async def close(self) -> None:
        async with self._lock:
            await self._stop_locked()


class PythonSandboxExecutor:
    """Исполняет пользовательский Python-код в одноразовых изолированных процессах."""

    def __init__(self, server: ServerConfig) -> None:
        self._server: ServerConfig = server
        self._runtime_dir: Path = Path(tempfile.mkdtemp(prefix="code-runner-py-"))
        self._worker_path: Path = self._runtime_dir / "python_sandbox_entry.py"
        self._sandbox_site: Path = ensure_python_sandbox_site()
        self._max_concurrent: int = sandbox_exec_max_concurrent("python")
        self._semaphore: asyncio.Semaphore = asyncio.Semaphore(self._max_concurrent)
        self._zygote: _LinuxZygoteSupervisor | None = None
        self._zygote_init_lock: asyncio.Lock = asyncio.Lock()
        _ = self._worker_path.write_text(self._worker_source(), encoding="utf-8")

    async def execute(self, request: CodeExecutionRequest) -> CodeExecutionResponse:
        security_error = self._verify_execution_request(request)
        if security_error is not None:
            return security_error
        if request.language != "python":
            return self._failed_response(
                request=request,
                stage="validation",
                message=f"code-runner-python cannot execute language={request.language}",
                exception_type="UnsupportedLanguageError",
            )

        exec_ctx = request.context
        runtime_mode = "cow_zygote_fork" if sys.platform == "linux" else "ephemeral_subprocess"
        trace_ctx = get_tracer().create_trace_context(
            user_id=exec_ctx.user_id,
            session_agent=exec_ctx.session_id,
            task_id=exec_ctx.task_id,
            context_id=exec_ctx.context_id,
            flow_id=exec_ctx.flow_id,
            branch_id=exec_ctx.branch_id,
            channel=exec_ctx.channel,
        )
        ambient_token = set_current_trace_context(trace_ctx.to_dict())
        try:
            async with traced_operation(
                "sandbox.python.execute",
                event_type="sandbox.exec.execute",
                operation_category="code_execution",
                trace_ctx=trace_ctx,
                extra_attributes={
                    "platform.sandbox_exec.language": request.language,
                    "platform.sandbox_exec.kind": request.kind,
                    "platform.sandbox_exec.entrypoint": request.entrypoint or "<first_function>",
                    "platform.sandbox_exec.runtime": runtime_mode,
                    "platform.sandbox_exec.sandbox_profile": request.sandbox.profile,
                    "platform.sandbox_exec.sandbox_memory_limit_mb": request.sandbox.limits.memory_limit_mb,
                    "platform.sandbox_exec.sandbox_network": request.sandbox.network.mode,
                    "platform.flow.branch_id": exec_ctx.branch_id,
                    "platform.flow.session_id": exec_ctx.session_id,
                    "platform.flow.task_id": exec_ctx.task_id,
                    "platform.flow.context_id": exec_ctx.context_id,
                },
            ):
                queue_timeout = sandbox_exec_queue_wait_timeout_seconds()
                try:
                    async with traced_operation(
                        "sandbox.python.slot.acquire",
                        operation_category="code_execution",
                    ):
                        _ = await asyncio.wait_for(
                            self._semaphore.acquire(),
                            timeout=queue_timeout,
                        )
                except TimeoutError as exc:
                    return self._failed_response(
                        request=request,
                        stage="overload",
                        message=f"code-runner-python concurrency queue wait exceeded {queue_timeout}s",
                        exception_type=type(exc).__name__,
                    )

                call_tmp_dir = Path(
                    tempfile.mkdtemp(prefix="call-", dir=self._runtime_dir)
                )
                try:
                    async with traced_operation(
                        "sandbox.python.worker.invoke",
                        operation_category="code_execution",
                    ):
                        carrier: dict[str, str] = {}
                        otel_inject(carrier)
                        traceparent = carrier.get("traceparent")
                        if sys.platform == "linux":
                            return await self._invoke_via_zygote(
                                request,
                                call_tmp_dir=call_tmp_dir,
                                traceparent=traceparent,
                            )
                        return await self._invoke_oneshot_subprocess(
                            request,
                            call_tmp_dir=call_tmp_dir,
                            traceparent=traceparent,
                        )
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    return self._failed_response(
                        request=request,
                        stage="runtime",
                        message=str(exc),
                        exception_type=type(exc).__name__,
                        traceback_text="".join(traceback.format_exception(exc)),
                    )
                finally:
                    self._semaphore.release()
                    shutil.rmtree(call_tmp_dir, ignore_errors=True)
        finally:
            reset_current_trace_context(ambient_token)

    async def validate(self, request: CodeValidationRequest) -> CodeValidationResponse:
        security_error = self._verify_validation_request(request)
        if security_error is not None:
            return security_error
        if request.language != "python":
            return self._failed_validation_response(
                request=request,
                stage="validation",
                message=f"code-runner-python cannot validate language={request.language}",
                exception_type="UnsupportedLanguageError",
            )

        exec_ctx = request.context
        trace_ctx = get_tracer().create_trace_context(
            user_id=exec_ctx.user_id,
            session_agent=exec_ctx.session_id,
            task_id=exec_ctx.task_id,
            context_id=exec_ctx.context_id,
            flow_id=exec_ctx.flow_id,
            branch_id=exec_ctx.branch_id,
            channel=exec_ctx.channel,
        )
        ambient_token = set_current_trace_context(trace_ctx.to_dict())
        try:
            async with traced_operation(
                "sandbox.python.validate",
                event_type="sandbox.exec.validate",
                operation_category="code_execution",
                trace_ctx=trace_ctx,
                extra_attributes={
                    "platform.sandbox_exec.language": request.language,
                    "platform.sandbox_exec.kind": request.kind,
                    "platform.sandbox_exec.entrypoint": request.entrypoint or "<first_function>",
                    "platform.sandbox_exec.runtime": "ast_compile_validator",
                    "platform.sandbox_exec.sandbox_profile": request.sandbox.profile,
                    "platform.sandbox_exec.sandbox_memory_limit_mb": request.sandbox.limits.memory_limit_mb,
                    "platform.sandbox_exec.sandbox_network": request.sandbox.network.mode,
                    "platform.flow.branch_id": exec_ctx.branch_id,
                    "platform.flow.session_id": exec_ctx.session_id,
                    "platform.flow.task_id": exec_ctx.task_id,
                    "platform.flow.context_id": exec_ctx.context_id,
                },
            ):
                return await asyncio.to_thread(self._validate_sync, request)
        finally:
            reset_current_trace_context(ambient_token)

    def _validate_sync(self, request: CodeValidationRequest) -> CodeValidationResponse:
        stage = "parse"
        try:
            tree = ast.parse(request.code)
            validate_python_sandbox_ast(
                tree,
                extra_roots=_sdk_namespace_names_from_manifest(request),
            )
            entrypoint_name = request.entrypoint
            if not entrypoint_name:
                for node in tree.body:
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        entrypoint_name = node.name
                        break
            if not entrypoint_name:
                raise RuntimeError("Entrypoint function not found: declare at least one function")
            has_entrypoint = any(
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name == entrypoint_name
                for node in tree.body
            )
            if not has_entrypoint:
                raise RuntimeError(f"Entrypoint not found: {entrypoint_name}")
            stage = "compile"
            compiled: CodeType = builtins.compile(
                request.code,
                "<sandbox:validation>",
                "exec",
                dont_inherit=True,
            )
            _ = compiled
            return CodeValidationResponse(valid=True, warnings=[])
        except BaseException as exc:
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            return self._failed_validation_response(
                request=request,
                stage=stage,
                message=str(exc),
                exception_type=type(exc).__name__,
                traceback_text="".join(traceback.format_exception(exc)),
            )

    async def _ensure_zygote(self) -> _LinuxZygoteSupervisor:
        async with self._zygote_init_lock:
            if self._zygote is None:
                gateway_url = self._server.get_service_url("sandbox").rstrip("/")
                self._zygote = _LinuxZygoteSupervisor(
                    worker_path=self._worker_path,
                    gateway_url=gateway_url,
                    sandbox_site=self._sandbox_site,
                    runtime_dir=self._runtime_dir,
                )
            return self._zygote

    def _serialize_ipc_payload(
        self,
        request: CodeExecutionRequest,
        *,
        call_tmp_dir: Path,
        traceparent: str | None,
    ) -> bytes:
        payload_object = request.model_dump(mode="json", exclude_none=True)
        payload_object["_call_tmp_dir"] = str(call_tmp_dir)
        if traceparent:
            payload_object["traceparent"] = traceparent
        return (
            json.dumps(payload_object, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            + b"\n"
        )

    async def _invoke_via_zygote(
        self,
        request: CodeExecutionRequest,
        *,
        call_tmp_dir: Path,
        traceparent: str | None,
    ) -> CodeExecutionResponse:
        zygote = await self._ensure_zygote()
        sock_path = await zygote.ensure_socket()
        reader, writer = await asyncio.open_unix_connection(
            path=str(sock_path),
            limit=WORKER_IPC_STREAM_LIMIT_BYTES,
        )
        child_pid = 0
        rss_task: asyncio.Task[bool] | None = None
        try:
            payload = self._serialize_ipc_payload(
                request,
                call_tmp_dir=call_tmp_dir,
                traceparent=traceparent,
            )
            writer.write(payload)
            await writer.drain()

            header_raw = await asyncio.wait_for(reader.readline(), timeout=10.0)
            if not header_raw:
                return self._failed_response(
                    request=request,
                    stage="worker_ipc",
                    message="python sandbox zygote fork closed socket before header",
                    exception_type="PythonSandboxWorkerExited",
                )
            header_parts = header_raw.decode("ascii", errors="replace").strip().split(":")
            child_pid = int(header_parts[0])
            baseline_rss = int(header_parts[1]) if len(header_parts) > 1 else 0

            rss_task = run_with_log_context(
                monitor_process_rss(
                    child_pid,
                    memory_limit_mb=request.sandbox.limits.memory_limit_mb,
                    baseline_rss_bytes=baseline_rss,
                ),
                name="sandbox.python.zygote_rss",
                background_kind="sandbox.exec",
            )
            response_line = await asyncio.wait_for(
                reader.readline(),
                timeout=float(request.wall_time_limit_seconds),
            )
            memory_exceeded = rss_task.done() and rss_task.result()
            if memory_exceeded:
                return self._failed_response(
                    request=request,
                    stage="resource_limit",
                    message=f"python sandbox exceeded memory limit ({request.sandbox.limits.memory_limit_mb} MB)",
                    exception_type="MemoryError",
                )
            if not response_line:
                return self._failed_response(
                    request=request,
                    stage="timeout",
                    message="python sandbox terminated by OS resource limit (CPU or memory)",
                    exception_type="SandboxCpuLimitExceededError",
                )
            return CodeExecutionResponse.model_validate_json(response_line.decode("utf-8"))
        except asyncio.CancelledError:
            if child_pid > 0:
                kill_process_group(child_pid)
            raise
        except TimeoutError as exc:
            if child_pid > 0:
                kill_process_group(child_pid)
            return self._failed_response(
                request=request,
                stage="timeout",
                message="python sandbox exceeded wall time limit",
                exception_type=type(exc).__name__,
                traceback_text="".join(traceback.format_exception(exc)),
            )
        finally:
            if rss_task is not None and not rss_task.done():
                _ = rss_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    _ = await rss_task
            writer.close()
            with contextlib.suppress(Exception):
                await writer.wait_closed()
            if child_pid > 0:
                kill_process_group(child_pid)

    async def _invoke_oneshot_subprocess(
        self,
        request: CodeExecutionRequest,
        *,
        call_tmp_dir: Path,
        traceparent: str | None,
    ) -> CodeExecutionResponse:
        gateway_url = self._server.get_service_url("sandbox").rstrip("/")
        limits = request.sandbox.limits
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-I",
            "-S",
            str(self._worker_path),
            "oneshot",
            gateway_url,
            str(self._sandbox_site),
            str(call_tmp_dir),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=WORKER_IPC_STREAM_LIMIT_BYTES,
            env=sandbox_process_env(call_tmp_dir),
            start_new_session=True,
            preexec_fn=build_rlimit_preexec(
                cpu_time_limit_seconds=limits.cpu_time_limit_seconds,
                memory_limit_mb=limits.memory_limit_mb,
                filesystem_limit_mb=limits.filesystem_limit_mb,
            ),
        )
        assert process.stdin is not None
        assert process.stdout is not None
        pid = process.pid or 0
        rss_task = run_with_log_context(
            monitor_process_rss(
                pid,
                memory_limit_mb=limits.memory_limit_mb,
                baseline_rss_bytes=32 * 1024 * 1024,
            ),
            name="sandbox.python.oneshot_rss",
            background_kind="sandbox.exec",
        )
        try:
            payload = self._serialize_ipc_payload(
                request,
                call_tmp_dir=call_tmp_dir,
                traceparent=traceparent,
            )
            process.stdin.write(payload)
            await process.stdin.drain()
            process.stdin.close()

            line = await asyncio.wait_for(
                process.stdout.readline(),
                timeout=float(request.wall_time_limit_seconds),
            )
            _ = await asyncio.wait_for(process.wait(), timeout=2.0)
            memory_exceeded = rss_task.done() and rss_task.result()
            if memory_exceeded:
                return self._failed_response(
                    request=request,
                    stage="resource_limit",
                    message=f"python sandbox exceeded memory limit ({limits.memory_limit_mb} MB)",
                    exception_type="MemoryError",
                )
            if not line:
                stderr_text = ""
                if process.stderr is not None:
                    raw_stderr = await process.stderr.read()
                    stderr_text = raw_stderr.decode("utf-8", errors="replace").strip()
                if is_cpu_rlimit_exit_code(process.returncode) or (
                    process.returncode is not None and process.returncode < 0
                ):
                    return self._failed_response(
                        request=request,
                        stage="timeout",
                        message="python sandbox exceeded CPU time limit",
                        exception_type="SandboxCpuLimitExceededError",
                        stderr=stderr_text or None,
                    )
                return self._failed_response(
                    request=request,
                    stage="worker_ipc",
                    message="python sandbox worker exited without response",
                    exception_type="PythonSandboxWorkerExited",
                    stderr=stderr_text or None,
                )
            return CodeExecutionResponse.model_validate_json(line.decode("utf-8"))
        except asyncio.CancelledError:
            kill_process_group(pid)
            raise
        except TimeoutError as exc:
            kill_process_group(pid)
            with contextlib.suppress(TimeoutError):
                _ = await asyncio.wait_for(process.wait(), timeout=2.0)
            return self._failed_response(
                request=request,
                stage="timeout",
                message="python sandbox exceeded wall time limit",
                exception_type=type(exc).__name__,
                traceback_text="".join(traceback.format_exception(exc)),
            )
        finally:
            if not rss_task.done():
                _ = rss_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    _ = await rss_task
            kill_process_group(pid)

    async def aclose(self) -> None:
        if self._zygote is not None:
            await self._zygote.close()
            self._zygote = None
        shutil.rmtree(self._runtime_dir, ignore_errors=True)

    def _verify_execution_request(
        self,
        request: CodeExecutionRequest,
    ) -> CodeExecutionResponse | None:
        try:
            verify_execution_context(request.context)
        except Exception as exc:
            return self._failed_response(
                request=request,
                stage="security",
                message=str(exc),
                exception_type=type(exc).__name__,
                traceback_text="".join(traceback.format_exception(exc)),
            )
        return None

    def _verify_validation_request(
        self,
        request: CodeValidationRequest,
    ) -> CodeValidationResponse | None:
        try:
            verify_execution_context(request.context)
        except Exception as exc:
            return self._failed_validation_response(
                request=request,
                stage="security",
                message=str(exc),
                exception_type=type(exc).__name__,
                traceback_text="".join(traceback.format_exception(exc)),
            )
        return None

    def _failed_response(
        self,
        *,
        request: CodeExecutionRequest,
        stage: str,
        message: str,
        exception_type: str,
        traceback_text: str | None = None,
        stdout: str | None = None,
        stderr: str | None = None,
    ) -> CodeExecutionResponse:
        return code_execution_failed_response(
            request,
            service=SERVICE_NAME,
            stage=stage,
            message=message,
            exception_type=exception_type,
            traceback_text=traceback_text,
            stdout=stdout,
            stderr=stderr,
        )

    def _failed_validation_response(
        self,
        *,
        request: CodeValidationRequest,
        stage: str,
        message: str,
        exception_type: str,
        traceback_text: str | None = None,
        stdout: str | None = None,
        stderr: str | None = None,
    ) -> CodeValidationResponse:
        return code_validation_failed_response(
            request,
            service=SERVICE_NAME,
            stage=stage,
            message=message,
            exception_type=exception_type,
            traceback_text=traceback_text,
            stdout=stdout,
            stderr=stderr,
        )

    def _worker_source(self) -> str:
        return textwrap.dedent(
            f"""
            import __future__
            import ast
            import asyncio
            import builtins
            import contextlib
            import ctypes
            import hashlib
            import inspect
            import io
            import json
            import math
            import os
            import resource
            import signal
            import socket
            import ssl
            import sys
            import tempfile
            import traceback
            import tracemalloc
            import types
            import typing
            from urllib.parse import urlparse

            mode = sys.argv[1]
            gateway_url = sys.argv[2]
            sandbox_site = sys.argv[3]
            if sandbox_site:
                sys.path.insert(0, sandbox_site)

            parsed_gateway = urlparse(gateway_url)
            gateway_scheme = (parsed_gateway.scheme or "http").lower()
            gateway_host = parsed_gateway.hostname or "127.0.0.1"
            gateway_port = parsed_gateway.port or (443 if gateway_scheme == "https" else 80)
            gateway_host_header = (
                gateway_host
                if gateway_port in (80, 443)
                else f"{{gateway_host}}:{{gateway_port}}"
            )
            gateway_allowed_ips = set()
            for addr_item in socket.getaddrinfo(gateway_host, gateway_port, 0, socket.SOCK_STREAM):
                gateway_allowed_ips.add(addr_item[4][0])

            capability_call_path = {json.dumps(CAPABILITY_CALL_PATH)}
            base_allowed_import_roots = set({json.dumps(sorted(PYTHON_ALLOWED_IMPORT_ROOTS))})
            forbidden_import_roots = set({json.dumps(sorted(PYTHON_FORBIDDEN_IMPORT_ROOTS))})
            forbidden_builtin_names = set({json.dumps(sorted(PYTHON_FORBIDDEN_BUILTIN_NAMES))})
            forbidden_attr_builtin_names = set({json.dumps(sorted(PYTHON_FORBIDDEN_ATTR_BUILTIN_NAMES))})
            forbidden_dunder_names = set({json.dumps(sorted(PYTHON_FORBIDDEN_DUNDER_NAMES))})
            forbidden_frame_attrs = set({json.dumps(sorted(PYTHON_FORBIDDEN_FRAME_ATTRIBUTES))})
            sandbox_builtin_names = {json.dumps([name for name in PYTHON_SANDBOX_BUILTINS if name != "FlowInterrupt"])}
            installed_sdk_modules = set()
            pathlib_locked = False
            pyyaml_locked = False
            traceback_locked = False
            jinja2_locked = False
            lxml_etree_locked = False
            lxml_html_locked = False
            operator_locked = False
            reportlab_locked = False

            readonly_roots = []
            for candidate_root in (
                sandbox_site,
                sys.prefix,
                sys.base_prefix,
                sys.exec_prefix,
                sys.base_exec_prefix,
                "/usr/share/zoneinfo",
                "/var/db/timezone",
                *sys.path,
            ):
                if candidate_root:
                    resolved_candidate = os.path.realpath(candidate_root)
                    if os.path.exists(resolved_candidate) and resolved_candidate not in readonly_roots:
                        readonly_roots.append(resolved_candidate)
            readonly_exact_files = {{
                "/dev/urandom",
                "/dev/random",
                "/dev/null",
                os.path.realpath("/etc/localtime"),
            }}


            class SandboxPolicyViolation(PermissionError):
                pass


            class CapabilityInterrupt(Exception):
                def __init__(self, payload):
                    self.payload = payload
                    super().__init__("Capability interrupt")


            class FlowInterrupt(Exception):
                def __init__(self, question=None, *, body=None, **kwargs):
                    if body is not None:
                        if question is not None:
                            raise ValueError("FlowInterrupt: pass question or body, not both")
                        if not isinstance(body, dict):
                            raise TypeError("FlowInterrupt.body must be a dict")
                        self.body = dict(body)
                    elif question is not None:
                        if not isinstance(question, str) or not question.strip():
                            raise ValueError("FlowInterrupt.question must be a non-empty string")
                        self.body = {{"kind": "user_message", "question": question.strip()}}
                    else:
                        raise ValueError("FlowInterrupt: question or body is required")
                    self.extra = dict(kwargs)
                    super().__init__(self.body.get("question", "Flow interrupted"))


            class ExecutionStateView(dict):
                def __getattr__(self, name):
                    try:
                        return self[name]
                    except KeyError:
                        raise AttributeError(f"state has no field: {{name}}") from None

                def __setattr__(self, name, value):
                    self[name] = value

                def __delattr__(self, name):
                    try:
                        del self[name]
                    except KeyError:
                        raise AttributeError(f"state has no field: {{name}}") from None


            def _is_under_any(resolved_path, roots):
                for root in roots:
                    if resolved_path == root or resolved_path.startswith(root + os.sep):
                        return True
                return False


            def _path_aliases(path):
                absolute = os.path.abspath(path)
                aliases = [absolute]
                if absolute.startswith("/private/tmp/"):
                    aliases.append("/tmp/" + absolute[len("/private/tmp/"):])
                elif absolute.startswith("/tmp/"):
                    aliases.append("/private/tmp/" + absolute[len("/tmp/"):])
                return aliases


            def _workspace_roots(call_tmp_dir):
                roots = []
                for candidate in (os.path.realpath(call_tmp_dir), os.path.abspath(call_tmp_dir)):
                    for alias in _path_aliases(candidate):
                        if alias not in roots:
                            roots.append(alias)
                return tuple(roots)


            def _in_workspace(path, roots):
                resolved = os.path.realpath(path)
                if _is_under_any(resolved, roots):
                    return True
                if resolved not in ("/tmp", "/private/tmp") and not resolved.startswith(("/tmp/", "/private/tmp/")):
                    return False
                for alias in _path_aliases(resolved):
                    if _is_under_any(alias, roots):
                        return True
                for alias in _path_aliases(os.path.abspath(path)):
                    if _is_under_any(alias, roots):
                        return True
                return False


            def install_filesystem_jail(call_tmp_dir):
                workspace = _workspace_roots(call_tmp_dir)
                read_roots = list(workspace)
                for root in readonly_roots:
                    if root not in read_roots:
                        read_roots.append(root)
                for system_root in ("/usr", "/System", "/Library", "/opt/homebrew", "/lib", "/lib64"):
                    if not os.path.isdir(system_root):
                        continue
                    resolved_root = os.path.realpath(system_root)
                    if resolved_root not in read_roots:
                        read_roots.append(resolved_root)
                if sys.platform == "darwin":
                    _install_darwin_seatbelt(workspace, read_roots)
                    return
                if sys.platform == "linux":
                    _install_linux_landlock(workspace, read_roots)
                    return
                raise SandboxPolicyViolation("filesystem jail is not implemented for " + sys.platform)


            def _seatbelt_path(path):
                if '"' in path or "\\\\" in path or "\\n" in path:
                    raise SandboxPolicyViolation("filesystem jail path cannot be quoted: " + path)
                return path


            def _install_darwin_seatbelt(workspace, read_roots):
                lines = [
                    "(version 1)",
                    "(allow default)",
                    "(deny file-read*)",
                    "(deny file-write*)",
                ]
                for root in workspace:
                    lines.append('(allow file-read* (subpath "' + _seatbelt_path(root) + '"))')
                    lines.append('(allow file-write* (subpath "' + _seatbelt_path(root) + '"))')
                    parent = os.path.dirname(root)
                    if parent not in ("/", "/tmp", "/private", "/private/tmp"):
                        lines.append('(allow file-read-metadata (subpath "' + _seatbelt_path(parent) + '"))')
                for root in read_roots:
                    lines.append('(allow file-read* (subpath "' + _seatbelt_path(root) + '"))')
                for meta in ("/tmp", "/private/tmp"):
                    if os.path.exists(meta):
                        lines.append('(allow file-read-metadata (literal "' + meta + '"))')
                        lines.append('(allow file-read* (literal "' + meta + '"))')
                for exact in (
                    "/dev/null",
                    "/dev/urandom",
                    "/dev/random",
                    "/dev/dtracehelper",
                    "/etc/localtime",
                    "/private/etc/localtime",
                ):
                    lines.append('(allow file-read* (literal "' + exact + '"))')
                profile = "\\n".join(lines).encode("utf-8")
                libsystem = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
                sandbox_init = libsystem.sandbox_init
                sandbox_init.argtypes = [ctypes.c_char_p, ctypes.c_uint64, ctypes.POINTER(ctypes.c_char_p)]
                sandbox_init.restype = ctypes.c_int
                error_buf = ctypes.c_char_p()
                status = sandbox_init(profile, 0, ctypes.byref(error_buf))
                if status != 0:
                    detail = error_buf.value.decode("utf-8", errors="replace") if error_buf.value else os.strerror(ctypes.get_errno())
                    raise SandboxPolicyViolation("darwin filesystem jail failed: " + detail)


            def _install_linux_landlock(workspace, read_roots):
                libc = ctypes.CDLL(None, use_errno=True)
                libc.syscall.restype = ctypes.c_long
                libc.prctl.restype = ctypes.c_int
                execute_bit = 1 << 0
                write_file_bit = 1 << 1
                read_file_bit = 1 << 2
                read_dir_bit = 1 << 3
                remove_dir_bit = 1 << 4
                remove_file_bit = 1 << 5
                make_dir_bit = 1 << 7
                make_reg_bit = 1 << 8
                refer_bit = 1 << 13
                truncate_bit = 1 << 14
                read_access = execute_bit | read_file_bit | read_dir_bit
                abi = libc.syscall(444, None, 0, 1)
                if abi < 0:
                    raise SandboxPolicyViolation(
                        "linux landlock abi probe failed: " + os.strerror(ctypes.get_errno())
                    )
                write_access = (
                    read_access
                    | write_file_bit
                    | remove_dir_bit
                    | remove_file_bit
                    | make_dir_bit
                    | make_reg_bit
                )
                if abi >= 2:
                    write_access |= refer_bit
                if abi >= 3:
                    write_access |= truncate_bit
                handled = write_access | (1 << 6) | (1 << 9) | (1 << 10) | (1 << 11) | (1 << 12)
                if abi >= 5:
                    handled |= 1 << 15

                class RulesetAttr(ctypes.Structure):
                    _fields_ = [("handled_access_fs", ctypes.c_uint64)]

                class PathBeneath(ctypes.Structure):
                    _fields_ = [("allowed_access", ctypes.c_uint64), ("parent_fd", ctypes.c_int32)]

                attr = RulesetAttr(handled)
                ruleset_fd = libc.syscall(444, ctypes.byref(attr), ctypes.sizeof(attr), 0)
                if ruleset_fd < 0:
                    raise SandboxPolicyViolation(
                        "linux landlock_create_ruleset failed: " + os.strerror(ctypes.get_errno())
                    )

                def allow(path, access):
                    open_flags = getattr(os, "O_PATH", os.O_RDONLY) | getattr(os, "O_CLOEXEC", 0)
                    parent_fd = os.open(path, open_flags)
                    rule = PathBeneath(access, parent_fd)
                    added = libc.syscall(445, ruleset_fd, 1, ctypes.byref(rule), 0)
                    os.close(parent_fd)
                    if added != 0:
                        raise SandboxPolicyViolation(
                            "linux landlock_add_rule failed for " + path + ": " + os.strerror(ctypes.get_errno())
                        )

                for root in read_roots:
                    if os.path.isdir(root):
                        allow(root, read_access)
                for root in workspace:
                    if os.path.isdir(root):
                        allow(root, write_access)
                if libc.prctl(38, 1, 0, 0, 0) != 0:
                    raise SandboxPolicyViolation(
                        "linux PR_SET_NO_NEW_PRIVS failed: " + os.strerror(ctypes.get_errno())
                    )
                if libc.syscall(446, ruleset_fd, 0) != 0:
                    raise SandboxPolicyViolation(
                        "linux landlock_restrict_self failed: " + os.strerror(ctypes.get_errno())
                    )
                os.close(ruleset_fd)


            def install_audit_guard(call_tmp_dir):
                workspace = _workspace_roots(call_tmp_dir)
                write_flags = (
                    os.O_WRONLY
                    | os.O_RDWR
                    | os.O_CREAT
                    | os.O_TRUNC
                    | os.O_APPEND
                )
                blocked_events = {{
                    "os.system",
                    "os.exec",
                    "os.posix_spawn",
                    "os.spawn",
                    "os.fork",
                    "os.forkpty",
                    "os.kill",
                    "os.killpg",
                    "subprocess.Popen",
                    "ctypes.dlopen",
                    "ctypes.dlsym",
                    "sys._current_frames",
                    "socket.bind",
                    "socket.sendto",
                    "socket.sendmsg",
                }}

                def _audit_hook(event, args):
                    if not audit_active[0]:
                        return
                    if event == "open":
                        target = args[0] if len(args) > 0 else None
                        open_mode = args[1] if len(args) > 1 else "r"
                        open_flags = args[2] if len(args) > 2 and isinstance(args[2], int) else 0
                        if isinstance(target, int):
                            raise SandboxPolicyViolation(
                                "Opening raw file descriptors is forbidden in code runner"
                            )
                        if isinstance(target, bytes):
                            target = target.decode("utf-8", errors="surrogateescape")
                        elif not isinstance(target, str):
                            target = os.fspath(target)
                        resolved = os.path.realpath(target)
                        is_write = bool(open_flags & write_flags) or (
                            isinstance(open_mode, str)
                            and any(flag in open_mode for flag in ("w", "a", "+", "x"))
                        )
                        if resolved == "/dev/null":
                            return
                        if _in_workspace(target, workspace):
                            return
                        if is_write:
                            raise SandboxPolicyViolation(
                                f"Write access outside ephemeral workspace is forbidden: {{target}}"
                            )
                        if resolved in readonly_exact_files or _is_under_any(resolved, readonly_roots):
                            return
                        raise SandboxPolicyViolation(
                            f"Filesystem read outside sandbox libraries is forbidden: {{target}}"
                        )
                    if event == "socket.getaddrinfo":
                        host = args[0] if len(args) > 0 else None
                        port = args[1] if len(args) > 1 else None
                        if host == gateway_host and int(port or 0) == gateway_port:
                            return
                        raise SandboxPolicyViolation(
                            "Direct DNS resolution is forbidden in code runner; use http.*"
                        )
                    if event == "socket.connect":
                        address = args[1] if len(args) > 1 else None
                        if (
                            isinstance(address, tuple)
                            and len(address) >= 2
                            and address[0] in gateway_allowed_ips
                            and address[1] == gateway_port
                        ):
                            return
                        raise SandboxPolicyViolation(
                            "Direct network socket connection is forbidden in code runner; use http.*"
                        )
                    if event in blocked_events:
                        raise SandboxPolicyViolation(
                            f"System operation is forbidden in code runner: {{event}}"
                        )
                    if event.startswith(("os.remove", "os.unlink", "os.mkdir", "os.rmdir", "os.rename", "os.chmod", "os.chown", "os.symlink", "os.link")):
                        target = args[0] if len(args) > 0 else ""
                        if isinstance(target, bytes):
                            target = target.decode("utf-8", errors="surrogateescape")
                        if not _in_workspace(str(target), workspace):
                            raise SandboxPolicyViolation(
                                f"Filesystem mutation outside ephemeral workspace is forbidden: {{event}}"
                            )

                sys.addaudithook(_audit_hook)


            async def _read_http_body(reader, headers_map):
                transfer_encoding = headers_map.get("transfer-encoding", "").lower()
                if "chunked" in transfer_encoding:
                    chunks = []
                    while True:
                        size_line = await reader.readline()
                        if not size_line:
                            break
                        chunk_size = int(size_line.split(b";", 1)[0].strip(), 16)
                        if chunk_size == 0:
                            await reader.readline()
                            break
                        chunks.append(await reader.readexactly(chunk_size))
                        await reader.readexactly(2)
                    return b"".join(chunks)
                content_length = headers_map.get("content-length")
                if content_length is not None:
                    return await reader.readexactly(int(content_length))
                return await reader.read()


            async def _async_gateway_post(payload_bytes, headers_dict, timeout_seconds):
                ssl_ctx = ssl.create_default_context() if gateway_scheme == "https" else None

                async def _exchange():
                    connect_host = next(iter(gateway_allowed_ips)) if gateway_scheme == "http" else gateway_host
                    async def connect():
                        return await asyncio.open_connection(
                            connect_host,
                            gateway_port,
                            ssl=ssl_ctx,
                            server_hostname=gateway_host if ssl_ctx is not None else None,
                        )

                    # Only connection establishment may be repeated. The outer deadline
                    # covers both attempts. Never replay a POST after a write or read failure.
                    try:
                        reader, writer = await connect()
                    except TimeoutError:
                        reader, writer = await connect()
                    try:
                        request_lines = [
                            f"POST {{capability_call_path}} HTTP/1.1",
                            f"Host: {{gateway_host_header}}",
                            f"Content-Length: {{len(payload_bytes)}}",
                            "Connection: close",
                        ]
                        for h_key, h_val in headers_dict.items():
                            request_lines.append(f"{{h_key}}: {{h_val}}")
                        request_head = ("\\r\\n".join(request_lines) + "\\r\\n\\r\\n").encode("utf-8")
                        writer.write(request_head + payload_bytes)
                        await writer.drain()

                        status_line = await reader.readline()
                        if not status_line:
                            raise RuntimeError("Capability gateway closed connection without status")
                        parts = status_line.decode("iso-8859-1").strip().split(" ", 2)
                        status_code = int(parts[1])
                        resp_headers = {{}}
                        while True:
                            h_line = await reader.readline()
                            if not h_line or h_line in (b"\\r\\n", b"\\n"):
                                break
                            decoded_h = h_line.decode("iso-8859-1").strip()
                            if ":" in decoded_h:
                                k, v = decoded_h.split(":", 1)
                                resp_headers[k.strip().lower()] = v.strip()
                        body_bytes = await _read_http_body(reader, resp_headers)
                        return status_code, body_bytes
                    finally:
                        writer.close()
                        with contextlib.suppress(Exception):
                            await writer.wait_closed()

                return await asyncio.wait_for(_exchange(), timeout=timeout_seconds)


            def manifest_capability_names():
                manifest = current_request.get("capability_manifest") or {{}}
                capabilities = manifest.get("capabilities") or []
                names = set()
                for item in capabilities:
                    if not isinstance(item, dict):
                        continue
                    name = item.get("name")
                    if isinstance(name, str) and name:
                        names.add(name)
                return names


            async def capability(capability_name, **kwargs):
                if capability_name not in manifest_capability_names():
                    raise SandboxPolicyViolation(
                        f"Capability is not declared in manifest: {{capability_name}}"
                    )
                payload = json.dumps({{
                    "context": current_request["context"],
                    "name": capability_name,
                    "args": [],
                    "kwargs": kwargs,
                    "state": current_request["state"],
                }}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                context = current_request["context"]
                headers = {{"Content-Type": "application/json"}}
                if context.get("request_id"):
                    headers["X-Request-Id"] = context["request_id"]
                if context.get("trace_id"):
                    headers["X-Trace-Id"] = context["trace_id"]
                if current_request.get("traceparent"):
                    headers["traceparent"] = current_request["traceparent"]
                capability_timeout = float(current_request.get("wall_time_limit_seconds") or 0)
                if capability_timeout <= 0:
                    raise RuntimeError("Capability call requires positive wall_time_limit_seconds")

                status_code, response_body = await _async_gateway_post(
                    payload,
                    headers,
                    capability_timeout,
                )
                if status_code >= 400:
                    error_body = response_body.decode("utf-8", errors="replace")
                    raise RuntimeError(
                        f"Capability {{capability_name}} failed: {{status_code}} {{error_body}}"
                    )
                decoded = json.loads(response_body.decode("utf-8"))
                platform_effects = decoded.get("platform_effects")
                if platform_effects is not None:
                    if not isinstance(platform_effects, list):
                        raise RuntimeError(
                            f"Capability {{capability_name}} returned invalid platform_effects"
                        )
                    current_request.setdefault("_platform_effects", []).extend(platform_effects)
                returned_state = decoded.get("state")
                if isinstance(returned_state, dict):
                    current_request["state"].clear()
                    current_request["state"].update(returned_state)
                if decoded.get("status") == "interrupt":
                    raise CapabilityInterrupt(decoded)
                return decoded.get("result")


            def sdk_call_factory(capability_name):
                async def sdk_call(**kwargs):
                    return await capability(capability_name, **kwargs)

                return sdk_call


            def sdk_namespace_call_factory(namespace, mapping):
                async def namespace_call(method, **kwargs):
                    if namespace == "tools":
                        if not isinstance(method, str) or not method:
                            raise AttributeError("Tool capability method must be a non-empty string")
                        capability_name = f"tools.{{method}}"
                    else:
                        capability_name = mapping.get(method)
                        if capability_name is None:
                            raise AttributeError(f"Unknown capability method: {{namespace}}.{{method}}")
                    return await capability(capability_name, **kwargs)

                return namespace_call


            def build_capability_namespace(namespace, mapping):
                attributes = {{
                    "call": sdk_namespace_call_factory(namespace, dict(mapping)),
                }}
                for method, capability_name in mapping.items():
                    if method == "call":
                        raise SandboxPolicyViolation(
                            f"Capability SDK method name is reserved: {{namespace}}.{{method}}"
                        )
                    attributes[method] = sdk_call_factory(capability_name)
                return types.SimpleNamespace(**attributes)


            def is_allowed_import(name, extra_roots):
                if not name:
                    return False
                if name.split(".", 1)[0] in forbidden_import_roots:
                    return False
                if name in forbidden_import_roots:
                    return False
                allowed = base_allowed_import_roots | extra_roots
                parts = name.split(".")
                for index in range(len(parts), 0, -1):
                    prefix = ".".join(parts[:index])
                    if prefix in allowed:
                        return True
                    if prefix in forbidden_import_roots:
                        return False
                return False


            def lock_pathlib(module):
                global pathlib_locked
                if pathlib_locked:
                    return module
                PathCls = module.Path

                def blocked(self, *args, **kwargs):
                    raise PermissionError("pathlib filesystem access is not allowed; use files.*")

                for method_name in (
                    "read_text", "read_bytes", "write_text", "write_bytes", "open",
                    "unlink", "mkdir", "rmdir", "iterdir", "glob", "rglob", "stat",
                    "exists", "is_file", "is_dir", "touch", "rename", "replace",
                    "chmod", "absolute", "resolve", "cwd", "home",
                ):
                    setattr(PathCls, method_name, blocked)
                pathlib_locked = True
                return module


            def lock_pyyaml(module):
                global pyyaml_locked
                if pyyaml_locked:
                    return module
                safe_loader = module.SafeLoader
                orig_load = module.load
                orig_load_all = module.load_all

                def blocked_unsafe(*args, **kwargs):
                    raise SandboxPolicyViolation(
                        "yaml unsafe loaders are not allowed in code runner; use yaml.safe_load"
                    )

                def safe_default_load(stream, Loader=None):
                    effective = safe_loader if Loader is None else Loader
                    if not (isinstance(effective, type) and issubclass(effective, safe_loader)):
                        raise SandboxPolicyViolation(
                            "yaml.load requires SafeLoader in code runner; use yaml.safe_load"
                        )
                    return orig_load(stream, Loader=effective)

                def safe_default_load_all(stream, Loader=None):
                    effective = safe_loader if Loader is None else Loader
                    if not (isinstance(effective, type) and issubclass(effective, safe_loader)):
                        raise SandboxPolicyViolation(
                            "yaml.load_all requires SafeLoader in code runner; use yaml.safe_load_all"
                        )
                    return orig_load_all(stream, Loader=effective)

                module.unsafe_load = blocked_unsafe
                module.unsafe_load_all = blocked_unsafe
                module.full_load = safe_default_load
                module.full_load_all = safe_default_load_all
                module.load = safe_default_load
                module.load_all = safe_default_load_all
                module.UnsafeLoader = safe_loader
                pyyaml_locked = True
                return module


            def lock_traceback(module):
                global traceback_locked
                if traceback_locked:
                    return module

                def blocked_walk_stack(*args, **kwargs):
                    raise SandboxPolicyViolation("traceback.walk_stack is not allowed in code runner")

                module.walk_stack = blocked_walk_stack
                traceback_locked = True
                return module


            def _reject_attr_name(name):
                if not isinstance(name, str):
                    return
                for part in name.split("."):
                    if (
                        part in forbidden_dunder_names
                        or part in forbidden_frame_attrs
                        or part in forbidden_attr_builtin_names
                    ):
                        raise SandboxPolicyViolation(
                            f"attribute is not allowed in code runner: {{part}}"
                        )


            def guarded_getattr(obj, name, *default):
                _reject_attr_name(name)
                return builtins.getattr(obj, name, *default)


            def guarded_hasattr(obj, name):
                _reject_attr_name(name)
                return builtins.hasattr(obj, name)


            def guarded_setattr(obj, name, value):
                _reject_attr_name(name)
                builtins.setattr(obj, name, value)


            def guarded_delattr(obj, name):
                _reject_attr_name(name)
                builtins.delattr(obj, name)


            def lock_jinja2(module):
                global jinja2_locked
                if jinja2_locked:
                    return module
                sandbox_mod = sys.modules.get("jinja2.sandbox")
                if sandbox_mod is None:
                    sandbox_mod = builtins.__import__(
                        "jinja2.sandbox",
                        fromlist=["SandboxedEnvironment"],
                    )
                sandbox_cls = sandbox_mod.SandboxedEnvironment

                def sandboxed_template(source, **kwargs):
                    return sandbox_cls(**kwargs).from_string(source)

                module.Template = sandboxed_template
                module.Environment = sandbox_cls
                environment_mod = sys.modules.get("jinja2.environment")
                if environment_mod is not None:
                    environment_mod.Environment = sandbox_cls
                    environment_mod.Template = sandboxed_template
                jinja2_locked = True
                return module


            def lock_lxml(module):
                global lxml_etree_locked, lxml_html_locked
                etree = sys.modules.get("lxml.etree")
                if etree is not None and not lxml_etree_locked:
                    class _BlockedResolver(etree.Resolver):
                        def resolve(self, url, pubid, context):
                            raise SandboxPolicyViolation(
                                "External XML/HTML entity and URI resolution is not allowed in code runner"
                            )

                    def _reject_parser_options(kwargs):
                        if kwargs.get("resolve_entities") is True:
                            raise SandboxPolicyViolation(
                                "lxml resolve_entities=True is not allowed in code runner"
                            )
                        if kwargs.get("load_dtd") is True or kwargs.get("dtd_validation") is True:
                            raise SandboxPolicyViolation(
                                "lxml DTD loading is not allowed in code runner"
                            )
                        if kwargs.get("no_network") is False:
                            raise SandboxPolicyViolation(
                                "lxml network access is not allowed in code runner"
                            )
                        if kwargs.get("huge_tree") is True:
                            raise SandboxPolicyViolation(
                                "lxml huge_tree is not allowed in code runner"
                            )

                    orig_xml_parser = etree.XMLParser
                    orig_html_parser = etree.HTMLParser

                    class SafeXMLParser(orig_xml_parser):
                        def __init__(self, *args, **kwargs):
                            _reject_parser_options(kwargs)
                            kwargs["resolve_entities"] = False
                            kwargs["no_network"] = True
                            kwargs["load_dtd"] = False
                            kwargs["dtd_validation"] = False
                            super().__init__(*args, **kwargs)
                            self.resolvers.add(_BlockedResolver())

                    class SafeHTMLParser(orig_html_parser):
                        def __init__(self, *args, **kwargs):
                            _reject_parser_options(kwargs)
                            kwargs["no_network"] = True
                            super().__init__(*args, **kwargs)
                            self.resolvers.add(_BlockedResolver())

                    safe_xml_parser = SafeXMLParser
                    safe_html_parser = SafeHTMLParser

                    def _open_source(source):
                        if hasattr(source, "read"):
                            return source
                        return builtins.open(source, "rb")

                    orig_parse = etree.parse
                    orig_iterparse = etree.iterparse

                    def safe_parse(source, parser=None, base_url=None):
                        if base_url is not None:
                            raise SandboxPolicyViolation(
                                "lxml base_url is not allowed in code runner"
                            )
                        if parser is None:
                            parser = safe_xml_parser()
                        return orig_parse(_open_source(source), parser=parser)

                    def safe_iterparse(source, *args, **kwargs):
                        return orig_iterparse(_open_source(source), *args, **kwargs)

                    def blocked_xslt(*args, **kwargs):
                        raise SandboxPolicyViolation("lxml XSLT is not allowed in code runner")

                    def blocked_xinclude(*args, **kwargs):
                        raise SandboxPolicyViolation("lxml XInclude is not allowed in code runner")

                    etree.XMLParser = safe_xml_parser
                    etree.HTMLParser = safe_html_parser
                    etree.parse = safe_parse
                    etree.iterparse = safe_iterparse
                    etree.XInclude = blocked_xinclude
                    etree.XSLT = blocked_xslt
                    lxml_etree_locked = True

                html_mod = sys.modules.get("lxml.html")
                if html_mod is not None and not lxml_html_locked and hasattr(html_mod, "parse"):
                    orig_html_parse = html_mod.parse

                    def safe_html_parse(filename_or_url, parser=None, base_url=None, **kwargs):
                        if base_url is not None:
                            raise SandboxPolicyViolation(
                                "lxml base_url is not allowed in code runner"
                            )
                        if hasattr(filename_or_url, "read"):
                            opened = filename_or_url
                        else:
                            opened = builtins.open(filename_or_url, "rb")
                        return orig_html_parse(opened, parser=parser, **kwargs)

                    html_mod.parse = safe_html_parse
                    lxml_html_locked = True
                return module


            def lock_operator(module):
                global operator_locked
                if operator_locked:
                    return module
                orig_attrgetter = module.attrgetter
                orig_methodcaller = module.methodcaller

                def safe_attrgetter(*attrs):
                    for attr in attrs:
                        _reject_attr_name(attr)
                    return orig_attrgetter(*attrs)

                def safe_methodcaller(name, *args, **kwargs):
                    _reject_attr_name(name)
                    return orig_methodcaller(name, *args, **kwargs)

                module.attrgetter = safe_attrgetter
                module.methodcaller = safe_methodcaller
                operator_locked = True
                return module


            def lock_reportlab(module):
                global reportlab_locked
                if reportlab_locked:
                    return module
                config_mod = sys.modules.get("reportlab.rl_config")
                if config_mod is None:
                    config_mod = builtins.__import__("reportlab.rl_config", fromlist=["trustedSchemes"])
                config_mod.trustedSchemes = []
                config_mod.trustedHosts = []
                reportlab_locked = True
                return module


            def install_sdk_modules(namespaces):
                for name in list(installed_sdk_modules):
                    sys.modules.pop(name, None)
                installed_sdk_modules.clear()
                modules = {{}}
                for name, obj in namespaces.items():
                    module = types.ModuleType(name)
                    for attr, value in vars(obj).items():
                        setattr(module, attr, value)
                    modules[name] = module
                    if name in sys.stdlib_module_names:
                        continue
                    sys.modules[name] = module
                    installed_sdk_modules.add(name)
                return modules


            def sdk_namespace_names(request):
                manifest = request.get("capability_manifest") or {{}}
                capabilities = manifest.get("capabilities") or []
                names = set()
                for item in capabilities:
                    if not isinstance(item, dict):
                        continue
                    name = item.get("name")
                    if not isinstance(name, str) or "." not in name:
                        continue
                    namespace = item.get("sdk_namespace")
                    if not isinstance(namespace, str) or not namespace:
                        namespace = name.split(".", 1)[0]
                    names.add(namespace)
                return names


            def build_sdk_namespaces_from(request):
                manifest = request.get("capability_manifest") or {{}}
                capabilities = manifest.get("capabilities") or []
                namespace_maps = {{}}
                for item in capabilities:
                    if not isinstance(item, dict):
                        continue
                    name = item.get("name")
                    if not isinstance(name, str) or "." not in name:
                        continue
                    namespace = item.get("sdk_namespace")
                    method = item.get("sdk_method")
                    if not isinstance(namespace, str) or not namespace:
                        namespace = name.split(".", 1)[0]
                    if not isinstance(method, str) or not method:
                        method = name.split(".", 1)[1]
                    namespace_maps.setdefault(namespace, {{}})[method] = name
                return {{
                    namespace: build_capability_namespace(namespace, mapping)
                    for namespace, mapping in namespace_maps.items()
                }}


            def build_namespace():
                sdk_modules = install_sdk_modules(build_sdk_namespaces_from(current_request))
                extra_roots = set(installed_sdk_modules)

                def safe_import(name, globals=None, locals=None, fromlist=(), level=0):
                    if level != 0:
                        raise ImportError("relative imports are not allowed in code runner")
                    if not is_allowed_import(name, extra_roots):
                        raise ImportError(f"import is not allowed in code runner: {{name}}")
                    root = name.split(".", 1)[0]
                    if name in installed_sdk_modules:
                        return sys.modules[name]
                    if root in installed_sdk_modules:
                        return sys.modules[root]
                    module = builtins.__import__(name, globals, locals, fromlist, level)
                    if name == "pathlib" or name.startswith("pathlib."):
                        lock_pathlib(sys.modules["pathlib"])
                    if name == "yaml" or name.startswith("yaml."):
                        lock_pyyaml(sys.modules["yaml"])
                    if name == "traceback" or name.startswith("traceback."):
                        lock_traceback(sys.modules["traceback"])
                    if name == "jinja2" or name.startswith("jinja2."):
                        lock_jinja2(sys.modules["jinja2"])
                    if name == "lxml" or name.startswith("lxml."):
                        lock_lxml(sys.modules["lxml"])
                    if name == "operator" or name.startswith("operator."):
                        lock_operator(sys.modules["operator"])
                    if name == "reportlab" or name.startswith("reportlab."):
                        lock_reportlab(sys.modules["reportlab"])
                    return module

                safe_builtins = {{name: getattr(builtins, name) for name in sandbox_builtin_names}}
                safe_builtins["__import__"] = safe_import
                safe_builtins["__build_class__"] = __build_class__
                safe_builtins["getattr"] = guarded_getattr
                safe_builtins["hasattr"] = guarded_hasattr
                safe_builtins["setattr"] = guarded_setattr
                safe_builtins["delattr"] = guarded_delattr
                namespace = {{
                    "__builtins__": safe_builtins,
                    "__name__": "__sandbox__",
                    "Any": typing.Any,
                    "Callable": typing.Callable,
                    "Dict": typing.Dict,
                    "List": typing.List,
                    "Literal": typing.Literal,
                    "Number": int | float,
                    "Optional": typing.Optional,
                    "Sequence": typing.Sequence,
                    "Set": typing.Set,
                    "Tuple": typing.Tuple,
                    "Union": typing.Union,
                    "FlowInterrupt": FlowInterrupt,
                    "ast": ast,
                    "capability": capability,
                    "json": json,
                    "math": math,
                    "typing": typing,
                }}
                namespace.update(sdk_modules)
                return namespace


            def infer_entrypoint(tree):
                for node in tree.body:
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        return node.name
                return None


            def validate_sandbox_source(tree):
                extra_roots = sdk_namespace_names(current_request)
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            if not is_allowed_import(alias.name, extra_roots):
                                raise SandboxPolicyViolation(
                                    f"import is not allowed in code runner: {{alias.name}}"
                                )
                    elif isinstance(node, ast.ImportFrom):
                        if node.level != 0:
                            raise SandboxPolicyViolation("relative imports are not allowed in code runner")
                        module = node.module or ""
                        if not is_allowed_import(module, extra_roots):
                            raise SandboxPolicyViolation(
                                f"import is not allowed in code runner: {{module}}"
                            )
                    elif isinstance(node, ast.Name):
                        if node.id in forbidden_builtin_names:
                            raise SandboxPolicyViolation(
                                f"builtin is not allowed in code runner: {{node.id}}"
                            )
                        if node.id in forbidden_dunder_names:
                            raise SandboxPolicyViolation(
                                f"dunder name is not allowed in code runner: {{node.id}}"
                            )
                    elif isinstance(node, ast.Attribute):
                        if node.attr in forbidden_attr_builtin_names:
                            raise SandboxPolicyViolation(
                                f"attribute is not allowed in code runner: {{node.attr}}"
                            )
                        if node.attr in forbidden_dunder_names or node.attr in forbidden_frame_attrs:
                            raise SandboxPolicyViolation(
                                f"attribute is not allowed in code runner: {{node.attr}}"
                            )


            def call_entrypoint(entrypoint, args, state):
                if current_request.get("kind") != "tool":
                    return entrypoint(args, state)
                signature = inspect.signature(entrypoint)
                parameters = [
                    param
                    for param in signature.parameters.values()
                    if param.kind in (
                        inspect.Parameter.POSITIONAL_ONLY,
                        inspect.Parameter.POSITIONAL_OR_KEYWORD,
                        inspect.Parameter.KEYWORD_ONLY,
                    )
                ]
                if len(parameters) >= 2 and parameters[0].name in ("args", "arguments") and parameters[1].name == "state":
                    return entrypoint(args, state)
                kwargs = dict(args)
                if "state" in signature.parameters:
                    kwargs["state"] = state
                return entrypoint(**kwargs)


            def _apply_child_rlimits(limits_dict):
                cpu_limit = max(1, int(limits_dict.get("cpu_time_limit_seconds") or 15))
                fs_mb = max(1, int(limits_dict.get("filesystem_limit_mb") or 64))
                mem_mb = max(64, int(limits_dict.get("memory_limit_mb") or 512))
                for kind, soft, hard in (
                    (resource.RLIMIT_CPU, cpu_limit, cpu_limit + 1),
                    (resource.RLIMIT_FSIZE, fs_mb * 1024 * 1024, fs_mb * 1024 * 1024),
                    (resource.RLIMIT_CORE, 0, 0),
                    (resource.RLIMIT_NOFILE, 256, 256),
                ):
                    with contextlib.suppress(OSError, ValueError):
                        _s, cur_hard = resource.getrlimit(kind)
                        eff_hard = hard if cur_hard == resource.RLIM_INFINITY else min(hard, cur_hard)
                        resource.setrlimit(kind, (min(soft, eff_hard), eff_hard))
                if sys.platform == "linux":
                    vm_bytes = 0
                    with contextlib.suppress(OSError, ValueError):
                        with open("/proc/self/status", "r", encoding="utf-8") as status_f:
                            for line in status_f:
                                if line.startswith("VmSize:"):
                                    vm_bytes = int(line.split()[1]) * 1024
                                    break
                    mem_bytes = mem_mb * 1024 * 1024
                    as_limit = vm_bytes + mem_bytes
                    for kind, val in ((resource.RLIMIT_DATA, mem_bytes), (resource.RLIMIT_AS, as_limit)):
                        with contextlib.suppress(OSError, ValueError):
                            _s, cur_hard = resource.getrlimit(kind)
                            eff = val if cur_hard == resource.RLIM_INFINITY else min(val, cur_hard)
                            resource.setrlimit(kind, (eff, eff))


            async def execute_one(raw_line, call_tmp_dir):
                global current_request
                stage = "bootstrap"
                stdout_buffer = io.StringIO()
                stderr_buffer = io.StringIO()
                real_stdout = sys.stdout
                real_stderr = sys.stderr
                try:
                    current_request = json.loads(raw_line)
                    effective_tmp = str(current_request.pop("_call_tmp_dir", call_tmp_dir))
                    tempfile.tempdir = effective_tmp
                    os.chdir(effective_tmp)
                    sandbox_cfg = current_request.get("sandbox") or {{}}
                    limits_cfg = sandbox_cfg.get("limits") or {{}}
                    mem_limit_mb = max(64, int(limits_cfg.get("memory_limit_mb") or 512))
                    mem_limit_bytes = mem_limit_mb * 1024 * 1024
                    _apply_child_rlimits(limits_cfg)

                    current_request["_platform_effects"] = []
                    state = ExecutionStateView(current_request["state"])
                    current_request["state"] = state
                    args = dict(current_request["args"])

                    stage = "compile"
                    source = current_request["code"]
                    tree = ast.parse(source)
                    validate_sandbox_source(tree)
                    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()[:16]
                    compiled = compile(
                        source,
                        f"<sandbox:{{digest}}>",
                        "exec",
                        flags=__future__.annotations.compiler_flag,
                        dont_inherit=True,
                    )

                    namespace = build_namespace()
                    namespace["variables"] = state.get("variables", {{}})
                    lock_traceback(traceback)
                    install_audit_guard(effective_tmp)
                    install_filesystem_jail(effective_tmp)
                    tracemalloc.start(1)
                    audit_active[0] = True
                    sys.stdout = stdout_buffer
                    sys.stderr = stderr_buffer
                    stage = "load"
                    exec(compiled, namespace)
                    entrypoint_name = current_request.get("entrypoint") or infer_entrypoint(tree)
                    if not entrypoint_name:
                        raise RuntimeError("Entrypoint function not found: declare at least one function")
                    entrypoint = namespace.get(entrypoint_name)
                    if not callable(entrypoint):
                        raise RuntimeError(f"Entrypoint not found: {{entrypoint_name}}")

                    stage = "user"
                    result = call_entrypoint(entrypoint, args, state)
                    if inspect.isawaitable(result):
                        result = await result
                    _cur_mem, peak_mem = tracemalloc.get_traced_memory()
                    if peak_mem > mem_limit_bytes:
                        raise MemoryError(
                            f"python sandbox exceeded memory limit ({{mem_limit_mb}} MB)"
                        )
                    state_returned = result is state
                    response_payload = {{
                        "status": "completed",
                        "result": None if state_returned else result,
                        "state": state,
                        "state_returned": state_returned,
                        "logs": [],
                        "platform_effects": current_request["_platform_effects"],
                    }}
                except CapabilityInterrupt as interrupt:
                    payload = interrupt.payload
                    response_payload = {{
                        "status": "interrupted",
                        "result": payload.get("result"),
                        "state": current_request.get("state", {{}}),
                        "interrupt": payload.get("interrupt"),
                        "logs": [],
                        "platform_effects": current_request.get("_platform_effects", []),
                    }}
                except FlowInterrupt as interrupt:
                    response_payload = {{
                        "status": "interrupted",
                        "result": None,
                        "state": current_request.get("state", {{}}),
                        "interrupt": {{
                            "kind": str(interrupt.body.get("kind", "user_message")),
                            "body": interrupt.body,
                        }},
                        "logs": [],
                        "platform_effects": current_request.get("_platform_effects", []),
                    }}
                except MemoryError as exc:
                    context = current_request.get("context", {{}}) if isinstance(current_request, dict) else {{}}
                    response_payload = {{
                        "status": "failed",
                        "result": None,
                        "state": current_request.get("state", {{}}) if isinstance(current_request, dict) else {{}},
                        "error": {{
                            "language": "python",
                            "service": {json.dumps(SERVICE_NAME)},
                            "stage": "resource_limit",
                            "message": str(exc) or "python sandbox exceeded memory limit",
                            "exception_type": "MemoryError",
                            "traceback": "".join(traceback.format_exception(exc)),
                            "request_id": context.get("request_id"),
                            "trace_id": context.get("trace_id"),
                        }},
                        "logs": [],
                        "platform_effects": current_request.get("_platform_effects", []),
                    }}
                except BaseException as exc:
                    context = current_request.get("context", {{}}) if isinstance(current_request, dict) else {{}}
                    response_payload = {{
                        "status": "failed",
                        "result": None,
                        "state": current_request.get("state", {{}}) if isinstance(current_request, dict) else {{}},
                        "error": {{
                            "language": current_request.get("language", "python") if isinstance(current_request, dict) else "python",
                            "service": {json.dumps(SERVICE_NAME)},
                            "stage": stage,
                            "message": str(exc),
                            "exception_type": type(exc).__name__,
                            "traceback": "".join(traceback.format_exception(exc)),
                            "request_id": context.get("request_id"),
                            "trace_id": context.get("trace_id"),
                        }},
                        "logs": [],
                        "platform_effects": current_request.get("_platform_effects", []),
                    }}
                finally:
                    audit_active[0] = False
                    if tracemalloc.is_tracing():
                        tracemalloc.stop()
                    sys.stdout = real_stdout
                    sys.stderr = real_stderr

                logs = response_payload.setdefault("logs", [])
                captured_stdout = stdout_buffer.getvalue().strip()
                captured_stderr = stderr_buffer.getvalue().strip()
                if captured_stdout:
                    logs.append({{"level": "info", "message": captured_stdout, "fields": {{"stream": "stdout"}}}})
                if captured_stderr:
                    logs.append({{"level": "warning", "message": captured_stderr, "fields": {{"stream": "stderr"}}}})
                return json.dumps(response_payload, ensure_ascii=False, separators=(",", ":"))


            def _preload_zygote_libraries():
                for mod_name in (
                    "pydantic",
                    "jinja2",
                    "yaml",
                    "rapidfuzz",
                    "bs4",
                    "defusedxml",
                    "lxml.etree",
                    "jinja2",
                    "reportlab.rl_config",
                    "pypdf",
                    "jwt",
                    "dateutil.parser",
                    "phonenumbers",
                    "PIL.Image",
                    "numpy",
                    "pandas",
                ):
                    mod = builtins.__import__(mod_name)
                    if mod_name == "yaml":
                        lock_pyyaml(mod)
                    if mod_name == "jinja2":
                        lock_jinja2(mod)
                    if mod_name == "lxml.etree":
                        lock_lxml(sys.modules["lxml"])
                    if mod_name == "reportlab.rl_config":
                        lock_reportlab(sys.modules["reportlab"])


            def _linux_self_rss_bytes():
                with contextlib.suppress(OSError, ValueError):
                    with open("/proc/self/statm", "r", encoding="ascii") as statm_f:
                        parts = statm_f.read().split()
                        if len(parts) >= 2:
                            return int(parts[1]) * os.sysconf("SC_PAGE_SIZE")
                return 0


            def run_zygote(socket_path):
                _preload_zygote_libraries()
                baseline_rss = _linux_self_rss_bytes()
                signal.signal(signal.SIGCHLD, signal.SIG_IGN)
                server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                server.bind(socket_path)
                server.listen(128)
                sys.stdout.write("ZYGOTE_READY\\n")
                sys.stdout.flush()
                while True:
                    conn, _ = server.accept()
                    pid = os.fork()
                    if pid == 0:
                        server.close()
                        try:
                            with contextlib.suppress(OSError):
                                os.setpgid(0, 0)
                            conn_reader = conn.makefile("rb")
                            raw_req = conn_reader.readline()
                            header = f"{{os.getpid()}}:{{baseline_rss}}\\n".encode("ascii")
                            conn.sendall(header)
                            if raw_req:
                                resp = asyncio.run(execute_one(raw_req.decode("utf-8"), "/tmp"))
                                conn.sendall(resp.encode("utf-8") + b"\\n")
                            conn_reader.close()
                            conn.close()
                        finally:
                            os._exit(0)
                    else:
                        conn.close()


            def run_oneshot(call_tmp_dir):
                raw_line = sys.stdin.readline()
                if not raw_line:
                    return
                response = asyncio.run(execute_one(raw_line, call_tmp_dir))
                sys.stdout.write(response + "\\n")
                sys.stdout.flush()


            current_request = {{}}
            audit_active = [False]

            if __name__ == "__main__":
                if mode == "zygote":
                    run_zygote(sys.argv[4])
                else:
                    run_oneshot(sys.argv[4])
            """
        ).strip()
