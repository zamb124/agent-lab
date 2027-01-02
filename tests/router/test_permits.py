"""Requests through the compiled gateway. There is deliberately no authorization service."""

import asyncio
import base64
import time
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx2
import pytest
from cryptography.exceptions import InvalidSignature
from fastapi import FastAPI, Request, Response
from linnex_native import inference_digest
from pydantic import SecretStr
from starlette.datastructures import Headers

from core.ai.inference import PREFIX, router_root
from core.ai.inference_contracts import (
    WARMUP_PREFIX,
    Intent,
    Permit,
    dimension_probe,
    json_body,
)
from core.ai.platform_config import require_ai_platform
from core.ai.providers import PROVIDER_INFERENCE
from core.ai.router_flow import FlowTurn, ProxyScope, ProxyTurn, RouterTurn
from core.capabilities.tokens import issue_execution_token, sign_claims, verify_execution_claims
from core.config import get_settings
from core.config.models import InferenceInfraConfig
from core.errors.boundary import PlatformAccessDeniedError
from core.secrets.signing import generate_keypair, private_key, public_key
from core.types import parse_json_object
from tests.fixtures.emulators import serve_http
from tests.fixtures.test_database_env import (
    TEST_PERMIT_PUBLIC,
    TEST_ROUTER_INFERENCE_TOKEN,
    TEST_ROUTER_SIGNING_ENV,
    TEST_WARMUP_PRIVATE,
)
from tests.router.client import running_router


@pytest.mark.parametrize("dedicated", [False, True])
@pytest.mark.parametrize("local", [False, True])
def test_signed_turn_pins_external_and_local_destinations(
    monkeypatch: pytest.MonkeyPatch, dedicated: bool, local: bool,
) -> None:
    common, external = "http://router:8030", "http://router-turns:8030"
    isolated = "http://router-local:8030"
    # The worker reads its own settings. The chat client uses the configuration bound at startup.
    servers = (get_settings().server, require_ai_platform().server)
    for server in servers:
        monkeypatch.setattr(server, "router_service_url", common)
        monkeypatch.setattr(server, "router_turns_url", external + "/" if dedicated else None)
        monkeypatch.setattr(server, "router_local_url", isolated + "/" if local else None)
    destination = isolated if local else common
    assert router_root() == destination + PREFIX
    for purpose in ("balance", "free_limits", "probe", "discovery"):
        destination_url = (external if dedicated else common) + PREFIX
        assert router_root("openai", purpose=purpose) == destination_url
    for purpose in ("discovery", "probe", "cache"):
        assert router_root(PROVIDER_INFERENCE, purpose=purpose) == destination + PREFIX
    assert router_root(purpose="warmup") == common + PREFIX
    assert router_root("openai") == router_root("openai", purpose="cache") == (external if dedicated else common) + PREFIX
    turn = ProxyTurn.for_request(
        company_id="test", user_id="test", request_id="first",
        scope=ProxyScope(kind="execution", namespace="test", resource_id="job"),
    )
    for server in servers:
        monkeypatch.setattr(server, "router_turns_url", None)
        monkeypatch.setattr(server, "router_local_url", None)
    expected = (external if dedicated else common) + "/v1"
    assert turn.url == expected
    assert turn.chat_url("openai") == expected + "/chat/completions"
    assert turn.chat_url(PROVIDER_INFERENCE) == destination + "/v1/chat/completions"


@pytest.mark.parametrize("proxy", [True, False])
async def test_turn_integrity_precedes_admission(router_executable: Path, unused_tcp_port: int, proxy: bool) -> None:
    app = FastAPI()
    calls: list[str] = []

    @app.post("/{action}")
    async def unavailable(action: str, request: Request) -> Response:
        calls.append(action)
        assert b"private text" not in await request.body()
        return Response(status_code=503)

    async with (
        serve_http(app, unused_tcp_port) as origin,
        running_router(router_executable, origin) as (url, _),
        httpx2.AsyncClient(base_url=url, trust_env=False) as client,
    ):
        turn: RouterTurn
        if proxy:
            turn = ProxyTurn(
                url, "tenant", "owner", ProxyScope(kind="execution", namespace="ns", resource_id="job"), "d" * 64,
            )
        else:
            turn = FlowTurn(
                url=url, company_id="tenant", initiator="owner", executor="actor", flow_id="flow", branch_id="branch",
                session_id="flow:ctx", task_id="task", context_id="ctx", execution_branch="branch", schedule=1,
                node_id="node", activity_id="activity", iteration=0, purpose="chat",
            )
        body, headers = turn.authorize(
            {"model": "test/chat", "messages": [{"role": "user", "content": "private text"}], "stream": True},
            model="test/chat", provider="openrouter", source="explicit", cost_origin="company",
            connection="f" * 64, attempt=0, endpoint="https://example.test/v1",
        )
        token = headers["Authorization"]
        wrong_scope = token.replace("lnxf_proxy_", "lnxf_") if proxy else token.replace("lnxf_", "lnxf_proxy_")
        for raw, auth in ((body + b" ", token), (body, token[:-2]), (body, wrong_scope)):
            denied = await client.post("chat/completions", headers={**headers, "Authorization": auth}, content=raw)
            assert denied.status_code == 401
        wrong_method = await client.post("responses", headers=headers, content=body)
        assert wrong_method.status_code == 403, wrong_method.status_code
        assert calls == []
        allowed = await client.post("chat/completions", headers=headers, content=body)
        assert allowed.status_code == 503 and calls == ["admit"], (allowed.status_code, calls)


def test_platform_verifier_only_and_key_mismatch(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    sandbox = settings.sandbox_exec
    private, public = generate_keypair()
    intent = Intent(
        audience="router.inference", company="system", principal="discovery", purpose="discovery",
        exp=int(time.time()) + 30, attempt=uuid4().hex, digest="a" * 64, method="models", model="catalog",
    )
    monkeypatch.setattr(sandbox, "execution_token_private_key", private)
    monkeypatch.setattr(sandbox, "execution_token_public_key", public)
    signed = issue_execution_token(intent)
    with pytest.raises(ValueError, match="Only Router"):
        _ = issue_execution_token(Permit(audience="inference.execute", intent=intent, exp=intent.exp,
                                         generation="", revision=""))
    monkeypatch.setattr(sandbox, "execution_token_private_key", "")
    assert verify_execution_claims(signed, Intent) == intent
    monkeypatch.setattr(sandbox, "execution_token_public_key", TEST_PERMIT_PUBLIC)
    with pytest.raises(ValueError):
        _ = verify_execution_claims(signed, Intent)
    monkeypatch.setattr(sandbox, "execution_token_private_key", private)
    with pytest.raises(ValueError, match="does not match"):
        _ = issue_execution_token(intent)
    with pytest.raises(ValueError, match="does not match"):
        _ = verify_execution_claims(signed, Intent)


@pytest.mark.inference_cpu
async def test_bootstrap_without_control(router_executable: Path, unused_tcp_port: int) -> None:
    from apps.inference.http import authorize
    from apps.inference.runtime import Runtime

    runtime = Runtime(
        InferenceInfraConfig(backend="placeholder", accelerator="cpu"),
        permit_public_key=TEST_PERMIT_PUBLIC, warmup_key=SecretStr(TEST_WARMUP_PRIVATE),
        replica_token=SecretStr(TEST_ROUTER_INFERENCE_TOKEN),
    )
    app = FastAPI()
    calls: list[str] = []
    permits: list[Permit] = []
    mime = "application/json"

    @app.get("/health")
    async def health() -> Response:
        return Response(status_code=200)

    @app.post("/control/{action}")
    async def unavailable(action: str) -> Response:
        calls.append(action)
        return Response(status_code=503)

    @app.post("/v1/{method:path}")
    async def replica(method: str, request: Request) -> Response:
        body = await request.body()
        headers = request.headers
        assert "x-linnex-service" not in headers
        token = headers["authorization"].removeprefix("Bearer ")
        # Check the Rust wire format using a different implementation.
        data, signature = token.split(".")
        raw = base64.urlsafe_b64decode(signature + "==")
        public_key(TEST_PERMIT_PUBLIC).verify(raw, data.encode())
        with pytest.raises(InvalidSignature):
            public_key(TEST_ROUTER_SIGNING_ENV["ROUTER_INTENT_PUBLIC_KEY"]).verify(raw, data.encode())
        for wrong_method, wrong_body in (("balance", body), (method, body + b" ")):
            with pytest.raises(PlatformAccessDeniedError):
                _ = authorize(headers, wrong_method, runtime, mime, wrong_body)
        with pytest.raises(PlatformAccessDeniedError):
            _ = authorize(Headers({"authorization": "Bearer " + token}), method, runtime, mime, body)
        permit = authorize(headers, method, runtime, mime, body)
        permits.append(permit)
        assert permit.exp <= min(permit.intent.exp, int(time.time()) + 15)
        with pytest.raises(PlatformAccessDeniedError):
            _ = authorize(headers, method, runtime, mime, body)
        return Response(b'{"data":[]}', media_type=mime)

    async with serve_http(app, unused_tcp_port) as origin:
        async with running_router(router_executable, origin + "/control", replica=origin) as (url, _):
            async with httpx2.AsyncClient(base_url=url.removesuffix("/v1"), trust_env=False) as client:
                assert (await client.get("/ready")).status_code == 503
                assert (await client.get("/ready/inference")).status_code == 200
                assert calls == ["ready"]
                calls.clear()

                async def post(method: str, body: bytes, token: str) -> int:
                    result = await client.post(
                        f"/internal/inference/v1/{method}", content=body,
                        headers={"content-type": mime, "authorization": "Bearer " + token},
                    )
                    assert "authorization" not in result.headers and "x-linnex-replica" not in result.headers
                    return result.status_code

                def warmup(intent: Intent) -> str:
                    return WARMUP_PREFIX + sign_claims(intent, private_key(TEST_WARMUP_PRIVATE))

                catalog = json_body({"model": "catalog"})
                intent = Intent(
                    audience="router.inference", company="system", principal="discovery", purpose="discovery",
                    exp=int(time.time()) + 30, attempt=uuid4().hex, digest=inference_digest(mime, catalog),
                    method="models", model="catalog",
                )
                assert await post("models", catalog, issue_execution_token(intent)) == 200
                assert permits[0].intent == intent and permits[0].generation == permits[0].revision == ""
                # Even a new 15-second permit cannot replay a live 30-second intent.
                first = permits[0]
                next_permit = first.model_copy(update={"exp": intent.exp})
                with patch("apps.inference.runtime.time.time", return_value=first.exp):
                    with pytest.raises(ValueError, match="repeated"):
                        runtime.consume(next_permit)
                with patch("apps.inference.runtime.time.time", return_value=intent.exp):
                    with pytest.raises(ValueError, match="Invalid"):
                        runtime.consume(next_permit)
                    runtime.consume(Permit(
                        audience="inference.execute", exp=intent.exp + 1, generation="", revision="",
                        intent=intent.model_copy(update={"exp": intent.exp + 1}),
                    ))
                assert await post("models", catalog, warmup(intent)) == 401
                for field, value in (("company", "tenant"), ("principal", "user"), ("byok", True), ("units", 1)):
                    changed = intent.model_copy(update={field: value})
                    assert await post("models", catalog, issue_execution_token(changed)) == 401
                forged = catalog + b" "
                altered = intent.model_copy(update={"digest": inference_digest(mime, forged)})
                assert await post("models", forged, issue_execution_token(altered)) == 403

                body = json_body({"model": "text", "input": "warmup"})
                intent = Intent(
                    audience="router.inference", company="system", principal="warmup", purpose="warmup",
                    exp=int(time.time()) + 9, attempt=uuid4().hex, digest=inference_digest(mime, body),
                    method="embeddings", model="text", target_generation="new", target_revision="rev",
                )
                assert await post("embeddings", body, warmup(intent)) == 200
                assert permits[-1].intent == intent and permits[-1].exp == intent.exp
                assert (permits[-1].generation, permits[-1].revision) == ("new", "rev")
                assert await post("embeddings", body, WARMUP_PREFIX + issue_execution_token(intent)) == 401
                assert await post("embeddings", body + b" ", warmup(intent)) == 401
                assert await post("rerank", body, warmup(intent)) == 401
                for field, value in (
                    ("purpose", "execute"), ("provider", "external"), ("company", "tenant"),
                    ("units", 1), ("exp", int(time.time())), ("audience", "router.proxy"),
                ):
                    assert await post("embeddings", body, warmup(intent.model_copy(update={field: value}))) == 401
                assert len(permits) == 2 and not calls
                # A probe can only read the dimension of the current ready artifact.
                model = 'текст"v2'
                query = json_body(dimension_probe(model))
                probe = Intent(
                    audience="router.inference", company="system", principal="probe", purpose="probe",
                    exp=int(time.time()) + 15, attempt=uuid4().hex, digest=inference_digest(mime, query),
                    method="embeddings", model=model,
                )
                assert await post("embeddings", query, issue_execution_token(probe)) == 200
                assert permits[-1].intent == probe
                assert (permits[-1].generation, permits[-1].revision) == ("", "")
                for field, value in (
                    ("company", "tenant"), ("principal", "user"), ("byok", True), ("units", 2),
                    ("target_generation", "old"), ("target_revision", "old"),
                ):
                    changed = probe.model_copy(update={field: value, "attempt": uuid4().hex})
                    assert await post("embeddings", query, issue_execution_token(changed)) == 401
                for other in (
                    json_body(dimension_probe("other")), query + b" ",
                    json_body({"model": model, "input": "ordinary text"}),
                    json_body({**dimension_probe(model), "other": 1}),
                    b'{"input":"another value",' + query[1:],
                ):
                    altered = probe.model_copy(update={"digest": inference_digest(mime, other), "attempt": uuid4().hex})
                    assert await post("embeddings", other, issue_execution_token(altered)) == 403
                changed = probe.model_copy(update={"method": "rerank", "attempt": uuid4().hex})
                assert await post("rerank", query, issue_execution_token(changed)) == 403
                assert await post("embeddings", query, warmup(probe)) == 401
                assert len(permits) == 3 and not calls
                # Paid requests cannot escape authorization, even while the replica is healthy.
                paid = intent.model_copy(update={
                    "purpose": "execute", "company": "tenant", "principal": "member",
                    "units": 1, "target_generation": None, "target_revision": None,
                })
                assert await post("embeddings", body, issue_execution_token(paid)) == 503
                assert calls == ["inference"] and len(permits) == 3


@pytest.mark.parametrize("expired", [False, True], ids=["unusable-permit", "late-grant"])
async def test_bound_but_unsent_admission_releases_its_hold(
    router_executable: Path, unused_tcp_port: int, expired: bool,
) -> None:
    from fastapi.responses import JSONResponse

    app = FastAPI()
    mime = "application/json"
    body = json_body({"model": "text", "input": "test"})
    operation = uuid4()
    calls: list[str] = []
    outcomes: list[object] = []

    @app.post("/{path:path}")
    async def control(path: str, request: Request) -> Response:
        calls.append(path)
        if path == "control/inference":
            if expired:
                await asyncio.sleep(max(0, deadline - time.time()) + 0.05)
            return JSONResponse({
                "attempt": operation.hex, "operation_id": str(operation),
                "local": {"generation": "new", "revision": "rev" if expired else ""},
            })
        if path == "control/finish":
            outcomes.append(parse_json_object(await request.body()))
            return JSONResponse({"operation_id": str(operation), "recorded": True})
        return Response(status_code=500)

    async with serve_http(app, unused_tcp_port) as origin:
        async with running_router(router_executable, origin + "/control", replica=origin) as (url, _):
            async with httpx2.AsyncClient(base_url=url.removesuffix("/v1"), trust_env=False) as client:
                deadline = int(time.time()) + (3 if expired else 30)
                intent = Intent(
                    audience="router.inference", company="tenant", principal="member", purpose="execute", units=1,
                    exp=deadline, attempt=operation.hex, digest=inference_digest(mime, body),
                    method="embeddings", model="text", provider="inference", byok=False,
                )
                response = await client.post("/internal/inference/v1/embeddings", content=body, headers={
                    "content-type": mime, "authorization": "Bearer " + issue_execution_token(intent),
                })
                assert response.status_code == 503
                assert response.headers["x-request-id"] == str(operation)
                assert calls == ["control/inference", "control/finish"]
                assert outcomes == [{"operation_id": str(operation), "outcome": "rejected", "usage": None}]


@pytest.mark.parametrize("local", [True, False])
async def test_mismatched_admission_never_settles_another_operation(
    router_executable: Path, unused_tcp_port: int, local: bool,
) -> None:
    from fastapi.responses import JSONResponse

    app = FastAPI()
    mime = "application/json"
    body = json_body({"model": "text", "input": "test"})
    operation = uuid4()
    intent = Intent(
        audience="router.inference", company="tenant", principal="member", purpose="execute", units=1,
        exp=int(time.time()) + 30, attempt=operation.hex, digest=inference_digest(mime, body),
        method="embeddings", model="text", provider="inference" if local else "custom:lab", byok=not local,
    )
    route = {"local": {"generation": "new", "revision": "rev"}} if local else {"external": {"model": "text", "units": 1}}
    normal = {"attempt": operation.hex, "operation_id": str(operation), **route}
    calls: list[str] = []
    grants = [
        {**normal, "operation_id": str(uuid4())},
        {**normal, "attempt": uuid4().hex},
        {**normal, "cache": {"generation": "new"}},
        {**normal, "external" if local else "local": {}},
        {**normal, "operation_id": None},
    ]

    @app.post("/{path:path}")
    async def control(path: str) -> Response:
        calls.append(path)
        if path != "control/inference":
            return Response(status_code=500)
        return JSONResponse(grants.pop())

    async with serve_http(app, unused_tcp_port) as origin:
        async with running_router(router_executable, origin + "/control", replica=origin if local else None) as (url, _):
            async with httpx2.AsyncClient(base_url=url.removesuffix("/v1"), trust_env=False) as client:
                headers = {"content-type": mime, "authorization": "Bearer " + issue_execution_token(intent)}
                path = "/internal/inference/v1/embeddings"
                invalid = await client.post(path, headers=headers, content=body + b" ")
                assert invalid.status_code == 401
                assert invalid.headers["x-request-id"] != str(operation)
                if not local:
                    disabled = intent.model_copy(update={"provider": "inference", "byok": False})
                    unavailable = await client.post(path, headers={
                        "content-type": mime, "authorization": "Bearer " + issue_execution_token(disabled),
                    }, content=body)
                    assert unavailable.status_code == 503
                    assert unavailable.headers["x-request-id"] == str(operation)
                assert not calls
                count = len(grants)
                for _ in range(count):
                    response = await client.post(path, headers=headers, content=body)
                    assert response.status_code == 503
                    assert response.headers["x-request-id"] == str(operation)
                    assert response.json()["request_id"] == str(operation)
                assert not grants
                assert calls == ["control/inference"] * count
