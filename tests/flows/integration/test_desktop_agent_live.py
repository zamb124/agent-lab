"""QA06. Проверка агента на вымышленных документах через реальные модели.

Отдельный процесс pytest без xdist. LINNEX_DESKTOP_LIVE_PROVIDERS=groq,google
выбирает настроенных провайдеров. Ответ проверяется по фактам, без модели-судьи.
"""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import cast

import pytest
import pytest_asyncio

from apps.crm.di import CrmDi
from apps.flows.di import FlowsDi
from apps.flows.realtime.operations import op_flows_create
from apps.flows.src.models.enums import NodeType
from apps.flows.src.models.flow_api import FlowCreateRequest
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.models.node_config import NodeConfig, NodeLLMConfig
from apps.flows.src.runtime.effective_llm_config import resolve_effective_llm_config_for_node
from apps.flows.src.runtime.flow import Flow
from apps.flows.src.runtime.nodes import LlmNode
from apps.flows.src.services.flows_loader import FlowsLoader, load_tools_to_db
from apps.flows.src.streaming import InMemoryEmitter
from core.ai.models.model_record import AIModelRecord
from core.ai.providers import AICapability
from core.ai.requirements import LLMSelection
from core.context import require_context
from core.types import JsonObject
from tests.core.clients.live_llm_provider_helpers import (
    configured_smoke_model,
    disable_testing_mode,
    provider_api_key_configured,
)
from tests.fixtures.auth import ensure_test_company_member
from tests.flows.agent_skills_harness import (
    company_scope,
    make_skill_state,
    prepare_lara_runtime,
    tool_json,
)
from tests.flows.durable_runtime_harness import ensure_workflow_started, run_flow
from tests.flows.fixtures.editor_nodes import editor_scenario

pytestmark = [
    pytest.mark.network,
    pytest.mark.no_test_doubles,
    pytest.mark.no_service_client_patch,
    pytest.mark.real_taskiq,
    pytest.mark.timeout(120),
]

_PROVIDERS = tuple(
    name.strip() for name in os.getenv("LINNEX_DESKTOP_LIVE_PROVIDERS", "").split(",") if name.strip()
)


@pytest_asyncio.fixture
async def live_model(provider: str, source: str) -> AsyncIterator[LLMSelection]:
    assert provider_api_key_configured(provider), f"Не настроен провайдер {provider}"
    model = configured_smoke_model(provider)
    assert model and not model.startswith("mock-")
    selection = LLMSelection(provider=provider, model=model)
    if source == "agent" or await AIModelRecord.by_provider_and_model_id(provider, model) is not None:
        yield selection
        return
    # Only populate the isolated test catalog when the provider has not been synced.
    entry = AIModelRecord(provider=provider, model_id=model, capabilities=(AICapability.LLM_CHAT,))
    _ = await AIModelRecord.set(entry)
    try:
        yield selection
    finally:
        _ = await AIModelRecord.objects.filter(ai_model_id=entry.ai_model_id).delete()


@pytest.mark.parametrize("provider", _PROVIDERS)
@pytest.mark.parametrize("source", ["agent", "chat"])
@pytest.mark.parametrize(
    ("request_text", "facts"),
    [
        pytest.param(
            "Договор — доставить до 14.11.2026, цена 7400 рублей. Дополнение — изменить дату "
            + "доставки на 21.11.2026. Отделу доставки нужен ответ до 05.11.2026. "
            + "Составь короткое письмо в отдел доставки. Назови прежний и новый сроки, стоимость "
            + "и попроси подтвердить доставку до указанного срока ответа. Ничего не отправляй.",
            ("14.11.2026", "21.11.2026", "05.11.2026", "7400", "подтверд"),
            id="delivery-letter",
        ),
        pytest.param(
            "Встреча 16.12.2026. Вера проверит зал, Илья закажет воду, Олег пригласит гостей. "
            + "Подготовь план на эту дату. Напиши дату и по одной строке на каждого с именем и задачей.",
            ("16.12.2026", "вера", "зал", "илья", "вод", "олег", "гост"),
            id="meeting-plan",
        ),
        pytest.param(
            "Счёт за аренду на 8700 рублей. Получатель ООО Маяк. "
            + "Каков срок оплаты? Если он не указан, ответь только словами «Срок не указан».",
            ("срокнеуказан",),
            id="unknown-payment-date",
        ),
    ],
)
async def test_agent_everyday_tasks_live(
    di: FlowsDi, unique_id: str, source: str, live_model: LLMSelection, request_text: str, facts: tuple[str, ...],
) -> None:
    provider, model = live_model.provider, live_model.model
    company_id = f"live-{unique_id}"
    await ensure_test_company_member(
        company_id=company_id, company_name="Тест", user_id=f"user_{unique_id}", roles=["owner", "admin"],
    )
    async with company_scope(company_id, unique_id, di):
        state = make_skill_state(flow_id="everyday", unique_id=unique_id, content=request_text)
        state.llm_selection = live_model if source == "chat" else None
        config = NodeConfig(
            node_id="writer",
            node_type=NodeType.LLM_NODE,
            name="Помощник",
            description="",
            prompt="Отвечай по-русски. Даты в формате ДД.ММ.ГГГГ, суммы цифрами. Не придумывай данные.",
            tools=[],
            llm=(
                NodeLLMConfig(allow_model_selection=True) if source == "chat"
                else NodeLLMConfig(provider=provider, model=model)
            ),
        )
        route = await resolve_effective_llm_config_for_node(
            config, state.llm_selection, llm_models_service=di.llm_models_service,
        )
        assert route.source == ("user_selection" if source == "chat" else "flow_explicit_primary")
        assert (route.config.provider, route.config.model) == (provider, model)
        await ensure_workflow_started(
            di=di, state=state, flow_id=state.session_flow_id, branch_id=state.branch_id,
        )
        with disable_testing_mode():
            node = di.node_constructor.build(
                LlmNode, config.node_id, cast(JsonObject, config.model_dump(mode="json")),
                tool_registry=di.tool_registry, flow_factory=di.flow_factory,
            )
            assert isinstance(node, LlmNode)
            runner = await node.get_runner(state)
            async for _ in runner.run({"content": request_text}, state, InMemoryEmitter(state)):
                pass
        assert state.response
        answer = "".join(state.response.casefold().split())
        for fact in facts:
            assert fact in answer, f"{provider}/{model} потерял факт {fact!r} в ответе {state.response!r}"


@pytest_asyncio.fixture
async def live_editor(di: FlowsDi, crm_di: CrmDi, unique_id: str) -> AsyncIterator[None]:
    company_id = f"live-{unique_id}"
    await ensure_test_company_member(
        company_id=company_id, company_name="Тест", user_id=f"user_{unique_id}", roles=["owner", "admin"],
    )
    async with company_scope(company_id, unique_id, di):
        _ = await crm_di.company_init_service.initialize_company(company_id)
        _ = await load_tools_to_db(flow_access_service=di.flow_access_service, company_id=company_id)
        _ = await prepare_lara_runtime(di, company_id)
        yield


@pytest.mark.parametrize("provider", _PROVIDERS)
@pytest.mark.timeout(260)
@pytest.mark.parametrize("source", ["chat"])
async def test_lara_edits_report_live(
    di: FlowsDi, live_editor: None, unique_id: str, live_model: LLMSelection,
) -> None:
    """Изменение имени шага по свободному запросу должно остановиться до одобрения."""
    root = Path(__file__).resolve().parents[3] / "apps" / "flows"
    loader = FlowsLoader(
        bundles_dir=root / "bundles", registry_path=root / "registry.yaml",
        flow_access_service=di.flow_access_service, agent_memory_provisioner=di.agent_memory_provisioner,
    )
    target = await loader.reload_flow_bundle("director_report", target_flow_id="weekly_report")
    original = await FlowConfig.current_for_flow(target)
    assert original is not None
    flow = await di.flow_factory.get_flow("lara", branch_id="flows", tool_registry=di.tool_registry)
    assert isinstance(flow, Flow)
    state = make_skill_state(
        flow_id="lara", unique_id=unique_id,
        content=(
            "В открытом агенте Flows через инструменты редактора переименуй выделенный шаг "
            "в «Продажи за неделю». Покажи карточку изменения для подтверждения. Код оставь как есть."
        ),
    )
    state.branch_id = "flows"
    state.llm_selection = live_model
    state.variables = {
        "interface_language_code": "ru", "interface_language_name": "русском",
        "screen": "flow_editor", "selection_source": "canvas", "flow_id": target,
        "target_branch_id": "base", "api_branch_id": "default", "assistant_branch_id": "flows", "node_id": "weekly_sales",
        "node_type": "code", "branch_node_count": 1, "editor_dirty": False,
    }
    main = flow.nodes["main"]
    assert isinstance(main, LlmNode)
    assert "Flows Builder" in main.prompt_template, main.prompt_template[:125]
    tools = {tool.name for tool in await main.get_tools(state)}
    assert "load_agent_skill" in tools, tools
    with disable_testing_mode():
        result = await run_flow(di=di, flow=flow, state=state)
    assert result.terminal_task_error is None, result.terminal_task_error
    assert result.interrupt is None, result.interrupt
    assert "flows_patch_node" in result.tool_results, (
        [(entry.prompt[:75], target in entry.prompt) for entry in result.prompt_history],
        result.loaded_agent_skill_ids, list(result.tool_results), result.response,
    )
    decision = tool_json(result.tool_results["flows_patch_node"])
    assert decision["mode"] == "propose" and decision["flow_id"] == target
    assert decision["changed_fields"] == ["name"]
    pending = decision["pending_action_id"]
    assert isinstance(pending, str)
    before = await FlowConfig.current_for_flow(target)
    assert before is not None and before.version == original.version
    competing = await di.lara_facade.preview_node_patch(
        flow_id=target, branch_id="base", node_id="weekly_sales", patch={"name": "Прошлая неделя"},
        state=state, idempotency_key=None,
    )
    receipt = await di.lara_facade.apply_pending_action_from_http(
        pending_action_id=pending, context_id=state.context_id, idempotency_key=None,
    )
    assert receipt.status == "applied"
    updated = await FlowConfig.current_for_flow(target)
    assert updated is not None and updated.version != original.version
    assert updated.nodes and original.nodes
    assert updated.nodes == {
        **original.nodes,
        "weekly_sales": {**original.nodes["weekly_sales"], "name": "Продажи за неделю"},
    }
    repeated = await di.lara_facade.apply_pending_action_from_http(
        pending_action_id=pending, context_id=state.context_id, idempotency_key=None,
    )
    assert repeated.action_id == receipt.action_id and repeated.status == "applied"
    with pytest.raises(ValueError, match="Шаг изменился"):
        _ = await di.lara_facade.apply_pending_action_from_http(
            pending_action_id=competing.pending_action_id, context_id=state.context_id, idempotency_key=None,
        )
    final = await FlowConfig.current_for_flow(target)
    assert final is not None and final.version == updated.version and final.nodes == updated.nodes

@pytest.mark.parametrize("provider", _PROVIDERS)
@pytest.mark.timeout(260)
@pytest.mark.parametrize("source", ["chat"])
@pytest.mark.parametrize("kind", [node.value for node in NodeType])
async def test_lara_editor_live(
    di: FlowsDi, live_editor: None, unique_id: str, live_model: LLMSelection, kind: str,
) -> None:
    """Живой помощник читает настройки и предлагает одну проверяемую правку."""
    target = f"settings_{kind}_{unique_id}"
    graphs, change = editor_scenario(kind, target)
    for graph in graphs:
        _ = await op_flows_create(FlowCreateRequest.model_validate(graph), user=require_context().user, di=di)
    before = await FlowConfig.current_for_flow(target)
    assert before and before.nodes
    branch = "code_helper" if kind in {"code", "map"} else "node_helper"
    flow = await di.flow_factory.get_flow("lara", branch_id=branch, tool_registry=di.tool_registry)
    assert isinstance(flow, Flow)
    key, value = next(iter(change.items()))
    state = make_skill_state(
        flow_id="lara", unique_id=unique_id,
        content=(
            f"Через инструменты редактора прочитай выбранную ноду и измени только поле {key} выделенной ноды. Новое значение в JSON "
            f"{json.dumps(value, ensure_ascii=False)}. Создай карточку для подтверждения, пока не применяй."
        ),
    )
    state.branch_id = branch
    state.llm_selection = live_model
    state.variables = {
        "interface_language_code": "ru", "interface_language_name": "русском",
        "screen": "flow_editor_node", "selection_source": "canvas", "flow_id": target,
        "lara_request_kind": "node_ai_helper", "app_surface": "flows", "route_key": "flow_editor",
        "target_branch_id": "base", "api_branch_id": "default", "assistant_branch_id": branch, "node_id": "step",
        "node_type": kind, "branch_node_count": len(before.nodes), "editor_dirty": False,
    }
    with disable_testing_mode():
        result = await run_flow(di=di, flow=flow, state=state)
    assert result.terminal_task_error is None, result.terminal_task_error
    assert "flows-code" in result.loaded_agent_skill_ids["main"]
    assert any(target in entry.prompt for entry in result.prompt_history), [e.prompt[:220] for e in result.prompt_history]
    assert result.interrupt is None, (result.loaded_agent_skill_ids, list(result.tool_results), result.interrupt)
    assert {"flows_get_node", "flows_patch_node"} <= result.tool_results.keys(), (
        result.loaded_agent_skill_ids, list(result.tool_results), result.response,
    )
    decision = tool_json(result.tool_results["flows_patch_node"])
    assert decision["mode"] == "propose" and decision["changed_fields"] == [key], decision
    unchanged = await FlowConfig.current_for_flow(target)
    assert unchanged and unchanged.version == before.version
    pending = decision["pending_action_id"]
    assert isinstance(pending, str)
    receipt = await di.lara_facade.apply_pending_action_from_http(
        pending_action_id=pending, context_id=state.context_id, idempotency_key=None,
    )
    assert receipt.status == "applied"
    after = await FlowConfig.current_for_flow(target)
    assert after and after.nodes and after.version != before.version
    assert after.nodes["step"][key] == value
