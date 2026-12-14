"""Контракт допуска к исполнению и проверки SDK."""

from __future__ import annotations

import pytest

from apps.sandbox.di import SandboxDi
from apps.sandbox.services.syntax import go_imports, validate_csharp, validate_go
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
from core.capabilities.sandbox_libraries import GO_FORBIDDEN_IMPORTS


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
    """``validate_go`` — pure-валидатор импортов."""

    def test_blocks_every_forbidden_top_level_import(self) -> None:
        for forbidden in sorted(GO_FORBIDDEN_IMPORTS):
            source = (
                "package main\n\n"
                f'import "{forbidden}"\n\n'
                "func Run(args map[string]any, state map[string]any) (any, error) {\n"
                "    return nil, nil\n"
                "}\n"
            )
            with pytest.raises(PermissionError, match="not allowed"):
                validate_go(source)

    def test_blocks_forbidden_subpath_import_root(self) -> None:
        source = (
            "package main\n\n"
            'import "os/exec"\n\n'
            "func Run(args map[string]any, state map[string]any) (any, error) {\n"
            "    return nil, nil\n"
            "}\n"
        )
        with pytest.raises(PermissionError, match="os"):
            validate_go(source)

    def test_allows_safe_imports(self) -> None:
        source = (
            "package main\n\n"
            'import "strings"\n\n'
            "func Run(args map[string]any, state map[string]any) (any, error) {\n"
            '    return strings.ToUpper("ok"), nil\n'
            "}\n"
        )
        validate_go(source)

    def test_blocks_stdlib_outside_allowlist(self) -> None:
        source = (
            "package main\n\n"
            'import "net/http"\n\n'
            "func Run(args map[string]any, state map[string]any) (any, error) {\n"
            "    return nil, nil\n"
            "}\n"
        )
        with pytest.raises(PermissionError, match="net/http"):
            validate_go(source)

    def test_go_imports_parses_single_and_multi_line(self) -> None:
        single = 'package main\nimport "fmt"\n'
        multi = (
            "package main\nimport (\n"
            '  "fmt"\n'
            '  "strings"\n'
            ")\n"
        )
        assert go_imports(single) == ["fmt"]
        assert go_imports(multi) == ["fmt", "strings"]

    def test_go_imports_returns_empty_when_no_imports(self) -> None:
        assert go_imports("package main\n") == []

    def test_go_imports_reads_dot_alias_and_ignores_strings(self) -> None:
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
        assert go_imports(source) == ["os", "os/exec", "fmt", "net/http"]
        with pytest.raises(PermissionError, match="os"):
            validate_go(source)


# --- C# static source guard -------------------------------------------------


class TestCsharpStaticSourceGuard:
    """``validate_csharp`` — using + forbidden patterns."""

    def test_rejects_disallowed_namespace(self) -> None:
        source = (
            "using System.Net.Http;\n\n"
            "object? Run(Dictionary<string, object?> args, Dictionary<string, object?> state)\n"
            "{\n"
            "    return null;\n"
            "}\n"
        )
        with pytest.raises(PermissionError, match="System.Net.Http"):
            validate_csharp(source)

    def test_allows_whitelisted_usings(self) -> None:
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
        validate_csharp(source)

    def test_rejects_forbidden_pattern_in_body(self) -> None:
        source = (
            "using System.Collections.Generic;\n\n"
            "object? Run(Dictionary<string, object?> args, Dictionary<string, object?> state)\n"
            "{\n"
            '    return System.Diagnostics.Process.Start("ls");\n'
            "}\n"
        )
        with pytest.raises(PermissionError, match="Diagnostics"):
            validate_csharp(source)

    def test_allows_forbidden_words_inside_strings_and_comments(self) -> None:
        source = (
            "using System.Collections.Generic;\n\n"
            "object? Run(Dictionary<string, object?> args, Dictionary<string, object?> state)\n"
            "{\n"
            '    // System.Diagnostics.Process.Start("ls")\n'
            '    var note = "Process the Environment Directory";\n'
            "    return note;\n"
            "}\n"
        )
        validate_csharp(source)

    def test_rejects_reflection_pattern(self) -> None:
        source = (
            "using System.Collections.Generic;\n\n"
            "object? Run(Dictionary<string, object?> args, Dictionary<string, object?> state)\n"
            "{\n"
            "    return System.Reflection.Assembly.Load(new byte[0]);\n"
            "}\n"
        )
        with pytest.raises(PermissionError, match="Reflection"):
            validate_csharp(source)


@pytest.mark.asyncio
async def test_invalid_company_rejected_before_execution(sandbox_di: SandboxDi) -> None:
    request = CodeExecutionRequest(program_id="a" * 64, timeout_seconds=5, context=_tampered_context())
    response = await sandbox_di.code_service.execute(request, gateway=sandbox_di.capability_registry.call)
    assert response.status == "failed"
    assert response.error is not None
    assert response.error.stage == "security"
    assert response.error.request_id == request.context.request_id
    assert response.error.trace_id == request.context.trace_id


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.asyncio
async def test_invalid_company_rejected_before_validation(sandbox_di: SandboxDi, language: CapabilityLanguage) -> None:
    request = _validation_request(language, "x", context=_tampered_context())
    response = await sandbox_di.code_service.prepare(request)
    assert not response.valid
    assert response.error is not None
    assert response.error.stage == "security"
    assert response.program_id is None
