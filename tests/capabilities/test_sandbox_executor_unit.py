"""Контракт допуска к исполнению и проверки SDK."""

from __future__ import annotations

import pytest

from apps.sandbox.csharp.services.executor import CsharpSandboxExecutor
from apps.sandbox.di import SandboxDi
from apps.sandbox.go.services.executor import (
    FORBIDDEN_GO_IMPORTS,
    GoSandboxExecutor,
)
from apps.sandbox.node.services.executor import NodeSandboxExecutor
from apps.sandbox.python.services.executor import PythonSandboxExecutor
from core.capabilities import (
    CAPABILITY_LANGUAGES,
    CapabilityExecutionContext,
    CapabilityExecutionTokenClaims,
    CapabilityLanguage,
    CapabilityManifest,
    CodeExecutionRequest,
    CodeSandboxPolicy,
    CodeValidationRequest,
    execution_token_exp,
    issue_execution_token,
    locked_down_code_sandbox_policy,
)
from core.capabilities.runner_pool import BuildPool
from core.config import get_settings


def _sandbox_policy(wall_time_limit_seconds: int) -> CodeSandboxPolicy:
    return locked_down_code_sandbox_policy(
        wall_time_limit_seconds=wall_time_limit_seconds,
        cpu_time_limit_seconds=wall_time_limit_seconds,
        memory_limit_mb=256,
        filesystem_limit_mb=64,
        stdout_stderr_limit_bytes=1_048_576,
    )


def _claims() -> CapabilityExecutionTokenClaims:
    return CapabilityExecutionTokenClaims(
        company_id="system",
        user_id="executor_unit_user",
        flow_id="executor_unit_flow",
        branch_id="main",
        session_id="executor_unit_flow:executor_unit_ctx",
        task_id="executor_unit_task",
        context_id="executor_unit_ctx",
        channel="a2a",
        request_id="executor-unit-request-id",
        exp=execution_token_exp(300),
    )


def _signed_context() -> CapabilityExecutionContext:
    return CapabilityExecutionContext(
        execution_token=issue_execution_token(_claims()),
        company_id="system",
        user_id="executor_unit_user",
        flow_id="executor_unit_flow",
        branch_id="main",
        session_id="executor_unit_flow:executor_unit_ctx",
        task_id="executor_unit_task",
        context_id="executor_unit_ctx",
        channel="a2a",
        request_id="executor-unit-request-id",
        trace_id="executor-unit-trace-id",
    )


def _tampered_context() -> CapabilityExecutionContext:
    """Context где company_id не совпадает с claims в token — verify_execution_context падает."""
    return CapabilityExecutionContext(
        execution_token=issue_execution_token(_claims()),
        company_id="attacker-company",
        user_id="executor_unit_user",
        flow_id="executor_unit_flow",
        branch_id="main",
        session_id="executor_unit_flow:executor_unit_ctx",
        task_id="executor_unit_task",
        context_id="executor_unit_ctx",
        channel="a2a",
        request_id="executor-unit-request-id",
        trace_id="executor-unit-trace-id",
    )


def _execution_request(
    language: CapabilityLanguage,
    code: str,
    *,
    context: CapabilityExecutionContext | None = None,
) -> CodeExecutionRequest:
    return CodeExecutionRequest(
        kind="node",
        language=language,
        code=code,
        entrypoint=None,
        wall_time_limit_seconds=30,
        sandbox=_sandbox_policy(30),
        args={},
        state={},
        context=context or _signed_context(),
        capability_manifest=CapabilityManifest(version="unit-test", capabilities=[]),
    )


def _validation_request(
    language: CapabilityLanguage,
    code: str,
    *,
    context: CapabilityExecutionContext | None = None,
) -> CodeValidationRequest:
    return CodeValidationRequest(
        kind="node",
        language=language,
        code=code,
        entrypoint=None,
        wall_time_limit_seconds=30,
        sandbox=_sandbox_policy(30),
        context=context or _signed_context(),
        capability_manifest=CapabilityManifest(version="unit-test", capabilities=[]),
    )


# --- Go static source guard -------------------------------------------------


class TestGoStaticSourceGuard:
    """``GoSandboxExecutor._validate_user_source`` — pure-валидатор импортов."""

    def test_blocks_every_forbidden_top_level_import(self) -> None:
        executor = GoSandboxExecutor(get_settings().server, BuildPool(get_settings().sandbox_exec))
        for forbidden in sorted(FORBIDDEN_GO_IMPORTS):
            source = (
                "package main\n\n"
                f'import "{forbidden}"\n\n'
                "func Run(args map[string]any, state map[string]any) (any, error) {\n"
                "    return nil, nil\n"
                "}\n"
            )
            with pytest.raises(PermissionError, match="not allowed"):
                executor._validate_user_source(source)

    def test_blocks_forbidden_subpath_import_root(self) -> None:
        executor = GoSandboxExecutor(get_settings().server, BuildPool(get_settings().sandbox_exec))
        source = (
            "package main\n\n"
            'import "os/exec"\n\n'
            "func Run(args map[string]any, state map[string]any) (any, error) {\n"
            "    return nil, nil\n"
            "}\n"
        )
        with pytest.raises(PermissionError, match="os"):
            executor._validate_user_source(source)

    def test_allows_safe_imports(self) -> None:
        executor = GoSandboxExecutor(get_settings().server, BuildPool(get_settings().sandbox_exec))
        source = (
            "package main\n\n"
            'import "strings"\n\n'
            "func Run(args map[string]any, state map[string]any) (any, error) {\n"
            '    return strings.ToUpper("ok"), nil\n'
            "}\n"
        )
        executor._validate_user_source(source)

    def test_blocks_stdlib_outside_allowlist(self) -> None:
        executor = GoSandboxExecutor(get_settings().server, BuildPool(get_settings().sandbox_exec))
        source = (
            "package main\n\n"
            'import "net/http"\n\n'
            "func Run(args map[string]any, state map[string]any) (any, error) {\n"
            "    return nil, nil\n"
            "}\n"
        )
        with pytest.raises(PermissionError, match="net/http"):
            executor._validate_user_source(source)

    def test_go_imports_parses_single_and_multi_line(self) -> None:
        executor = GoSandboxExecutor(get_settings().server, BuildPool(get_settings().sandbox_exec))
        single = 'package main\nimport "fmt"\n'
        multi = (
            "package main\nimport (\n"
            '  "fmt"\n'
            '  "strings"\n'
            ")\n"
        )
        assert executor._go_imports(single) == ["fmt"]
        assert executor._go_imports(multi) == ["fmt", "strings"]

    def test_go_imports_returns_empty_when_no_imports(self) -> None:
        executor = GoSandboxExecutor(get_settings().server, BuildPool(get_settings().sandbox_exec))
        assert executor._go_imports("package main\n") == []

    def test_go_imports_reads_dot_alias_and_ignores_strings(self) -> None:
        executor = GoSandboxExecutor(get_settings().server, BuildPool(get_settings().sandbox_exec))
        source = "\n".join(
            [
                "package main",
                'import . "os"',
                'import alias "os/exec"',
                "import (",
                '    "fmt"',
                '    renamed "net/http"',
                ")",
                "func Run(args map[string]any, state map[string]any) (any, error) {",
                '    note := "import \\"os\\""',
                "    // import \"syscall\"",
                "    _ = note",
                "    return nil, nil",
                "}",
            ]
        )
        assert executor._go_imports(source) == ["os", "os/exec", "fmt", "net/http"]
        with pytest.raises(PermissionError, match="os"):
            executor._validate_user_source(source)


# --- C# static source guard -------------------------------------------------


class TestCsharpStaticSourceGuard:
    """``CsharpSandboxExecutor._validate_user_source`` — using + forbidden patterns."""

    def test_rejects_disallowed_namespace(self) -> None:
        executor = CsharpSandboxExecutor(get_settings().server, BuildPool(get_settings().sandbox_exec))
        source = (
            "using System.Net.Http;\n\n"
            "object? Run(Dictionary<string, object?> args, Dictionary<string, object?> state)\n"
            "{\n"
            "    return null;\n"
            "}\n"
        )
        with pytest.raises(PermissionError, match="System.Net.Http"):
            executor._validate_user_source(source)

    def test_allows_whitelisted_usings(self) -> None:
        executor = CsharpSandboxExecutor(get_settings().server, BuildPool(get_settings().sandbox_exec))
        source = (
            "using System;\n"
            "using System.Collections.Generic;\n"
            "using System.Linq;\n"
            "using System.Text.RegularExpressions;\n"
            "using System.Threading.Tasks;\n\n"
            "object? Run(Dictionary<string, object?> args, Dictionary<string, object?> state)\n"
            "{\n"
            "    return args.Count;\n"
            "}\n"
        )
        executor._validate_user_source(source)

    def test_rejects_forbidden_pattern_in_body(self) -> None:
        executor = CsharpSandboxExecutor(get_settings().server, BuildPool(get_settings().sandbox_exec))
        source = (
            "using System.Collections.Generic;\n\n"
            "object? Run(Dictionary<string, object?> args, Dictionary<string, object?> state)\n"
            "{\n"
            '    return System.Diagnostics.Process.Start("ls");\n'
            "}\n"
        )
        with pytest.raises(PermissionError, match="Diagnostics"):
            executor._validate_user_source(source)

    def test_allows_forbidden_words_inside_strings_and_comments(self) -> None:
        executor = CsharpSandboxExecutor(get_settings().server, BuildPool(get_settings().sandbox_exec))
        source = (
            "using System.Collections.Generic;\n\n"
            "object? Run(Dictionary<string, object?> args, Dictionary<string, object?> state)\n"
            "{\n"
            '    // System.Diagnostics.Process.Start("ls")\n'
            '    var note = "Process the Environment Directory";\n'
            "    return note;\n"
            "}\n"
        )
        executor._validate_user_source(source)

    def test_rejects_reflection_pattern(self) -> None:
        executor = CsharpSandboxExecutor(get_settings().server, BuildPool(get_settings().sandbox_exec))
        source = (
            "using System.Collections.Generic;\n\n"
            "object? Run(Dictionary<string, object?> args, Dictionary<string, object?> state)\n"
            "{\n"
            "    return System.Reflection.Assembly.Load(new byte[0]);\n"
            "}\n"
        )
        with pytest.raises(PermissionError, match="Reflection"):
            executor._validate_user_source(source)


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.asyncio
async def test_invalid_company_rejected_before_execution(sandbox_di: SandboxDi, language: CapabilityLanguage) -> None:
    request = _execution_request(language, "x", context=_tampered_context())
    response = await sandbox_di.code_service.run(request)
    assert response.status == "failed"
    assert response.error is not None
    assert response.error.stage == "security"
    assert response.error.request_id == request.context.request_id
    assert response.error.trace_id == request.context.trace_id


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.asyncio
async def test_invalid_company_rejected_before_validation(sandbox_di: SandboxDi, language: CapabilityLanguage) -> None:
    request = _validation_request(language, "x", context=_tampered_context())
    response = await sandbox_di.code_service.run(request)
    assert not response.valid
    assert response.error is not None
    assert response.error.stage == "security"
    assert response.error.language == language


class TestPythonExecutorInProcess:
    """Pure-логика ``PythonSandboxExecutor`` без subprocess."""

    def test_worker_source_contains_sandbox_imports(self) -> None:
        executor = PythonSandboxExecutor(get_settings().server)
        source = executor._worker_source()
        assert "import ast" in source
        assert "import json" in source
        assert "import traceback" in source
        assert "capability_call_path" in source

    def test_worker_source_compiles_to_valid_python(self) -> None:
        executor = PythonSandboxExecutor(get_settings().server)
        source = executor._worker_source()
        _ = compile(source, "<python_worker_source>", "exec")

    def test_worker_source_forwards_traceparent_to_gateway(self) -> None:
        executor = PythonSandboxExecutor(get_settings().server)
        source = executor._worker_source()
        assert 'current_request.get("traceparent")' in source
        assert 'headers["traceparent"]' in source

    def test_serialize_ipc_payload_injects_traceparent(self) -> None:
        import json
        from pathlib import Path

        executor = PythonSandboxExecutor(get_settings().server)
        request = _execution_request("python", "async def run(args, state):\n    return args\n")
        traceparent = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"
        payload = json.loads(
            executor._serialize_ipc_payload(
                request,
                call_tmp_dir=Path("/tmp/sandbox-call"),
                traceparent=traceparent,
            )
        )
        assert payload["traceparent"] == traceparent
        assert payload["_call_tmp_dir"] == "/tmp/sandbox-call"

    def test_serialize_ipc_payload_omits_traceparent_when_absent(self) -> None:
        import json
        from pathlib import Path

        executor = PythonSandboxExecutor(get_settings().server)
        request = _execution_request("python", "async def run(args, state):\n    return args\n")
        payload = json.loads(
            executor._serialize_ipc_payload(
                request,
                call_tmp_dir=Path("/tmp/sandbox-call"),
                traceparent=None,
            )
        )
        assert "traceparent" not in payload

    def test_execute_rejects_wrong_language_without_worker(self) -> None:
        import asyncio

        executor = PythonSandboxExecutor(get_settings().server)
        request = _execution_request("go", "package main\n")
        response = asyncio.run(executor.execute(request))
        assert response.status == "failed"
        assert response.error is not None
        assert response.error.stage == "validation"
        assert response.error.exception_type == "UnsupportedLanguageError"

    def test_validate_rejects_wrong_language_without_worker(self) -> None:
        import asyncio

        executor = PythonSandboxExecutor(get_settings().server)
        request = _validation_request("go", "package main\n")
        response = asyncio.run(executor.validate(request))
        assert response.valid is False
        assert response.error is not None
        assert response.error.stage == "validation"
        assert response.error.exception_type == "UnsupportedLanguageError"


# --- Node executor specifics ------------------------------------------------


class TestNodeExecutorInProcess:
    """Pure-логика ``NodeSandboxExecutor`` без subprocess."""

    def test_execute_rejects_wrong_language_without_worker(self) -> None:
        import asyncio

        executor = NodeSandboxExecutor(get_settings().server)
        request = _execution_request("python", "x = 1\n")
        response = asyncio.run(executor.execute(request))
        assert response.status == "failed"
        assert response.error is not None
        assert response.error.stage == "validation"
        assert response.error.exception_type == "UnsupportedLanguageError"

    def test_validate_rejects_wrong_language_without_worker(self) -> None:
        import asyncio

        executor = NodeSandboxExecutor(get_settings().server)
        request = _validation_request("python", "x = 1\n")
        response = asyncio.run(executor.validate(request))
        assert response.valid is False
        assert response.error is not None
        assert response.error.stage == "validation"
        assert response.error.exception_type == "UnsupportedLanguageError"


# --- Go executor specifics --------------------------------------------------


class TestGoExecutorInProcess:
    """Pure-логика ``GoSandboxExecutor`` без subprocess."""

    def test_execute_rejects_wrong_language_without_build(self) -> None:
        import asyncio

        executor = GoSandboxExecutor(get_settings().server, BuildPool(get_settings().sandbox_exec))
        request = _execution_request("python", "x = 1\n")
        response = asyncio.run(executor.execute(request))
        assert response.status == "failed"
        assert response.error is not None
        assert response.error.stage == "validation"
        assert response.error.exception_type == "UnsupportedLanguageError"

    def test_validate_rejects_wrong_language_without_build(self) -> None:
        import asyncio

        executor = GoSandboxExecutor(get_settings().server, BuildPool(get_settings().sandbox_exec))
        request = _validation_request("python", "x = 1\n")
        response = asyncio.run(executor.validate(request))
        assert response.valid is False
        assert response.error is not None
        assert response.error.stage == "validation"
        assert response.error.exception_type == "UnsupportedLanguageError"


# --- C# executor specifics --------------------------------------------------


class TestCsharpExecutorInProcess:
    """Pure-логика ``CsharpSandboxExecutor`` без subprocess."""

    def test_execute_rejects_wrong_language_without_build(self) -> None:
        import asyncio

        executor = CsharpSandboxExecutor(get_settings().server, BuildPool(get_settings().sandbox_exec))
        request = _execution_request("python", "x = 1\n")
        response = asyncio.run(executor.execute(request))
        assert response.status == "failed"
        assert response.error is not None
        assert response.error.stage == "validation"
        assert response.error.exception_type == "UnsupportedLanguageError"

    def test_validate_rejects_wrong_language_without_build(self) -> None:
        import asyncio

        executor = CsharpSandboxExecutor(get_settings().server, BuildPool(get_settings().sandbox_exec))
        request = _validation_request("python", "x = 1\n")
        response = asyncio.run(executor.validate(request))
        assert response.valid is False
        assert response.error is not None
        assert response.error.stage == "validation"
        assert response.error.exception_type == "UnsupportedLanguageError"
