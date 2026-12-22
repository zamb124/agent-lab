"""Native client requests and metering expectations shared across control backends."""

import httpx2

from core.types import JsonObject, require_json_object

GENERATE = "models/custom-gemini:generateContent"
STREAM = "models/custom-gemini:streamGenerateContent?alt=sse"
USER: JsonObject = {"role": "user", "parts": [{"text": "hello"}]}


def gemini_payload(case: str) -> JsonObject:
    return {"contents": [USER], "generationConfig": {"maxOutputTokens": 100}, "fixture_case": case}


def gemini(url: str, key: str = "personal") -> httpx2.AsyncClient:
    return httpx2.AsyncClient(base_url=url.removesuffix("/v1") + "/v1beta/",
                              headers={"x-goog-api-key": key}, trust_env=False)


def check_gemini_usage(receipt: JsonObject) -> None:
    assert receipt["outcome"] == "completed" and "opaque" not in str(receipt)
    usage = require_json_object(receipt["usage"])
    assert usage["prompt_tokens"] == 40 and usage["completion_tokens"] == 15 and usage["total_tokens"] == 55
    assert require_json_object(usage["prompt_tokens_details"])["cached_tokens"] == 32
    assert require_json_object(usage["completion_tokens_details"])["reasoning_tokens"] == 9


def claude_payload(case: str, *, stream: bool = True) -> JsonObject:
    return {"model": "test/opus", "messages": [{"role": "user", "content": "hello"}],
            "max_tokens": 200, "stream": stream, "system": case}


def check_claude_usage(receipt: JsonObject) -> None:
    assert "opaque" not in str(receipt)
    assert receipt["outcome"] == "completed"
    counts = require_json_object(receipt["usage"])
    assert counts["prompt_tokens"] == 40 and counts["completion_tokens"] == 15 and counts["total_tokens"] == 55
    details = require_json_object(counts["prompt_tokens_details"])
    assert details["cached_tokens"] == 31 and details["cache_write_tokens"] == 4
    assert details["cache_write_5m_tokens"] == 3 and details["cache_write_1h_tokens"] == 1
