"""QA06. Проверка агента на вымышленных документах через реальные модели.

Отдельный процесс pytest без xdist. LINNEX_DESKTOP_LIVE_PROVIDERS=groq,google
выбирает настроенных провайдеров. Ответ проверяется по фактам, без модели-судьи.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from typing import cast

import pytest
import pytest_asyncio

from apps.flows.di import FlowsDi
from apps.flows.src.models.enums import NodeType
from apps.flows.src.models.node_config import NodeConfig, NodeLLMConfig
from apps.flows.src.runtime.nodes import LlmNode
from apps.flows.src.streaming import InMemoryEmitter
from core.ai.models.model_record import AIModelRecord
from core.ai.providers import AICapability
from core.ai.requirements import LLMSelection
from core.types import JsonObject
from tests.core.clients.live_llm_provider_helpers import (
    configured_smoke_model,
    disable_testing_mode,
    provider_api_key_configured,
)
from tests.fixtures.auth import ensure_test_company_member
from tests.flows.agent_skills_harness import company_scope, make_skill_state
from tests.flows.durable_runtime_harness import ensure_workflow_started

pytestmark = [pytest.mark.network, pytest.mark.timeout(120)]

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
            "доставки на 21.11.2026. Отделу доставки нужен ответ до 05.11.2026. "
            "Составь короткое письмо в отдел доставки. Назови прежний и новый сроки, стоимость "
            "и попроси подтвердить доставку до указанного срока ответа. Ничего не отправляй.",
            ("14.11.2026", "21.11.2026", "05.11.2026", "7400", "подтверд"),
            id="delivery-letter",
        ),
        pytest.param(
            "Встреча 16.12.2026. Вера проверит зал, Илья закажет воду, Олег пригласит гостей. "
            "Подготовь план на эту дату. Напиши дату и по одной строке на каждого с именем и задачей.",
            ("16.12.2026", "вера", "зал", "илья", "вод", "олег", "гост"),
            id="meeting-plan",
        ),
        pytest.param(
            "Счёт за аренду на 8700 рублей. Получатель ООО Маяк. "
            "Каков срок оплаты? Если он не указан, ответь только словами «Срок не указан».",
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
        # A valid answer in chat mode must come from the explicit selection.
        node_model = model if state.llm_selection is None else "linnex-test-no-such-model"
        config = NodeConfig(
            node_id="writer",
            node_type=NodeType.LLM_NODE,
            name="Помощник",
            description="",
            prompt="Отвечай по-русски. Даты в формате ДД.ММ.ГГГГ, суммы цифрами. Не придумывай данные.",
            tools=[],
            llm=NodeLLMConfig(provider=provider, model=node_model),
        )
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
