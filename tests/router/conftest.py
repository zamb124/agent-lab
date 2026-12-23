"""Official SDK → compiled Router → HTTP control and provider, with no external calls."""

import asyncio
import json
from base64 import b64encode
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from starlette.datastructures import UploadFile

from core.ai.router_control import RouterCall, RouterControl
from core.billing.exceptions import BillingBalanceBlockedError
from core.billing.router import (
    RouterBinding,
    RouterConflictError,
    RouterProjectQuotaExceeded,
    RouterReceipt,
)
from core.http.router_egress import NetworkPath
from core.types import JsonObject, parse_json_object, require_json_object
from tests.fixtures.emulators import EmulatorServer
from tests.fixtures.router_gateway import catalog_router as catalog_router
from tests.fixtures.router_gateway import control as control
from tests.fixtures.router_gateway import router_executable as router_executable
from tests.router.application import CONTROL
from tests.router.client import SERVICE_TOKEN, Router, running_router
from tests.router.media import PNG, REFERENCE_PNG, WAV
from tests.router.provider_events import (
    chat_events,
    gemini_events,
    install_messages_provider,
    response_events,
)


@pytest.fixture
def refused_proxy(unused_tcp_port: int) -> str:
    # A bound non-listening socket silently drops SYNs on macOS. Use a closed port for ECONNREFUSED.
    return f"http://127.0.0.1:{unused_tcp_port}"


@pytest.fixture
def approved_proxy_routes() -> dict[str, list[str]]:
    return {}


@pytest.fixture
def billing_bindings() -> dict[str, RouterBinding]:
    return {}


@pytest.fixture
def admissions() -> list[RouterCall]:
    return []


@pytest.fixture
async def router_control_url(
    billing_bindings: dict[str, RouterBinding], admissions: list[RouterCall], control: RouterControl,
    emulator_server: EmulatorServer, approved_proxy_routes: dict[str, list[str]]
) -> AsyncIterator[Router]:
    app = FastAPI()
    sends: list[str] = []
    receipts: list[JsonObject] = []
    failed_ack: dict[str, str] = {}
    grants: dict[str, NetworkPath] = {}
    billed: set[str] = set()
    with emulator_server.serve(app) as url:

        @app.post("/catalog")
        async def catalog(request: Request) -> JsonObject:
            assert request.headers["x-linnex-service"] == SERVICE_TOKEN
            entry: JsonObject = {
                "id": "test/chat", "created": 123, "owned_by": "test",
                "capabilities": ["llm_chat", "llm_vision"], "input_modalities": ["text", "image"],
                "output_modalities": ["text"], "supported_parameters": ["tools", "temperature"],
                "context_length": 8192, "supports_tools": True, "supports_structured_output": False,
                "payload": {"internal": "internal-only"}, "endpoint": "/private",
            }
            if request.headers["authorization"] == "Bearer duplicate":
                return {"models": [entry, entry]}
            return {"models": [entry]}

        @app.post("/admit")
        async def admit(request: Request) -> Response:
            assert request.headers["x-linnex-service"] == SERVICE_TOKEN
            body = parse_json_object(await request.body(), "admission")
            call = RouterCall.model_validate(body)
            admissions.append(call)
            assert "idempotency-key" not in request.headers
            assert not {"messages", "input", "prompt", "query", "passages"} & body.keys()
            if body["endpoint"] == "messages":
                assert body["api_version"] in ("2023-06-01", "2026-10-21")
                assert body["max_tokens"] == 200
                assert "x-api-key" not in request.headers and "opaque" not in str(body)
            if body["endpoint"] == "responses":
                assert body["max_tokens"] == 100
                assert "private" not in str(body)
            dimensions = require_json_object(body["pricing_dimensions"], "pricing_dimensions")
            if body["endpoint"] == "audio/transcriptions":
                assert dimensions == {"audio_bytes": len(WAV)}
                assert "private.wav" not in str(body) and "example audio" not in str(body)
            if body["endpoint"] == "audio/speech":
                assert dimensions == {"characters": 6, "format": "wav"}
                assert "Привет" not in str(body)
            if body["endpoint"] == "images/edits":
                inputs = dimensions["input_images"]
                assert dimensions["images"] == 1 and inputs in (1, 2, 16)
                assert isinstance(inputs, int)
                assert dimensions["image_bytes"] == len(PNG) + (inputs - 1) * len(REFERENCE_PNG)
                assert dimensions["mask_bytes"] == len(PNG) and "private" not in str(body)
            if body["endpoint"] == "images/generations":
                assert dimensions["images"] == 2 and dimensions["size"] == "1024x1024"
            if body["endpoint"] == "rerank":
                assert dimensions == {"passages": 2}
            key = request.headers["authorization"]
            if key in {"Bearer wrong-ack", "Bearer negative-ack"}:
                failed_ack[str(body["operation_id"])] = key
            if key == "Bearer denied":
                return JSONResponse({}, status_code=403)
            if key == "Bearer unavailable":
                return JSONResponse({}, status_code=503)
            byok = key not in {"Bearer managed", "Bearer managed-openrouter", "Bearer missing-hold"}
            egress: JsonObject = {"kind": "direct"}
            reservation = "reserved" if key in {
                "Bearer managed", "Bearer managed-openrouter", "Bearer byok-hold"
            } else None
            endpoint = url + "/v1"
            binding = billing_bindings.get(key)
            if binding is not None:
                try:
                    path, egress = await control.egress.select(url, approved_proxy_routes.get(key))
                    approved = call.bind(binding, selection_digest=call.request_digest if call.chain else None)
                    operation, _ = await control.admit(binding.company_id, path, lambda _: (approved, None))
                except RouterConflictError as exc:
                    return JSONResponse({"code": str(exc)}, status_code=409)
                except RouterProjectQuotaExceeded as exc:
                    return JSONResponse({"code": str(exc)}, status_code=429)
                except BillingBalanceBlockedError as exc:
                    return JSONResponse({"code": str(exc)}, status_code=402)
                billed.add(operation.operation_id)
                reservation = operation.reservation_id
                byok = operation.cost_origin == "company"
            elif key in approved_proxy_routes:
                path, egress = await control.egress.select(url, approved_proxy_routes[key])
                grants[str(call.operation_id)] = path
            if key == "Bearer invalid-path":
                egress = {"kind": "proxy", "url": "invalid"}
            secret = "client-key" if byok else "provider-key"
            grant: JsonObject = {
                "operation_id": body["operation_id"],
                "provider_model": "upstream",
                "egress": egress,
                "endpoint": endpoint,
                "cost_origin": "company" if byok else "platform",
                "credential": {"kind": "authorization", "value": f"Bearer {secret}"},
                "reservation_id": reservation,
            }
            if call.chain and call.model.startswith("limited/"):
                grant["credential"] = {"kind": "authorization", "value": "Bearer limited-pool-key"}
            if body["endpoint"] == "messages":
                grant["adapter"] = "anthropic"
                if key != "Bearer wrong-profile":
                    grant["credential"] = {"kind": "anthropic", "value": secret}
            elif body["endpoint"] in ("generateContent", "streamGenerateContent"):
                assert body["api_version"] == "v1beta" and body["max_tokens"] == 100
                assert "x-goog-api-key" not in request.headers and "opaque" not in str(body)
                assert "contents" not in body and dimensions == {"candidates": 1}
                grant["adapter"] = "gemini"
                grant["endpoint"] = url + "/v1beta"
                grant["credential"] = {"kind": "google", "value": secret}
            elif key in {"Bearer managed-openrouter", "Bearer openrouter"}:
                grant["adapter"] = "openrouter"
            elif key == "Bearer explicit":
                grant["adapter"] = "openai_compatible"
            elif key == "Bearer invalid-adapter":
                grant["adapter"] = "typo"
            elif key == "Bearer incompatible":
                grant["adapter"] = "gemini"
            return JSONResponse(grant)

        @app.post("/v1beta/models/image-{image_model}:generateContent")
        async def generate_native_image(image_model: str, request: Request) -> Response:
            assert image_model and not request.url.query
            assert not {"authorization", "x-api-key", "x-linnex-service"} & set(request.headers)
            sends.append(request.headers["x-goog-api-key"])
            body = parse_json_object(await request.body())
            prompt = {"text": "landscape"}
            encoded = {"mimeType": "image/png", "data": b64encode(PNG).decode()}
            assert body["generationConfig"] == {"responseModalities": ["TEXT", "IMAGE"]}
            assert "model" not in body
            assert body["contents"] in (
                [{"role": "user", "parts": [prompt]}],
                [{"role": "user", "parts": [prompt, {"inlineData": encoded}]}],
            )
            return JSONResponse({
                "candidates": [{"finishReason": "STOP", "content": {"parts": [
                    {"thought": True, "text": "hidden"}, {"text": "caption"}, {"inlineData": encoded},
                ]}}],
                "usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 2, "totalTokenCount": 3},
            })

        @app.post("/v1beta/models/upstream:generateContent")
        @app.post("/v1beta/models/upstream:streamGenerateContent")
        async def generate(request: Request) -> Response:
            sends.append(request.headers["x-goog-api-key"])
            assert not {"authorization", "x-api-key", "x-linnex-service"} & set(request.headers)
            stream = request.url.path.endswith(":streamGenerateContent")
            assert request.url.query == ("alt=sse" if stream else "")
            return gemini_events(parse_json_object(await request.body()), stream=stream)

        @app.post("/finish")
        async def finish(request: Request) -> JsonObject:
            assert request.headers["x-linnex-service"] == SERVICE_TOKEN
            assert "authorization" not in request.headers
            receipt = parse_json_object(await request.body(), "outcome")
            receipts.append(receipt)
            operation_id = str(receipt["operation_id"])
            if operation_id in billed:
                _ = await control.finish(RouterReceipt.model_validate(receipt))
            elif selected := grants.pop(operation_id, None):
                measurement = RouterReceipt.model_validate(receipt)
                await control.egress.observe(
                    selected, measurement.proxy_connect_us, failed=measurement.proxy_connect_failed is True,
                )
            fault = failed_ack.get(str(receipt["operation_id"]))
            if fault == "Bearer wrong-ack":
                return {"recorded": True, "operation_id": "different"}
            if fault == "Bearer negative-ack":
                return {"recorded": False, "operation_id": receipt["operation_id"]}
            return {"recorded": True, "operation_id": receipt["operation_id"]}

        @app.post("/v1/audio/transcriptions")
        async def transcribe(request: Request) -> JsonObject:
            sends.append(request.headers["authorization"])
            async with request.form() as form:
                assert form["model"] == "upstream" and form["language"] == "ru"
                assert form["prompt"] == "example audio"
                file = form["file"]
                assert isinstance(file, UploadFile) and file.filename == "audio.wav"
                assert await file.read() == WAV
                if form.get("response_format") == "verbose_json":
                    assert form.getlist("timestamp_granularities[]") == ["word", "segment"]
            return {"text": "Привет"}

        @app.post("/v1/audio/speech")
        async def speech(request: Request) -> Response:
            sends.append(request.headers["authorization"])
            body = parse_json_object(await request.body(), "speech")
            assert body["input"] == "Привет" and body["model"] == "upstream"
            if body["voice"] == "invalid":
                return JSONResponse({"error": "no audio"})
            return Response(content=b"RIFFtestWAVE", media_type="audio/wav")

        @app.post("/v1/images/edits")
        async def edit(request: Request) -> JsonObject:
            sends.append(request.headers["authorization"])
            async with request.form() as form:
                assert form["model"] == "upstream" and form["n"] == "1"
                assert form["prompt"] == "private task"
                images = form.getlist("image[]") or form.getlist("image")
                assert len(images) in (1, 2, 16)
                for index, image in enumerate(images):
                    assert isinstance(image, UploadFile) and image.filename == "image.png"
                    assert await image.read() == (PNG if index == 0 else REFERENCE_PNG)
                mask = form["mask"]
                assert isinstance(mask, UploadFile) and mask.filename == "mask.png"
                assert await mask.read() == PNG
            return {
                "created": 123,
                "data": [{"b64_json": "dGVzdA=="}],
                "usage": {"input_tokens": 10, "output_tokens": 32, "total_tokens": 42},
            }

        @app.post("/v1/images/generations")
        async def images(request: Request) -> JsonObject:
            sends.append(request.headers["authorization"])
            body = parse_json_object(await request.body(), "image")
            assert body["model"] == "upstream" or str(body["model"]).startswith("image-")
            if body["prompt"] == "retouch":
                assert "image" not in body and "mask" not in body
                assert body["input_references"] == [
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64," + b64encode(PNG).decode()}},
                ] * 2
                return {"created": 123, "data": [{"b64_json": b64encode(PNG).decode()}], "usage": {"cost": 0.0123}}
            if body["prompt"] == "signed landscape":
                assert body["response_format"] == "b64_json" and body["n"] == 1
                assert body["size"] == "1024x1024"
                return {
                    "created": 123, "data": [{"b64_json": b64encode(PNG).decode()}],
                    "usage": {"cost": 0.0123},
                }
            assert body["prompt"] == "landscape"
            if body.get("response_format") == "b64_json":
                return {
                    "created": 123, "data": [{"b64_json": "YQ=="}, {"b64_json": "Yg=="}],
                    "usage": {"cost": 0.0123} if body.get("quality") == "high" else {},
                }
            return {
                "created": 123,
                "data": [{"url": "https://example.test/1.png"}, {"url": "https://example.test/2.png"}],
                "usage": {"input_tokens": 10, "output_tokens": 32, "total_tokens": 42},
            }

        @app.post("/v1/rerank")
        async def rerank(request: Request) -> JsonObject:
            sends.append(request.headers["authorization"])
            body = parse_json_object(await request.body(), "rerank")
            if "documents" in body:
                assert "passages" not in body and body["documents"] == ["first", "second"]
                assert body["model"] == "upstream" and body["top_n"] == 2
                case = body["query"]
                usage: JsonObject = {"search_units": 1, "total_tokens": 12}
                if case == "priced":
                    usage["cost"] = 0.000001
                results: list[JsonObject] = [
                    {"index": 1, "relevance_score": 0.8, "document": {"text": "private"}},
                    {"index": 0, "relevance_score": 0.2},
                ]
                if case == "duplicate":
                    results[1]["index"] = 1
                elif case == "missing":
                    _ = results.pop()
                elif case == "out-of-range":
                    results[1]["index"] = 2
                elif case == "invalid":
                    results[1]["relevance_score"] = False
                return {"results": results, "usage": usage, "provider": "private"}
            assert body["passages"] == ["first", "second"]
            assert body["model"] == "upstream"
            return {"scores": [0.9, 0.1], "usage": {"prompt_tokens": 12}}

        @app.post("/v1/embeddings")
        async def embeddings(request: Request) -> JsonObject:
            assert "idempotency-key" not in request.headers
            assert "x-linnex-service" not in request.headers
            sends.append(request.headers["authorization"])
            body = parse_json_object(await request.body(), "provider")
            assert "fallback_models" not in body
            assert body["model"] == "upstream"
            rows: list[JsonObject] = [{"index": 0, "object": "embedding", "embedding": [0.5, 0.25]}]
            if body["input"] == ["first", "second"]:
                rows.insert(0, {"index": 1, "object": "embedding", "embedding": [0.1, 0.2]})
            elif body["input"] == ["first", "duplicate"]:
                rows.append(rows[0])
            elif body["input"] == "encoded":
                assert body["encoding_format"] == "base64"
                rows[0]["embedding"] = "AAAAPwAAgD4="
            else:
                assert body["input"] == "example"
            return {
                "object": "list",
                "model": "upstream",
                "data": rows,
                "usage": {"prompt_tokens": 1, "total_tokens": 1},
            }

        install_messages_provider(app, sends)

        @app.post("/v1/responses")
        async def responses(request: Request) -> Response:
            sends.append(request.headers["authorization"])
            body = parse_json_object(await request.body(), "responses")
            assert "fallback_models" not in body
            if request.headers["authorization"] == "Bearer limited-pool-key":
                return Response(status_code=429)
            return response_events(body)

        @app.post("/v1/chat/completions")
        async def chat(request: Request) -> Response:
            assert "idempotency-key" not in request.headers
            assert "x-linnex-service" not in request.headers
            sends.append(request.headers["authorization"])
            body = parse_json_object(await request.body(), "provider")
            assert body["model"] == "upstream" and "fallback_models" not in body
            if request.headers["authorization"] == "Bearer limited-pool-key":
                return JSONResponse({"error": {"message": "limited"}}, status_code=429)
            if request.headers["authorization"] == "Bearer veto-pool-key":
                return Response(status_code=429, headers={"x-should-retry": "false"})
            if request.headers["authorization"] == "Bearer uncertain-pool-key":
                return Response(status_code=500)
            if isinstance(body.get("fixture_status"), int):
                status = body["fixture_status"]
                assert isinstance(status, int)
                return JSONResponse({"error": {"message": "private-provider-detail", "code": body.get("fixture_code")}},
                                    status_code=status,
                                    headers={"x-should-retry": "false"} if body.get("fixture_code") == "veto" else {})
            if body.get("fixture_case"):
                return chat_events(body)
            if body["messages"] == [{"role": "user", "content": "timeout"}]:
                return Response(status_code=408)
            if body["messages"] == [{"role": "user", "content": "partial-tool"}]:
                chunk = b'data: {"id":"r","choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":"{"}}]},"finish_reason":null}]}\n\n'
                return StreamingResponse(iter([chunk]), media_type="text/event-stream")
            usage: JsonObject = {
                "prompt_tokens": 100,
                "completion_tokens": 5,
                "total_tokens": 105,
                "cost": 0.000001,
                "prompt_tokens_details": {"cached_tokens": 80, "cache_write_tokens": 5},
            }
            if (request.headers["authorization"] == "Bearer free-key"
                    or body["messages"] == [{"role": "user", "content": "token-price"}]):
                _ = usage.pop("cost")
            if body["messages"] == [{"role": "user", "content": "mixed-ttl"}]:
                _ = usage.pop("cost")
                usage["prompt_tokens_details"] = {
                    "cached_tokens": 80, "cache_write_tokens": 5, "cache_write_5m_tokens": 3, "cache_write_1h_tokens": 2,
                }
            if body["messages"] == [{"role": "user", "content": "partial-usage"}]:
                usage = {"prompt_tokens": 100}
            if body.get("stream"):
                assert body["stream_options"] == {"include_usage": True}
                if body["messages"] == [{"role": "user", "content": "cancel"}]:

                    async def unfinished() -> AsyncIterator[bytes]:
                        yield b'data: {"id":"partial","choices":[{"index":0,"delta":{"content":"partial"},"finish_reason":null}]}\n\n'
                        await asyncio.sleep(10)

                    return StreamingResponse(unfinished(), media_type="text/event-stream")
                content = "ok"
                output = body.get("response_format")
                if isinstance(output, dict) and isinstance(schema := output.get("json_schema"), dict):
                    if schema.get("name") == "ToolTagGroupDescribeResult":
                        assert output["type"] == "json_schema" and schema["strict"] is True
                        assert "calculator: Math expressions" in str(body["messages"])
                        assert "flow_ids" not in str(body["messages"])
                        content = json.dumps({"description_ru": "Формулы", "description_en": "Formulas"})
                    if schema.get("name") == "ReflectionCritiqueResult":
                        assert output["type"] == "json_schema" and schema["strict"] is True
                        content = json.dumps({"decision": "approved", "summary": "checked", "confidence": 1, "issues": []})
                chunk = {"id": "r", "object": "chat.completion.chunk", "model": "upstream",
                         "choices": [{"index": 0, "delta": {"content": content}, "finish_reason": None}]}
                return StreamingResponse(
                    iter(
                        [
                            b"data: " + json.dumps(chunk).encode() + b"\r\n\r\n",
                            b'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\n',
                            b"data: " + json.dumps({"choices": [], "usage": usage}).encode() + b"\n\n",
                            b"data: [DONE]\n\n",
                        ]
                    ),
                    media_type="text/event-stream",
                )
            return JSONResponse(
                {
                    "id": "r",
                    "object": "chat.completion",
                    "model": "upstream",
                    "created": 123,
                    "choices": [
                        {
                            "index": 0,
                            "message": {
                                "role": "assistant",
                                "content": "x" * 1024 if body["messages"] == [
                                    {"role": "user", "content": "x" * 1024}
                                ] else "ok",
                            },
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": usage,
                }
            )

        yield url, sends, receipts


@pytest.fixture
async def router_url(router_executable: Path, router_control_url: Router) -> AsyncIterator[Router]:
    url, sends, receipts = router_control_url
    async with running_router(router_executable, url) as (address, _):
        yield address, sends, receipts


@pytest.fixture(scope="session")
async def application_url(router_executable: Path, emulator_server: EmulatorServer, frontend_app: FastAPI) -> AsyncIterator[str]:
    """One gateway per frontend. Each application still owns its keys and provider routes."""
    with emulator_server.serve(frontend_app, strip_prefix=True) as origin:
        async with running_router(router_executable, origin + CONTROL) as (url, _):
            yield url
