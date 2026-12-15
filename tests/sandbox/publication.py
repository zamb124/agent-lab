"""Публикация SDK через штатный HTTP-контракт тестового стека."""

from httpx2 import AsyncClient

from core.capabilities import CodeExecutionRequest, CodeValidationRequest, CodeValidationResponse
from core.capabilities.models import SANDBOX_VALIDATE_PATH
from core.config import get_settings
from core.types import JsonObject


async def validate_function(source: CodeValidationRequest) -> CodeValidationResponse:
    url = get_settings().server.get_service_url("sandbox")
    async with AsyncClient(base_url=url, timeout=250, trust_env=False) as client:
        response = await client.post(SANDBOX_VALIDATE_PATH, json=source.model_dump(mode="json"))
    response.raise_for_status()
    return CodeValidationResponse.model_validate_json(response.content)


async def publish_function(
    source: CodeValidationRequest, *, args: JsonObject, state: JsonObject,
) -> CodeExecutionRequest:
    publication = await validate_function(source)
    assert publication.valid, publication.error
    return publication.invocation(
        args=args, state=state, context=source.context, timeout_seconds=source.wall_time_limit_seconds,
    )
