"""Exercise the compiled gateway and both HTTP boundaries with no external model traffic."""

import asyncio
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID, uuid4

import httpx2
import pytest
from fastapi import FastAPI, Request, Response
from linnex_native import rerank_scope as native_rerank_scope
from pydantic import SecretStr, ValidationError
from starlette.datastructures import UploadFile

from core.ai import PROVIDER_INFERENCE
from core.ai.adapters import create_model_catalog_adapter_registry
from core.ai.company_settings import CompanyAIProviders, CompanyVoiceOverride, encrypt_secret
from core.ai.inference import VadStream, invoke, rerank_scope, router_root
from core.ai.inference_contracts import KINDS, MAX_BODY_BYTES, Method, dimension_probe
from core.ai.inference_publication import publish_units
from core.ai.provider_error import router_billing_error
from core.ai.router_access import RouterApplicationAccess
from core.ai.router_control import RouterControl
from core.ai.router_routes import FlowPoolGrant, PublicFlowGrant, RouterDeployment
from core.ai.runtime import create_embedding_client_from_runtime
from core.api.router_control import RouterControlHttp
from core.authz import AuthzService
from core.authz.company_sync import sync_company_member_roles
from core.billing.router import RouterDelivery, RouterProjectLimits, RouterReceipt
from core.clients.redis_client import RedisClient
from core.config import BaseSettings, ProxyConfig, get_settings
from core.config.models import InferenceInfraConfig
from core.config.router_egress import RouterEgressPolicy
from core.context import reset_context, set_context
from core.errors.boundary import PlatformUnavailableError
from core.http.proxy_pool import ProxyPool
from core.http.router_egress import RouterEgress
from core.identity.embed_sessions import public_embed_execution
from core.middleware.auth.route_config import RouteMatcher
from core.models.billing_models import UsageRecord
from core.models.billing_resource_price import BillingResourcePrice
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.models.inference_model import InferenceModel
from core.models.router_operation import RouterOperation
from core.rag.post_retrieval_rerank import RerankResolution, RerankScoreCache, score_rerank_passages
from core.types import JsonObject, parse_json_object, require_json_array, require_json_object
from core.utils.time import utcnow
from core.utils.tokens import get_token_service
from tests.fixtures.audio_bytes import minimal_wav_silence
from tests.fixtures.emulators import EmulatorServer
from tests.fixtures.financial import post_test_movement
from tests.fixtures.router_billing import admission
from tests.fixtures.services import LiveStack
from tests.fixtures.test_database_env import (
    TEST_PERMIT_PUBLIC,
    TEST_ROUTER_CONTROL_TOKEN,
    TEST_ROUTER_INFERENCE_TOKEN,
    TEST_WARMUP_PRIVATE,
)
from tests.rag.semantic_retrieval import assert_semantic_paraphrases
from tests.router.client import CatalogReader, inference_router, running_router
from tests.router.load_probe import router_metrics


def test_proxy_origins_are_exact_and_unique() -> None:
    origin = "https://provider.example:443"
    policy = RouterEgressPolicy(providers={"custom:test": "direct_then_proxy"}, proxy_origins=[origin])
    assert policy.egress_for("custom:test", "https://PROVIDER.example/v1/embeddings") == "proxy"
    assert policy.egress_for("custom:test", "https://provider.example:8443/v1/embeddings") == "direct_then_proxy"
    assert policy.egress_for("custom:test", "https://provider.example.org/v1/embeddings") == "direct_then_proxy"
    policy.providers = {
        "custom:lab": "direct_then_proxy", "cloud_ru": "direct", "openrouter": "blocked", "openai": "proxy",
    }
    assert policy.egress_for("custom:lab", origin) == "proxy"
    assert policy.egress_for("custom:lab", "https://other.test/v1") == "direct_then_proxy"
    assert policy.egress_for("custom:lab", "https://other.test/v1", "proxy") == "proxy"
    assert policy.egress_for("cloud_ru", origin) == "blocked"
    assert policy.egress_for("openrouter", origin) == "blocked"
    assert policy.egress_for("openai", "https://other.test/v1") == "proxy"
    for typo in ("openroutr", "OpenRouter", " openrouter", "custom:", "custom:space here"):
        with pytest.raises(ValidationError):
            _ = RouterEgressPolicy(providers={typo: "proxy"})
    for origins in ([origin, origin], [origin + "/v1"], ["https://provider.example"], ["https://user@host:443"]):
        with pytest.raises(ValidationError):
            _ = RouterEgressPolicy(providers={}, proxy_origins=origins)


def test_replica_routes_have_no_anonymous_platform_exception() -> None:
    matcher = RouteMatcher()
    for method in ("models", *KINDS):
        path = f"/v1/{method}"
        assert not matcher.should_skip(path)
        rule = matcher.match(path)
        assert rule is None or rule.auth_required


async def test_inference_preflight_waits_for_replica(
    router_executable: Path, emulator_server: EmulatorServer,
) -> None:
    app = emulator_server.app
    available = False

    @app.post("/control/ready")
    async def control_ready() -> JsonObject:
        return {"ready": True}

    @app.get("/health")
    async def replica_health() -> Response:
        return Response(status_code=200 if available else 503)

    routes = app.router.routes[-2:]
    origin = emulator_server.origin
    try:
        async with running_router(router_executable, origin + "/control", replica=origin) as (url, _):
            async with httpx2.AsyncClient(base_url=url.removesuffix("/v1"), trust_env=False) as client:
                assert (await client.get("/ready")).status_code == 200
                assert (await client.get("/ready/inference")).status_code == 503
                available = True
                assert (await client.get("/ready/inference")).status_code == 200
    finally:
        for route in routes:
            app.router.routes.remove(route)


async def test_catalog_grants_only_named_sections(
    catalog_reader: CatalogReader,
    catalog_router: BaseSettings, emulator_server: EmulatorServer, monkeypatch: pytest.MonkeyPatch, unused_tcp_port: int,
) -> None:
    from core.ai.adapters.catalog_base import AIProviderAdapterError
    from core.config.models import OpenRouterProviderConfig

    supplier = FastAPI()
    calls: list[tuple[str, str | None]] = []

    @supplier.get("/{section:path}")
    async def read(section: str, request: Request) -> JsonObject:
        assert request.headers["authorization"] == "Bearer platform-only"
        assert request.headers["http-referer"] == "https://platform.example"
        assert not await request.body() and "x-linnex-service" not in request.headers
        modality = request.query_params.get("output_modalities")
        calls.append((section, modality))
        if section == "images/models":
            return {"data": []}
        return {"data": [{"id": modality or "vectors"}]}

    with emulator_server.serve(supplier) as origin:
        catalog_router.llm.openrouter = OpenRouterProviderConfig(
            base_url=origin, models_url=origin + "/models", api_key="platform-only", site_url="https://platform.example",
        )
        await catalog_reader(origin, "system")
        consumer = catalog_router.model_copy(deep=True)
        consumer.llm.openrouter = OpenRouterProviderConfig(
            api_key="consumer-key", base_url=origin + "/invalid", models_url=origin + "/invalid",
        )
        adapter = create_model_catalog_adapter_registry(consumer).get("openrouter")
        expected = [("models", "text,image"), ("images/models", None), ("embeddings/models", None), ("models", "rerank")]
        invalid_catalog: list[tuple[JsonObject, str, bool]] = [
            ({"model": "catalog"}, "openrouter", True),
            ({"model": "catalog", "url": origin}, "openrouter", False),
            ({"model": "images"}, "openai", False),
            ({"model": "unknown"}, "openrouter", False),
            ({"model": "catalog", "headers": {}}, "inference", False),
        ]
        for data, provider, own in invalid_catalog:
            rejected = await invoke("models", data, provider=provider, purpose="discovery", byok=own, timeout=10)
            assert rejected.status_code == 403
        assert not calls
        rows = await adapter.list_models(probe_embeddings=False)
        assert {item.model_id for item in rows} == {"text,image", "vectors", "rerank"}
        assert calls == expected
        monkeypatch.setattr(get_settings().server, "router_service_url", f"http://127.0.0.1:{unused_tcp_port}")
        monkeypatch.setattr(get_settings().server, "router_turns_url", None)
        with pytest.raises(AIProviderAdapterError, match="Router"):
            _ = await adapter.list_models(probe_embeddings=False)
        assert calls == expected


@pytest.mark.inference_cpu
async def test_router_inference(
    router_executable: Path, emulator_server: EmulatorServer, control: RouterControl,
    inference_dsn: str | None, frontend_client: httpx2.AsyncClient,
    system_user_id: str, authz_service: AuthzService, platform_redis_client: RedisClient,
) -> None:
    await _exercise_gateway(router_executable, emulator_server, control, system_user_id, authz_service, platform_redis_client, frontend_client, dsn=inference_dsn)


@pytest.mark.slow
@pytest.mark.network
@pytest.mark.timeout(300)
@pytest.mark.usefixtures("live_embedding_model", "live_rerank_model")
async def test_router_qwen_retrieval(
    router_executable: Path, emulator_server: EmulatorServer, control: RouterControl,
    inference_dsn: str | None, frontend_client: httpx2.AsyncClient,
    system_user_id: str, authz_service: AuthzService, platform_redis_client: RedisClient,
) -> None:
    await _exercise_gateway(router_executable, emulator_server, control, system_user_id, authz_service, platform_redis_client, frontend_client,
                            dsn=inference_dsn, real_weights=True)


async def _exercise_gateway(router_executable: Path, emulator_server: EmulatorServer, ledger: RouterControl, principal: str,
    authz: AuthzService, redis: RedisClient, frontend: httpx2.AsyncClient, *, dsn: str | None, real_weights: bool = False,
) -> None:
    from apps.inference.http import execute
    from apps.inference.runtime import Runtime

    account = await admission(principal, balance=-1)
    company = account.company_id
    await BillingResourcePrice.replace_catalog(company, {"embedding": {"*": 0.125}, "vad": {"inference": 0.0}, "rerank": {"*": 1.0}})
    _ = await ledger.billing.update_router_project_limits(company, principal, RouterProjectLimits(
        project_id="inference", revision=0, managed_daily_limit_rub=Decimal("0.25"), byok_daily_requests=None,
    ))
    scope = SimpleNamespace(visitor_scope=None, user=SimpleNamespace(user_id=principal), active_company=SimpleNamespace(company_id=company))
    deployment = RouterDeployment(
        service_token=SecretStr(TEST_ROUTER_CONTROL_TOKEN), network="test", inference_project="inference",
    )
    access = RouterApplicationAccess(authz, ledger, deployment, get_settings().llm, ProxyConfig())
    control = RouterControlHttp(access)
    dimension = 1024 if real_weights else 24
    cfg = InferenceInfraConfig(
        backend="transformers" if real_weights else "placeholder", accelerator="cpu",
    )
    runtime = Runtime(cfg, permit_public_key=TEST_PERMIT_PUBLIC, warmup_key=SecretStr(TEST_WARMUP_PRIVATE), replica_token=SecretStr(TEST_ROUTER_INFERENCE_TOKEN))
    row = InferenceModel(model_id=uuid4().hex, kind="embedding", api_model_id=f"local/embedding-{uuid4().hex}",
                         hf_model_id=cfg.embedding_models[0].hf_model_id if real_weights else "test/model",
                         status="warming", params={"dimension": dimension, "context_length": 64},
                         artifact_revision=cfg.embedding_models[0].revision if real_weights else "rev",
                         generation="g1")
    attempts: list[str] = []

    async def run(method: str, request: Request) -> Response:
        attempts.append(method)
        return await execute(method, request, runtime)

    app = emulator_server.app
    app.add_api_route("/v1/{method:path}", run, methods=["POST"])
    app.add_api_route("/control/{action}", control.handle, methods=["POST"])
    routes = app.router.routes[-2:]
    payload: JsonObject = {"model": row.api_model_id, "input": ["alpha", "beta"]}
    try:
        async with runtime.serving(), inference_router(router_executable, emulator_server.origin, access, dsn) as (url, _):
            with (patch.object(get_settings().server, "router_service_url", url.removesuffix("/v1")),
                  patch.object(InferenceModel, "by_api_model_id", return_value=row)):
                async with httpx2.AsyncClient(trust_env=False) as client:
                    direct = await client.post(emulator_server.origin + "/v1/embeddings", json=payload)
                    assert direct.status_code == 403
                    if not real_weights:
                        # Bind the Python upload budget to the compiled Router, before any dispatch.
                        for size, status in ((MAX_BODY_BYTES, 401), (MAX_BODY_BYTES + 1, 413)):
                            boundary = await client.post(
                                router_root() + "/audio/transcriptions", content=bytes(size),
                                headers={"content-type": "multipart/form-data; boundary=recording"},
                            )
                            assert boundary.status_code == status
                assert attempts == ["embeddings"]  # direct request without a grant
                attempts.clear()
                # Only the replica knows the current generation. A probe cannot load a warming model.
                denied = await invoke("embeddings", dimension_probe(row.api_model_id), timeout=10, purpose="probe")
                assert denied.status_code == 403 and attempts == ["embeddings"]
                assert not runtime.residents and not runtime.profiles
                warm = await invoke("embeddings", payload, timeout=180, purpose="warmup", warmup_key=SecretStr(TEST_WARMUP_PRIVATE), target_revision=row.artifact_revision, target_generation=row.generation)
                assert warm.status_code == 200, warm.text
                assert len(warm.headers["x-linnex-attempt"]) == 32
                row.status = "ready"
                row.ready_until = InferenceModel.deadline()
                assert await InferenceModel.set(row)
                catalog = create_model_catalog_adapter_registry(get_settings()).get(PROVIDER_INFERENCE)
                before = len(attempts)
                with patch.object(InferenceModel, "list_ready_by_created_at_asc", return_value=[row]):
                    records = await catalog.list_models(probe_embeddings=False)
                assert attempts[before:] == ["models"]
                assert [(item.provider, item.model_id, item.native_dimension) for item in records] == [
                    (PROVIDER_INFERENCE, row.api_model_id, dimension),
                ]
                response = await invoke("embeddings", dimension_probe(row.api_model_id), timeout=10, purpose="probe")
                assert response.status_code == 200, response.text
                vector, = require_json_array(parse_json_object(response.content)["data"])
                probe = require_json_object(vector)
                assert len(require_json_array(probe["embedding"])) == dimension
                assert probe["index"] == 0
                assert attempts[before:] == ["models", "embeddings"]
                invalid = await invoke("embeddings", payload, timeout=10, purpose="probe")
                assert invalid.status_code == 403 and attempts[before:] == ["models", "embeddings"]
                assert len(runtime.residents) == 1
                with patch("core.ai.inference.get_context", return_value=scope):
                    forbidden = await invoke("embeddings", payload, timeout=10)
                    assert forbidden.status_code == 403
                    await sync_company_member_roles(authz, company_id=company, user_id=principal, roles=["owner"])
                    embedded = await invoke("embeddings", payload, timeout=10)
                    assert embedded.status_code == 200, embedded.text
                    output = parse_json_object(embedded.content)
                    vectors = [require_json_object(v) for v in require_json_array(output["data"])]
                    assert [v["index"] for v in vectors] == [0, 1]
                    assert all(len(require_json_array(v["embedding"])) == dimension for v in vectors)
                    operation = await RouterOperation.get(str(UUID(hex=embedded.headers["x-linnex-attempt"])))
                    assert operation and operation.state == "settled" and operation.project_id == "inference"
                    assert operation.charged_rub == 0 and operation.held_rub == 0
                    receipt = RouterReceipt.model_validate(operation.receipt)
                    assert receipt.inference_units == 2
                    assert (await ledger.finish(RouterDelivery(receipt))).usage_id == operation.usage_id
                    usage = await UsageRecord.by_span_and_rule(operation.operation_id, "router:inference")
                    assert usage and usage.quantity == 2 and usage.cost == 0
                    assert output["usage"] == {"prompt_tokens": 2, "total_tokens": 2}
                    async with httpx2.AsyncClient(trust_env=False) as client:
                        metrics = await client.get(url.removesuffix("/v1") + "/metrics")
                    counts = router_metrics(metrics.text)
                    assert int(counts["router_inference_admission_seconds_count"]) >= 2
                    assert counts["router_admission_seconds_count"] == "0"
                    for stage in ("queue", "compute"):
                        assert f"router_inference_embedding_{stage}_seconds_count 1" in metrics.text
                    embedding = create_embedding_client_from_runtime(
                        provider="inference", billing_service=ledger.billing, cost_origin="platform", model=row.api_model_id,
                    )
                    with patch("core.ai.embedding_client.get_context", return_value=scope):
                        assert len(await embedding.generate_embedding("no balance")) == dimension
                    current = await Company.get(company)
                    assert current and current.balance == -1
                    if real_weights:
                        sent = len(attempts)
                        row.ready_until = InferenceModel.deadline()
                        assert await InferenceModel.set(row)
                        attempt = await assert_semantic_paraphrases(row.api_model_id, company)
                        assert attempts[sent:] == ["embeddings"]
                        semantic = await RouterOperation.get(str(UUID(hex=attempt)))
                        assert semantic and semantic.state == "settled" and semantic.company_id == company
                        assert semantic.project_id == "inference" and semantic.held_rub == 0
                        await _assert_context_rejection(
                            ledger, company, "embeddings", {"model": row.api_model_id, "input": ["ok", "word " * 80]},
                        )
                row.ready_until = None
                before = len(attempts)
                expired = await invoke("embeddings", dimension_probe(row.api_model_id), timeout=10, purpose="probe")
                assert expired.status_code == 403
                row.ready_until = InferenceModel.deadline()
                row.generation = "g2"
                stale = await invoke("embeddings", dimension_probe(row.api_model_id), timeout=10, purpose="probe")
                assert stale.status_code == 503
                assert attempts[before:] == ["embeddings", "embeddings"]
                assert len(runtime.residents) == 1
                _ = runtime.drop(row.api_model_id)
                assert not runtime.residents
                if real_weights:
                    row.hf_model_id = cfg.rerank_models[0].hf_model_id
                    row.artifact_revision = cfg.rerank_models[0].revision
                with (patch("core.ai.inference.get_context", return_value=scope),
                      patch("core.ai.rerank_client.get_context", return_value=scope)):
                    await _check_rerank_cache(row, attempts, scope, principal, authz, redis, company=company, real_weights=real_weights)
                    await _check_guest_rerank(frontend, access, row, attempts)
                    activity = await ledger.billing.router_project_activity(company, "inference")
                    ranked = [item for item in activity.items if item.endpoint == "rerank"]
                    assert ranked and all(item.charged_rub == 0 and item.state == "settled" for item in ranked)
                    current = await Company.get(company)
                    assert current and current.balance == -1
                    if real_weights:
                        await _assert_context_rejection(
                            ledger, company, "rerank", {"model": row.api_model_id, "query": "q", "passages": ["ok", "word " * 220]},
                        )
    finally:
        _ = await row.delete()
        for route in routes:
            app.router.routes.remove(route)


@pytest.mark.parametrize("interrupt", [False, True])
async def test_router_shared_vad_streams(
    inference_dsn: str | None,
    router_executable: Path, emulator_server: EmulatorServer, control: RouterControl, live_stack: LiveStack,
    interrupt: bool, live_vad_model: str, system_user_id: str, authz_service: AuthzService,
) -> None:
    """Two independent recurrent states on the already warmed ONNX session."""
    company = (await admission(system_user_id)).company_id
    await sync_company_member_roles(authz_service, company_id=company, user_id=system_user_id, roles=["owner"])
    await BillingResourcePrice.replace_catalog(company, {"vad": {"inference": 0.0}})
    scope = SimpleNamespace(visitor_scope=None, user=SimpleNamespace(user_id=system_user_id), active_company=SimpleNamespace(company_id=company))
    deployment = RouterDeployment(
        service_token=SecretStr(TEST_ROUTER_CONTROL_TOKEN), network="test", inference_project="inference",
    )
    access = RouterApplicationAccess(authz_service, control, deployment, get_settings().llm, ProxyConfig())
    app = FastAPI()
    app.add_api_route("/control/{action}", RouterControlHttp(access).handle, methods=["POST"])
    replica = live_stack.http("inference")
    with emulator_server.serve(app) as origin, patch("core.ai.inference.get_context", return_value=scope):
        async with inference_router(router_executable, origin, access, inference_dsn, replica=replica) as (url, process):
            with patch.object(get_settings().server, "router_service_url", url.removesuffix("/v1")):
                if not interrupt:
                    await _assert_live_vad(live_vad_model, control, company)
                    await _assert_metered_vad(live_vad_model, control, company, system_user_id)
                    return
                stream = VadStream(live_vad_model, 10)
                try:
                    assert await stream.probability(bytes(1024), 16000) < 0.5
                    _ = await RouterOperation.objects.filter(company_id=company).update(
                        created_at=utcnow() - timedelta(hours=1),
                    )
                    notice, = await RouterOperation.flag_overdue(company)
                    assert notice["reason"] == "open_stream"
                    current, = (await control.billing.router_project_activity(company, "inference")).items
                    assert current.state == "admitted" and current.charged_rub is None
                    assert await stream.probability(bytes(1024), 16000) < 0.5
                    process.terminate()
                    assert await asyncio.wait_for(process.wait(), timeout=6) == 0
                finally:
                    await stream.close()
                page = await control.billing.router_project_activity(company, "inference")
                item, = page.items
                assert item.endpoint == "audio/vad/stream" and item.state == "reconciliation"
                assert item.charged_rub is None and not item.reconciled
                overdue, = await RouterOperation.flag_overdue(company)
                assert overdue["operation_id"] == notice["operation_id"] and overdue["reason"] == "unknown_outcome"


async def _assert_metered_vad(model: str, control: RouterControl, company: str, principal: str) -> None:
    async def call() -> httpx2.Response:
        return await invoke("audio/vad", {"model": model, "sample_rate": 16000}, audio=bytes(32000), timeout=15)

    # Live price changes must take effect even if the publisher is offline.
    before = await Company.get(company)
    assert before
    await BillingResourcePrice.replace_catalog(company, {"vad": {"inference": 0.125}})
    billing = control.billing
    rates = await billing.get_effective_resource_base_prices_for_company(company)
    unit = billing.catalog_unit(rates, before.tariff_plan, "vad", PROVIDER_INFERENCE)
    assert unit is not None and unit > 0
    paid = await call()
    assert paid.status_code == 200, paid.text
    op = await RouterOperation.get(str(UUID(hex=paid.headers["x-linnex-attempt"])))
    assert op and op.state == "settled" and op.charged_rub == unit and op.held_rub == 0
    usage = await UsageRecord.by_span_and_rule(op.operation_id, "router:inference")
    assert usage and usage.quantity == 1 and usage.cost == unit
    after = await Company.get(company)
    assert after and after.balance == before.balance - unit
    _ = await billing.update_router_project_limits(company, principal, RouterProjectLimits(
        project_id="inference", revision=0, managed_daily_limit_rub=unit, byok_daily_requests=None,
    ))
    count = await RouterOperation.objects.filter(company_id=company).count()
    denied = await call()
    assert denied.status_code == 402, denied.text
    assert denied.json()["error"]["code"] == "project_daily_limit_exceeded"
    assert await RouterOperation.objects.filter(company_id=company).count() == count
    latest = await Company.get(company)
    assert latest and latest.balance == after.balance


async def _assert_live_vad(live_vad_model: str, control: RouterControl, company: str) -> None:
    pcm = bytes(32000)
    response = await invoke("audio/vad", {"model": live_vad_model, "sample_rate": 16000}, audio=pcm, timeout=15)
    assert response.status_code == 200 and response.json()["segments"] == []
    stream = VadStream(live_vad_model, 10)
    other = VadStream(live_vad_model, 10)
    try:
        first = await stream.probability(pcm[:1024], 16000)
        second = await stream.probability(pcm[:1024], 16000)
        assert first < 0.5 and second < 0.5 and stream.sequence == 2
        assert await other.probability(pcm[:1024], 16000) == first
        assert other.sequence == 1 and stream.sequence == 2
        stream.reset = True
        assert await stream.probability(pcm[:1024], 16000) == first
        assert await other.probability(pcm[:1024], 16000) == second
    finally:
        _ = await asyncio.gather(stream.close(), other.close())
    async with asyncio.timeout(5):
        while True:
            page = await control.billing.router_project_activity(company, "inference")
            if any(i.endpoint == "audio/vad/stream" and i.state == "settled" for i in page.items):
                break
            await asyncio.sleep(0.05)


async def _assert_context_rejection(
    control: RouterControl, company: str, method: Method, payload: JsonObject,
) -> None:
    before = await Company.get(company)
    assert before
    previous = await control.billing.router_project_activity(company, "inference")
    response = await invoke(method, payload, timeout=15)
    assert response.status_code == 400, response.text
    page = await control.billing.router_project_activity(company, "inference")
    assert len(page.items) == len(previous.items) + 1
    failed = page.items[0]
    assert failed.endpoint == method and failed.state == "rejected"
    assert failed.held_rub == 0 and failed.charged_rub is None
    operation = await RouterOperation.get(failed.operation_id)
    assert operation and operation.usage_id is None
    after = await Company.get(company)
    assert after and after.balance == before.balance


async def _check_guest_rerank(
    frontend: httpx2.AsyncClient, access: RouterApplicationAccess, row: InferenceModel, attempts: list[str],
) -> None:
    origin = str(frontend.base_url).rstrip("/")
    response = await frontend.post(
        "/frontend/api/public/search/session", headers={"origin": origin, "referer": origin + "/search"},
        json={"mode": "quick", "action": "run", "origin": origin, "run_id": uuid4().hex},
    )
    assert response.status_code == 200
    signed = parse_json_object(response.content)["token"]
    assert isinstance(signed, str)
    token = get_token_service().validate_token(signed)
    assert token is not None
    guest = public_embed_execution(token)
    assert guest and guest.company_id == "system" and guest.visitor_id != "system"
    context = SimpleNamespace(visitor_scope=guest, user=SimpleNamespace(user_id=guest.visitor_id),
                              active_company=SimpleNamespace(company_id=guest.company_id))
    pool = FlowPoolGrant(
        company_id=guest.company_id, user_id="system", flow_id=guest.flow_id, project_id="inference", egress="direct",
    )
    grant = PublicFlowGrant(
        embed_id=guest.embed_id, issuer=guest.issuer, branch_id=guest.branch_id, company_id=guest.company_id,
        flow_id=guest.flow_id, user_id=pool.user_id, project_id=pool.project_id, payment="free", local_search_rerank=True,
    )
    model = row.api_model_id

    async def lookup() -> int:
        return (await invoke("rerank", {"model": model}, timeout=10, purpose="cache")).status_code

    before = len(attempts)
    with patch("core.ai.inference.get_context", return_value=context):
        assert await lookup() == 403
        access.deployment = RouterDeployment(
            service_token=access.deployment.service_token, network="test", inference_project=pool.project_id,
            flow_pools=[pool], public_flows=[grant],
        )
        if access.publisher:
            assert await access.publish_local()
        assert (await rerank_scope(model, 10)).generation == row.generation
        for invalid in (
            guest.model_copy(update={"issuer": "unknown"}),
            guest.model_copy(update={"revision": utcnow()}),
            guest.model_copy(update={"session_id": "unrelated"}),
        ):
            with patch.object(context, "visitor_scope", invalid):
                assert await lookup() == 403
        assert len(attempts) == before
        run = await invoke("rerank", {"model": model, "query": "q", "passages": ["ok"]},
                           timeout=15, target_generation=row.generation)
        assert run.status_code == 200 and attempts[before:] == ["rerank"]
        op = await RouterOperation.get(str(UUID(hex=run.headers["x-linnex-attempt"])))
        assert op and op.state == "settled" and op.charged_rub == 0
        assert (op.company_id, op.project_id, op.user_id) == (guest.company_id, pool.project_id, guest.visitor_id)
        access.deployment = RouterDeployment(
            service_token=access.deployment.service_token, network="test", inference_project=pool.project_id,
            flow_pools=[pool], public_flows=[grant.model_copy(update={"local_search_rerank": False})],
        )
        if access.publisher:
            assert await access.publish_local()
        assert await lookup() == 403
        assert len(attempts) == before + 1


async def _check_rerank_cache(row: InferenceModel, attempts: list[str], scope: SimpleNamespace, principal: str,
    authz: AuthzService, redis: RedisClient, *, company: str, real_weights: bool,
) -> None:
    row.kind = "rerank"
    row.params = {"context_length": 192}
    row.api_model_id = f"rank-{uuid4().hex}"
    resolution = RerankResolution(
        enabled=True, provider="inference", model=row.api_model_id, max_candidates=None, cost_origin="platform",
    )
    cache = RerankScoreCache(redis)

    async def publish(generation: str) -> None:
        row.generation = generation
        row.status = "warming"
        response = await invoke("rerank", {"model": row.api_model_id, "query": "warmup", "passages": ["warmup"]},
                                purpose="warmup", warmup_key=SecretStr(TEST_WARMUP_PRIVATE), target_revision=row.artifact_revision, target_generation=generation, timeout=180)
        assert response.status_code == 200
        row.status = "ready"
        row.ready_until = InferenceModel.deadline()
        assert await InferenceModel.set(row)

    query = "What is the capital of France?"
    relevant = "Paris is the capital of France."
    unrelated = "Bananas are yellow fruit."

    async def score(passages: list[str]) -> list[float]:
        return await score_rerank_passages(
            passages=passages, query=query, resolution=resolution,
            score_cache=cache, timeout_seconds=10,
        )

    await publish("first")
    initial = await rerank_scope(row.api_model_id, 10)
    assert row.artifact_revision
    assert initial.scope == native_rerank_scope(
        company, "inference", row.api_model_id, initial.generation, row.artifact_revision,
    )
    other_id = (await admission(principal)).company_id
    with patch.object(scope, "active_company", SimpleNamespace(company_id=other_id)):
        await sync_company_member_roles(authz, company_id=other_id, user_id=principal, roles=["owner"])
        other = await rerank_scope(row.api_model_id, 10)
    assert other.scope != initial.scope
    calls = len(attempts)
    first, duplicate = await score([relevant, relevant])
    assert first == duplicate
    cached, second, repeat = await score([relevant, unrelated, relevant])
    assert first == cached == repeat and first > second
    if real_weights:
        assert 0 <= second < first <= 1
    else:
        assert (first, second) == (4, 0)
    assert await score([unrelated, relevant]) == [second, first]
    assert len(attempts) == calls + 2
    await publish("second")
    stale = await invoke("rerank", {"model": row.api_model_id, "query": query, "passages": [unrelated]},
                         timeout=10, target_generation=initial.generation)
    assert stale.status_code == 403
    assert await score([unrelated, relevant]) == pytest.approx([second, first], abs=1e-5)
    assert len(attempts) == calls + 4

@pytest.mark.timeout(90)
async def test_router_cloud_speech(
    router_executable: Path, emulator_server: EmulatorServer, control: RouterControl,
    inference_dsn: str | None, system_user_id: str, authz_service: AuthzService, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No replica configured. Exercise approved provider, stale payer, rotation and fail-closed transport."""
    account = await admission(system_user_id)
    cid = account.company_id
    await sync_company_member_roles(authz_service, company_id=cid, user_id=system_user_id, roles=["owner"])
    await BillingResourcePrice.replace_catalog(cid, {"stt": {"cloud_ru": 0.125}, "tts": {"cloud_ru": 0.125}})
    company = await Company.get(cid)
    user = await User.get(system_user_id)
    assert company and user
    settings = get_settings()
    deployment = RouterDeployment(service_token=SecretStr(TEST_ROUTER_CONTROL_TOKEN), network="test", inference_project="inference")
    access = RouterApplicationAccess(authz_service, control, deployment, settings.llm, ProxyConfig())
    requests: list[tuple[str, str]] = []
    wav = minimal_wav_silence(duration_sec=1.0)
    speech: JsonObject = {"model": "openai/tts-1", "input": "Test", "voice": "alloy", "response_format": "wav"}
    origin = emulator_server.origin
    app = emulator_server.app

    async def provider(request: Request) -> Response:
        assert not request.headers.get("x-linnex-replica")
        requests.append((request.url.path, request.headers["authorization"]))
        if "/supplier/audio/" in request.url.path:
            assert request.headers["x-tenant"] == "company"
        if request.url.path.endswith("transcriptions"):
            async with request.form() as form:
                assert form["model"] == "openai/whisper-large-v3"
                assert form["language"] == "ru"
                source = form["file"]
                assert isinstance(source, UploadFile) and await source.read() == wav
            return Response("Привет", media_type="text/plain")
        assert await request.json() == speech
        return Response(wav, media_type="audio/wav", headers={"x-linnex-inference-units": "999"})

    for config, path in ((settings.voice.stt.cloud_ru, "transcriptions"), (settings.voice.tts.cloud_ru, "speech")):
        monkeypatch.setattr(config, "enabled", True)
        monkeypatch.setattr(config, "api_key", "test-platform")
        monkeypatch.setattr(config, "base_url", origin + "/supplier/" + path)
    start = len(app.router.routes)
    app.add_api_route("/control/{action}", RouterControlHttp(access).handle, methods=["POST"])
    app.add_api_route("/supplier/{method}", provider, methods=["POST"])
    app.add_api_route("/supplier/audio/{method}", provider, methods=["POST"])

    async def synthesize(byok: bool):
        return await invoke("audio/speech", speech, timeout=10, provider="cloud_ru", byok=byok)

    token = set_context(Context(user=user, active_company=company, channel="test"))
    try:
        async with inference_router(router_executable, origin, access, inference_dsn, tenant=cid) as (url, _):
            monkeypatch.setattr(settings.server, "router_service_url", url.removesuffix("/v1"))
            if inference_dsn:
                monkeypatch.setattr(settings.server, "router_turns_url", url.removesuffix("/v1"))
                monkeypatch.setattr(settings.server, "router_service_url", "http://127.0.0.1:1")
            assert (await synthesize(True)).status_code == 403
            denied = await invoke("audio/speech", {**speech, "model": "unknown"}, provider="cloud_ru", timeout=10)
            assert denied.status_code == 403 and not requests
            stt = await invoke("audio/transcriptions", {"model": "openai/whisper-large-v3", "language": "ru"},
                               provider="cloud_ru", audio=wav, file_name="input.wav", content_type="audio/wav", timeout=10)
            assert stt.status_code == 200 and stt.text == "Привет"
            assert (await synthesize(False)).content == wav
            for key in ("company-a", "company-b"):
                profile = CompanyAIProviders(voice_tts=CompanyVoiceOverride(
                    provider="cloud_ru", api_key_encrypted=encrypt_secret(key),
                ))
                await company.replace_ai_providers(profile.to_metadata_dict())
                assert (await synthesize(False)).status_code == 403
                if inference_dsn:
                    # Even a previous BYOK binding cannot be opened during key rotation.
                    assert (await synthesize(True)).status_code == 403
                    assert await publish_units(access, cid)
                assert (await synthesize(True)).content == wav
            await company.replace_ai_providers({})
            assert (await synthesize(True)).status_code == 403
            page = await control.billing.router_project_activity(cid, "inference")
            assert len(page.items) == 4 and all(item.state == "settled" for item in page.items)
            assert sorted(item.charged_rub for item in page.items if item.charged_rub is not None) == [0, 0, Decimal("0.125"), Decimal("0.5")]
            assert sum(item.billing_mode == "byok" for item in page.items) == 2

            from core.ai.runtime import synthesize_speech_audio, transcribe_audio_bytes

            profile = CompanyAIProviders.model_validate({
                "custom_providers": [{
                    "id": "lab", "label": "Lab", "base_url": origin + "/supplier",
                    "api_key_encrypted": encrypt_secret("company-custom"),
                    "extra_request_headers": {"x-tenant": "company"},
                    "capabilities": ["voice_stt", "voice_tts"],
                    "model_by_capability": {"voice_stt": "openai/whisper-large-v3", "voice_tts": "openai/tts-1"},
                }],
                "voice_stt": {"provider": "custom:lab", "language": "ru"},
                "voice_tts": {"provider": "custom:lab", "voice": "alloy", "response_format": "wav", "sample_rate": 24000},
            })
            await company.replace_ai_providers(profile.to_metadata_dict())
            if inference_dsn:
                assert await publish_units(access, cid)
            for ref, byok, model in (
                ("custom:other", True, speech["model"]), ("custom:lab", False, speech["model"]),
                ("custom:lab", True, "other-model"),
            ):
                denied = await invoke("audio/speech", {**speech, "model": model}, timeout=10, provider=ref, byok=byok)
                assert denied.status_code == 403
            transcript = await transcribe_audio_bytes(
                company_id=cid, audio_bytes=wav, file_name="input.wav", content_type="audio/wav",
            )
            assert (transcript.provider, transcript.text) == ("custom:lab", "Привет")
            audio = await synthesize_speech_audio(company_id=cid, text="Test")
            assert (audio.provider, audio.audio_bytes) == ("custom:lab", wav)
            await company.replace_ai_providers({})
            assert (await invoke("audio/speech", speech, timeout=10, provider="custom:lab", byok=True)).status_code == 403
            page = await control.billing.router_project_activity(cid, "inference")
            assert len(page.items) == 6 and all(item.state == "settled" for item in page.items)
            assert sum(item.billing_mode == "byok" for item in page.items) == 4

            # A real rejection returned by the Rust gateway. No additional supplier
            # request, operation or charge, even if the cached principal has credit.
            depleted = await Company.get(cid)
            assert depleted
            _ = await post_test_movement(cid, -depleted.balance - 1)
            if inference_dsn:
                assert await publish_units(access, cid)
            blocked = await invoke("audio/transcriptions", {"model": "openai/whisper-large-v3", "language": "ru"},
                                   provider="cloud_ru", audio=wav, file_name="question.wav", content_type="audio/wav", timeout=10)
            with pytest.raises(httpx2.HTTPStatusError) as denial:
                _ = blocked.raise_for_status()
            assert blocked.status_code == 402
            assert router_billing_error(denial.value) == "billing_balance_blocked"
            assert router_billing_error(await synthesize(False)) == "billing_balance_blocked"
            assert len((await control.billing.router_project_activity(cid, "inference")).items) == 6
        with pytest.raises(httpx2.RequestError):
            _ = await synthesize(False)
        assert requests == [
            ("/supplier/transcriptions", "Bearer test-platform"), ("/supplier/speech", "Bearer test-platform"),
            ("/supplier/speech", "Bearer company-a"), ("/supplier/speech", "Bearer company-b"),
            ("/supplier/audio/transcriptions", "Bearer company-custom"), ("/supplier/audio/speech", "Bearer company-custom"),
        ]
    finally:
        reset_context(token)
        del app.router.routes[start:]


@pytest.mark.timeout(90)
async def test_router_company_text_models(
    router_executable: Path, emulator_server: EmulatorServer, control: RouterControl,
    inference_dsn: str | None, system_user_id: str, authz_service: AuthzService, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from contextlib import AsyncExitStack

    from fastapi.responses import JSONResponse

    from core.ai.company_settings import METADATA_KEY, encrypt_secret
    from core.ai.platform_config import require_ai_platform
    from core.ai.runtime import create_embedding_client_from_runtime
    from core.config.models import OpenAIProviderConfig
    from core.rag.post_retrieval_rerank import rerank_options

    company = await Company.get((await admission(system_user_id)).company_id)
    user = await User.get(system_user_id)
    assert company and user
    cid = company.company_id
    await sync_company_member_roles(authz_service, company_id=cid, user_id=system_user_id, roles=["owner"])
    settings = get_settings()
    deployment = RouterDeployment(service_token=SecretStr(TEST_ROUTER_CONTROL_TOKEN), network="test", inference_project="inference")
    access = RouterApplicationAccess(authz_service, control, deployment, settings.llm, ProxyConfig())
    origin = emulator_server.origin
    app = emulator_server.app
    calls: list[tuple[str, str]] = []

    async def save_profile(key: str, tenant: str = "alpha", field: str = "X-Tenant", *, base: str = origin) -> None:
        company.metadata = {METADATA_KEY: {
            "embedding": {"provider": "openai", "model": "vectors", "dimension": 2, "base_url": base,
                          "extra_request_headers": {field: tenant}, "api_key_encrypted": encrypt_secret(key)},
            "rerank": {"provider": "openrouter", "model": "sort", "base_url": origin + "/rerank",
                       "extra_request_headers": {field: tenant}, "api_key_encrypted": encrypt_secret(key)},
        }}
        _ = await Company.set(company)
        if access.publisher:
            assert await publish_units(access, cid)

    async def supplier(request: Request) -> Response:
        body = parse_json_object(await request.body())
        calls.append((request.url.path, request.headers["authorization"]))
        if request.url.path == "/v1/embeddings":
            assert "x-tenant" not in request.headers
            assert body == dimension_probe("vectors")
            return JSONResponse({"data": [{"index": 0, "embedding": [1, 2]}]})
        assert request.headers["x-tenant"] == "alpha"
        if request.url.path == "/embeddings":
            assert body == {"input": ["first", "second"], "model": "vectors"}
            return JSONResponse({"data": [{"index": 1, "embedding": [3, 4]}, {"index": 0, "embedding": [1, 2]}]})
        assert body == {"query": "q", "documents": ["a", "b"], "top_n": 2, "model": "sort"}
        return JSONResponse({"results": [{"index": 1, "relevance_score": 0.9}, {"index": 0, "relevance_score": 0.1}]})

    await save_profile("fixture-a")
    token = set_context(Context(user=user, active_company=company, channel="test"))
    start = len(app.router.routes)
    app.add_api_route("/control/{action}", RouterControlHttp(access).handle, methods=["POST"])
    app.add_api_route("/embeddings", supplier, methods=["POST"])
    app.add_api_route("/v1/embeddings", supplier, methods=["POST"])
    app.add_api_route("/rerank", supplier, methods=["POST"])
    try:
        async with (
            running_router(router_executable, origin + "/control") as (url, _),
            AsyncExitStack() as pool,
        ):
            monkeypatch.setattr(settings.server, "router_service_url", url.removesuffix("/v1"))
            platform = require_ai_platform()
            monkeypatch.setattr(platform.llm, "openai", OpenAIProviderConfig(
                api_key="catalog-only", base_url=origin + "/v1",
            ))
            if inference_dsn:
                # The catalog probe has its own identity and credentials. Only the
                # execution and cache requests may go to the publisher-only pool.
                reader, _ = await pool.enter_async_context(
                    inference_router(router_executable, origin, access, inference_dsn, tenant=cid)
                )
                monkeypatch.setattr(settings.server, "router_turns_url", reader.removesuffix("/v1"))
            adapter = create_model_catalog_adapter_registry(platform).get("openai")
            assert await adapter.probe_embedding_dimension("vectors") == 2
            invalid_probes: list[tuple[JsonObject, bool]] = [
                (dimension_probe("vectors"), True), ({"model": "vectors", "input": "other"}, False),
            ]
            for payload, own in invalid_probes:
                rejected_probe = await invoke("embeddings", payload, provider="openai", purpose="probe", byok=own, timeout=10)
                assert rejected_probe.status_code == 403
            assert calls == [("/v1/embeddings", "Bearer catalog-only")]
            assert not (await control.billing.router_project_activity(cid, "inference")).items
            client = create_embedding_client_from_runtime(
                provider="openai", model="vectors", cost_origin="company", dimension=2, billing_service=control.billing,
            )
            assert await client.generate_embeddings(["first", "second"]) == [[1, 2], [3, 4]]
            stale = await rerank_scope("sort", 10, provider="openrouter", byok=True)
            await save_profile("fixture-a", tenant="beta")
            other = await rerank_scope("sort", 10, provider="openrouter", byok=True)
            assert stale.scope != other.scope
            await save_profile("fixture-a", field="Authorization")
            refused = await invoke("embeddings", {"model": "vectors", "input": ["a"]},
                                   provider="openai", byok=True, timeout=10)
            assert refused.status_code == 403
            if inference_dsn:
                access.control.egress.policy = RouterEgressPolicy(
                    providers={"openai": "proxy_then_direct", "openrouter": "direct"},
                )
                access.proxy = ProxyConfig(enabled=True, proxies=["http://127.0.0.1:1"])
            await save_profile("fixture-b")
            current = await rerank_scope("sort", 10, provider="openrouter", byok=True)
            assert stale.scope != current.scope
            for byok, generation in [(True, stale.generation), (False, current.generation)]:
                refused = await invoke("rerank", {"query": "q", "passages": ["a", "b"], "model": "sort"},
                                       provider="openrouter", byok=byok, target_generation=generation, timeout=10)
                assert refused.status_code == 403
            resolution = rerank_options(True, None, settings)
            assert resolution.cost_origin == "company" and resolution.model == "sort"
            assert await score_rerank_passages(
                resolution=resolution, query="q", passages=["a", "b"], score_cache=None, timeout_seconds=10,
            ) == [0.1, 0.9]
            assert await client.generate_embeddings(["first", "second"]) == [[1, 2], [3, 4]]
            page = await control.billing.router_project_activity(cid, "inference")
            assert len(page.items) == 3
            assert all(item.state == "settled" and item.charged_rub == 0 and item.billing_mode == "byok" for item in page.items)
            invalid = await invoke("embeddings", {"model": "vectors", "input": ["a"], "encoding_format": "bogus"},
                                   provider="openai", byok=True, timeout=10)
            assert invalid.status_code == 400
            page = await control.billing.router_project_activity(cid, "inference")
            assert len(page.items) == 4
            rejected = [item for item in page.items if item.state == "rejected"]
            assert len(rejected) == 1 and rejected[0].held_rub == 0
            if not inference_dsn:
                await _check_inference_proxy(access, origin, cid)
                access.control.egress.policy = RouterEgressPolicy(providers={"openai": "proxy_then_direct"})
                access.proxy = ProxyConfig(enabled=True, proxies=["http://127.0.0.1:1"])
            before = len(calls)
            result = await invoke("embeddings", {"model": "vectors", "input": ["first", "second"]},
                                  provider="openai", byok=True, timeout=10)
            assert result.status_code == 200, result.text
            assert calls[before:] == [("/embeddings", "Bearer fixture-b")]
            operation = await RouterOperation.get(str(UUID(hex=result.headers["x-linnex-attempt"])))
            assert operation and operation.state == "settled" and operation.network_path and operation.receipt
            assert operation.network_path["alternate_direct"]
            assert operation.receipt["proxy_attempt"] == "replacement"
            assert operation.receipt.get("proxy_connect_us") is None
            await save_profile("fixture-b", base="http://127.0.0.1:1")
            if not inference_dsn:
                await _check_inference_proxy(access, "http://127.0.0.1:1", cid, direct_first=True)
            else:
                assert access.catalog_revision
                await company.replace_ai_providers({})
                revoked = await invoke("rerank", {"model": "sort"}, purpose="cache",
                                       provider="openrouter", byok=True, timeout=10)
                assert revoked.status_code == 403
        with pytest.raises(PlatformUnavailableError, match="Embedding request failed"):
            _ = await client.generate_embeddings(["first", "second"])
        assert await adapter.probe_embedding_dimension("vectors") is None
        assert calls == [("/v1/embeddings", "Bearer catalog-only"), ("/embeddings", "Bearer fixture-a"), ("/rerank", "Bearer fixture-b"),
                         ("/embeddings", "Bearer fixture-b"), ("/embeddings", "Bearer fixture-b")]
    finally:
        del app.router.routes[start:]
        reset_context(token)


async def _check_inference_proxy(
    access: RouterApplicationAccess, origin: str, cid: str, *, direct_first: bool = False,
) -> None:
    access.control.egress.policy = RouterEgressPolicy(
        proxy_origins=[] if direct_first else [origin], providers={"openai": "direct_then_proxy"},
    )
    body: JsonObject = {"model": "vectors", "input": ["first", "second"]}
    if not direct_first:
        unavailable = await invoke("embeddings", body, provider="openai", byok=True, timeout=10)
        assert unavailable.status_code == 503 and "egress_unavailable" in unavailable.text
        probe = await invoke("embeddings", dimension_probe("vectors"), provider="openai", purpose="probe", timeout=10)
        assert probe.status_code == 503 and "egress_unavailable" in probe.text
        assert len((await access.control.billing.router_project_activity(cid, "inference")).items) == 4
    received: list[bytes] = []

    async def proxy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            received.append(await reader.readline())
            headers = (await reader.readuntil(b"\r\n\r\n")).lower()
            length = next(int(line.split(b":")[1]) for line in headers.splitlines() if line.startswith(b"content-length:"))
            _ = await reader.readexactly(length)
            assert b"authorization: bearer fixture-b" in headers
            data = b'{"data":[{"index":0,"embedding":[1,2]},{"index":1,"embedding":[3,4]}]}'
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n"
                         + f"Content-Length: {len(data)}\r\n\r\n".encode() + data)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    async with await asyncio.start_server(proxy, "127.0.0.1", 0) as server:
        access.proxy = ProxyConfig(enabled=True, proxies=[f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"])
        if not direct_first:
            access.proxy.proxies.insert(0, "http://127.0.0.1:1")
        preference = access.control.egress.preference
        fastest = preference.fastest
        approved = list(access.proxy.proxies)

        async def withdraw(scope: str, routes: list[str], *, reserve_probe: bool) -> list[str] | None:
            ranked = await fastest(scope, routes, reserve_probe=reserve_probe)
            access.proxy.proxies = approved[:-1]
            return ranked

        previous = await access.control.billing.router_project_activity(cid, "inference")
        # A rejected admission may already have reserved a probe. Isolate both Redis and local rankings.
        isolated = RouterEgress(uuid4().hex, ProxyPool(), preference, policy=access.control.egress.policy)
        with patch.object(access.control, "egress", isolated), patch.object(preference, "fastest", withdraw):
            denied = await invoke("embeddings", body, provider="openai", byok=True, timeout=10)
        assert denied.status_code == 403 and not received
        assert (await access.control.billing.router_project_activity(cid, "inference")).items == previous.items
        access.proxy.proxies = approved
        result = await invoke("embeddings", body, provider="openai", byok=True, timeout=10)
        assert result.status_code == 200
    assert received == [f"POST {origin}/embeddings HTTP/1.1\r\n".encode()]
    operation = await RouterOperation.get(str(UUID(hex=result.headers["x-linnex-attempt"])))
    assert operation and operation.state == "settled" and operation.charged_rub == 0
    assert operation.network_path and not operation.network_path["can_replace"]
    assert operation.network_path["alternate_proxy"]
    assert bool(operation.network_path["proxy"]) != direct_first
    assert operation.network_path["alternate_proxy"] != operation.network_path["proxy"]
    receipt = RouterReceipt.model_validate(operation.receipt)
    assert receipt.proxy_attempt == "replacement"
    assert receipt.proxy_connect_us is not None and receipt.inference_units == 2
    page = await access.control.billing.router_project_activity(cid, "inference")
    item = next(row for row in page.items if row.operation_id == operation.operation_id)
    assert item.inference_units == 2 and item.pricing is None and item.billing_mode == "byok"
    assert item.proxy_replaced
    if direct_first:
        return
    # The listening socket has closed. This must produce a new rejection, never a direct POST.
    refused = await invoke("embeddings", body, provider="openai", byok=True, timeout=10)
    assert refused.status_code == 503 and "egress_unavailable" in refused.text
    page = await access.control.billing.router_project_activity(cid, "inference")
    assert len(page.items) == 6 and sum(row.state == "rejected" for row in page.items) == 2
    assert all(row.held_rub == 0 for row in page.items)
