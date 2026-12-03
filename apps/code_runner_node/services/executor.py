"""Node.js sandbox executor: изоляция каждого вызова в одноразовом worker_threads Worker с V8 resourceLimits."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import shutil
import subprocess
import tempfile
import textwrap
import traceback
import uuid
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
from core.capabilities.runner_cache import code_runner_node_sandbox_modules, sandbox_cache_lock
from core.capabilities.runner_pool import (
    code_runner_max_concurrent,
    code_runner_queue_wait_timeout_seconds,
)
from core.capabilities.runtime_executables import (
    resolve_runtime_executable,
    runtime_executable_required_message,
)
from core.capabilities.sandbox_libraries import NODE_ALLOWED_PACKAGES, NODE_SAFE_GLOBALS
from core.capabilities.sandbox_os import kill_process_group
from core.config.models import ServerConfig
from core.tracing.context import reset_current_trace_context, set_current_trace_context
from core.tracing.operation_span import traced_operation
from core.tracing.tracer import get_tracer
from core.types import JsonObject, parse_json_value
from core.utils.background import run_with_log_context
from core.utils.process_env import sandbox_process_env

CAPABILITY_CALL_PATH = "/capability-gateway/api/v1/capabilities/call"
SERVICE_NAME = "code_runner_node"
WORKER_IPC_STREAM_LIMIT_BYTES = 64 * 1024 * 1024
_SANDBOX_PACKAGE_JSON = Path(__file__).resolve().parents[1] / "sandbox_modules" / "package.json"
_REQUIRED_NODE_PACKAGES = ("lodash", "zod", "cheerio", "yaml", "typescript")

_JS_SHARED_HELPERS = """
function stripCommentsAndStrings(source) {
  let out = '';
  let i = 0;
  const len = source.length;
  let mode = 'code';
  const templateBraceDepthStack = [];

  while (i < len) {
    const ch = source[i];
    const next = i + 1 < len ? source[i + 1] : '';

    if (mode === 'code') {
      if (ch === '/' && next === '/') {
        out += '  ';
        i += 2;
        mode = 'line_comment';
        continue;
      }
      if (ch === '/' && next === '*') {
        out += '  ';
        i += 2;
        mode = 'block_comment';
        continue;
      }
      if (ch === "'") {
        out += "' '";
        i += 1;
        mode = 'single_quote';
        continue;
      }
      if (ch === '"') {
        out += '" "';
        i += 1;
        mode = 'double_quote';
        continue;
      }
      if (ch === '`') {
        out += '`';
        i += 1;
        mode = 'template';
        continue;
      }
      if (ch === '{' && templateBraceDepthStack.length > 0) {
        templateBraceDepthStack[templateBraceDepthStack.length - 1] += 1;
      } else if (ch === '}' && templateBraceDepthStack.length > 0) {
        templateBraceDepthStack[templateBraceDepthStack.length - 1] -= 1;
        if (templateBraceDepthStack[templateBraceDepthStack.length - 1] === 0) {
          templateBraceDepthStack.pop();
          out += '}';
          i += 1;
          mode = 'template';
          continue;
        }
      }
      out += ch;
      i += 1;
      continue;
    }

    if (mode === 'line_comment') {
      if (ch === '\\n') {
        out += '\\n';
        mode = 'code';
      } else {
        out += ' ';
      }
      i += 1;
      continue;
    }

    if (mode === 'block_comment') {
      if (ch === '*' && next === '/') {
        out += '  ';
        i += 2;
        mode = 'code';
      } else {
        out += ch === '\\n' ? '\\n' : ' ';
        i += 1;
      }
      continue;
    }

    if (mode === 'single_quote') {
      if (ch === '\\\\') {
        i += 2;
        continue;
      }
      if (ch === "'") {
        mode = 'code';
      } else if (ch === '\\n') {
        out += '\\n';
      }
      i += 1;
      continue;
    }

    if (mode === 'double_quote') {
      if (ch === '\\\\') {
        i += 2;
        continue;
      }
      if (ch === '"') {
        mode = 'code';
      } else if (ch === '\\n') {
        out += '\\n';
      }
      i += 1;
      continue;
    }

    if (mode === 'template') {
      if (ch === '\\\\') {
        i += 2;
        continue;
      }
      if (ch === '$' && next === '{') {
        out += '${';
        i += 2;
        templateBraceDepthStack.push(1);
        mode = 'code';
        continue;
      }
      if (ch === '`') {
        out += '`';
        mode = 'code';
      } else if (ch === '\\n') {
        out += '\\n';
      } else {
        out += ' ';
      }
      i += 1;
    }
  }
  return out;
}

function rewriteAllowedImports(source, allowedPackages) {
  const failUnknown = (spec) => {
    const err = new Error(`sandbox policy violation: import is not allowed: ${spec}`);
    err.name = 'SandboxPolicyViolation';
    throw err;
  };
  const load = (spec) => {
    if (!allowedPackages.has(spec)) failUnknown(spec);
    return `__sandboxModules[${JSON.stringify(spec)}]`;
  };
  let rewritten = source.replace(
    /^[ \\t]*import\\s+type\\s+[\\s\\S]*?from\\s+['"]([^'"]+)['"][ \\t]*;?[ \\t]*$/gm,
    (_match, spec) => {
      if (!allowedPackages.has(spec)) failUnknown(spec);
      return '';
    }
  );
  rewritten = rewritten.replace(
    /^[ \\t]*import\\s+([A-Za-z_$][\\w$]*)\\s*,\\s*(\\{[^}]+\\})\\s+from\\s+['"]([^'"]+)['"][ \\t]*;?[ \\t]*$/gm,
    (_match, ident, named, spec) => {
      const moduleRef = load(spec);
      return `const ${ident} = ${moduleRef}; const ${named} = ${ident};`;
    }
  );
  rewritten = rewritten.replace(
    /^[ \\t]*import\\s+\\*\\s+as\\s+([A-Za-z_$][\\w$]*)\\s+from\\s+['"]([^'"]+)['"][ \\t]*;?[ \\t]*$/gm,
    (_match, ident, spec) => `const ${ident} = ${load(spec)};`
  );
  rewritten = rewritten.replace(
    /^[ \\t]*import\\s+(\\{[^}]+\\})\\s+from\\s+['"]([^'"]+)['"][ \\t]*;?[ \\t]*$/gm,
    (_match, named, spec) => {
      const normalizedNamed = named.replace(/\\s+as\\s+/g, ': ');
      return `const ${normalizedNamed} = ${load(spec)};`;
    }
  );
  rewritten = rewritten.replace(
    /^[ \\t]*import\\s+([A-Za-z_$][\\w$]*)\\s+from\\s+['"]([^'"]+)['"][ \\t]*;?[ \\t]*$/gm,
    (_match, ident, spec) => `const ${ident} = ${load(spec)};`
  );
  const codeOnly = stripCommentsAndStrings(rewritten);
  if (/^[ \\t]*import\\s+/m.test(codeOnly)) {
    const err = new Error('sandbox policy violation: unsupported import form');
    err.name = 'SandboxPolicyViolation';
    throw err;
  }
  return rewritten;
}

const FORBIDDEN_CODE_PATTERNS = [
  /\\bimport\\s*\\(/,
  /\\brequire\\s*\\(/,
  /\\beval\\s*\\(/,
  /\\bFunction\\s*\\(/,
  /(?<![.\\w$])fetch\\s*\\(/,
  /\\bXMLHttpRequest\\b/,
  /\\bWebSocket\\b/,
  /(?<![.\\w$])process(?![\\w$]|\\s*:)/,
  /\\bchild_process\\b/,
  /\\bworker_threads\\b/,
];

function validateSandboxSource(source) {
  const codeOnly = stripCommentsAndStrings(source);
  for (const pattern of FORBIDDEN_CODE_PATTERNS) {
    if (pattern.test(codeOnly)) {
      const err = new Error(`sandbox policy violation: forbidden source pattern ${pattern.source}`);
      err.name = 'SandboxPolicyViolation';
      throw err;
    }
  }
}

function inferEntrypoint(source) {
  const codeOnly = stripCommentsAndStrings(source);
  const candidates = [];
  const patterns = [
    /(?:export\\s+)?(?:async\\s+)?function\\s+([$A-Za-z_][$\\w]*)\\s*\\(/g,
    /(?:export\\s+)?(?:const|let|var)\\s+([$A-Za-z_][$\\w]*)\\s*=\\s*(?:async\\s*)?(?:\\([^)]*\\)|[$A-Za-z_][$\\w]*)\\s*=>/g,
  ];
  for (const pattern of patterns) {
    for (const match of codeOnly.matchAll(pattern)) {
      candidates.push({ index: match.index ?? 0, name: match[1] });
    }
  }
  candidates.sort((a, b) => a.index - b.index);
  return candidates[0]?.name ?? null;
}

function hasEntrypoint(source, entrypointName) {
  const codeOnly = stripCommentsAndStrings(source);
  const escaped = entrypointName.replace(/[.*+?^${}()|[\\]\\\\]/g, '\\\\$&');
  const ident = `(?<![$\\\\w])${escaped}(?![$\\\\w])`;
  const patterns = [
    new RegExp(`(?:export\\\\s+)?(?:async\\\\s+)?function\\\\s+${escaped}\\\\s*\\\\(`),
    new RegExp(`(?:export\\\\s+)?(?:const|let|var)\\\\s+${escaped}\\\\s*=`),
    new RegExp(`export\\\\s*\\\\{[^}]*${ident}[^}]*\\\\}`),
  ];
  return patterns.some((pattern) => pattern.test(codeOnly));
}

function transformSourceToScriptBody(request, entrypointName, allowedPackages, tsCompiler) {
  let source = String(request.code ?? '');
  if (request.language === 'typescript') {
    const transpiled = tsCompiler.transpileModule(source, {
      compilerOptions: {
        target: tsCompiler.ScriptTarget.ES2022,
        module: tsCompiler.ModuleKind.ESNext,
        isolatedModules: false,
      },
      reportDiagnostics: true,
    });
    const diagnostics = transpiled.diagnostics ?? [];
    if (diagnostics.length > 0) {
      const message = diagnostics
        .map((diagnostic) => tsCompiler.flattenDiagnosticMessageText(diagnostic.messageText, '\\n'))
        .join('\\n');
      const err = new Error(message);
      err.name = 'SyntaxError';
      throw err;
    }
    source = transpiled.outputText;
  }
  source = rewriteAllowedImports(source, allowedPackages);
  validateSandboxSource(source);
  source = source
    .replace(/^\\s*export\\s+default\\s+/gm, '')
    .replace(/^\\s*export\\s+(?=(async\\s+)?function|const|let|var|class)/gm, '')
    .replace(/^\\s*export\\s*\\{[^}]+\\};?\\s*$/gm, '');
  return `${source}\\n\\nglobalThis.__entrypoint = ${entrypointName};\\n`;
}
""".strip()


def _node_modules_ready(cache_root: Path, expected_digest: str) -> bool:
    marker = cache_root / ".package.sha256"
    if not marker.is_file():
        return False
    if marker.read_text(encoding="utf-8").strip() != expected_digest:
        return False
    node_modules = cache_root / "node_modules"
    return all((node_modules / pkg).is_dir() for pkg in _REQUIRED_NODE_PACKAGES)


def ensure_node_sandbox_modules() -> Path:
    """Устанавливает allowlisted npm-пакеты в отдельный каталог вне platform node_modules."""
    cache_root = code_runner_node_sandbox_modules()
    package_bytes = _SANDBOX_PACKAGE_JSON.read_bytes()
    digest = hashlib.sha256(package_bytes).hexdigest()
    if _node_modules_ready(cache_root, digest):
        return cache_root
    with sandbox_cache_lock(cache_root):
        if _node_modules_ready(cache_root, digest):
            return cache_root
        if cache_root.exists():
            shutil.rmtree(cache_root)
        cache_root.mkdir(parents=True, exist_ok=True)
        _ = (cache_root / "package.json").write_bytes(package_bytes)
        npm_bin = shutil.which("npm")
        if npm_bin is None:
            raise RuntimeError("npm is required to install node sandbox modules")
        completed = subprocess.run(
            [npm_bin, "install", "--omit=dev", "--no-audit", "--no-fund"],
            cwd=cache_root,
            check=False,
            capture_output=True,
            text=True,
        )
        if completed.returncode != 0:
            raise RuntimeError(f"node sandbox modules install failed: {completed.stderr}")
        _ = (cache_root / ".package.sha256").write_text(digest, encoding="utf-8")
    return cache_root


class _NodeMultiplexedSupervisor:
    """Несекретный диспетчер Node.js, запускающий каждый запрос в своём worker_threads Worker."""

    def __init__(
        self,
        *,
        node_bin: str,
        supervisor_path: Path,
        worker_entry_path: Path,
        gateway_url: str,
        sandbox_modules: Path,
        runtime_dir: Path,
    ) -> None:
        self._node_bin: str = node_bin
        self._supervisor_path: Path = supervisor_path
        self._worker_entry_path: Path = worker_entry_path
        self._gateway_url: str = gateway_url
        self._sandbox_modules: Path = sandbox_modules
        self._supervisor_home: Path = runtime_dir / "node-home"
        self._start_lock: asyncio.Lock = asyncio.Lock()
        self._write_lock: asyncio.Lock = asyncio.Lock()
        self._process: asyncio.subprocess.Process | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._pending: dict[str, asyncio.Future[bytes]] = {}

    async def call_raw(
        self,
        op: str,
        payload_dict: JsonObject | str,
        *,
        timeout_seconds: float,
    ) -> bytes:
        process = await self._ensure_started()
        assert process.stdin is not None
        call_id = uuid.uuid4().hex
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[bytes] = loop.create_future()
        self._pending[call_id] = fut

        envelope_line: bytes
        if isinstance(payload_dict, str):
            envelope_line = (
                json.dumps(
                    {"call_id": call_id, "op": op, "raw_json": payload_dict},
                    ensure_ascii=False,
                    separators=(",", ":"),
                ).encode("utf-8")
                + b"\n"
            )
        else:
            envelope_line = (
                json.dumps(
                    {"call_id": call_id, "op": op, "request": payload_dict},
                    ensure_ascii=False,
                    separators=(",", ":"),
                ).encode("utf-8")
                + b"\n"
            )

        try:
            async with self._write_lock:
                process.stdin.write(envelope_line)
                await process.stdin.drain()
            return await asyncio.wait_for(fut, timeout=timeout_seconds + 5.0)
        except (TimeoutError, asyncio.CancelledError):
            _ = self._pending.pop(call_id, None)
            with contextlib.suppress(Exception):
                cancel_msg = (
                    json.dumps({"call_id": call_id, "op": "cancel"}).encode("utf-8") + b"\n"
                )
                async with self._write_lock:
                    if not process.stdin.is_closing():
                        process.stdin.write(cancel_msg)
                        await process.stdin.drain()
            raise
        finally:
            _ = self._pending.pop(call_id, None)

    async def _ensure_started(self) -> asyncio.subprocess.Process:
        async with self._start_lock:
            if self._process is not None and self._process.returncode is None:
                return self._process
            await self._stop_locked()
            self._supervisor_home.mkdir(parents=True, exist_ok=True)
            process = await asyncio.create_subprocess_exec(
                self._node_bin,
                "--disallow-code-generation-from-strings",
                "--no-warnings",
                str(self._supervisor_path),
                self._gateway_url,
                str(self._sandbox_modules),
                str(self._worker_entry_path),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                limit=WORKER_IPC_STREAM_LIMIT_BYTES,
                env=sandbox_process_env(self._supervisor_home),
                start_new_session=True,
            )
            self._process = process
            self._reader_task = run_with_log_context(
                self._read_loop(process),
                name="code_runner_node.supervisor_read",
                background_kind="code_runner",
            )
            return process

    async def _read_loop(self, process: asyncio.subprocess.Process) -> None:
        assert process.stdout is not None
        try:
            while True:
                line = await process.stdout.readline()
                if not line:
                    break
                parsed = parse_json_value(line.decode("utf-8"), "node_supervisor.ipc")
                if not isinstance(parsed, dict):
                    continue
                call_id = parsed.get("call_id")
                response_json = parsed.get("response_json")
                if isinstance(call_id, str) and isinstance(response_json, str):
                    fut = self._pending.pop(call_id, None)
                    if fut is not None and not fut.done():
                        fut.set_result(response_json.encode("utf-8"))
        except Exception as exc:
            for fut in list(self._pending.values()):
                if not fut.done():
                    fut.set_exception(exc)
            self._pending.clear()
        finally:
            for fut in list(self._pending.values()):
                if not fut.done():
                    fut.set_exception(RuntimeError("Node sandbox supervisor exited unexpectedly"))
            self._pending.clear()

    async def _stop_locked(self) -> None:
        reader = self._reader_task
        self._reader_task = None
        proc = self._process
        self._process = None
        if proc is not None and proc.returncode is None:
            kill_process_group(proc.pid)
            with contextlib.suppress(TimeoutError):
                _ = await asyncio.wait_for(proc.wait(), timeout=2.0)
        if reader is not None and not reader.done():
            _ = reader.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await reader

    async def close(self) -> None:
        async with self._start_lock:
            await self._stop_locked()


class NodeSandboxExecutor:
    """Исполняет JavaScript/TypeScript код в изолированных worker_threads с лимитами памяти и CPU."""

    def __init__(self, server: ServerConfig) -> None:
        self._server: ServerConfig = server
        self._runtime_dir: Path = Path(tempfile.mkdtemp(prefix="code-runner-node-"))
        self._supervisor_path: Path = self._runtime_dir / "node_supervisor.mjs"
        self._worker_entry_path: Path = self._runtime_dir / "node_sandbox_worker.mjs"
        self._sandbox_modules: Path = ensure_node_sandbox_modules()
        self._max_concurrent: int = code_runner_max_concurrent("node")
        self._semaphore: asyncio.Semaphore = asyncio.Semaphore(self._max_concurrent)
        self._supervisor: _NodeMultiplexedSupervisor | None = None
        self._init_lock: asyncio.Lock = asyncio.Lock()
        _ = self._supervisor_path.write_text(self._supervisor_source(), encoding="utf-8")
        _ = self._worker_entry_path.write_text(self._worker_thread_source(), encoding="utf-8")

    async def execute(self, request: CodeExecutionRequest) -> CodeExecutionResponse:
        security_error = self._verify_execution_request(request)
        if security_error is not None:
            return security_error
        if request.language not in ("javascript", "typescript"):
            return self._failed_response(
                request=request,
                stage="validation",
                message=f"code-runner-node cannot execute language={request.language}",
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
                "code_runner_node.execute",
                event_type="code_runner.execute",
                operation_category="code_runner",
                trace_ctx=trace_ctx,
                extra_attributes={
                    "platform.code_runner.language": request.language,
                    "platform.code_runner.kind": request.kind,
                    "platform.code_runner.entrypoint": request.entrypoint or "<first_function>",
                    "platform.code_runner.runtime": "isolated_worker_thread",
                    "platform.code_runner.sandbox_profile": request.sandbox.profile,
                    "platform.code_runner.sandbox_memory_limit_mb": request.sandbox.limits.memory_limit_mb,
                    "platform.code_runner.sandbox_network": request.sandbox.network.mode,
                    "platform.flow.branch_id": exec_ctx.branch_id,
                    "platform.flow.session_id": exec_ctx.session_id,
                    "platform.flow.task_id": exec_ctx.task_id,
                    "platform.flow.context_id": exec_ctx.context_id,
                },
            ):
                queue_timeout = code_runner_queue_wait_timeout_seconds()
                try:
                    _ = await asyncio.wait_for(self._semaphore.acquire(), timeout=queue_timeout)
                except TimeoutError as exc:
                    return self._failed_response(
                        request=request,
                        stage="overload",
                        message=f"code-runner-node concurrency queue wait exceeded {queue_timeout}s",
                        exception_type=type(exc).__name__,
                    )
                try:
                    supervisor = await self._ensure_supervisor()
                    carrier: dict[str, str] = {}
                    otel_inject(carrier)
                    req_json = request.model_dump(mode="json", exclude_none=True)
                    traceparent = carrier.get("traceparent")
                    if traceparent:
                        req_json["traceparent"] = traceparent
                    raw_bytes = await supervisor.call_raw(
                        "execute",
                        json.dumps(req_json, ensure_ascii=False, separators=(",", ":")),
                        timeout_seconds=float(request.wall_time_limit_seconds),
                    )
                    return CodeExecutionResponse.model_validate_json(raw_bytes.decode("utf-8"))
                except asyncio.CancelledError:
                    raise
                except TimeoutError as exc:
                    return self._failed_response(
                        request=request,
                        stage="timeout",
                        message="node sandbox exceeded wall time limit",
                        exception_type=type(exc).__name__,
                        traceback_text="".join(traceback.format_exception(exc)),
                    )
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
        finally:
            reset_current_trace_context(ambient_token)

    async def validate(self, request: CodeValidationRequest) -> CodeValidationResponse:
        security_error = self._verify_validation_request(request)
        if security_error is not None:
            return security_error
        if request.language not in ("javascript", "typescript"):
            return self._failed_validation_response(
                request=request,
                stage="validation",
                message=f"code-runner-node cannot validate language={request.language}",
                exception_type="UnsupportedLanguageError",
            )

        async with traced_operation(
            "code_runner_node.validate",
            event_type="code_runner.validate",
            operation_category="code_runner",
            extra_attributes={
                "platform.code_runner.language": request.language,
                "platform.code_runner.kind": request.kind,
                "platform.code_runner.entrypoint": request.entrypoint or "<first_function>",
                "platform.code_runner.runtime": "isolated_worker_thread",
                "platform.code_runner.sandbox_profile": request.sandbox.profile,
                "platform.code_runner.sandbox_memory_limit_mb": request.sandbox.limits.memory_limit_mb,
                "platform.code_runner.sandbox_network": request.sandbox.network.mode,
            },
        ):
            try:
                supervisor = await self._ensure_supervisor()
                raw_bytes = await supervisor.call_raw(
                    "validate",
                    request.model_dump_json(),
                    timeout_seconds=min(15.0, float(request.wall_time_limit_seconds)),
                )
                return CodeValidationResponse.model_validate_json(raw_bytes.decode("utf-8"))
            except TimeoutError as exc:
                return self._failed_validation_response(
                    request=request,
                    stage="timeout",
                    message="node sandbox validation exceeded wall time limit",
                    exception_type=type(exc).__name__,
                    traceback_text="".join(traceback.format_exception(exc)),
                )
            except Exception as exc:
                return self._failed_validation_response(
                    request=request,
                    stage="runtime",
                    message=str(exc),
                    exception_type=type(exc).__name__,
                    traceback_text="".join(traceback.format_exception(exc)),
                )

    async def _ensure_supervisor(self) -> _NodeMultiplexedSupervisor:
        async with self._init_lock:
            if self._supervisor is None:
                node_bin = resolve_runtime_executable("node")
                if node_bin is None:
                    raise RuntimeError(runtime_executable_required_message("node"))
                gateway_url = self._server.get_service_url("capability_gateway").rstrip("/")
                self._supervisor = _NodeMultiplexedSupervisor(
                    node_bin=node_bin,
                    supervisor_path=self._supervisor_path,
                    worker_entry_path=self._worker_entry_path,
                    gateway_url=gateway_url,
                    sandbox_modules=self._sandbox_modules,
                    runtime_dir=self._runtime_dir,
                )
            return self._supervisor

    async def aclose(self) -> None:
        if self._supervisor is not None:
            await self._supervisor.close()
            self._supervisor = None
        shutil.rmtree(self._runtime_dir, ignore_errors=True)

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

    def _supervisor_source(self) -> str:
        return textwrap.dedent(
            f"""
            import {{ createInterface }} from 'node:readline';
            import {{ createRequire }} from 'node:module';
            import {{ Worker }} from 'node:worker_threads';
            import path from 'node:path';
            import vm from 'node:vm';

            const gatewayUrl = process.argv[2];
            const sandboxModulesPath = process.argv[3];
            const workerEntryPath = process.argv[4];
            const requirePkg = createRequire(path.join(sandboxModulesPath, 'package.json'));
            const tsCompiler = requirePkg('typescript');
            const allowedPackages = new Set({json.dumps(sorted(NODE_ALLOWED_PACKAGES))});
            const activeWorkers = new Map();

            {_JS_SHARED_HELPERS}

            function validateOne(request) {{
              let stage = 'bootstrap';
              try {{
                const sourceForInference = String(request.code ?? '');
                const entrypointName = request.entrypoint || inferEntrypoint(sourceForInference);
                if (!entrypointName) {{
                  throw new Error('Entrypoint function not found: declare at least one function');
                }}
                if (!hasEntrypoint(sourceForInference, entrypointName)) {{
                  throw new Error(`Entrypoint function not found: ${{entrypointName}}`);
                }}
                stage = 'compile';
                const normalized = transformSourceToScriptBody(
                  request,
                  entrypointName,
                  allowedPackages,
                  tsCompiler
                );
                new vm.Script(normalized, {{ filename: '<sandbox:validation>' }});
                return {{ valid: true, warnings: [] }};
              }} catch (error) {{
                return {{
                  valid: false,
                  error: {{
                    language: request.language ?? 'javascript',
                    service: {json.dumps(SERVICE_NAME)},
                    stage,
                    message: error?.message ?? String(error),
                    exception_type: error?.name ?? 'Error',
                    traceback: error?.stack ?? String(error),
                    request_id: request.context?.request_id ?? null,
                    trace_id: request.context?.trace_id ?? null,
                  }},
                  warnings: [],
                }};
              }}
            }}

            function runInIsolatedWorker(callId, request) {{
              return new Promise((resolve) => {{
                const limits = request.sandbox?.limits ?? {{}};
                const wallMs = Math.max(1, Number(request.wall_time_limit_seconds || 15)) * 1000;
                const cpuLimitMs = Math.max(1, Number(limits.cpu_time_limit_seconds || 15)) * 1000;
                const memMb = Math.max(64, Number(limits.memory_limit_mb || 512));
                const youngMb = Math.min(64, Math.max(16, Math.floor(memMb / 4)));

                const worker = new Worker(workerEntryPath, {{
                  workerData: {{
                    request,
                    gatewayUrl,
                    sandboxModulesPath,
                  }},
                  env: {{}},
                  resourceLimits: {{
                    maxOldGenerationSizeMb: memMb,
                    maxYoungGenerationSizeMb: youngMb,
                  }},
                }});
                activeWorkers.set(callId, worker);

                let settled = false;
                let terminationReason = null;
                let eluBaseline = worker.performance.eventLoopUtilization();

                const cleanupTimers = () => {{
                  clearTimeout(wallTimer);
                  clearInterval(cpuTimer);
                  activeWorkers.delete(callId);
                }};

                const finish = (responseObj) => {{
                  if (settled) return;
                  settled = true;
                  cleanupTimers();
                  resolve(responseObj);
                }};

                const wallTimer = setTimeout(() => {{
                  terminationReason = 'wall_timeout';
                  void worker.terminate();
                }}, wallMs);

                const cpuTimer = setInterval(() => {{
                  const currentElu = worker.performance.eventLoopUtilization(eluBaseline);
                  if (currentElu.active >= cpuLimitMs) {{
                    terminationReason = 'cpu_timeout';
                    void worker.terminate();
                  }}
                }}, 100);

                worker.on('message', (msg) => {{
                  finish(msg);
                  void worker.terminate();
                }});

                worker.on('error', (err) => {{
                  const isOom = err?.code === 'ERR_WORKER_OUT_OF_MEMORY' || /out of memory/i.test(String(err?.message));
                  finish({{
                    status: 'failed',
                    result: null,
                    state: request.state ?? {{}},
                    error: {{
                      language: request.language ?? 'javascript',
                      service: {json.dumps(SERVICE_NAME)},
                      stage: isOom ? 'resource_limit' : 'runtime',
                      message: isOom ? `node sandbox exceeded memory limit (${{memMb}} MB)` : (err?.message ?? String(err)),
                      exception_type: isOom ? 'MemoryError' : (err?.name ?? 'Error'),
                      traceback: err?.stack ?? String(err),
                      request_id: request.context?.request_id ?? null,
                      trace_id: request.context?.trace_id ?? null,
                    }},
                    logs: [],
                    platform_effects: [],
                  }});
                }});

                worker.on('exit', (code) => {{
                  if (settled) return;
                  if (terminationReason === 'cpu_timeout') {{
                    finish({{
                      status: 'failed',
                      result: null,
                      state: request.state ?? {{}},
                      error: {{
                        language: request.language ?? 'javascript',
                        service: {json.dumps(SERVICE_NAME)},
                        stage: 'timeout',
                        message: 'node sandbox exceeded CPU time limit',
                        exception_type: 'SandboxCpuLimitExceededError',
                        request_id: request.context?.request_id ?? null,
                        trace_id: request.context?.trace_id ?? null,
                      }},
                      logs: [],
                      platform_effects: [],
                    }});
                    return;
                  }}
                  if (terminationReason === 'wall_timeout') {{
                    finish({{
                      status: 'failed',
                      result: null,
                      state: request.state ?? {{}},
                      error: {{
                        language: request.language ?? 'javascript',
                        service: {json.dumps(SERVICE_NAME)},
                        stage: 'timeout',
                        message: 'node sandbox exceeded wall time limit',
                        exception_type: 'TimeoutError',
                        request_id: request.context?.request_id ?? null,
                        trace_id: request.context?.trace_id ?? null,
                      }},
                      logs: [],
                      platform_effects: [],
                    }});
                    return;
                  }}
                  finish({{
                    status: 'failed',
                    result: null,
                    state: request.state ?? {{}},
                    error: {{
                      language: request.language ?? 'javascript',
                      service: {json.dumps(SERVICE_NAME)},
                      stage: 'worker_ipc',
                      message: `node sandbox worker exited unexpectedly with code ${{code}}`,
                      exception_type: 'NodeSandboxWorkerExited',
                      request_id: request.context?.request_id ?? null,
                      trace_id: request.context?.trace_id ?? null,
                    }},
                    logs: [],
                    platform_effects: [],
                  }});
                }});
              }});
            }}

            function sendReply(callId, payload) {{
              process.stdout.write(JSON.stringify({{
                call_id: callId,
                response_json: JSON.stringify(payload),
              }}) + '\\n');
            }}

            const rl = createInterface({{ input: process.stdin, crlfDelay: Infinity }});
            rl.on('line', (line) => {{
              if (!line) return;
              let envelope;
              try {{
                envelope = JSON.parse(line);
              }} catch {{
                return;
              }}
              const callId = envelope.call_id;
              const op = envelope.op;
              if (op === 'cancel') {{
                const w = activeWorkers.get(callId);
                if (w) void w.terminate();
                return;
              }}
              let request;
              try {{
                request = typeof envelope.raw_json === 'string'
                  ? JSON.parse(envelope.raw_json)
                  : envelope.request;
              }} catch (err) {{
                sendReply(callId, {{
                  status: 'failed',
                  result: null,
                  state: {{}},
                  error: {{
                    language: 'javascript',
                    service: {json.dumps(SERVICE_NAME)},
                    stage: 'bootstrap',
                    message: err?.message ?? String(err),
                    exception_type: err?.name ?? 'Error',
                  }},
                  logs: [],
                  platform_effects: [],
                }});
                return;
              }}
              if (op === 'validate') {{
                sendReply(callId, validateOne(request));
                return;
              }}
              void runInIsolatedWorker(callId, request).then((result) => {{
                sendReply(callId, result);
              }});
            }});
            """
        ).strip()

    def _worker_thread_source(self) -> str:
        return textwrap.dedent(
            f"""
            import {{ createRequire }} from 'node:module';
            import {{ parentPort, workerData }} from 'node:worker_threads';
            import path from 'node:path';
            import vm from 'node:vm';

            const nativeFetch = globalThis.fetch.bind(globalThis);
            delete globalThis.fetch;
            delete globalThis.WebSocket;

            const blockedDynamicCode = function () {{
              const err = new Error('Dynamic code generation is not allowed in code runner');
              err.name = 'SandboxPolicyViolation';
              throw err;
            }};
            for (const hostFn of [
              Function,
              (async function () {{}}).constructor,
              (function* () {{}}).constructor,
              (async function* () {{}}).constructor,
            ]) {{
              Object.defineProperty(hostFn.prototype, 'constructor', {{
                value: blockedDynamicCode,
                writable: false,
                configurable: false,
              }});
            }}
            const SafeBuffer = {{
              from: (...args) => Buffer.from(...args),
              alloc: (...args) => Buffer.alloc(...args),
              concat: (...args) => Buffer.concat(...args),
              isBuffer: (value) => Buffer.isBuffer(value),
              isEncoding: (encoding) => Buffer.isEncoding(encoding),
              byteLength: (...args) => Buffer.byteLength(...args),
              compare: (...args) => Buffer.compare(...args),
              allocUnsafe: (size) => Buffer.alloc(size),
              allocUnsafeSlow: (size) => Buffer.alloc(size),
            }};

            const {{ request, gatewayUrl, sandboxModulesPath }} = workerData;
            const capabilityCallPath = {json.dumps(CAPABILITY_CALL_PATH)};
            const nodeSafeGlobals = {json.dumps(list(NODE_SAFE_GLOBALS))};
            const allowedPackages = new Set({json.dumps(sorted(NODE_ALLOWED_PACKAGES))});
            const requirePkg = createRequire(path.join(sandboxModulesPath, 'package.json'));
            const tsCompiler = requirePkg('typescript');
            const sandboxModules = Object.freeze(
              Object.fromEntries([...allowedPackages].map((name) => [name, requirePkg(name)]))
            );

            {_JS_SHARED_HELPERS}

            class CapabilityInterrupt extends Error {{
              constructor(payload) {{
                super('Capability interrupt');
                this.name = 'CapabilityInterrupt';
                this.payload = payload;
              }}
            }}

            class FlowInterrupt extends Error {{
              constructor(questionOrOptions, maybeOptions) {{
                let body;
                if (typeof questionOrOptions === 'string') {{
                  if (!questionOrOptions.trim()) {{
                    throw new Error('FlowInterrupt.question must be a non-empty string');
                  }}
                  body = {{ kind: 'user_message', question: questionOrOptions.trim() }};
                }} else if (questionOrOptions && typeof questionOrOptions === 'object') {{
                  if (questionOrOptions.body && typeof questionOrOptions.body === 'object') {{
                    body = {{ ...questionOrOptions.body }};
                  }} else if (typeof questionOrOptions.question === 'string' && questionOrOptions.question.trim()) {{
                    body = {{ kind: 'user_message', question: questionOrOptions.question.trim() }};
                  }} else {{
                    body = {{ ...questionOrOptions }};
                  }}
                }} else if (maybeOptions && typeof maybeOptions === 'object' && maybeOptions.body) {{
                  body = {{ ...maybeOptions.body }};
                }} else {{
                  throw new Error('FlowInterrupt: question or body is required');
                }}
                super(String(body.question ?? 'Flow interrupted'));
                this.name = 'FlowInterrupt';
                this.body = body;
              }}
            }}

            function manifestCapabilityNames(req) {{
              const capabilities = Array.isArray(req.capability_manifest?.capabilities)
                ? req.capability_manifest.capabilities
                : [];
              return new Set(
                capabilities
                  .filter((item) => item && typeof item === 'object' && typeof item.name === 'string')
                  .map((item) => item.name)
              );
            }}

            function makeConsole(logs) {{
              const push = (level, values) => {{
                const message = values.map((value) => {{
                  if (typeof value === 'string') return value;
                  try {{ return JSON.stringify(value); }} catch {{ return String(value); }}
                }}).join(' ');
                if (message) logs.push({{ level, message, fields: {{ stream: 'console' }} }});
              }};
              return {{
                log: (...values) => push('info', values),
                info: (...values) => push('info', values),
                warn: (...values) => push('warning', values),
                error: (...values) => push('error', values),
              }};
            }}

            function installSdkNamespaces(sandbox, req, capability) {{
              const manifest = req.capability_manifest ?? {{}};
              const capabilities = Array.isArray(manifest.capabilities) ? manifest.capabilities : [];
              const namespaceMaps = new Map();
              for (const item of capabilities) {{
                if (!item || typeof item !== 'object' || typeof item.name !== 'string' || !item.name.includes('.')) continue;
                const [defaultNamespace, defaultMethod] = item.name.split('.', 2);
                const namespace = typeof item.sdk_namespace === 'string' && item.sdk_namespace.length > 0
                  ? item.sdk_namespace
                  : defaultNamespace;
                const method = typeof item.sdk_method === 'string' && item.sdk_method.length > 0
                  ? item.sdk_method
                  : defaultMethod;
                if (!namespaceMaps.has(namespace)) namespaceMaps.set(namespace, new Map());
                namespaceMaps.get(namespace).set(method, item.name);
              }}
              for (const [namespace, mapping] of namespaceMaps.entries()) {{
                const namespaceObject = {{}};
                namespaceObject.call = async (method, kwargs = {{}}) => {{
                  if (namespace === 'tools') {{
                    if (typeof method !== 'string' || method.length === 0) {{
                      throw new Error('Tool capability method must be a non-empty string');
                    }}
                    return capability(`tools.${{method}}`, kwargs);
                  }}
                  const capabilityName = mapping.get(method);
                  if (!capabilityName) {{
                    throw new Error(`Unknown capability method: ${{namespace}}.${{method}}`);
                  }}
                  return capability(capabilityName, kwargs);
                }};
                for (const [method, capabilityName] of mapping.entries()) {{
                  if (method === 'call') {{
                    throw new Error(`Capability SDK method name is reserved: ${{namespace}}.${{method}}`);
                  }}
                  namespaceObject[method] = async (kwargs = {{}}) => capability(capabilityName, kwargs);
                }}
                sandbox[namespace] = Object.freeze(namespaceObject);
              }}
            }}

            async function executeInWorker() {{
              const logs = [];
              const platformEffects = [];
              let stage = 'bootstrap';
              try {{
                const sourceForInference = String(request.code ?? '');
                const entrypointName = request.entrypoint || inferEntrypoint(sourceForInference);
                if (!entrypointName) {{
                  throw new Error('Entrypoint function not found: declare at least one function');
                }}

                stage = 'compile';
                const normalized = transformSourceToScriptBody(
                  request,
                  entrypointName,
                  allowedPackages,
                  tsCompiler
                );
                const script = new vm.Script(normalized, {{ filename: '<sandbox:user>' }});

                const allowedCaps = manifestCapabilityNames(request);
                const capability = async (name, kwargs = {{}}) => {{
                  if (!allowedCaps.has(name)) {{
                    const err = new Error(`Capability is not declared in manifest: ${{name}}`);
                    err.name = 'SandboxPolicyViolation';
                    throw err;
                  }}
                  const headers = {{ 'Content-Type': 'application/json' }};
                  if (request.context?.request_id) headers['X-Request-Id'] = request.context.request_id;
                  if (request.context?.trace_id) headers['X-Trace-Id'] = request.context.trace_id;
                  if (request.traceparent) headers['traceparent'] = request.traceparent;
                  const response = await nativeFetch(`${{gatewayUrl}}${{capabilityCallPath}}`, {{
                    method: 'POST',
                    headers,
                    body: JSON.stringify({{
                      context: request.context,
                      name,
                      args: [],
                      kwargs,
                      state: request.state,
                    }}),
                  }});
                  if (!response.ok) {{
                    throw new Error(`Capability ${{name}} failed: ${{response.status}} ${{await response.text()}}`);
                  }}
                  const payload = await response.json();
                  if (payload.platform_effects !== undefined) {{
                    if (!Array.isArray(payload.platform_effects)) {{
                      throw new Error(`Capability ${{name}} returned invalid platform_effects`);
                    }}
                    platformEffects.push(...payload.platform_effects);
                  }}
                  if (payload.state && typeof payload.state === 'object' && !Array.isArray(payload.state)) {{
                    for (const key of Object.keys(request.state ?? {{}})) delete request.state[key];
                    Object.assign(request.state, payload.state);
                  }}
                  if (payload.status === 'interrupt') {{
                    throw new CapabilityInterrupt(payload);
                  }}
                  return payload.result;
                }};

                stage = 'user';
                const state = request.state ?? {{}};
                const sandbox = {{}};
                for (const name of nodeSafeGlobals) {{
                  if (name in globalThis) {{
                    sandbox[name] = globalThis[name];
                  }}
                }}
                sandbox.capability = capability;
                sandbox.Buffer = SafeBuffer;
                sandbox.FlowInterrupt = FlowInterrupt;
                sandbox.variables = (state.variables && typeof state.variables === 'object') ? state.variables : {{}};
                sandbox.console = makeConsole(logs);
                sandbox.setTimeout = setTimeout;
                sandbox.clearTimeout = clearTimeout;
                sandbox.Promise = Promise;
                sandbox.__sandboxModules = sandboxModules;
                installSdkNamespaces(sandbox, request, capability);

                const context = vm.createContext(sandbox, {{
                  name: 'code-runner-node-sandbox',
                  codeGeneration: {{ strings: false, wasm: false }},
                }});
                const cpuTimeoutMs = Math.max(1, Number(request.sandbox?.limits?.cpu_time_limit_seconds || 15)) * 1000;
                script.runInContext(context, {{ timeout: cpuTimeoutMs }});
                const entrypoint = context.__entrypoint;
                if (typeof entrypoint !== 'function') {{
                  throw new Error(`Entrypoint function not found: ${{entrypointName}}`);
                }}
                const result = await entrypoint(request.args ?? {{}}, state);
                const stateReturned = result === state;
                return {{
                  status: 'completed',
                  result: stateReturned ? null : result,
                  state,
                  state_returned: stateReturned,
                  logs,
                  platform_effects: platformEffects,
                }};
              }} catch (error) {{
                if (error instanceof CapabilityInterrupt) {{
                  return {{
                    status: 'interrupted',
                    result: error.payload?.result,
                    state: request.state ?? {{}},
                    interrupt: error.payload?.interrupt,
                    logs,
                    platform_effects: platformEffects,
                  }};
                }}
                if (error instanceof FlowInterrupt) {{
                  return {{
                    status: 'interrupted',
                    result: null,
                    state: request.state ?? {{}},
                    interrupt: {{
                      kind: String(error.body?.kind ?? 'user_message'),
                      body: error.body,
                    }},
                    logs,
                    platform_effects: platformEffects,
                  }};
                }}
                return {{
                  status: 'failed',
                  result: null,
                  state: request.state ?? {{}},
                  error: {{
                    language: request.language ?? 'javascript',
                    service: {json.dumps(SERVICE_NAME)},
                    stage,
                    message: error?.message ?? String(error),
                    exception_type: error?.name ?? 'Error',
                    traceback: error?.stack ?? String(error),
                    request_id: request.context?.request_id ?? null,
                    trace_id: request.context?.trace_id ?? null,
                  }},
                  logs,
                  platform_effects: platformEffects,
                }};
              }}
            }}

            const outcome = await executeInWorker();
            parentPort.postMessage(outcome);
            """
        ).strip()
