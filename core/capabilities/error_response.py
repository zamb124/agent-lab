"""Хелперы для language-neutral envelope ошибок исполнения кода."""

from __future__ import annotations

from core.capabilities.models import (
    SANDBOX_SERVICE,
    CodeExecutionErrorEnvelope,
    CodeExecutionRequest,
    CodeExecutionResponse,
    CodeValidationRequest,
    CodeValidationResponse,
)


def code_execution_failed_response(
    request: CodeExecutionRequest,
    *,
    stage: str,
    message: str,
    exception_type: str,
    traceback_text: str | None = None,
    stdout: str | None = None,
    stderr: str | None = None,
) -> CodeExecutionResponse:
    """Собирает failed CodeExecutionResponse с сохранением полей корреляции."""
    return CodeExecutionResponse(
        status="failed",
        state=request.state,
        error=CodeExecutionErrorEnvelope(
            language=request.language,
            service=SANDBOX_SERVICE,
            stage=stage,
            message=message,
            exception_type=exception_type,
            traceback=traceback_text,
            stdout=stdout,
            stderr=stderr,
            request_id=request.context.request_id,
            trace_id=request.context.trace_id,
        ),
    )


def code_validation_failed_response(
    request: CodeValidationRequest,
    *,
    stage: str,
    message: str,
    exception_type: str,
    traceback_text: str | None = None,
    stdout: str | None = None,
    stderr: str | None = None,
) -> CodeValidationResponse:
    """Собирает failed CodeValidationResponse с сохранением полей корреляции."""
    return CodeValidationResponse(
        valid=False,
        error=CodeExecutionErrorEnvelope(
            language=request.language,
            service=SANDBOX_SERVICE,
            stage=stage,
            message=message,
            exception_type=exception_type,
            traceback=traceback_text,
            stdout=stdout,
            stderr=stderr,
            request_id=request.context.request_id,
            trace_id=request.context.trace_id,
        ),
    )
