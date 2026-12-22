"""Gemini Developer API → real Router → local HTTP service."""

import pytest

from core.types import parse_json_object, require_json_array, require_json_object
from tests.router.client import Router
from tests.router.native import GENERATE, STREAM, USER, check_gemini_usage, gemini, gemini_payload


@pytest.mark.parametrize("key", ["personal", "managed"])
async def test_gemini_followup(router_url: Router, key: str) -> None:
    url, sends, receipts = router_url
    async with gemini(url, key) as client:
        result = await client.post(GENERATE, json=gemini_payload("normal"))
        assert result.status_code == 200
        reply = parse_json_object(result.content)
        assert reply["modelVersion"] == "custom-gemini"
        item = require_json_object(require_json_array(reply["candidates"])[0])
        content = require_json_object(item["content"])
        parts = require_json_array(content["parts"])
        assert require_json_object(parts[1])["thoughtSignature"] == "opaque-sig"
        followup = gemini_payload("followup")
        followup["contents"] = [USER, content, USER]
        result = await client.post(GENERATE, json=followup)
        assert result.status_code == 200
    assert sends == ["provider-key" if key == "managed" else "client-key"] * 2
    assert len(receipts) == 2
    for receipt in receipts:
        check_gemini_usage(receipt)


@pytest.mark.parametrize("case", ["normal", "tools", "bad-total", "safety", "partial", "mismatch", "error"])
async def test_gemini_stream(router_url: Router, case: str) -> None:
    url, sends, receipts = router_url
    async with gemini(url) as client:
        result = await client.post(STREAM, json=gemini_payload(case))
    assert result.status_code == 200 and sends == ["client-key"]
    assert "opaque-sig" in result.text and "custom-gemini" in result.text
    assert "upstream" not in result.text and "[DONE]" not in result.text
    assert ("outcome_unknown" in result.text) == (case in {"partial", "mismatch", "error"})
    if case in {"partial", "mismatch", "error"}:
        assert result.headers["x-request-id"] in result.text and "INTERNAL" in result.text
    assert len(receipts) == 1
    if case == "normal":
        check_gemini_usage(receipts[0])
    else:
        assert receipts[0]["outcome"] == "unknown"


async def test_gemini_invalid_options(router_url: Router) -> None:
    url, sends, receipts = router_url
    async with gemini(url) as client:
        for path in (GENERATE + "?key=override", STREAM + "&key=override", STREAM.split("?")[0]):
            response = await client.post(path, json=gemini_payload("normal"))
            assert response.status_code == 400
        for field in ("cachedContent", "cached_content", "model", "stream", "max_tokens"):
            response = await client.post(GENERATE, json={**gemini_payload("normal"), field: "override"})
            assert response.status_code == 400
        response = await client.post(GENERATE, json={**gemini_payload("normal"), "generationConfig": {"candidateCount": 2}})
        assert response.status_code == 400
        response = await client.post(GENERATE, headers={"x-api-key": "override"}, json=gemini_payload("normal"))
        assert response.status_code == 401
    assert not sends and not receipts
