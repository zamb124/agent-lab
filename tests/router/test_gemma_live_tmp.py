"""Authenticated Auto → Rust Router → private Inference, without provider keys or a paid grant."""

import os
from collections.abc import Callable
from pathlib import Path
from uuid import uuid4

import httpx2
import pytest
from fastapi import FastAPI, Request, Response
from pydantic import SecretStr

from apps.flows.config import get_settings as flow_settings
from apps.flows.di import FlowsDi
from apps.frontend.di import FrontendDi
from apps.inference.http import execute
from apps.inference.runtime import Runtime
from apps.inference.scheduler import DeviceStream
from core.ai.free_pool import PlatformFreeModelRecord, PlatformFreeModelsCache, serialize_platform_free_models
from core.ai.inference_contracts import Permit
from core.ai.platform_config import require_ai_platform
from core.ai.router_access import RouterApplicationAccess
from core.ai.router_control import RouterControl
from core.ai.router_flow import ProxyScope
from core.ai.router_routes import FlowPoolGrant, RouterDeployment
from core.clients.llm.candidate_cooldown import CandidateCooldownStore
from core.clients.llm.runtime import LLMClientFactory
from core.clients.redis_client import RedisClient
from core.config import get_settings
from core.config.models import InferenceChatModelEntry, InferenceInfraConfig, LLMConfig
from core.models.billing_models import UsageRecord
from core.models.inference_model import InferenceCatalogEntry, InferenceModel, inference_entry_params
from core.types import JsonObject
from core.utils.time import utcnow
from tests.fixtures.auth import seed_principal
from tests.fixtures.emulators import EmulatorServer, serve_http
from tests.fixtures.llm_runtime import confirm_emulated_free, production_llm_env
from tests.fixtures.platform_redis_stores import FreeCatalog
from tests.fixtures.router_gateway import serve_router_control
from tests.fixtures.test_database_env import TEST_ROUTER_CONTROL_TOKEN, TEST_ROUTER_INFERENCE_TOKEN
from tests.flows.llm_proxy._helpers import LLM_CHAT_COMPLETIONS_PATH, execution_bearer
from tests.router.client import Router


@pytest.mark.skipif(not os.environ.get("LAB"), reason="Requires the local Gemma lab and its recorded requests")
@pytest.mark.timeout(350)
@pytest.mark.parametrize("with_refusal", [False])
async def test_local_auto(
    with_refusal: bool, router_control_url: Router, free_catalog: FreeCatalog, platform_free_cache_key: str,
    di: FlowsDi, flows_client: httpx2.AsyncClient, frontend_di: FrontendDi, control: RouterControl,
    platform_redis_client: RedisClient, unique_id: str, monkeypatch: pytest.MonkeyPatch,
    router_executable: Path, emulator_server: EmulatorServer, unused_tcp_port_factory: Callable[[], int],
) -> None:
    actor = await seed_principal(frontend_di, unique_id=unique_id, platform_llm=True)
    from apps.inference.chat import LocalChatEngine
    from core.ai.router_flow import ProxyTurn
    from core.ai.runtime import LLMRuntime
    from core.text_transforms.service import TextTransformService
    from apps.flows.src.runtime.runners.llm_runner import parse_structured_output
    import yaml, json
    d=Path(os.environ["LAB"])
    entry=InferenceChatModelEntry.model_validate(yaml.safe_load(open("deploy/helm/agent-lab/values-prod.yaml"))["inference"]["chatModels"][0])
    class Live(LocalChatEngine):
        @property
        def alive(self):return True
    engine = Live.__new__(Live)
    engine.entry=entry
    engine.client=httpx2.Client(transport=httpx2.HTTPTransport(uds=(d/"socket").read_text()),base_url="http://localhost",timeout=180,trust_env=False)
    row = InferenceModel(
        model_id=uuid4().hex, kind="chat", api_model_id=entry.api_model_id, hf_model_id=entry.hf_model_id,
        params=inference_entry_params(entry), artifact_revision=entry.revision, artifact_digest=entry.sha256,
        generation=uuid4().hex, status="ready", ready_until=InferenceModel.deadline(),
    )
    external, sends, _ = router_control_url
    grants: list[FlowPoolGrant] = []
    llm = LLMConfig()
    if with_refusal:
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
    settings = get_settings()
    platform = require_ai_platform()
    monkeypatch.setattr(platform, "llm", llm)
    monkeypatch.setattr(settings, "llm", llm)
    monkeypatch.setattr(settings.proxy, "router", control.egress.policy)
    cache = PlatformFreeModelsCache(platform_redis_client, settings)
    factory = LLMClientFactory(CandidateCooldownStore(platform_redis_client), cache, llm, platform.server)
    monkeypatch.setattr(di.llm_runtime, "_client_factory", factory)
    monkeypatch.setattr(flow_settings(), "llm_proxy_use_mock_auto", False)
    deployment = RouterDeployment(
        service_token=SecretStr(TEST_ROUTER_CONTROL_TOKEN), network="test", inference_project="inference", flow_pools=grants,
    )
    access = RouterApplicationAccess(frontend_di.authz_service, control, deployment, llm, settings.proxy, cache)
    runtime = Runtime(InferenceInfraConfig(accelerator="cpu"), replica_token=SecretStr(TEST_ROUTER_INFERENCE_TOKEN))
    calls: list[Permit] = []

    def generate(permit: Permit, profile: InferenceCatalogEntry, payload: JsonObject, audio: bytes) -> Response:
        assert profile == entry and not audio and payload["stream"]
        assert permit.generation == row.generation and permit.intent.company == actor.company_id
        calls.append(permit)
        print('PAYLOAD',list(payload.keys()),payload.get('max_tokens'),flush=True)
        (d/f"live-body-{len(calls)}.json").write_text(json.dumps(payload,ensure_ascii=False))
        return engine.complete(payload)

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
        assert [r.id for r in records] == (["upstream"] if with_refusal else []) + [entry.api_model_id]
        async with runtime.serving(), serve_http(replica, unused_tcp_port_factory()) as origin, serve_router_control(
            router_executable, emulator_server, access, replica=origin,
        ) as url:
            monkeypatch.setattr(platform.server, "router_service_url", url.removesuffix("/v1"))
            with production_llm_env():
                async with actor.context():
                    scope=ProxyScope(kind="note_markdown",namespace="default", resource_id="notes")
                    def turn(): return ProxyTurn.for_request(company_id=actor.company_id,user_id=actor.user_id,scope=scope,request_id=uuid4().hex)
                    service=TextTransformService(LLMRuntime(factory))
                    plain=json.load(open(d/"markdown.json"))["body"]["messages"][-1]["content"].split("following text to Markdown:")[-1].strip()
                    md,n=await service.format_markdown_with_stats(plain,turn=turn())
                    print("MARKDOWN",n,md,flush=True)
                    assert all(x in md for x in ["Анна Орлова","Маяк","82 500","25 марта","https://example.org/docs/17","А-17"])
                    out=await service.summarize(plain,turn=turn())
                    print("SUMMARY",out,flush=True)
                    assert "Маяк" in out
                    from core.ai.runtime import require_llm_model
                    from core.ai.providers import AICapability
                    from core.clients.llm.context_layer import openai_messages_to_a2a_messages
                    from a2a.types import TaskArtifactUpdateEvent
                    tool_out = await service.summarize_structured(plain,turn=turn(),schema={"type":"object","properties":{"name":{"type":"string"},"budget":{"type":"number"}},"required":["name","budget"],"additionalProperties":False}, instruction="name = project name, budget in rubles.")
                    print("TOOL",tool_out,flush=True)
                    assert tool_out["budget"] == 82500
                    for fixture in ("analyze_normal","analyze_known"):
                        await InferenceModel.renew([row.generation])
                        data=json.load(open(d/(fixture+".json")))["body"]
                        text=[]
                        llm=LLMRuntime(factory).client_from_ai_model(require_llm_model(AICapability.LLM_CHAT),temperature=0.1)
                        async for event in llm.stream(messages=openai_messages_to_a2a_messages(data["messages"]),flow_turn=turn(),response_format=data["response_format"],llm_context={"profile":"compact","budget":"medium"}):
                            if isinstance(event,TaskArtifactUpdateEvent) and event.artifact and event.artifact.name != "reasoning":
                                text.extend(part.text for part in event.artifact.parts if part.text)
                        result=parse_structured_output("".join(text),data["response_format"]["json_schema"]["schema"])
                        print("CONTEXT",fixture,[(x["entity_type"],x["name"]) for x in result["entities"]],flush=True)
                        assert {"Маяк","Север"} <= {x["name"] for x in result["entities"]}
                        assert result["relationships"]
                        (d/("context-"+fixture+".json")).write_text(json.dumps(result,ensure_ascii=False,indent=2))
                for fixture in ("summarize","deduplicate"):
                    await InferenceModel.renew([row.generation])
                    data=json.load(open(d/(fixture+".json")))["body"]
                    headers["Idempotency-Key"]=uuid4().hex
                    body.update(messages=data["messages"],response_format=data["response_format"],temperature=0.1)
                    response = await flows_client.post(LLM_CHAT_COMPLETIONS_PATH, headers=headers, json=body,timeout=170)
                    assert response.status_code == 200,response.text[:500]
                    msg=response.json()["choices"][0]["message"]["content"]
                    result=parse_structured_output(msg,data["response_format"]["json_schema"]["schema"])
                    print("VALID",fixture, str(result)[:170],flush=True)
                    (d/("live-"+fixture+".json")).write_text(json.dumps(result,ensure_ascii=False,indent=2))
                    if fixture.startswith("analyze"):
                        assert {"Анна Орлова","Маяк","Север"} <= {x["name"] for x in result["entities"]} | ({"Анна Орлова"} if fixture.endswith("known") else set())
                        assert result["relationships"]
        usage = await UsageRecord.list_unordered_since(actor.company_id, since)
        assert usage and all(x.cost == 0 for x in usage)
    finally:
        engine.client.close()
        _ = await row.delete()
