"""Flows → ranked Redis pool → signed Router request → one settlement."""

import asyncio
import json
import time
from contextlib import AsyncExitStack
from pathlib import Path

import httpx2
import pytest
from pydantic import SecretStr

from apps.flows.config import get_settings as flow_settings
from apps.flows.di import FlowsDi
from apps.flows.src.evaluation.lab_service import evaluation_step_id
from apps.flows.src.models.enums import NodeType
from apps.flows.src.models.node_config import NodeConfig, NodeLLMConfig
from apps.flows.src.models.tool_tag_group import ToolTagGroup
from apps.flows.src.runtime.effective_llm_config import resolve_effective_llm_config_for_node
from apps.flows.src.runtime.nodes import ReflectionNode, create_node
from apps.flows.src.services.tool_tag_group_service import ToolTagGroupService
from apps.frontend.di import FrontendDi
from apps.frontend.services.router_catalog import refresh_catalogs
from core.ai.company_settings import METADATA_KEY
from core.ai.free_pool import (
    PLATFORM_FREE_MODEL_SOURCE,
    PlatformFreeModelRecord,
    PlatformFreeModelsCache,
    serialize_platform_free_models,
)
from core.ai.llm_config import router_connection_id
from core.ai.platform_config import require_ai_platform
from core.ai.providers import (
    PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER,
    ZERO_PRICE_LLM_PROVIDER_SLUGS,
)
from core.ai.requirements import LLMSelection
from core.ai.router_access import RouterApplicationAccess
from core.ai.router_control import RouterControl
from core.ai.router_flow import ProxyScope, ProxyTurn
from core.ai.router_routes import FlowPoolGrant, RouterDeployment
from core.ai.runtime import LLMRuntime
from core.clients.llm.candidate_cooldown import CandidateCooldownStore
from core.clients.llm.client import LLMClient
from core.clients.llm.provider_runtime_status import LLMRuntimeStatusService
from core.clients.llm.runtime import LLMClientFactory
from core.clients.redis_client import RedisClient
from core.config import get_settings
from core.config.llm_openai_compat import llm_provider_block
from core.config.models import FreeProviderQuota, LLMConfig
from core.context import reset_context, set_context
from core.identity.system_bootstrap import build_system_admin_job_context
from core.models.billing_models import UsageRecord
from core.models.identity_models import Company
from core.models.router_operation import RouterOperation
from core.utils.time import utcnow
from scripts.testing.load_metrics import elapsed, timings
from scripts.testing.paths import RUN_DIR
from tests.fixtures.auth import seed_principal
from tests.fixtures.emulators import EmulatorServer
from tests.fixtures.financial import post_test_movement
from tests.fixtures.llm_runtime import (
    confirm_emulated_free,
    make_test_llm_models_service,
    production_llm_env,
)
from tests.fixtures.messages import text_message
from tests.fixtures.platform_redis_stores import FreeCatalog
from tests.fixtures.router_gateway import serve_router_control
from tests.fixtures.test_database_env import TEST_ROUTER_CONTROL_TOKEN
from tests.flows.durable_runtime_harness import ensure_workflow_started, run_node
from tests.flows.fixtures.llm_runner import make_llm_runner
from tests.flows.fixtures.reflection import reflection_node_config
from tests.flows.fixtures.state import workflow_state
from tests.flows.llm_proxy._helpers import (
    LLM_CHAT_COMPLETIONS_PATH,
    execution_bearer,
    office_editor_bearer,
)
from tests.router.client import Router, published_identity, running_router


async def _pool_factory(
    pool: FlowPoolGrant, provider: str, origin: str, platform_free_cache_key: str, free_catalog: FreeCatalog, frontend_di: FrontendDi,
    control: RouterControl, platform_redis_client: RedisClient, application_url: str, monkeypatch: pytest.MonkeyPatch,
) -> LLMClientFactory:
    deployment = RouterDeployment(service_token=SecretStr(TEST_ROUTER_CONTROL_TOKEN), network="test", flow_pools=[pool])
    assert deployment.projects_for(pool.company_id, pool.user_id) == []
    # Every catalog provider must work with only its own credentials.
    llm = LLMConfig.model_validate({provider: {"api_key": "free-key", "base_url": origin + "/v1"}})
    confirm_emulated_free(llm, provider)
    platform = require_ai_platform()
    monkeypatch.setattr(platform, "llm", llm)
    monkeypatch.setattr(platform.server, "router_service_url", application_url.removesuffix("/v1"))
    # The resolver and the admitting replica read the same isolated catalog.
    settings = get_settings()
    monkeypatch.setattr(settings, "llm", llm)
    monkeypatch.setattr(settings.proxy, "router", control.egress.policy)
    cache = PlatformFreeModelsCache(platform_redis_client, settings)
    free = PlatformFreeModelRecord(
        provider=provider, id="upstream", score=100, context_length=8192,
        supported_parameters=("tools", "structured_outputs"), input_modalities=("text",), output_modalities=("text",),
        free_reason="verified_zero_price" if provider in ZERO_PRICE_LLM_PROVIDER_SLUGS else "account_free_tier",
    )
    await free_catalog.seed(free)
    assert await platform_redis_client.set(platform_free_cache_key, serialize_platform_free_models([free]), ttl=120)
    access = RouterApplicationAccess(frontend_di.authz_service, control, deployment, llm, settings.proxy, cache)
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    return LLMClientFactory(
        CandidateCooldownStore(platform_redis_client), cache, llm, platform.server,
    )


@pytest.mark.parametrize("provider", PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER)
async def test_flow_auto_free_turn(
    di: FlowsDi, platform_free_cache_key: str, free_catalog: FreeCatalog, provider: str,
    frontend_di: FrontendDi, monkeypatch: pytest.MonkeyPatch, free_gateway: tuple[str, bool],
    router_control_url: Router, control: RouterControl, platform_redis_client: RedisClient, unique_id: str,
) -> None:
    application_url, direct = free_gateway
    origin, sends, _ = router_control_url
    record = await seed_principal(frontend_di, unique_id=unique_id)
    company = await Company.get(record.company_id)
    assert company
    if company.balance:
        company = await post_test_movement(record.company_id, -company.balance)
    assert company.balance == 0
    owner = record.user_id
    flow = "agent"
    pool = FlowPoolGrant(
        company_id=company.company_id, user_id=owner, flow_id=flow, project_id="support", egress="direct",
    )
    factory = await _pool_factory(
        pool, provider, origin, platform_free_cache_key, free_catalog, frontend_di, control, platform_redis_client,
        application_url, monkeypatch,
    )
    llm = require_ai_platform().llm
    step = NodeConfig(
        node_id="step", node_type=NodeType.LLM_NODE, name="Chat", llm=NodeLLMConfig(allow_model_selection=True),
    )
    # The session DI was constructed before the provider emulator. Build the
    # actual catalog reader with the same deployment as the admitting gateway.
    models = make_test_llm_models_service()
    async with record.context():
        selected = await resolve_effective_llm_config_for_node(
            step, LLMSelection(provider="linnex_llm", model="free"), llm_models_service=models,
        )
    assert selected.source == "user_selection"
    with production_llm_env():
        client = factory.create(
            provider=selected.config.provider, model_name=selected.config.model,
        )
    assert isinstance(client, LLMClient)
    state = workflow_state(flow_id=flow, user_id=owner, unique_id=unique_id)
    state.attach_durable_node_context(execution_branch_id=None, node_schedule_sequence=1, superstep_sequence=1)
    runner = make_llm_runner(di=di, node_config=step)
    messages = [text_message("Привет")]

    async def read(iteration: int):
        return [item async for item in runner.stream_turn(
            client, None, messages, None, state.context_id, state.task_id, None, state, iteration=iteration,
        )]

    async def await_reset() -> None:
        assert (await RouterOperation.free_pauses([provider]))[provider] == 1
        assert frontend_di.router_http.access is not None
        cache = frontend_di.router_http.access.free_models
        assert cache is not None
        assert not any(item.provider == provider for item in await cache.available_records(llm))
        async with asyncio.timeout(4):
            while await RouterOperation.free_pauses([provider]):
                await asyncio.sleep(0.1)

    since = utcnow()
    async with record.context():
        await ensure_workflow_started(di=di, state=state, flow_id=flow, branch_id=state.branch_id)
        # The admitting replica sees a different primary. Never redirect an
        # already selected turn to that key, including after a rotation.
        replica = llm.model_copy(deep=True)
        replica_block = llm_provider_block(replica, provider)
        assert replica_block is not None
        replica_block.api_key = "replacement"
        with monkeypatch.context() as patch:
            patch.setattr(frontend_di.router_http.access, "llm", replica)
            with pytest.raises(httpx2.HTTPStatusError) as revoked:
                _ = await read(8)
            assert revoked.value.response.status_code == 403
            assert not sends
            replica_block.api_keys = ["free-key"]
            confirm_emulated_free(replica, provider)
            replica.platform_free_pool.quotas[provider] = FreeProviderQuota(
                requests_per_minute=1000, requests_per_day=10000, project_requests_per_minute=1,
            )
            first = await read(1)
            with pytest.raises(httpx2.HTTPStatusError) as quota:
                _ = await read(2)
            denied = quota.value.response
            assert denied.status_code == 429
            assert denied.json()["error"]["code"] == "free_quota_exceeded"
            assert 0 < int(denied.headers["retry-after"]) <= 60
            assert "x-linnex-model-refused" not in denied.headers
        assert len(first) > 1
        assert await read(1) == [first[-1]]
        assert sends == ["Bearer free-key"]
        messages.append(text_message("Результат инструмента"))
        with pytest.raises(httpx2.HTTPStatusError) as conflict:
            _ = await read(1)
        assert conflict.value.response.status_code == 409
        assert len(await read(2)) > 1
        assert sends == ["Bearer free-key"] * 2
        config = llm_provider_block(llm, provider)
        assert config
        config.api_keys = ["free-key"]
        config.api_key = "limited-pool-key"
        confirm_emulated_free(llm, provider)
        with pytest.raises(httpx2.HTTPStatusError) as limited:
            _ = await read(3)
        assert limited.value.response.status_code == 429
        assert limited.value.response.headers["x-linnex-model-refused"] == "true"
        assert sends[2:] == ["Bearer limited-pool-key"]
        await await_reset()
        config.api_key = "free-key"
        confirm_emulated_free(llm, provider)
        assert len(await read(7)) > 1
        assert sends[3:] == ["Bearer free-key"]
        config.api_key = "veto-pool-key"
        confirm_emulated_free(llm, provider)
        with pytest.raises(httpx2.HTTPStatusError) as veto:
            _ = await read(6)
        assert veto.value.response.status_code == 429
        assert sends[4:] == ["Bearer veto-pool-key"]
        await await_reset()
        config.api_key = "uncertain-pool-key"
        confirm_emulated_free(llm, provider)
        with pytest.raises(httpx2.HTTPStatusError) as uncertain:
            _ = await read(4)
        assert uncertain.value.response.status_code >= 500
        assert sends[5:] == ["Bearer uncertain-pool-key"]
        assert await platform_redis_client.set(platform_free_cache_key, serialize_platform_free_models([]), ttl=120)
        with pytest.raises(RuntimeError, match="free-pool"):
            _ = await read(5)
        async with record.context():
            with pytest.raises(ValueError, match="catalog"):
                _ = await resolve_effective_llm_config_for_node(
                    step, LLMSelection(provider="linnex_llm", model="free"), llm_models_service=models,
                )
        assert len(sends) == 6
    usage = await UsageRecord.list_unordered_since(company.company_id, since)
    assert len(usage) == 3 and len({row.span_id for row in usage}) == 3
    assert all(row.cost == 0 and row.rule_id == "router:inference" for row in usage)
    assert all(row.metadata["tariff"] == {"source": "platform_free", "provider": provider} for row in usage)
    operations = await RouterOperation.objects.filter(company_id=company.company_id).all()
    assert len(operations) == 6
    assert all(bool((op.network_path or {}).get("settlement_digest")) == direct for op in operations)
    assert all(op.receipt and op.pending_receipt is None and op.held_rub == 0 for op in operations)
    current = await Company.get(company.company_id)
    assert current and current.balance == 0


async def test_reflection_structured_turn_replays_without_another_charge(
    di: FlowsDi, platform_free_cache_key: str, free_catalog: FreeCatalog, frontend_di: FrontendDi, monkeypatch: pytest.MonkeyPatch,
    application_url: str, router_control_url: Router, control: RouterControl, platform_redis_client: RedisClient,
    unique_id: str,
) -> None:
    origin, sends, _ = router_control_url
    record = await seed_principal(frontend_di, unique_id=unique_id)
    flow = "critic"
    pool = FlowPoolGrant(
        company_id=record.company_id, user_id=record.user_id, flow_id=flow, project_id="review", egress="direct",
    )
    factory = await _pool_factory(
        pool, PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER[0], origin, platform_free_cache_key, free_catalog,
        frontend_di, control, platform_redis_client, application_url, monkeypatch,
    )
    state, replay = (
        workflow_state(flow_id=flow, unique_id=unique_id, user_id=record.user_id, response="Check this response.")
        for _ in range(2)
    )
    since = utcnow()
    async with record.context() as ctx:
        assert ctx.active_company is not None
        monkeypatch.delitem(ctx.active_company.metadata, METADATA_KEY, raising=False)
        config = reflection_node_config()
        config["llm"] = {"provider": "linnex_llm", "model": "free"}
        node = await create_node(
            "critic", config, node_constructor=di.node_constructor, tool_registry=di.tool_registry,
            flow_factory=di.flow_factory,
        )
        assert isinstance(node, ReflectionNode)
        node.llm_runtime = LLMRuntime(factory)
        with production_llm_env():
            first = await run_node(di=di, node=node, state=state)
            assert first.validation and first.validation["approved"] is True
            history = first.reflection_history[0]
            replay.attach_durable_node_context(
                execution_branch_id=history.execution_branch_id,
                node_schedule_sequence=history.node_schedule_sequence, superstep_sequence=0,
            )
            second = await node.execute(replay)
        assert second.validation == first.validation
    assert sends == ["Bearer free-key"]
    usage = await UsageRecord.list_unordered_since(record.company_id, since)
    assert len(usage) == 1 and usage[0].cost == 0 and usage[0].rule_id == "router:inference"


async def test_probe_requires_matching_free_model_and_grant(
    platform_free_cache_key: str, free_catalog: FreeCatalog, frontend_di: FrontendDi, monkeypatch: pytest.MonkeyPatch,
    application_url: str, router_control_url: Router, control: RouterControl, platform_redis_client: RedisClient,
    unique_id: str,
) -> None:
    origin, sends, _ = router_control_url
    ctx = await build_system_admin_job_context(trace_id=unique_id, session_id=unique_id)
    assert ctx.active_company is not None
    pool = FlowPoolGrant(
        company_id=ctx.active_company.company_id, user_id=ctx.user.user_id, project_id="probes", egress="direct",
        proxy_scope=ProxyScope(kind="provider_probe", namespace=ctx.active_namespace, resource_id="groq"),
    )
    _ = await _pool_factory(
        pool, "groq", origin, platform_free_cache_key, free_catalog, frontend_di, control, platform_redis_client,
        application_url, monkeypatch,
    )
    platform = require_ai_platform()
    assert platform.llm.groq is not None
    health_key = f"llm:platform:provider_health:test:{unique_id}"
    monkeypatch.setattr("core.clients.llm.provider_runtime_status.PROVIDER_HEALTH_REDIS_KEY", health_key)
    service = LLMRuntimeStatusService(
        platform_redis_client, CandidateCooldownStore(platform_redis_client), platform.llm, platform.server,
    )
    token = set_context(ctx)
    try:
        with production_llm_env():
            for model, allowed in (("upstream", True), ("outside-pool", False)):
                platform.llm.groq.smoke_model = model
                snapshot, = await service.probe_providers(
                    company_id=pool.company_id, user_id=ctx.user.user_id, namespace=ctx.active_namespace,
                    request_id=f"{unique_id}-{model}",
                )
                assert snapshot.ok is allowed, snapshot
                assert sends == ["Bearer free-key"]
            platform.llm.groq.smoke_model = "upstream"
            denied, = await service.probe_providers(
                company_id=pool.company_id, user_id=ctx.user.user_id, namespace="another", request_id=unique_id,
            )
            assert not denied.ok and denied.error_class == "probe_denied" and sends == ["Bearer free-key"]
    finally:
        reset_context(token)
        _ = await platform_redis_client.delete(health_key)


async def test_tool_catalog_signed_delivery_and_skip(
    platform_free_cache_key: str, free_catalog: FreeCatalog, frontend_di: FrontendDi, monkeypatch: pytest.MonkeyPatch,
    application_url: str, router_control_url: Router, control: RouterControl, platform_redis_client: RedisClient,
    unique_id: str,
) -> None:
    origin, sends, _ = router_control_url
    ctx = await build_system_admin_job_context(trace_id=unique_id, session_id=unique_id)
    assert ctx.active_company is not None
    monkeypatch.delitem(ctx.active_company.metadata, METADATA_KEY, raising=False)
    pool = FlowPoolGrant(
        company_id=ctx.active_company.company_id, user_id=ctx.user.user_id, project_id=f"tools-{unique_id}", egress="direct",
        proxy_scope=ProxyScope(kind="tool_catalog", namespace=ctx.active_namespace, resource_id="tool_tag_groups"),
    )
    factory = await _pool_factory(
        pool, PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER[0], origin, platform_free_cache_key, free_catalog,
        frontend_di, control, platform_redis_client, application_url, monkeypatch,
    )
    service = ToolTagGroupService(LLMRuntime(factory))
    tag = f"catalog_{unique_id}"
    monkeypatch.setattr(service, "_collect_builtin_tools_by_tag", lambda: {tag: [("calculator", "Math expressions")]})
    since = utcnow()
    token = set_context(ctx)
    try:
        with production_llm_env():
            assert (await service.describe_all_platform_tags(job_id=unique_id)).tags_updated == 1
            assert (await service.describe_all_platform_tags(job_id=unique_id)).tags_skipped == 1
        row = await ToolTagGroup.get(tag)
        assert row and row.description_ru == "Формулы" and row.description_en == "Formulas"
        assert sends == ["Bearer free-key"]
        # The system company also records background embeddings from parallel workers.
        usage = [
            row for row in await UsageRecord.list_unordered_since(pool.company_id, since)
            if row.metadata.get("project_id") == pool.project_id
        ]
        assert len(usage) == 1 and usage[0].cost == 0 and usage[0].rule_id == "router:inference"
    finally:
        reset_context(token)
        _ = await ToolTagGroup.delete_by_id(tag)


def test_evaluation_step_identity_is_scoped_to_the_run_and_position() -> None:
    inputs = [
        ("run", "case", 0, 0, None), ("run", "case", 0, 0, 0), ("run", "case", 0, 0, 1),
        ("run", "case", 0, 1, None), ("run", "case", 1, 0, None), ("run", "other", 0, 0, None),
        ("new", "case", 0, 0, None),
    ]
    assert len({evaluation_step_id(*values) for values in inputs}) == len(inputs)


async def test_evaluation_signed_once_for_the_selected_flow(
    di: FlowsDi, platform_free_cache_key: str, free_catalog: FreeCatalog, frontend_di: FrontendDi, monkeypatch: pytest.MonkeyPatch,
    application_url: str, router_control_url: Router, control: RouterControl, platform_redis_client: RedisClient,
    unique_id: str,
) -> None:
    origin, sends, _ = router_control_url
    record = await seed_principal(frontend_di, unique_id=unique_id, platform_llm=True)
    state = workflow_state(flow_id="lab", user_id=record.user_id, unique_id=unique_id)
    other = workflow_state(flow_id="other", user_id=record.user_id, unique_id=unique_id)
    node = NodeConfig(node_id="judge", node_type=NodeType.LLM_NODE, name="Judge")
    service = di.evaluation_lab_service
    since = utcnow()
    async with record.context() as ctx:
        assert ctx.active_company is not None
        assert METADATA_KEY not in ctx.active_company.metadata
        pool = FlowPoolGrant(
            company_id=record.company_id, user_id=record.user_id, project_id="evaluation", egress="direct",
            proxy_scope=ProxyScope(kind="evaluation", namespace=ctx.active_namespace, resource_id=state.session_flow_id),
        )
        factory = await _pool_factory(
            pool, PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_ORDER[0], origin, platform_free_cache_key, free_catalog,
            frontend_di, control, platform_redis_client, application_url, monkeypatch,
        )
        monkeypatch.setattr(service, "_llm_runtime", LLMRuntime(factory))
        with production_llm_env():
            result = await service._invoke_evaluation_llm(
                messages=[{"role": "user", "content": "judge"}],
                task_id=evaluation_step_id(unique_id, "case", 0, 0), state=state, node_config=node,
            )
            assert result.content == "ok"
            assert (result.usage.input_tokens, result.usage.output_tokens) == (100, 5)
            for target, task_id, status in (
                (state, evaluation_step_id(unique_id, "case", 0, 0), 409),
                (other, evaluation_step_id(unique_id, "case", 0, 1), 403),
            ):
                with pytest.raises(httpx2.HTTPStatusError) as rejected:
                    _ = await service._invoke_evaluation_llm(
                        messages=[{"role": "user", "content": "judge"}], task_id=task_id, state=target, node_config=node,
                    )
                assert rejected.value.response.status_code == status
    assert sends == ["Bearer free-key"]
    usage = await UsageRecord.list_unordered_since(record.company_id, since)
    assert len(usage) == 1 and usage[0].cost == 0 and usage[0].rule_id == "router:inference"


@pytest.mark.parametrize("office", [False, True])
@pytest.mark.parametrize("stream", [False, True])
async def test_proxy_auto_via_router(
    office: bool, stream: bool, flows_client: httpx2.AsyncClient, di: FlowsDi, platform_free_cache_key: str, free_catalog: FreeCatalog,
    frontend_di: FrontendDi, monkeypatch: pytest.MonkeyPatch, application_url: str,
    router_control_url: Router, control: RouterControl, platform_redis_client: RedisClient, unique_id: str,
) -> None:
    origin, sends, _ = router_control_url
    actor = await seed_principal(frontend_di, unique_id=unique_id)
    company_id = actor.company_id
    if office:
        token = office_editor_bearer(auth_token=actor.token)
        scope = ProxyScope(kind="office_editor", namespace="docs", resource_id="file_contract")
    else:
        token = execution_bearer(user_id=actor.user_id, company_id=company_id, unique_id=unique_id)
        scope = ProxyScope(kind="execution", namespace="default", resource_id=f"flow_guest_llm_{unique_id}")
    pool = FlowPoolGrant(company_id=company_id, user_id=actor.user_id, proxy_scope=scope, project_id="guest", egress="direct")
    factory = await _pool_factory(
        pool, "groq", origin, platform_free_cache_key, free_catalog, frontend_di, control, platform_redis_client,
        application_url, monkeypatch,
    )
    monkeypatch.setattr(di.llm_runtime, "_client_factory", factory)
    monkeypatch.setattr(flow_settings(), "llm_proxy_use_mock_auto", False)
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": unique_id}
    body = {"model": "auto", "stream": stream, "messages": [{"role": "user", "content": "Hello"}]}
    since = utcnow()
    with production_llm_env():
        response = await flows_client.post(LLM_CHAT_COMPLETIONS_PATH, headers=headers, json=body)
        assert response.status_code == 200, response.text
        assert ("[DONE]" in response.text if stream else response.json()["choices"][0]["message"]["content"])
        duplicate = await flows_client.post(LLM_CHAT_COMPLETIONS_PATH, headers=headers, json=body)
        assert duplicate.status_code == (200 if stream else 409), duplicate.text
        assert "operation_already_admitted" in duplicate.text and "[DONE]" not in duplicate.text
        invalid = await flows_client.post(
            LLM_CHAT_COMPLETIONS_PATH, headers={**headers, "Idempotency-Key": "two,keys"}, json=body,
        )
        assert invalid.status_code == 400
    assert sends == ["Bearer free-key"]
    row, = await UsageRecord.list_unordered_since(company_id, since)
    assert row.rule_id == "router:inference" and row.cost == 0
    assert row.metadata["tariff"] == {"source": "platform_free", "provider": "groq"}

    # A tool delta without a terminal event cannot be reported as a success or replayed.
    with production_llm_env():
        interrupted = await flows_client.post(
            LLM_CHAT_COMPLETIONS_PATH, headers={**headers, "Idempotency-Key": unique_id + "-interrupt"},
            json={**body, "messages": [{"role": "user", "content": "partial-tool"}]},
        )
    assert interrupted.status_code == (200 if stream else 502), interrupted.text
    assert "outcome_unknown" in interrupted.text and "[DONE]" not in interrupted.text
    assert sends == ["Bearer free-key", "Bearer free-key"]


@pytest.mark.parametrize(("replicas", "published"), [(1, False), (3, False), (3, True)])
async def test_free_replica_load(
    router_binary_sha256: str, published: bool, receipt_dsn: str, publication_release: str,
    replicas: int, platform_free_cache_key: str, free_catalog: FreeCatalog, frontend_di: FrontendDi,
    monkeypatch: pytest.MonkeyPatch, application_url: str, router_control_url: Router, control: RouterControl,
    platform_redis_client: RedisClient, unique_id: str, router_executable: Path, emulator_server: EmulatorServer,
) -> None:
    """Independent gateways share one transactional project quota in the Billing ledger."""
    origin, sends, _ = router_control_url
    actor = await seed_principal(frontend_di, unique_id=unique_id)
    scope = ProxyScope(kind="office_editor", namespace="docs", resource_id="replica-load")
    grant = FlowPoolGrant(
        company_id=actor.company_id, user_id=actor.user_id, proxy_scope=scope, project_id="load", egress="direct",
    )
    provider = "requesty"
    count, limit, concurrency = 96, 48, 8
    factory = await _pool_factory(
        grant, provider, origin, platform_free_cache_key, free_catalog, frontend_di, control, platform_redis_client,
        application_url, monkeypatch,
    )
    factory.llm.platform_free_pool.quotas[provider] = FreeProviderQuota(
        requests_per_minute=1000, requests_per_day=10000, project_requests_per_minute=limit,
    )
    settings = get_settings()
    access = frontend_di.router_http.access
    assert access is not None
    urls: list[str] = []
    since = utcnow()
    async with AsyncExitStack() as stack:
        if published:
            env, access.publisher = published_identity(publication_release)
            access.catalog_revision = publication_release
            assert await refresh_catalogs(access) == 1
            for _ in range(replicas):
                url, _process = await stack.enter_async_context(running_router(
                    router_executable, None, identity=env, receipt_dsn=receipt_dsn, isolate_to=origin,
                ))
                urls.append(url)
        else:
            urls.append(application_url)
        for _ in range(replicas - len(urls)):
            redis = RedisClient(settings.database.redis_url)
            _ = stack.push_async_callback(redis.close)
            replica = RouterApplicationAccess(
                frontend_di.authz_service, control, access.deployment, factory.llm, settings.proxy,
                PlatformFreeModelsCache(redis, settings),
            )
            urls.append(await stack.enter_async_context(serve_router_control(router_executable, emulator_server, replica)))
        assert len(set(urls)) == replicas
        client = await stack.enter_async_context(httpx2.AsyncClient(trust_env=False, timeout=15))
        slots = asyncio.Semaphore(concurrency)

        async def submit(i: int, url: str) -> tuple[int, float, float]:
            queued = time.monotonic()
            async with slots:
                start = time.monotonic()
                turn = ProxyTurn.for_request(
                    company_id=actor.company_id, user_id=actor.user_id, scope=scope, request_id=f"{unique_id}-{i}",
                )
                body, headers = turn.authorize(
                    {"model": "upstream", "messages": [{"role": "user", "content": "test"}], "stream": True},
                    model="upstream", provider=provider, source=PLATFORM_FREE_MODEL_SOURCE, cost_origin="platform",
                    connection=router_connection_id(provider, "free-key"), attempt=0, endpoint=origin + "/v1",
                )
                response = await client.post(url + "/chat/completions", headers=headers, content=body)
                status = response.status_code
                if status == 200:
                    assert response.text.count("data: [DONE]") == 1
                elif status == 429:
                    assert response.json()["error"]["code"] == "free_quota_exceeded"
                    assert 0 < int(response.headers["retry-after"]) <= 86400
                    assert "x-linnex-model-refused" not in response.headers
                elif status == 409:
                    assert response.json()["error"]["code"] == "operation_already_admitted"
                else:
                    pytest.fail(f"unexpected Router status {status}")
                return status, elapsed(start), elapsed(queued)

        started = time.monotonic()
        async with asyncio.timeout(45):
            results = await asyncio.gather(*(submit(i, urls[i % replicas]) for i in range(count)))
        duration = elapsed(started)
        accepted = [i for i, (status, _, _) in enumerate(results) if status == 200]
        assert len(accepted) == limit
        assert sum(status == 429 for status, _, _ in results) == count - limit
        assert {i % replicas for i in accepted} == set(range(replicas))
        first = accepted[0]
        assert (await submit(first, urls[(first + 1) % replicas]))[0] == 409
        assert sends == ["Bearer free-key"] * limit
        rows = await UsageRecord.list_unordered_since(actor.company_id, since)
        assert len(rows) == len({row.span_id for row in rows}) == limit
        for row in rows:
            assert row.cost == 0
            assert row.metadata["tariff"] == {"source": "platform_free", "provider": provider}
        report = {
            "router_binary_sha256": router_binary_sha256,
            "replicas": replicas, "concurrency": concurrency, "attempts": count, "admitted": len(rows),
            "rejected": count - limit, "provider_calls": len(sends), "duration_ms": duration,
            "requests_per_second": round(count * 1000 / duration, 2),
            "latency_ms": {str(code): timings([ms for status, ms, _ in results if status == code]) for code in (200, 429)},
            "total_ms": timings([ms for _, _, ms in results]),
        }
        _ = (RUN_DIR / f"router-free-load-{replicas}.json").write_text(json.dumps(report, indent=2))
