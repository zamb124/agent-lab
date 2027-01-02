"""Official SDK → compiled Router → HTTP control and provider, with no external calls."""

import asyncio
from base64 import b64encode
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager, nullcontext
from hashlib import file_digest
from pathlib import Path
from uuid import uuid4

import pytest
from asyncpg.exceptions import InsufficientPrivilegeError
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import SecretStr
from starlette.datastructures import UploadFile

from core.ai.router_access import RouterApplicationAccess
from core.ai.router_control import RouterCall, RouterControl
from core.ai.router_publication import RoutePublisher
from core.ai.router_routes import RouterDeployment
from core.authz import AuthzService
from core.billing.exceptions import BillingBalanceBlockedError
from core.billing.router import (
    RouterBinding,
    RouterConflictError,
    RouterDelivery,
    RouterProjectQuotaExceeded,
)
from core.config import BaseSettings, ProxyConfig, get_settings
from core.config.models import InferenceInfraConfig, InferenceTextModelEntry
from core.db.postgres_service_databases import open_postgres_connection
from core.http.router_egress import NetworkPath
from core.types import JsonObject, parse_json_object, require_json_object
from tests.fixtures.emulators import EmulatorServer
from tests.fixtures.router_gateway import catalog_router as catalog_router
from tests.fixtures.router_gateway import control as control
from tests.fixtures.router_gateway import openai_chat_deployment as openai_chat_deployment
from tests.fixtures.router_gateway import router_executable as router_executable
from tests.fixtures.shared_setup import SharedSetup
from tests.fixtures.test_database_env import (
    TEST_DATABASE_ENV,
    TEST_POSTGRES_PORT,
    TEST_ROUTER_CONTROL_TOKEN,
    router_identity_env,
)
from tests.router.application import CONTROL
from tests.router.client import (
    CatalogReader,
    Router,
    inference_router,
    published_identity,
    running_router,
)
from tests.router.media import PNG, REFERENCE_PNG, WAV
from tests.router.provider_events import (
    gemini_events,
    install_chat_provider,
    install_messages_provider,
    response_events,
)
from tests.timing.contention import resource_lock


@pytest.fixture(scope="session")
def router_binary_sha256(router_executable: Path) -> str:
    with router_executable.open("rb") as binary:
        return file_digest(binary, "sha256").hexdigest()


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
def receipt_failures() -> list[tuple[int, int | None]]:
    """HTTP failures before opening the settlement transaction, in arrival order."""
    return []


@pytest.fixture
async def router_control_url(
    billing_bindings: dict[str, RouterBinding], admissions: list[RouterCall], control: RouterControl,
    emulator_server: EmulatorServer, approved_proxy_routes: dict[str, list[str]],
    receipt_failures: list[tuple[int, int | None]],
) -> AsyncIterator[Router]:
    app = FastAPI()
    sends: list[str] = []
    receipts: list[JsonObject] = []
    failed_ack: dict[str, str] = {}
    stalled: dict[str, asyncio.Event] = {}
    grants: dict[str, NetworkPath] = {}
    billed: set[str] = set()
    with emulator_server.serve(app) as url:

        @app.post("/catalog")
        async def catalog(request: Request) -> JsonObject:
            assert request.headers["x-linnex-service"] == TEST_ROUTER_CONTROL_TOKEN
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
            assert request.headers["x-linnex-service"] == TEST_ROUTER_CONTROL_TOKEN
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
            if key in {
                "Bearer wrong-ack", "Bearer negative-ack", "Bearer lost-ack", "Bearer outage",
                "Bearer retry-later", "Bearer stalled-ack", "Bearer stalled-body",
            }:
                failed_ack[str(body["operation_id"])] = key
            if key == "Bearer denied":
                return JSONResponse({}, status_code=403)
            if key == "Bearer unavailable":
                return JSONResponse({}, status_code=503)
            managed = key in {"Bearer managed", "Bearer managed-openrouter", "Bearer managed-free"}
            byok = not managed and key != "Bearer missing-hold"
            egress: JsonObject = {"kind": "direct"}
            reservation = "reserved" if managed or key == "Bearer byok-hold" else None
            endpoint = url + "/v1"
            binding = billing_bindings.get(key)
            if binding is not None:
                try:
                    proxies = approved_proxy_routes.get(key)
                    route = await control.egress.plan(url, "proxy" if proxies is not None else "direct", proxies or [])
                    path, egress = route.path, route.egress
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
                route = await control.egress.plan(url, "proxy", approved_proxy_routes[key])
                path, egress = route.path, route.egress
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
            if key == "Bearer managed-free":
                grant["free_pool"] = True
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

        @app.post("/finish", response_model=None)
        async def finish(request: Request, response: Response) -> JsonObject | Response:
            assert request.headers["x-linnex-service"] == TEST_ROUTER_CONTROL_TOKEN
            assert "authorization" not in request.headers
            raw = await request.body()
            delivery = RouterDelivery.from_wire(raw)
            measurement = delivery.receipt
            receipt = parse_json_object(raw, "outcome")
            receipts.append(receipt)
            operation_id = str(receipt["operation_id"])
            if receipt_failures:
                status, delay = receipt_failures.pop(0)
                return Response(status_code=status, headers={"Retry-After": str(delay)} if delay is not None else {})
            if operation_id in billed:
                _ = await control.finish(delivery)
            elif selected := grants.pop(operation_id, None):
                await control.egress.observe(
                    selected, measurement.proxy_connect_us, failed=measurement.proxy_connect_failed is True,
                )
            if previous := stalled.pop(operation_id, None):
                previous.set()
            fault = failed_ack.get(operation_id)
            if fault in {"Bearer stalled-ack", "Bearer stalled-body"}:
                del failed_ack[operation_id]
                released = stalled[operation_id] = asyncio.Event()

                async def wait_for_replay() -> None:
                    async with asyncio.timeout(6):
                        _ = await released.wait()

                async def partial_ack() -> AsyncIterator[bytes]:
                    yield b'{"recorded":'
                    await wait_for_replay()
                    yield b'false}'

                if fault == "Bearer stalled-body":
                    return StreamingResponse(partial_ack(), media_type="application/json")
                await wait_for_replay()
            if fault in {"Bearer lost-ack", "Bearer outage"}:
                if fault == "Bearer lost-ack":
                    del failed_ack[operation_id]
                response.status_code = 503
                return {}
            if fault == "Bearer retry-later":
                response.status_code = 503
                response.headers["Retry-After"] = "30"
                return {}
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

        install_chat_provider(app, sends)

        yield url, sends, receipts


@pytest.fixture
async def router_url(router_executable: Path, router_control_url: Router) -> AsyncIterator[Router]:
    url, sends, receipts = router_control_url
    async with running_router(router_executable, url) as (address, _):
        yield address, sends, receipts


@pytest.fixture
async def receipt_dsn(setup_database_before_tests: None, shared_setup: SharedSetup) -> AsyncIterator[str]:
    _ = setup_database_before_tests
    async with _receipt_login(shared_setup) as dsn:
        yield dsn


@pytest.fixture(params=["control", "published"])
async def inference_dsn(
    request: pytest.FixtureRequest, setup_database_before_tests: None, shared_setup: SharedSetup,
) -> AsyncIterator[str | None]:
    _ = setup_database_before_tests
    if getattr(request, "param", None) == "control":
        yield None
        return
    async with _receipt_login(shared_setup) as dsn:
        yield dsn


@pytest.fixture
async def catalog_reader(
    router_executable: Path, authz_service: AuthzService, control: RouterControl, catalog_router: BaseSettings,
    inference_dsn: str | None, monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[CatalogReader]:
    """Publish after configuring the supplier. Rotation starts another immutable reader generation."""
    async with AsyncExitStack() as stack:
        async def activate(origin: str, tenant: str) -> None:
            if inference_dsn is None:
                return
            deployment = RouterDeployment(
                service_token=SecretStr(TEST_ROUTER_CONTROL_TOKEN), network="test", inference_project="inference",
            )
            access = RouterApplicationAccess(authz_service, control, deployment, catalog_router.llm, ProxyConfig())
            reader, _ = await stack.enter_async_context(
                inference_router(router_executable, origin, access, inference_dsn, tenant=tenant)
            )
            server = get_settings().server
            # Send malformed local catalog queries to the isolated reader too.
            # It must reject them before trying to reach a replica or the control service.
            monkeypatch.setattr(server, "router_local_url", reader.removesuffix("/v1"))
            monkeypatch.setattr(server, "router_turns_url", reader.removesuffix("/v1"))
            monkeypatch.setattr(server, "router_service_url", "http://127.0.0.1:1")

        yield activate


@asynccontextmanager
async def _receipt_login(shared_setup: SharedSetup) -> AsyncGenerator[str]:
    # Claims are intentionally global. Other test workers have different control servers.
    async with (
        resource_lock(shared_setup.directory / "router-receipt-worker.lock", timeout=45),
        _delivery_role() as dsn,
    ):
        yield dsn


@asynccontextmanager
async def _delivery_role() -> AsyncGenerator[str]:
    role, password = f"receipt_{uuid4().hex}", uuid4().hex
    owner = await open_postgres_connection(TEST_DATABASE_ENV["DATABASE__SHARED_URL"], command_timeout=8)
    dsn = f"postgresql://{role}:{password}@127.0.0.1:{TEST_POSTGRES_PORT}/platform_shared"
    try:
        _ = await owner.execute(f"CREATE ROLE {role} LOGIN PASSWORD '{password}'")
        grants = Path("deploy/scripts/router_receipts.sql").read_text().split("BEGIN;", 1)[1]
        _ = await owner.execute("BEGIN;" + grants.replace(':"receipt_role"', role))
        client = await open_postgres_connection(dsn, command_timeout=8)
        try:
            for sql in (
                "SELECT * FROM router_operations", "UPDATE companies SET balance=0 WHERE false",
                "SELECT * FROM usage", "SELECT public.router_add_usage(NULL,NULL,NULL,NULL,NULL)",
            ):
                with pytest.raises(InsufficientPrivilegeError):
                    _ = await client.execute(sql)
        finally:
            await client.close()
        yield dsn + "?sslmode=disable"
    finally:
        try:
            _ = await owner.execute(f"DROP OWNED BY {role}; DROP ROLE {role}")
        finally:
            await owner.close()


@asynccontextmanager
async def _application_gateway(
    binary: Path, emulator: EmulatorServer, app: FastAPI, *, release: str | None = None, dsn: str | None = None,
) -> AsyncGenerator[str]:
    env = router_identity_env()
    if release is not None:
        env = {**env, "ROUTER_CATALOG_REVISION": release}
    with emulator.serve(app, strip_prefix=True) as origin:
        async with running_router(binary, origin + CONTROL, identity=env, receipt_dsn=dsn) as (url, _):
            yield url


@pytest.fixture(params=["control", "direct"])
async def free_gateway(
    request: pytest.FixtureRequest, router_executable: Path, emulator_server: EmulatorServer, frontend_app: FastAPI,
    application_url: str, shared_setup: SharedSetup, setup_database_before_tests: None,
) -> AsyncIterator[tuple[str, bool]]:
    _ = setup_database_before_tests
    if getattr(request, "param", None) == "control":
        yield application_url, False
        return
    async with (
        _receipt_login(shared_setup) as dsn,
        _application_gateway(router_executable, emulator_server, frontend_app, dsn=dsn) as url,
    ):
        yield url, True


@pytest.fixture(scope="session")
async def application_url(router_executable: Path, emulator_server: EmulatorServer, frontend_app: FastAPI) -> AsyncIterator[str]:
    """One gateway per frontend. Each application still owns its keys and provider routes."""
    async with _application_gateway(router_executable, emulator_server, frontend_app) as url:
        yield url


@pytest.fixture
def publication_release() -> str:
    return uuid4().hex


@pytest.fixture(params=["control", "published"])
async def admission_gateway(
    request: pytest.FixtureRequest, router_executable: Path, emulator_server: EmulatorServer, frontend_app: FastAPI,
    publication_release: str, setup_database_before_tests: None, shared_setup: SharedSetup,
) -> AsyncIterator[tuple[str, RoutePublisher | None]]:
    """Exercise the same transport assertions with and without a control address."""
    _ = setup_database_before_tests
    mode = getattr(request, "param", None)
    if mode == "control":
        async with _application_gateway(router_executable, emulator_server, frontend_app, release=publication_release) as url:
            yield url, None
        return
    env, publisher = published_identity(publication_release)
    async with (
        _receipt_login(shared_setup) as dsn,
        running_router(
            router_executable, None, identity=env, receipt_dsn=dsn,
            isolate_to=emulator_server.origin if mode == "isolated" else None,
        ) as (url, _),
    ):
        yield url, publisher


@pytest.fixture
async def planned_url(
    router_executable: Path, emulator_server: EmulatorServer, frontend_app: FastAPI, publication_release: str,
) -> AsyncIterator[str]:
    async with _application_gateway(router_executable, emulator_server, frontend_app, release=publication_release) as url:
        yield url


@pytest.fixture
async def probe_url(
    router_executable: Path, emulator_server: EmulatorServer, frontend_app: FastAPI, publication_release: str,
    delivery: str, shared_setup: SharedSetup, setup_database_before_tests: None,
) -> AsyncIterator[str]:
    _ = setup_database_before_tests
    release = None if delivery == "dynamic" else publication_release
    async with (
        _receipt_login(shared_setup) if delivery == "direct" else nullcontext(None) as dsn,
        _application_gateway(router_executable, emulator_server, frontend_app, release=release, dsn=dsn) as url,
    ):
        yield url


@pytest.fixture
async def offline_catalog(router_executable: Path, publication_release: str) -> AsyncIterator[tuple[str, str]]:
    revision = publication_release
    env = {**router_identity_env(), "ROUTER_CATALOG_REVISION": revision}
    async with running_router(router_executable, "http://127.0.0.1:1/unreachable", identity=env) as (url, _):
        yield revision, url


@pytest.fixture
def live_embedding_model(local_model_slot: None) -> InferenceTextModelEntry:
    _ = local_model_slot
    return InferenceInfraConfig().embedding_models[0]


@pytest.fixture
def live_rerank_model(local_model_slot: None) -> InferenceTextModelEntry:
    _ = local_model_slot
    return InferenceInfraConfig().rerank_models[0]
