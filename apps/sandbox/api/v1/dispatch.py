"""Исполнение, валидация и анализ кода."""

from fastapi import APIRouter

from apps.sandbox.di import Di
from core.capabilities import (
    CodeExecutionRequest,
    CodeExecutionResponse,
    CodeValidationRequest,
    CodeValidationResponse,
)
from core.code_contract import (
    CodeContractAnalyzeRequest,
    CodeContractAnalyzeResponse,
    scan_code_contract,
)

router = APIRouter(tags=["code"])


@router.post("/exec")
async def execute(payload: CodeExecutionRequest, di: Di) -> CodeExecutionResponse:
    return await di.code_service.execute(payload, gateway=di.capability_registry.call)


@router.post("/validate")
async def validate(payload: CodeValidationRequest, di: Di) -> CodeValidationResponse:
    return await di.code_service.prepare(payload)


@router.post("/analyze")
async def analyze(payload: CodeContractAnalyzeRequest) -> CodeContractAnalyzeResponse:
    contract = scan_code_contract(payload.language, payload.code)
    return CodeContractAnalyzeResponse(language=payload.language, contract=contract)
