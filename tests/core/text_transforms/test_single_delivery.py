"""A transform must not replay an already delivered model call."""

import httpx2
import pytest
from a2a.types import Message, Part

from core.clients.llm.mock import MockLLM
from core.text_transforms.service import TextTransformService
from tests.fixtures.llm_runtime import capability_turn, llm_http_error, make_test_llm_runtime


@pytest.mark.parametrize("operation", ["complete", "summary", "schema", "vision", "vision_schema"])
@pytest.mark.parametrize("failure", ["timeout", "disconnect", "http", "invalid_output"])
async def test_model_result_is_consumed_once(operation: str, failure: str, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    async def chat(*_args: object, **_kwargs: object) -> Message:
        nonlocal calls
        assert _kwargs["flow_turn"] == capability_turn("text_transform")
        calls += 1
        if failure == "timeout":
            raise TimeoutError("after request")
        if failure == "disconnect":
            raise ConnectionResetError("during response")
        if failure == "http":
            raise llm_http_error(503, "busy")
        return Message()

    monkeypatch.setattr(MockLLM, "chat", chat)
    service = TextTransformService(make_test_llm_runtime())
    media = [Part(raw=b"image", media_type="image/png")] if operation.startswith("vision") else None
    expected = {
        "timeout": TimeoutError, "disconnect": ConnectionResetError,
        "http": httpx2.HTTPStatusError, "invalid_output": ValueError,
    }
    with pytest.raises(expected[failure]):
        if operation == "complete":
            _ = await service.complete("hello", turn=capability_turn("text_transform"), provider="mock", model="mock-gpt-4")
        elif operation.endswith("schema"):
            _ = await service.summarize_structured(
                "hello", turn=capability_turn("text_transform"), schema={"type": "object"}, media_parts=media, provider="mock", model="mock-gpt-4",
            )
        else:
            _ = await service.summarize("hello", turn=capability_turn("text_transform"), media_parts=media, provider="mock", model="mock-gpt-4")
    assert calls == 1
