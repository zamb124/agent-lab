"""Authenticated Auto → Rust Router → private Inference, without provider keys or a paid grant."""

from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import httpx2
import pytest
from fastapi import FastAPI, Request, Response
from pydantic import SecretStr

from apps.flows.config import get_settings as flow_settings
from apps.flows.di import FlowsDi
from apps.flows.src.runtime.documents import DocumentContract, DocumentRun
from apps.frontend.di import FrontendDi
from apps.inference.scheduler import DeviceStream
from core.ai.free_pool import (
    LOCAL_CHAT_ENDPOINT,
    PLATFORM_FREE_MODEL_SOURCE,
    PlatformFreeModelRecord,
    PlatformFreeModelsCache,
    serialize_platform_free_models,
)
from core.ai.inference_contracts import Permit
from core.ai.llm_config import router_connection_id
from core.ai.platform_config import require_ai_platform
from core.ai.router_access import RouterApplicationAccess
from core.ai.router_control import RouterControl
from core.ai.router_flow import ProxyScope, ProxyTurn
from core.ai.router_routes import FlowPoolGrant, RouterDeployment
from core.ai.runtime import LLMRuntime
from core.clients.llm.candidate_cooldown import CandidateCooldownStore, cooldown_redis_key
from core.clients.llm.messages import normalize_messages
from core.clients.llm.platform_pool import llm_call_configs_for_provider_model
from core.clients.llm.provider_runtime_status import LLMModelAvailability, LLMRuntimeStatusService
from core.clients.llm.runtime import LLMClientFactory
from core.clients.redis_client import RedisClient
from core.config import get_settings
from core.config.models import (
    FreeProviderQuota,
    InferenceChatModelEntry,
    InferenceInfraConfig,
    LLMConfig,
)
from core.models.billing_models import UsageRecord
from core.models.inference_model import (
    InferenceCatalogEntry,
    InferenceModel,
    inference_entry_params,
)
from core.models.router_operation import RouterOperation
from core.text_transforms.service import TextTransformService
from core.types import JsonObject
from core.utils.time import utcnow
from tests.fixtures.auth import seed_principal
from tests.fixtures.emulators import EmulatorServer, serve_http
from tests.fixtures.llm_runtime import confirm_emulated_free, production_llm_env
from tests.fixtures.platform_redis_stores import FreeCatalog
from tests.fixtures.router_gateway import serve_router_control
from tests.fixtures.test_database_env import (
    TEST_PERMIT_PUBLIC,
    TEST_ROUTER_CONTROL_TOKEN,
    TEST_ROUTER_INFERENCE_TOKEN,
    TEST_WARMUP_PRIVATE,
)
from tests.flows.llm_proxy._helpers import LLM_CHAT_COMPLETIONS_PATH, execution_bearer
from tests.router.client import Router, published_identity, running_router
from tests.router.free import wait_free_window

pytestmark = pytest.mark.inference_cpu


@pytest.mark.parametrize("native", [False, True], ids=["control", "published"])
@pytest.mark.parametrize("with_refusal", [False, True])
async def test_local_auto(
    native: bool, receipt_dsn: str, publication_release: str,
    with_refusal: bool, router_control_url: Router, free_catalog: FreeCatalog, platform_free_cache_key: str,
    di: FlowsDi, flows_client: httpx2.AsyncClient, frontend_di: FrontendDi, control: RouterControl,
    platform_redis_client: RedisClient, unique_id: str, monkeypatch: pytest.MonkeyPatch,
    router_executable: Path, emulator_server: EmulatorServer, unused_tcp_port_factory: Callable[[], int],
) -> None:
    from apps.inference.http import execute
    from apps.inference.runtime import Runtime

    actor = await seed_principal(frontend_di, unique_id=unique_id, platform_llm=True)
    entry = InferenceChatModelEntry(
        api_model_id=f"test/{uuid4().hex}", hf_model_id="test/gguf", filename="chat.gguf",
        revision="a" * 40, sha256="1" * 64, size_bytes=1234, context_length=8192, max_tokens=1024,
    )
    row = InferenceModel(
        model_id=uuid4().hex, kind="chat", api_model_id=entry.api_model_id, hf_model_id=entry.hf_model_id,
        params=inference_entry_params(entry), artifact_revision=entry.revision, artifact_digest=entry.sha256,
        generation=uuid4().hex, status="ready", ready_until=InferenceModel.deadline(),
    )
    external, sends, _ = router_control_url
    grants: list[FlowPoolGrant] = []
    llm = LLMConfig()
    if with_refusal:
        await wait_free_window("groq")
        grants.append(FlowPoolGrant(
            company_id=actor.company_id, user_id=actor.user_id, project_id="guest", egress="direct",
            proxy_scope=ProxyScope(kind="execution", namespace="default", resource_id=f"flow_guest_llm_{unique_id}"),
        ))
        llm = LLMConfig.model_validate({"groq": {"api_key": "limited-pool-key", "base_url": external + "/v1"}})
        confirm_emulated_free(llm, "groq")
        provider = PlatformFreeModelRecord(
            provider="groq", id="upstream", score=1, context_length=4096, supported_parameters=(),
            input_modalities=("text",), output_modalities=("text",), free_reason="account_free_tier",
        )
        await free_catalog.seed(provider)
        assert await platform_redis_client.set(platform_free_cache_key, serialize_platform_free_models([provider]), ttl=120)

    llm.platform_free_pool.local_fallback = entry.api_model_id
    llm.platform_free_pool.quotas["inference"] = FreeProviderQuota(
        requests_per_minute=1000, requests_per_day=10000, project_requests_per_minute=4,
    )
    settings = get_settings()
    platform = require_ai_platform()
    monkeypatch.setattr(platform, "llm", llm)
    monkeypatch.setattr(settings, "llm", llm)
    monkeypatch.setattr(settings.proxy, "router", control.egress.policy)
    cache = PlatformFreeModelsCache(platform_redis_client, settings)
    cooldowns = CandidateCooldownStore(platform_redis_client)
    factory = LLMClientFactory(cooldowns, cache, llm, platform.server)
    monkeypatch.setattr(di.llm_runtime, "_client_factory", factory)
    monkeypatch.setattr(flow_settings(), "llm_proxy_use_mock_auto", False)
    deployment = RouterDeployment(
        service_token=SecretStr(TEST_ROUTER_CONTROL_TOKEN), network="test", inference_project="inference", flow_pools=grants,
    )
    env, publisher = published_identity(publication_release, local=not grants)
    access = RouterApplicationAccess(
        frontend_di.authz_service, control, deployment, llm, settings.proxy, cache,
        catalog_revision=publication_release if native else None, publisher=publisher if native else None,
    )

    @asynccontextmanager
    async def gateway(replica_url: str) -> AsyncGenerator[str]:
        if not native:
            async with serve_router_control(router_executable, emulator_server, access, replica=replica_url) as address:
                yield address
            return
        assert await access.publish_local()
        assert not await access.publish_local()
        if grants:
            assert await access.publish_pool(grants[0]) == 1
        async with running_router(
            router_executable, None, replica=replica_url, identity=env, receipt_dsn=receipt_dsn,
            isolate_to=None if grants else replica_url,
        ) as (address, _):
            yield address

    runtime = Runtime(InferenceInfraConfig(accelerator="cpu"), permit_public_key=TEST_PERMIT_PUBLIC, warmup_key=SecretStr(TEST_WARMUP_PRIVATE), replica_token=SecretStr(TEST_ROUTER_INFERENCE_TOKEN))
    calls: list[Permit] = []
    rejected: list[Permit] = []

    def generate(permit: Permit, profile: InferenceCatalogEntry, payload: JsonObject, audio: bytes) -> Response:
        assert profile == entry and not audio and payload["stream"]
        assert permit.generation == row.generation and permit.intent.company == actor.company_id
        if payload.get("response_format") and not rejected:
            rejected.append(permit)
            return Response(
                content=b'{"error":{"code":"context_length_exceeded"}}', status_code=422, media_type="application/json",
            )
        calls.append(permit)
        return DeviceStream(iter([
            b'data: {"id":"local","choices":[{"index":0,"delta":{"role":"assistant","content":"Hello"},"finish_reason":null}]}\n\n',
            b'data: {"id":"local","choices":[{"index":0,"delta":{},"finish_reason":"stop"}],'
            + b'"timings":{"predicted_n":1,"predicted_ms":12.5,"prompt_ms":73}}\n\n',
            b'data: {"id":"local","choices":[],"usage":{"prompt_tokens":4,"completion_tokens":1,"total_tokens":5}}\n\n',
            b'data: [DONE]\n\n',
        ]), lambda: None)

    monkeypatch.setattr(runtime, "execute", generate)
    replica = FastAPI()

    @replica.post("/v1/chat/completions")
    async def chat(request: Request) -> Response:
        return await execute("chat/completions", request, runtime)

    token = execution_bearer(user_id=actor.user_id, company_id=actor.company_id, unique_id=unique_id)
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": unique_id}
    body = {"model": "auto", "stream": False, "messages": [{"role": "user", "content": "Привет"}]}
    since = utcnow()
    assert await InferenceModel.set(row)
    try:
        records = await cache.available_records(llm)
        ranking = await cache.ranking({})
        [local] = [item for item in ranking.models if item.access.origin == "local"]
        assert local.catalog.model_id == entry.api_model_id
        assert local.access.context_length == 8192
        assert local.access.restrictions == []
        assert ranking.local == records[-1]
        [candidate] = llm_call_configs_for_provider_model(
            provider="inference", model_id=entry.api_model_id, settings=settings, local=ranking.local,
        )
        status_service = LLMRuntimeStatusService(platform_redis_client, cooldowns, llm, platform.server)
        try:
            await cooldowns.set_cooldown(candidate, 30)
            statuses, _ = await status_service.collect_free_pool_runtime_status(
                [("inference", entry.api_model_id, True)], local=ranking.local,
            )
            assert statuses["inference", entry.api_model_id].availability == LLMModelAvailability.COOLDOWN
        finally:
            _ = await platform_redis_client.delete(cooldown_redis_key(candidate))
        assert [r.id for r in records] == (["upstream"] if with_refusal else []) + [entry.api_model_id]
        async with runtime.serving(), serve_http(replica, unused_tcp_port_factory()) as origin, gateway(origin) as url:
            monkeypatch.setattr(platform.server, "router_service_url", url.removesuffix("/v1"))
            async def submit_local(tokens: int) -> int:
                assert row.generation
                step = ProxyTurn.for_request(
                    company_id=actor.company_id, user_id=actor.user_id, request_id=uuid4().hex,
                    scope=ProxyScope(kind="note_markdown", namespace="default", resource_id=unique_id),
                )
                packet, auth = step.authorize(
                    {"model": entry.api_model_id, "stream": True, "messages": [{"role": "user", "content": "question"}],
                     "stream_options": {"include_usage": True}, "max_tokens": tokens},
                    provider="inference", model=entry.api_model_id, source=PLATFORM_FREE_MODEL_SOURCE,
                    cost_origin="platform", connection=router_connection_id("inference", row.generation),
                    attempt=0, endpoint=LOCAL_CHAT_ENDPOINT,
                )
                async with httpx2.AsyncClient(trust_env=False) as http:
                    return (await http.post(url + "/chat/completions", headers=auth, content=packet)).status_code

            with production_llm_env():
                if native:
                    assert await submit_local(entry.max_tokens + 1) == 403
                    assert not await RouterOperation.objects.filter(company_id=actor.company_id).exists()
                response = await flows_client.post(LLM_CHAT_COMPLETIONS_PATH, headers=headers, json=body)
                assert response.status_code == 200, response.text
                assert response.json()["choices"][0]["message"]["content"] == "Hello"
                duplicate = await flows_client.post(LLM_CHAT_COMPLETIONS_PATH, headers=headers, json=body)
                assert duplicate.status_code == 409, duplicate.text
                if not with_refusal:
                    # The normal text-transform profile reserves more than an 8K model window.
                    turn = ProxyTurn.for_request(
                        company_id=actor.company_id, user_id=actor.user_id, request_id=uuid4().hex,
                        scope=ProxyScope(kind="note_markdown", namespace="default", resource_id=unique_id),
                    )
                    async with actor.context():
                        service = TextTransformService(LLMRuntime(factory))
                        assert await service.format_markdown_with_stats("Hello", turn=turn) == ("Hello", 1)
                        # A definite rejection from the loaded tokenizer can only authorize
                        # a smaller packet via a new signed admission. No billed generation is replayed.
                        client = factory.create(provider="linnex_llm", model_name="free")
                        source = "evidence " * 1400
                        job = DocumentRun("report", DocumentContract(), "Read", {}, "Read", source, {"type": "json_object"})
                        messages = normalize_messages([
                            {"role": "system", "content": "Read"}, {"role": "user", "content": source},
                        ])
                        _ = [e async for e in client.stream(
                            messages, flow_turn=turn.part(1), response_format={"type": "json_object"},
                            max_tokens=256, packet_factory=job.prepare, llm_context={"document_max_calls": 5},
                        )]
                        assert len(rejected) == 1 and job.plan and len(job.plan.packets) >= 2
                        assert "".join(source[p.start:p.end] for p in job.plan.packets) == source
                        assert job.policy and job.policy.document_max_calls == 4
                if native:
                    if not with_refusal:
                        # Three completions and the confirmed rejection used the four project slots.
                        assert await submit_local(32) == 429
                    before = await RouterOperation.objects.filter(company_id=actor.company_id).count()
                    assert row.generation
                    assert await InferenceModel.fail_placement(row.api_model_id, row.generation, "engine_stopped")
                    assert await submit_local(32) == 403
                    assert await RouterOperation.objects.filter(company_id=actor.company_id).count() == before
            async with httpx2.AsyncClient(trust_env=False) as probe:
                metrics = await probe.get(url.removesuffix("/v1") + "/metrics")
            assert metrics.status_code == 200
            samples = set(metrics.text.splitlines())
            for stage in ("queue", "ready", "stream"):
                assert f"router_inference_chat_{stage}_seconds_count {len(calls)}" in samples
            assert f"router_inference_chat_stream_tokens_total {len(calls)}" in samples
        assert sends == (["Bearer limited-pool-key"] if with_refusal else [])
        assert len(calls) == (1 if with_refusal else 3)
        receipts = await UsageRecord.list_unordered_since(actor.company_id, since)
        assert len(receipts) == len(calls)
        for usage in receipts:
            assert usage.cost == 0 and usage.metadata["tariff"] == {"source": "platform_free", "provider": "inference"}
        if not native:
            assert row.generation and await InferenceModel.fail_placement(row.api_model_id, row.generation, "engine_stopped")
        assert all(r.id != entry.api_model_id for r in await cache.available_records(llm))
        offline = await cache.ranking({})
        assert offline.local is None
        [unavailable] = [item for item in offline.models if item.access.origin == "local"]
        assert unavailable.access.restrictions == ["local_unavailable"]
    finally:
        _ = await row.delete()
