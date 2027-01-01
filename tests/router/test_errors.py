"""API errors at the public boundary. Use HTTP instead of SDK exception mappings."""

from pathlib import Path

import httpx2
import pytest
from aiohttp import web

from core.ai.router_control import RouterCall
from core.types import parse_json_object, require_json_object
from tests.fixtures.aiohttp_ephemeral import ephemeral_web_server
from tests.fixtures.test_database_env import TEST_ROUTER_CONTROL_TOKEN
from tests.router.client import Router, running_router
from tests.router.load_probe import router_metrics
from tests.router.media import PNG, WAV


def check_failure(response: httpx2.Response, status: int, code: str) -> str:
    assert response.status_code == status
    body = parse_json_object(response.content)
    error = require_json_object(body["error"])
    assert body["request_id"] == response.headers["x-request-id"]
    assert response.headers["x-should-retry"] == "false" and "no-store" in response.headers["cache-control"]
    assert error["code"] == code
    message = error["message"]
    assert isinstance(message, str) and len(message) > 10 and message != code
    assert "private" not in response.text and "upstream:" not in response.text
    return message


@pytest.mark.parametrize(("status", "public", "code"), [
    (400, 400, "provider_rejected"), (401, 401, "provider_access_denied"),
    (402, 402, "provider_balance"), (403, 403, "provider_access_denied"),
    (404, 404, "provider_model_not_found"), (407, 503, "egress_unavailable"),
    (408, 502, "upstream_timeout"), (413, 413, "payload_too_large"),
    (415, 415, "unsupported_media_type"), (422, 422, "provider_rejected"),
    (429, 429, "provider_rate_limited"), (500, 502, "upstream_outcome_unknown"),
    (502, 502, "upstream_outcome_unknown"), (503, 503, "provider_overloaded"),
    (504, 502, "upstream_timeout"), (529, 503, "provider_overloaded"),
])
async def test_provider_failure(router_url: Router, status: int, public: int, code: str) -> None:
    url, sends, receipts = router_url
    async with httpx2.AsyncClient(base_url=url, trust_env=False) as client:
        result = await client.post("chat/completions", headers={"authorization": "Bearer managed"},
                                   json={"model": "test/chat", "messages": [{"role": "user", "content": "private"}],
                                         "fixture_status": status})
    _ = check_failure(result, public, code)
    assert sends == ["Bearer provider-key"] and len(receipts) == 1
    assert receipts[0]["operation_id"] == result.headers["x-request-id"]
    assert receipts[0]["outcome"] == ("unknown" if status >= 500 or status == 408 else "rejected")
    assert "provider_retry_after" not in receipts[0]


@pytest.mark.parametrize(("status", "delay", "expected"), [
    (429, "12", 12), (402, "34", 34), (429, "bad value", 60), (429, "0", 1),
    (429, "999999999", 60), (404, "9", None),
])
async def test_free_pause_is_bounded_and_only_for_exhausted_accounts(
    router_url: Router, status: int, delay: str, expected: int | None,
) -> None:
    url, sends, receipts = router_url
    async with httpx2.AsyncClient(base_url=url, trust_env=False) as client:
        result = await client.post("chat/completions", headers={"authorization": "Bearer managed-free"}, json={
            "model": "test/chat", "messages": [{"role": "user", "content": "test"}],
            "fixture_status": status, "fixture_delay": delay,
        })
    assert result.status_code == status and len(sends) == len(receipts) == 1
    assert receipts[0]["outcome"] == "rejected"
    assert receipts[0].get("provider_retry_after") == expected


async def test_input_failures_before_admission(router_url: Router) -> None:
    url, sends, receipts = router_url
    async with httpx2.AsyncClient(base_url=url, trust_env=False, headers={"accept-language": "ru-RU, en;q=0.5"}) as client:
        message = check_failure(await client.post("chat/completions", json={}), 400, "missing_model")
        assert "модель" in message
        _ = check_failure(await client.post("chat/completions", content="private"), 415, "unsupported_media_type")
        _ = check_failure(await client.post("chat/completions", headers={"content-type": "application/json"},
                                        content=b'{"private"'), 400, "invalid_request")
        _ = check_failure(await client.get("missing"), 404, "endpoint_not_found")
        method = await client.get("chat/completions")
        _ = check_failure(method, 405, "method_not_allowed")
        assert "POST" in method.headers["allow"]
        _ = check_failure(await client.get("models"), 401, "invalid_api_key")
        claude = await client.post("messages", json={"model": "test"})
        _ = check_failure(claude, 400, "invalid_request")
        assert parse_json_object(claude.content)["type"] == "error"
        google = await client.post(url.removesuffix("/v1") + "/v1beta/models/private:generateContent", json={})
        error = require_json_object(parse_json_object(google.content)["error"])
        assert error["code"] == 400 and error["status"] == "INVALID_ARGUMENT"
        assert google.headers["x-request-id"] in google.text and "private" not in google.text
    assert not sends and not receipts


@pytest.mark.parametrize(("endpoint", "field", "name", "data", "mime", "code"), [
    ("audio/transcriptions", "file", "private.wav", PNG, "audio/wav", "invalid_audio"),
    ("audio/transcriptions", "file", "private.wav", WAV, "image/png", "invalid_audio"),
    ("audio/transcriptions", "file", "private.m4a", WAV, "audio/mp4", "invalid_audio"),
    ("images/edits", "image", "private.jpg", PNG, "image/jpeg", "invalid_image"),
    ("images/edits", "image", "private.png", WAV, "image/png", "invalid_image"),
    ("images/edits", "mask", "private.jpg", PNG, "image/jpeg", "invalid_image"),
    ("images/edits", "unsupported", "private.png", PNG, "image/png", "invalid_multipart"),
])
async def test_bad_files_never_leave_router(
    router_url: Router, endpoint: str, field: str, name: str, data: bytes, mime: str, code: str
) -> None:
    url, sends, receipts = router_url
    async with httpx2.AsyncClient(base_url=url, trust_env=False, headers={"authorization": "Bearer managed"}) as client:
        result = await client.post(endpoint, data={"model": "test/image", "prompt": "private"},
                                   files={field: (name, data, mime)})
        _ = check_failure(result, 400, code)
    assert not sends and not receipts


@pytest.mark.parametrize(("provider_code", "expected"), [
    ("insufficient_quota", "provider_balance"),
    ("credit_balance_exhausted", "provider_balance"),
    ("project_spend_limit_exceeded", "provider_spend_limit"),
    ("organization_spend_limit_exceeded", "provider_spend_limit"),
    ("private-unknown-code", "provider_rate_limited"),
])
async def test_provider_quota_codes(router_url: Router, provider_code: str, expected: str) -> None:
    url, sends, receipts = router_url
    async with httpx2.AsyncClient(base_url=url, trust_env=False) as client:
        result = await client.post("chat/completions", headers={"authorization": "Bearer personal"},
                                   json={"model": "test/chat", "messages": [{"role": "user", "content": "test"}],
                                         "fixture_status": 429, "fixture_code": provider_code})
    _ = check_failure(result, 429, expected)
    assert len(sends) == len(receipts) == 1


async def test_audio_timestamp_lists_and_image_options(router_url: Router) -> None:
    url, sends, receipts = router_url
    async with httpx2.AsyncClient(base_url=url, trust_env=False, headers={"authorization": "Bearer personal"}) as client:
        options = {"model": "test/audio", "language": "ru", "prompt": "example audio"}
        for levels, fmt in [(["segment"], "json"), (["word", "word"], "verbose_json"), (["bad"], "verbose_json"),
                            (["word", "segment"], "verbose_json")]:
            result = await client.post("audio/transcriptions",
                                       data={**options, "timestamp_granularities[]": levels, "response_format": fmt},
                                       files={"file": ("private.wav", WAV, "audio/wav")})
            if levels == ["word", "segment"]:
                assert result.status_code == 200
            else:
                _ = check_failure(result, 400, "invalid_multipart")
        result = await client.post("images/generations", json={"model": "test/image", "prompt": "test",
                                                               "background": "transparent", "output_format": "jpeg"})
        _ = check_failure(result, 400, "invalid_request")
    assert len(sends) == len(receipts) == 1


async def test_interrupted_stream_preserves_locale_and_operation(router_url: Router) -> None:
    url, sends, receipts = router_url
    headers = {"authorization": "Bearer managed", "accept-language": "ru"}
    async with httpx2.AsyncClient(base_url=url, trust_env=False, headers=headers) as client:
        result = await client.post("chat/completions", json={
            "model": "test/chat", "stream": True, "messages": [{"role": "user", "content": "partial-tool"}],
        })
    assert result.status_code == 200 and "[DONE]" not in result.text
    assert "Поток прерван" in result.text and "outcome_unknown" in result.text
    assert result.headers["x-request-id"] in result.text
    assert len(receipts) == len(sends) == 1 and receipts[0]["outcome"] == "unknown"
    assert result.headers["x-request-id"] == receipts[0]["operation_id"]


@pytest.mark.parametrize(("preference", "language"), [
    ("ru;q=0, en", "en"),
    ("de, en;q=0.2, ru-RU;q=0.8", "ru"),
    ("es, RU;q=0.8, en;q=0.8", "ru"),
    ("en, ru", "en"),
    ("ru;q=0, *", "en"),
    ("de, *;q=1, en;q=0", "ru"),
    ("ru;q=NaN", "en"),
])
async def test_error_language_priority(router_url: Router, preference: str, language: str) -> None:
    url, sends, receipts = router_url
    async with httpx2.AsyncClient(base_url=url, trust_env=False) as client:
        response = await client.get("models", headers={"accept-language": preference})
    message = check_failure(response, 401, "invalid_api_key")
    assert response.headers["content-language"] == language
    assert message.startswith("Передайте" if language == "ru" else "Supply")
    assert not sends and not receipts


@pytest.mark.parametrize("names", [
    ("image", "image"), ("image", "image[]"), ("image[]", "image"), ("image[]", "mask", "mask"),
])
async def test_ambiguous_image_form_is_rejected(router_url: Router, names: tuple[str, ...]) -> None:
    url, sends, receipts = router_url
    async with httpx2.AsyncClient(base_url=url, trust_env=False, headers={"authorization": "Bearer managed"}) as client:
        response = await client.post("images/edits", data={"model": "test/image", "prompt": "private"},
                                     files=[(name, ("private.png", PNG, "image/png")) for name in names])
        _ = check_failure(response, 400, "invalid_multipart")
        generation = await client.post("images/generations", json={
            "model": "test/image", "prompt": "private", "image": [1, 2],
        })
        _ = check_failure(generation, 400, "invalid_request")
    assert not sends and not receipts


@pytest.mark.parametrize("models", [None, "b", [""], ["a"], ["b", "b"], ["b", "c", "d", "e"], ["a b"], [{"model": "b"}]])
async def test_invalid_model_sequence_is_rejected_before_admission(
    router_url: Router, admissions: list[RouterCall], models: object,
) -> None:
    url, sends, receipts = router_url
    async with httpx2.AsyncClient(base_url=url, trust_env=False) as client:
        result = await client.post("chat/completions", headers={"authorization": "Bearer managed"},
                                   json={"model": "a", "messages": [], "fallback_models": models})
    assert result.status_code == 400 and "invalid_fallback_models" in result.text
    assert not (sends or receipts or admissions)


@pytest.mark.parametrize(("status", "code"), [
    (401, ""), (402, ""), (403, ""), (408, ""), (429, "insufficient_quota"), (429, "veto"), (500, ""), (503, ""),
])
async def test_chain_never_bypasses_access_or_retries_uncertain_outcomes(router_url: Router, status: int, code: str) -> None:
    url, sends, receipts = router_url
    async with httpx2.AsyncClient(base_url=url, trust_env=False) as client:
        result = await client.post("chat/completions", headers={"authorization": "Bearer managed"},
                                   json={"model": "a", "messages": [{"role": "user", "content": "t"}],
                                         "fixture_status": status, "fixture_code": code, "fallback_models": ["b"]})
    assert result.is_error and len(sends) == len(receipts) == 1


@pytest.mark.parametrize("stream", [False, True])
async def test_explicit_responses_chain(router_url: Router, stream: bool) -> None:
    url, sends, receipts = router_url
    async with httpx2.AsyncClient(base_url=url, trust_env=False) as client:
        response = await client.post("responses", headers={"authorization": "Bearer byok"}, json={
            "model": "limited/a", "fallback_models": ["test/response"], "input": "ok",
            "store": False, "stream": stream, "max_output_tokens": 100,
        })
    assert response.status_code == 200 and response.headers["x-linnex-fallbacks"] == "1"
    assert "test/response" in response.text and "limited/a" not in response.text and "upstream" not in response.text
    assert len(sends) == len(receipts) == 2


@pytest.mark.parametrize("key", ["wrong-ack", "negative-ack"])
async def test_unconfirmed_rejection_stops_model_sequence(router_url: Router, key: str) -> None:
    url, sends, _ = router_url
    async with httpx2.AsyncClient(base_url=url, trust_env=False) as client:
        response = await client.post("chat/completions", headers={"authorization": f"Bearer {key}"}, json={
            "model": "limited/a", "fallback_models": ["b"], "messages": [{"role": "user", "content": "hi"}],
        })
    assert response.is_error and sends == ["Bearer limited-pool-key"]
    assert "x-linnex-model-refused" not in response.headers


@pytest.mark.parametrize("field", ["models", "fallbacks", "chain"])
async def test_provider_native_overrides_cannot_bypass_admission(
    router_url: Router, admissions: list[RouterCall], field: str,
) -> None:
    url, sends, receipts = router_url
    async with httpx2.AsyncClient(base_url=url, trust_env=False) as client:
        result = await client.post("chat/completions", headers={"authorization": "Bearer byok"},
                                   json={"model": "a", "messages": [{"role": "user", "content": "ok"}], field: ["b"]})
    assert result.status_code == 400 and not (sends or receipts or admissions)


@pytest.mark.parametrize(("status", "attempts"), [(404, 2), (429, 2), (403, 1)])
async def test_chain_stops_at_last_authorized_model(router_url: Router, status: int, attempts: int) -> None:
    url, sends, receipts = router_url
    async with httpx2.AsyncClient(base_url=url, trust_env=False) as client:
        response = await client.post("chat/completions", headers={"authorization": "Bearer byok"}, json={
            "model": "test/chat", "fallback_models": ["test/second"], "fixture_status": status,
            "messages": [{"role": "user", "content": "hello"}],
        })
    assert len(sends) == len(receipts) == attempts
    assert response.status_code == status
    assert response.headers["x-request-id"] == receipts[0]["operation_id"]
    assert "x-linnex-model-refused" not in response.headers


@pytest.mark.parametrize(("delay", "code", "expected"), [
    ("120", "rate_limit", "120"),
    ("Wed, 21 Oct 2037 07:28:00 GMT", "veto", "Wed, 21 Oct 2037 07:28:00 GMT"),
    ("25", "insufficient_quota", None),
    ("invalid-private-details", "rate_limit", None),
    ("-3", "rate_limit", None),
])
async def test_rate_limit_preserves_only_valid_retry_after(
    router_url: Router, delay: str, code: str, expected: str | None,
) -> None:
    url, sends, receipts = router_url
    async with httpx2.AsyncClient(base_url=url, trust_env=False) as client:
        response = await client.post("chat/completions", headers={"authorization": "Bearer byok"}, json={
            "model": "test/chat", "messages": [{"role": "user", "content": "hello"}],
            "fixture_status": 429, "fixture_delay": delay, "fixture_code": code,
        })
    assert response.status_code == 429
    assert response.headers.get("retry-after") == expected
    assert response.headers.get("x-should-retry") == "false"
    assert "private" not in response.text
    assert len(sends) == len(receipts) == 1


@pytest.mark.parametrize(("status", "code", "mapped"), [
    (400, "context_length_exceeded", "provider_context_length"),
    (422, "context_length_exceeded", "provider_context_length"),
    (400, "context_length_exceeded_lookalike", "provider_rejected"),
    (422, "insufficient_quota", "provider_rejected"),
    (429, "context_length_exceeded", "provider_rate_limited"),
])
async def test_context_rejection_is_typed_bounded_and_private(
    router_url: Router, status: int, code: str, mapped: str,
) -> None:
    url, sends, receipts = router_url
    async with httpx2.AsyncClient(base_url=url, trust_env=False) as client:
        result = await client.post("chat/completions", headers={"authorization": "Bearer personal"}, json={
            "model": "test/chat", "messages": [{"role": "user", "content": "test"}],
            "fixture_status": status, "fixture_code": code,
        })
    _ = check_failure(result, status, mapped)
    assert "x-linnex-model-refused" not in result.headers
    assert len(sends) == len(receipts) == 1


async def test_cold_start_and_control_outage_do_not_grant_access(router_executable: Path) -> None:
    """Exercise a real Rust process before, during and after a control-plane outage."""
    online = False
    calls: list[str] = []
    auth = {"Authorization": "Bearer private"}

    async def control(request: web.Request) -> web.Response:
        assert request.headers["x-linnex-service"] == TEST_ROUTER_CONTROL_TOKEN
        calls.append(request.path)
        if not online:
            assert request.transport is not None
            request.transport.abort()
            return web.Response(status=503)
        if request.path == "/ready":
            return web.json_response({"ready": True})
        assert request.headers["Authorization"] == auth["Authorization"]
        return web.json_response({"models": [{"id": "test/model", "created": 1, "owned_by": "test"}]})

    async def unavailable(client: httpx2.AsyncClient) -> None:
        assert (await client.get("/health")).status_code == 200
        assert (await client.get("/ready")).status_code == 503
        _ = check_failure(await client.get("/v1/models"), 401, "invalid_api_key")
        _ = check_failure(await client.get("/v1/models", headers=auth), 503, "control_unavailable")
        payload = {"model": "test/model", "messages": [{"role": "user", "content": "private"}]}
        reply = await client.post("/v1/chat/completions", json=payload, headers=auth)
        _ = check_failure(reply, 503, "control_unavailable")
        assert TEST_ROUTER_CONTROL_TOKEN not in reply.text

    app = web.Application()
    _ = app.router.add_post("/ready", control)
    _ = app.router.add_post("/catalog", control)
    _ = app.router.add_post("/admit", control)
    async with (
        ephemeral_web_server(app) as endpoint,
        running_router(router_executable, endpoint) as (url, process),
        httpx2.AsyncClient(base_url=url.removesuffix("/v1"), trust_env=False) as client,
    ):
        await unavailable(client)
        assert calls == ["/ready", "/catalog", "/admit"]
        calls.clear()
        online = True
        assert (await client.get("/ready")).status_code == 200
        assert (await client.get("/v1/models", headers=auth)).status_code == 200
        assert calls == ["/ready", "/catalog"]
        calls.clear()
        online = False
        await unavailable(client)
        assert calls == ["/ready", "/catalog", "/admit"]
        metrics = router_metrics((await client.get("/metrics")).text)
        assert metrics["router_catalog_seconds_count"] == "3"
        assert metrics["router_admission_seconds_count"] == "2"
        for stage in ("confirmation", "inference_admission", "reconnect"):
            assert metrics[f"router_{stage}_seconds_count"] == "0"
        assert process.returncode is None
