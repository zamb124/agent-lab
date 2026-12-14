"""Go sandbox executor по контракту CodeExecutionRequest."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import re
import tempfile
import textwrap
import traceback
from pathlib import Path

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
from core.capabilities.runner_pool import (
    sandbox_exec_build_timeout_seconds,
    sandbox_exec_max_concurrent,
    sandbox_exec_pool_size,
    sandbox_exec_queue_wait_timeout_seconds,
)
from core.capabilities.runtime_executables import (
    resolve_runtime_executable,
    runtime_executable_required_message,
)
from core.capabilities.sandbox_libraries import GO_FORBIDDEN_IMPORTS, is_allowed_go_import
from core.capabilities.sandbox_os import (
    build_rlimit_preexec,
    is_cpu_rlimit_exit_code,
    kill_process_group,
    monitor_process_rss,
)
from core.config.models import ServerConfig
from core.tracing.operation_span import traced_operation
from core.utils.background import run_with_log_context
from core.utils.process_env import sandbox_process_env

CAPABILITY_CALL_PATH = "/sandbox/api/v1/capabilities/call"
RESPONSE_PREFIX = "__SANDBOX_RESPONSE__"
SERVICE_NAME = "sandbox"
FORBIDDEN_GO_IMPORTS: frozenset[str] = GO_FORBIDDEN_IMPORTS


class GoSandboxExecutor:
    """Исполняет Go user code через cached build artifact."""

    def __init__(self, server: ServerConfig) -> None:
        self._server: ServerConfig = server
        self._artifact_root: Path = Path(tempfile.mkdtemp(prefix="code-runner-go-artifacts-"))
        self._build_locks: dict[str, asyncio.Lock] = {}
        self._build_locks_guard: asyncio.Lock = asyncio.Lock()
        self._compile_slots: asyncio.Semaphore | None = None
        self._compile_slots_guard: asyncio.Lock = asyncio.Lock()
        self._execution_slots: asyncio.Semaphore | None = None
        self._execution_slots_guard: asyncio.Lock = asyncio.Lock()

    async def execute(self, request: CodeExecutionRequest) -> CodeExecutionResponse:
        security_error = self._verify_execution_request(request)
        if security_error is not None:
            return security_error
        if request.language != "go":
            return self._failed_response(
                request=request,
                stage="validation",
                message=f"code-runner-go cannot execute language={request.language}",
                exception_type="UnsupportedLanguageError",
            )

        entrypoint = request.entrypoint.strip() if isinstance(request.entrypoint, str) and request.entrypoint.strip() else self._infer_entrypoint(request.code)
        if entrypoint is None:
            return self._failed_response(
                request=request,
                stage="validation",
                message="Entrypoint function not found: declare at least one function",
                exception_type="EntrypointNotFoundError",
            )
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", entrypoint) is None:
            return self._failed_response(
                request=request,
                stage="validation",
                message=f"invalid Go entrypoint name: {entrypoint!r}",
                exception_type="InvalidEntrypointError",
            )

        go_bin = resolve_runtime_executable("go")
        if go_bin is None:
            return self._failed_response(
                request=request,
                stage="runtime",
                message=runtime_executable_required_message("go"),
                exception_type="MissingRuntimeExecutableError",
            )

        gateway_url = self._server.get_service_url("sandbox").rstrip("/")
        async with traced_operation(
            "sandbox.go.execute",
            event_type="sandbox.exec.execute",
            operation_category="code_execution",
            extra_attributes={
                "platform.sandbox_exec.language": request.language,
                "platform.sandbox_exec.kind": request.kind,
                "platform.sandbox_exec.entrypoint": entrypoint,
                "platform.sandbox_exec.runtime": "build_artifact_cache",
                "platform.sandbox_exec.sandbox_profile": request.sandbox.profile,
                "platform.sandbox_exec.sandbox_memory_limit_mb": request.sandbox.limits.memory_limit_mb,
                "platform.sandbox_exec.sandbox_network": request.sandbox.network.mode,
            },
        ):
            try:
                await self._acquire_execution_slot()
            except TimeoutError as exc:
                return self._failed_response(
                    request=request,
                    stage="overload",
                    message=str(exc),
                    exception_type=type(exc).__name__,
                )
            try:
                artifact_key = self._artifact_key(request, entrypoint)
                artifact_path = self._artifact_root / artifact_key
                binary_path = artifact_path / "sandbox"
                try:
                    self._validate_user_source(request.code)
                    await self._ensure_artifact(
                        request=request,
                        go_bin=go_bin,
                        entrypoint=entrypoint,
                        artifact_path=artifact_path,
                        binary_path=binary_path,
                    )
                except Exception as exc:
                    return self._failed_response(
                        request=request,
                        stage="compile",
                        message=str(exc),
                        exception_type=type(exc).__name__,
                        traceback_text="".join(traceback.format_exception(exc)),
                    )
                with tempfile.TemporaryDirectory(prefix="code-runner-go-call-") as call_dir_name:
                    call_dir = Path(call_dir_name)
                    request_path = call_dir / "request.json"
                    _ = request_path.write_text(
                        self._request_payload_json(request),
                        encoding="utf-8",
                    )
                    completed = await self._run_go(
                        request=request,
                        binary_path=binary_path,
                        request_path=request_path,
                        gateway_url=gateway_url,
                        call_dir=call_dir,
                    )
            finally:
                self._release_execution_slot()
        return completed

    async def validate(self, request: CodeValidationRequest) -> CodeValidationResponse:
        security_error = self._verify_validation_request(request)
        if security_error is not None:
            return security_error
        if request.language != "go":
            return self._failed_validation_response(
                request=request,
                stage="validation",
                message=f"code-runner-go cannot validate language={request.language}",
                exception_type="UnsupportedLanguageError",
            )

        entrypoint = request.entrypoint.strip() if isinstance(request.entrypoint, str) and request.entrypoint.strip() else self._infer_entrypoint(request.code)
        if entrypoint is None:
            return self._failed_validation_response(
                request=request,
                stage="validation",
                message="Entrypoint function not found: declare at least one function",
                exception_type="EntrypointNotFoundError",
            )
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", entrypoint) is None:
            return self._failed_validation_response(
                request=request,
                stage="validation",
                message=f"invalid Go entrypoint name: {entrypoint!r}",
                exception_type="InvalidEntrypointError",
            )

        go_bin = resolve_runtime_executable("go")
        if go_bin is None:
            return self._failed_validation_response(
                request=request,
                stage="runtime",
                message=runtime_executable_required_message("go"),
                exception_type="MissingRuntimeExecutableError",
            )

        async with traced_operation(
            "sandbox.go.validate",
            event_type="sandbox.exec.validate",
            operation_category="code_execution",
            extra_attributes={
                "platform.sandbox_exec.language": request.language,
                "platform.sandbox_exec.kind": request.kind,
                "platform.sandbox_exec.entrypoint": entrypoint,
                "platform.sandbox_exec.runtime": "build_artifact_cache",
                "platform.sandbox_exec.sandbox_profile": request.sandbox.profile,
                "platform.sandbox_exec.sandbox_memory_limit_mb": request.sandbox.limits.memory_limit_mb,
                "platform.sandbox_exec.sandbox_network": request.sandbox.network.mode,
            },
        ):
            artifact_key = self._artifact_key(request, entrypoint)
            artifact_path = self._artifact_root / artifact_key
            binary_path = artifact_path / "sandbox"
            try:
                self._validate_user_source(request.code)
                await self._ensure_artifact(
                    request=request,
                    go_bin=go_bin,
                    entrypoint=entrypoint,
                    artifact_path=artifact_path,
                    binary_path=binary_path,
                )
            except Exception as exc:
                return self._failed_validation_response(
                    request=request,
                    stage="compile",
                    message=str(exc),
                    exception_type=type(exc).__name__,
                    traceback_text="".join(traceback.format_exception(exc)),
                )
        return CodeValidationResponse(valid=True)

    def _artifact_key(self, request: CodeExecutionRequest | CodeValidationRequest, entrypoint: str) -> str:
        payload = {
            "language": request.language,
            "code": request.code,
            "entrypoint": entrypoint,
            "capability_manifest": request.capability_manifest.model_dump(mode="json"),
            "runtime_source": self._runtime_source(),
            "main_source": self._main_source(),
            "entrypoint_source": self._entrypoint_source(entrypoint),
            "sdk_source": self._sdk_source(request),
            "user_source": self._user_go_source(request.code),
        }
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def _validate_user_source(self, code: str) -> None:
        for package in self._go_imports(code):
            if not is_allowed_go_import(package):
                raise PermissionError(f"go import is not allowed in code runner: {package}")

    def _go_imports(self, code: str) -> list[str]:
        """Все import-спеки, включая `.`, алиасы и блоки. Строки и комментарии не считаются."""
        imports: list[str] = []
        index = 0
        length = len(code)
        while index < length:
            index = self._skip_go_non_code(code, index)
            if index >= length:
                break
            if self._go_keyword_at(code, index, "import"):
                index += len("import")
                index = self._skip_go_trivia(code, index)
                if index < length and code[index] == "(":
                    index += 1
                    while index < length:
                        index = self._skip_go_trivia(code, index)
                        if index < length and code[index] == ")":
                            index += 1
                            break
                        next_index = self._consume_go_import_spec(code, index, imports)
                        if next_index == index:
                            index += 1
                        else:
                            index = next_index
                    continue
                index = self._consume_go_import_spec(code, index, imports)
                continue
            index += 1
        return imports

    def _go_keyword_at(self, code: str, index: int, word: str) -> bool:
        end = index + len(word)
        if not code.startswith(word, index):
            return False
        if index > 0 and (code[index - 1].isalnum() or code[index - 1] == "_"):
            return False
        if end < len(code) and (code[end].isalnum() or code[end] == "_"):
            return False
        return True

    def _skip_go_non_code(self, code: str, index: int) -> int:
        if index >= len(code):
            return index
        if code.startswith("//", index):
            return self._skip_go_line_comment(code, index)
        if code.startswith("/*", index):
            return self._skip_go_block_comment(code, index)
        if code[index] == '"':
            return self._skip_go_interpreted_string(code, index)
        if code[index] == "`":
            return self._skip_go_raw_string(code, index)
        if code[index] == "'":
            return self._skip_go_rune(code, index)
        return index

    def _skip_go_trivia(self, code: str, index: int) -> int:
        length = len(code)
        while index < length:
            if code[index] in " \t\r\n;":
                index += 1
                continue
            if code.startswith("//", index) or code.startswith("/*", index):
                index = self._skip_go_non_code(code, index)
                continue
            break
        return index

    def _skip_go_line_comment(self, code: str, index: int) -> int:
        index += 2
        while index < len(code) and code[index] != "\n":
            index += 1
        return index

    def _skip_go_block_comment(self, code: str, index: int) -> int:
        index += 2
        length = len(code)
        while index + 1 < length and not (code[index] == "*" and code[index + 1] == "/"):
            index += 1
        if index + 1 < length:
            return index + 2
        return length

    def _skip_go_interpreted_string(self, code: str, index: int) -> int:
        index += 1
        length = len(code)
        while index < length:
            if code[index] == "\\":
                index += 2
                continue
            if code[index] == '"':
                return index + 1
            index += 1
        return length

    def _skip_go_raw_string(self, code: str, index: int) -> int:
        end = code.find("`", index + 1)
        if end < 0:
            return len(code)
        return end + 1

    def _skip_go_rune(self, code: str, index: int) -> int:
        index += 1
        length = len(code)
        while index < length:
            if code[index] == "\\":
                index += 2
                continue
            if code[index] == "'":
                return index + 1
            index += 1
        return length

    def _consume_go_import_spec(self, code: str, index: int, imports: list[str]) -> int:
        length = len(code)
        index = self._skip_go_trivia(code, index)
        if index >= length or code[index] == ")":
            return index
        if code[index] == ".":
            index = self._skip_go_trivia(code, index + 1)
        elif code[index].isalpha() or code[index] == "_":
            index += 1
            while index < length and (code[index].isalnum() or code[index] == "_"):
                index += 1
            index = self._skip_go_trivia(code, index)
        if index >= length or code[index] != '"':
            return index
        index += 1
        start = index
        while index < length and code[index] != '"':
            if code[index] == "\\":
                index += 2
                continue
            index += 1
        imports.append(code[start:index])
        if index < length and code[index] == '"':
            index += 1
        return index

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

    def _request_payload_json(self, request: CodeExecutionRequest) -> str:
        payload = request.model_dump(mode="json")
        carrier: dict[str, str] = {}
        otel_inject(carrier)
        traceparent = carrier.get("traceparent")
        if traceparent:
            payload["traceparent"] = traceparent
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))

    async def _execution_slots_semaphore(self) -> asyncio.Semaphore:
        async with self._execution_slots_guard:
            if self._execution_slots is None:
                self._execution_slots = asyncio.Semaphore(sandbox_exec_max_concurrent("go"))
            return self._execution_slots

    async def _acquire_execution_slot(self) -> None:
        slots = await self._execution_slots_semaphore()
        timeout = sandbox_exec_queue_wait_timeout_seconds()
        try:
            _ = await asyncio.wait_for(slots.acquire(), timeout=timeout)
        except TimeoutError as exc:
            raise TimeoutError(
                f"code-runner-go concurrency queue wait exceeded {timeout}s"
            ) from exc

    def _release_execution_slot(self) -> None:
        if self._execution_slots is not None:
            self._execution_slots.release()

    def _toolchain_env(self, workspace: Path, *, memory_limit_mb: int | None) -> dict[str, str]:
        gocache = self._artifact_root / "gocache"
        gomodcache = self._artifact_root / "gomodcache"
        gocache.mkdir(parents=True, exist_ok=True)
        gomodcache.mkdir(parents=True, exist_ok=True)
        extra = {
            "GOCACHE": str(gocache),
            "GOMODCACHE": str(gomodcache),
            "GOFLAGS": "-mod=readonly",
            "GOSUMDB": "off",
            "GOPROXY": "off",
            "CGO_ENABLED": "0",
            "GOTOOLCHAIN": "local",
            "GOTELEMETRY": "off",
            "GOTMPDIR": str(workspace),
        }
        if memory_limit_mb is None:
            # При холодной сборке go build компилирует и стандартную библиотеку.
            extra["GOMAXPROCS"] = str(min(4, self._compile_slot_count()))
        else:
            extra["GOMAXPROCS"] = "1"
            extra["GOMEMLIMIT"] = f"{memory_limit_mb}MiB"
        return sandbox_process_env(workspace, extra)

    async def _compile_slots_semaphore(self) -> asyncio.Semaphore:
        async with self._compile_slots_guard:
            if self._compile_slots is None:
                self._compile_slots = asyncio.Semaphore(self._compile_slot_count())
            return self._compile_slots

    def _compile_slot_count(self) -> int:
        return sandbox_exec_pool_size("go")

    async def _build_lock(self, artifact_key: str) -> asyncio.Lock:
        async with self._build_locks_guard:
            lock = self._build_locks.get(artifact_key)
            if lock is None:
                lock = asyncio.Lock()
                self._build_locks[artifact_key] = lock
            return lock

    async def _ensure_artifact(
        self,
        *,
        request: CodeExecutionRequest | CodeValidationRequest,
        go_bin: str,
        entrypoint: str,
        artifact_path: Path,
        binary_path: Path,
    ) -> None:
        if binary_path.exists():
            return
        lock = await self._build_lock(artifact_path.name)
        async with lock:
            if binary_path.exists():
                return
            slots = await self._compile_slots_semaphore()
            async with slots:
                artifact_path.mkdir(parents=True, exist_ok=True)
                runtime_dir = artifact_path / "internal" / "sandboxrt"
                runtime_dir.mkdir(parents=True, exist_ok=True)
                _ = (artifact_path / "go.mod").write_text(self._go_mod_source(), encoding="utf-8")
                _ = (runtime_dir / "runtime.go").write_text(self._runtime_source(), encoding="utf-8")
                _ = (artifact_path / "main.go").write_text(self._main_source(), encoding="utf-8")
                _ = (artifact_path / "user.go").write_text(
                    self._user_go_source(request.code),
                    encoding="utf-8",
                )
                _ = (artifact_path / "entrypoint.go").write_text(
                    self._entrypoint_source(entrypoint),
                    encoding="utf-8",
                )
                _ = (artifact_path / "sdk.go").write_text(self._sdk_source(request), encoding="utf-8")
                build_workspace = artifact_path / "toolchain"
                build_workspace.mkdir(parents=True, exist_ok=True)
                build_timeout = sandbox_exec_build_timeout_seconds()
                process = await asyncio.create_subprocess_exec(
                    go_bin,
                    "build",
                    "-o",
                    str(binary_path),
                    ".",
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=str(artifact_path),
                    env=self._toolchain_env(build_workspace, memory_limit_mb=None),
                    start_new_session=True,
                )
                try:
                    stdout, stderr = await asyncio.wait_for(
                        process.communicate(),
                        timeout=build_timeout,
                    )
                except TimeoutError as exc:
                    kill_process_group(process.pid or 0)
                    _ = await process.wait()
                    raise RuntimeError(
                        f"go artifact build exceeded {build_timeout}s"
                    ) from exc
                if process.returncode != 0:
                    raise RuntimeError(
                        "go artifact build failed: "
                        + stdout.decode("utf-8", errors="replace")
                        + stderr.decode("utf-8", errors="replace")
                    )

    async def _run_go(
        self,
        *,
        request: CodeExecutionRequest,
        binary_path: Path,
        request_path: Path,
        gateway_url: str,
        call_dir: Path,
    ) -> CodeExecutionResponse:
        limits = request.sandbox.limits
        process = await asyncio.create_subprocess_exec(
            str(binary_path),
            str(request_path),
            gateway_url,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=self._toolchain_env(call_dir, memory_limit_mb=limits.memory_limit_mb),
            start_new_session=True,
            preexec_fn=build_rlimit_preexec(
                cpu_time_limit_seconds=limits.cpu_time_limit_seconds,
                memory_limit_mb=limits.memory_limit_mb,
                filesystem_limit_mb=limits.filesystem_limit_mb,
                apply_address_space_limit=False,
            ),
        )
        pid = process.pid or 0
        rss_task = run_with_log_context(
            monitor_process_rss(
                pid,
                memory_limit_mb=limits.memory_limit_mb,
                baseline_rss_bytes=32 * 1024 * 1024,
            ),
            name="sandbox.go.rss",
            background_kind="sandbox.exec",
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(),
                timeout=float(request.wall_time_limit_seconds),
            )
        except TimeoutError as exc:
            kill_process_group(pid)
            _ = await process.wait()
            return self._failed_response(
                request=request,
                stage="timeout",
                message="go sandbox exceeded wall time limit",
                exception_type=type(exc).__name__,
                traceback_text="".join(traceback.format_exception(exc)),
            )
        finally:
            if not rss_task.done():
                _ = rss_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    _ = await rss_task
        memory_exceeded = rss_task.done() and not rss_task.cancelled() and rss_task.result()
        stdout_text = stdout.decode("utf-8", errors="replace")
        stderr_text = stderr.decode("utf-8", errors="replace")
        if memory_exceeded:
            return self._failed_response(
                request=request,
                stage="resource_limit",
                message=f"go sandbox exceeded memory limit ({limits.memory_limit_mb} MB)",
                exception_type="MemoryError",
                stdout=stdout_text,
                stderr=stderr_text,
            )
        if process.returncode != 0:
            if is_cpu_rlimit_exit_code(process.returncode):
                return self._failed_response(
                    request=request,
                    stage="timeout",
                    message="go sandbox exceeded CPU time limit",
                    exception_type="SandboxCpuLimitExceededError",
                    stdout=stdout_text,
                    stderr=stderr_text,
                )
            return self._failed_response(
                request=request,
                stage="process",
                message=f"go sandbox process exited with code {process.returncode}",
                exception_type="GoSandboxProcessError",
                stdout=stdout_text,
                stderr=stderr_text,
            )

        try:
            response_line = self._extract_response_line(stdout_text)
            response = CodeExecutionResponse.model_validate_json(response_line)
        except Exception as exc:
            return self._failed_response(
                request=request,
                stage="response_parse",
                message=str(exc),
                exception_type=type(exc).__name__,
                traceback_text="".join(traceback.format_exception(exc)),
                stdout=stdout_text,
                stderr=stderr_text,
            )
        if response.status == "failed" and response.error is not None:
            response.error.stdout = stdout_text
            response.error.stderr = stderr_text
        return response

    def _extract_response_line(self, stdout_text: str) -> str:
        for line in reversed(stdout_text.splitlines()):
            if line.startswith(RESPONSE_PREFIX):
                return line.removeprefix(RESPONSE_PREFIX)
        raise RuntimeError("go sandbox did not return execution response")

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

    def _infer_entrypoint(self, code: str) -> str | None:
        match = re.search(r"func\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(", code)
        return match.group(1) if match else None

    def _entrypoint_source(self, entrypoint: str) -> str:
        return textwrap.dedent(
            f"""
            package main

            func callEntrypoint(args map[string]any, state map[string]any) (any, error) {{
                return {entrypoint}(args, state)
            }}
            """
        ).strip()

    def _go_exported_name(self, raw: str) -> str:
        parts: list[str] = []
        current: list[str] = []
        for ch in raw:
            if ch.isalnum():
                current.append(ch)
            elif current:
                parts.append("".join(current))
                current = []
        if current:
            parts.append("".join(current))
        if not parts:
            return "Call"
        name = "".join(part[:1].upper() + part[1:] for part in parts)
        if name[:1].isdigit():
            name = f"Call{name}"
        return name

    def _go_namespace_name(self, raw: str) -> str:
        cleaned = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in raw).strip("_")
        if not cleaned:
            cleaned = "capabilities"
        if cleaned[0].isdigit():
            cleaned = f"capabilities_{cleaned}"
        return cleaned[:1].lower() + cleaned[1:]

    def _sdk_source(self, request: CodeExecutionRequest | CodeValidationRequest) -> str:
        grouped: dict[str, dict[str, str]] = {}
        for capability in request.capability_manifest.capabilities:
            if "." not in capability.name:
                continue
            default_namespace, default_method = capability.name.split(".", 1)
            namespace = capability.sdk_namespace or default_namespace
            method = capability.sdk_method or default_method
            grouped.setdefault(namespace, {})[method] = capability.name

        chunks = [
            "package main",
            "",
            'import "sandboxrunner/internal/sandboxrt"',
            "",
            "var _ = sandboxrt.Capability",
            "",
        ]
        for namespace in sorted(grouped):
            var_name = self._go_namespace_name(namespace)
            type_name = f"{var_name}Namespace"
            chunks.append(f"type {type_name} struct{{}}")
            chunks.append(f"var {var_name} {type_name}")
            chunks.append("")
            chunks.append(
                f"func ({type_name}) Call(method string, kwargs map[string]any) (any, error) {{"
            )
            if namespace == "tools":
                chunks.append('    return sandboxrt.Capability("tools." + method, kwargs)')
            else:
                chunks.append("    switch method {")
                for method, capability_name in sorted(grouped[namespace].items()):
                    chunks.append(f'    case "{method}":')
                    chunks.append(f'        return sandboxrt.Capability("{capability_name}", kwargs)')
                chunks.append("    default:")
                chunks.append(
                    f'        return nil, sandboxrt.UndeclaredCapabilityMethod("{namespace}", method)'
                )
                chunks.append("    }")
            chunks.append("}")
            chunks.append("")
            for method, capability_name in sorted(grouped[namespace].items()):
                go_method = self._go_exported_name(method)
                chunks.append(
                    f"func ({type_name}) {go_method}(kwargs map[string]any) (any, error) {{"
                )
                chunks.append(f'    return sandboxrt.Capability("{capability_name}", kwargs)')
                chunks.append("}")
                chunks.append("")
        return "\n".join(chunks).strip() + "\n"

    def _go_mod_source(self) -> str:
        return "module sandboxrunner\n\ngo 1.22\n"

    def _user_go_source(self, code: str) -> str:
        stripped = code.lstrip()
        if stripped.startswith("package "):
            body = code
        else:
            body = "package main\n\n" + code
        if body.endswith("\n"):
            return body
        return body + "\n"

    def _main_source(self) -> str:
        return textwrap.dedent(
            """
            package main

            import (
                "os"

                "sandboxrunner/internal/sandboxrt"
            )

            var variables = map[string]any{}

            type FlowInterrupt struct {
                Body map[string]any
            }

            func (e FlowInterrupt) Error() string {
                if question, ok := e.Body["question"].(string); ok && question != "" {
                    return question
                }
                return "flow interrupt"
            }

            func Interrupt(question string) error {
                return FlowInterrupt{Body: map[string]any{
                    "kind":     "user_message",
                    "question": question,
                }}
            }

            func Capability(name string, kwargs map[string]any) (any, error) {
                return sandboxrt.Capability(name, kwargs)
            }

            func main() {
                stage := "bootstrap"
                defer func() {
                    if recovered := recover(); recovered != nil {
                        sandboxrt.EmitFailure(stage, recovered)
                    }
                }()
                if len(os.Args) != 3 {
                    panic("usage: runner <request.json> <gateway-url>")
                }
                sandboxrt.Boot(os.Args[1], os.Args[2])
                variables = sandboxrt.Variables()
                stage = "user"
                result, err := callEntrypoint(sandboxrt.Args(), sandboxrt.State())
                if err != nil {
                    if sandboxrt.EmitIfCapabilityInterrupt(err) {
                        return
                    }
                    if interrupt, ok := err.(FlowInterrupt); ok {
                        sandboxrt.EmitFlowInterrupt(interrupt.Body)
                        return
                    }
                    sandboxrt.EmitFailure(stage, err)
                    return
                }
                sandboxrt.EmitCompleted(result)
            }
            """
        ).strip() + "\n"

    def _runtime_source(self) -> str:
        return textwrap.dedent(
            f"""
            package sandboxrt

            import (
                "bytes"
                "encoding/json"
                "errors"
                "fmt"
                "io"
                nethttp "net/http"
                "os"
                "reflect"
                "runtime/debug"
            )

            const capabilityCallPath = "{CAPABILITY_CALL_PATH}"
            const responsePrefix = "{RESPONSE_PREFIX}"

            type ExecutionRequest struct {{
                Kind string `json:"kind"`
                Language string `json:"language"`
                Code string `json:"code"`
                Entrypoint string `json:"entrypoint"`
                WallTimeLimitSeconds int `json:"wall_time_limit_seconds"`
                Args map[string]any `json:"args"`
                State map[string]any `json:"state"`
                Context map[string]any `json:"context"`
                CapabilityManifest map[string]any `json:"capability_manifest"`
                Traceparent string `json:"traceparent"`
                PlatformEffects []any `json:"-"`
            }}

            var currentRequest ExecutionRequest
            var gatewayURL string

            type CapabilityInterruptError struct {{
                Payload map[string]any
            }}

            func (e CapabilityInterruptError) Error() string {{
                return "capability interrupt"
            }}

            func contextString(key string) any {{
                if currentRequest.Context == nil {{
                    return nil
                }}
                value, ok := currentRequest.Context[key]
                if !ok {{
                    return nil
                }}
                return value
            }}

            func manifestCapabilityNames() map[string]bool {{
                names := map[string]bool{{}}
                rawCapabilities, ok := currentRequest.CapabilityManifest["capabilities"]
                if !ok {{
                    return names
                }}
                capabilities, ok := rawCapabilities.([]any)
                if !ok {{
                    return names
                }}
                for _, rawCapability := range capabilities {{
                    capability, ok := rawCapability.(map[string]any)
                    if !ok {{
                        continue
                    }}
                    name, ok := capability["name"].(string)
                    if ok && name != "" {{
                        names[name] = true
                    }}
                }}
                return names
            }}

            func Boot(requestPath string, gateway string) {{
                requestBytes, err := os.ReadFile(requestPath)
                if err != nil {{
                    panic(err)
                }}
                gatewayURL = gateway
                if err := json.Unmarshal(requestBytes, &currentRequest); err != nil {{
                    panic(err)
                }}
                if currentRequest.Args == nil {{
                    currentRequest.Args = map[string]any{{}}
                }}
                if currentRequest.State == nil {{
                    currentRequest.State = map[string]any{{}}
                }}
                if currentRequest.Context == nil {{
                    currentRequest.Context = map[string]any{{}}
                }}
                if currentRequest.PlatformEffects == nil {{
                    currentRequest.PlatformEffects = []any{{}}
                }}
            }}

            func Args() map[string]any {{
                return currentRequest.Args
            }}

            func State() map[string]any {{
                return currentRequest.State
            }}

            func Variables() map[string]any {{
                if raw, ok := currentRequest.State["variables"].(map[string]any); ok {{
                    return raw
                }}
                return map[string]any{{}}
            }}

            func UndeclaredCapabilityMethod(namespace string, method string) error {{
                return fmt.Errorf("capability method is not declared in manifest: %s.%s", namespace, method)
            }}

            func platformEffectsPayload() []any {{
                if currentRequest.PlatformEffects == nil {{
                    return []any{{}}
                }}
                return currentRequest.PlatformEffects
            }}

            func emitFailure(stage string, err any) {{
                message := fmt.Sprint(err)
                traceback := fmt.Sprintf("%s\\n%s", message, string(debug.Stack()))
                responsePayload := map[string]any{{
                    "status": "failed",
                    "result": nil,
                    "state": currentRequest.State,
                    "error": map[string]any{{
                        "language": currentRequest.Language,
                        "service": "{SERVICE_NAME}",
                        "stage": stage,
                        "message": message,
                        "exception_type": "GoError",
                        "traceback": traceback,
                        "request_id": contextString("request_id"),
                        "trace_id": contextString("trace_id"),
                    }},
                    "logs": []any{{}},
                    "platform_effects": platformEffectsPayload(),
                }}
                responseBytes, marshalErr := json.Marshal(responsePayload)
                if marshalErr != nil {{
                    fmt.Println(responsePrefix + `{{"status":"failed","state":{{}},"error":{{"language":"go","service":"{SERVICE_NAME}","stage":"failure_encode","message":"failed to encode error","exception_type":"GoError"}},"logs":[]}}`)
                    return
                }}
                fmt.Println(responsePrefix + string(responseBytes))
            }}

            func emitInterrupt(payload map[string]any) {{
                responsePayload := map[string]any{{
                    "status": "interrupted",
                    "result": payload["result"],
                    "state": currentRequest.State,
                    "interrupt": payload["interrupt"],
                    "logs": []any{{}},
                    "platform_effects": platformEffectsPayload(),
                }}
                responseBytes, marshalErr := json.Marshal(responsePayload)
                if marshalErr != nil {{
                    emitFailure("interrupt_encode", marshalErr)
                    return
                }}
                fmt.Println(responsePrefix + string(responseBytes))
            }}

            func Capability(name string, kwargs map[string]any) (any, error) {{
                if !manifestCapabilityNames()[name] {{
                    return nil, fmt.Errorf("capability is not declared in manifest: %s", name)
                }}
                payload := map[string]any{{
                    "context": currentRequest.Context,
                    "name": name,
                    "args": []any{{}},
                    "kwargs": kwargs,
                    "state": currentRequest.State,
                }}
                body, err := json.Marshal(payload)
                if err != nil {{
                    return nil, err
                }}
                httpRequest, err := nethttp.NewRequest("POST", gatewayURL + capabilityCallPath, bytes.NewReader(body))
                if err != nil {{
                    return nil, err
                }}
                httpRequest.Header.Set("Content-Type", "application/json")
                if requestID, ok := currentRequest.Context["request_id"].(string); ok && requestID != "" {{
                    httpRequest.Header.Set("X-Request-Id", requestID)
                }}
                if traceID, ok := currentRequest.Context["trace_id"].(string); ok && traceID != "" {{
                    httpRequest.Header.Set("X-Trace-Id", traceID)
                }}
                if currentRequest.Traceparent != "" {{
                    httpRequest.Header.Set("traceparent", currentRequest.Traceparent)
                }}
                response, err := nethttp.DefaultClient.Do(httpRequest)
                if err != nil {{
                    return nil, err
                }}
                defer response.Body.Close()
                responseBody, err := io.ReadAll(response.Body)
                if err != nil {{
                    return nil, err
                }}
                if response.StatusCode < 200 || response.StatusCode >= 300 {{
                    return nil, fmt.Errorf("capability %s failed: %d %s", name, response.StatusCode, string(responseBody))
                }}
                var decoded map[string]any
                if err := json.Unmarshal(responseBody, &decoded); err != nil {{
                    return nil, err
                }}
                if returnedState, ok := decoded["state"].(map[string]any); ok {{
                    for key := range currentRequest.State {{
                        delete(currentRequest.State, key)
                    }}
                    for key, value := range returnedState {{
                        currentRequest.State[key] = value
                    }}
                }}
                if rawEffects, exists := decoded["platform_effects"]; exists {{
                    effects, ok := rawEffects.([]any)
                    if !ok {{
                        return nil, fmt.Errorf("capability %s returned invalid platform_effects", name)
                    }}
                    currentRequest.PlatformEffects = append(currentRequest.PlatformEffects, effects...)
                }}
                statusValue, ok := decoded["status"].(string)
                if !ok {{
                    return nil, fmt.Errorf("capability %s returned invalid status", name)
                }}
                if statusValue == "interrupt" {{
                    return nil, CapabilityInterruptError{{Payload: decoded}}
                }}
                return decoded["result"], nil
            }}

            func EmitFailure(stage string, err any) {{
                emitFailure(stage, err)
            }}

            func EmitIfCapabilityInterrupt(err error) bool {{
                var interruptErr CapabilityInterruptError
                if !errors.As(err, &interruptErr) {{
                    return false
                }}
                emitInterrupt(interruptErr.Payload)
                return true
            }}

            func EmitFlowInterrupt(body map[string]any) {{
                kind := "user_message"
                if rawKind, ok := body["kind"].(string); ok && rawKind != "" {{
                    kind = rawKind
                }}
                responsePayload := map[string]any{{
                    "status": "interrupted",
                    "result": nil,
                    "state": currentRequest.State,
                    "interrupt": map[string]any{{
                        "kind": kind,
                        "body": body,
                    }},
                    "logs": []any{{}},
                    "platform_effects": platformEffectsPayload(),
                }}
                responseBytes, marshalErr := json.Marshal(responsePayload)
                if marshalErr != nil {{
                    emitFailure("interrupt_encode", marshalErr)
                    return
                }}
                fmt.Println(responsePrefix + string(responseBytes))
            }}

            func EmitCompleted(result any) {{
                stateReturned := false
                if resultMap, ok := result.(map[string]any); ok {{
                    stateReturned = reflect.ValueOf(resultMap).Pointer() == reflect.ValueOf(currentRequest.State).Pointer()
                }}
                responsePayload := map[string]any{{
                    "status": "completed",
                    "result": nil,
                    "state": currentRequest.State,
                    "state_returned": stateReturned,
                    "logs": []any{{}},
                    "platform_effects": platformEffectsPayload(),
                }}
                if !stateReturned {{
                    responsePayload["result"] = result
                }}
                responseBytes, err := json.Marshal(responsePayload)
                if err != nil {{
                    panic(err)
                }}
                fmt.Println(responsePrefix + string(responseBytes))
            }}
            """
        ).strip()
