"""The same chat pipeline for paid and customer-owned workflow routes."""

from dataclasses import replace
from decimal import Decimal

import httpx2
import pytest

from apps.frontend.di import FrontendDi
from core.ai.company_settings import CUSTOM_PROVIDER_SLUG
from core.ai.router_control import RouterControl
from core.ai.router_flow import FlowTurn
from core.ai.router_routes import RouterTarget
from core.clients.llm.billing import LLMClientBilling
from core.clients.llm.candidate_cooldown import CandidateCooldownStore
from core.clients.llm.client import LLMClient
from core.clients.redis_client import RedisClient
from core.config.models import OpenRouterProviderConfig
from core.models.billing_models import TariffPlan, UsageRecord
from core.models.exchange_rate import ExchangeRate
from core.models.identity_models import Company
from core.models.router_operation import RouterOperation
from core.types import JsonObject
from core.utils.time import utcnow
from tests.fixtures.auth import seed_principal
from tests.fixtures.messages import text_message
from tests.fixtures.router_billing import router_rate
from tests.router.application import application_access, attach_chat_provider
from tests.router.client import Router

__all__ = ["router_rate"]


@pytest.mark.parametrize("managed", [True, False])
async def test_workflow_payer_and_receipt(
    managed: bool, frontend_client: httpx2.AsyncClient, frontend_di: FrontendDi, rate: ExchangeRate,
    application_url: str, router_control_url: Router, control: RouterControl, monkeypatch: pytest.MonkeyPatch,
    platform_redis_client: RedisClient, unique_id: str,
) -> None:
    assert rate.rate == 80
    origin, sends, _ = router_control_url
    principal = await seed_principal(frontend_di, unique_id=unique_id)
    initial = 10 if managed else 0
    _ = await Company.objects.filter(company_id=principal.company_id).update(
        tariff_plan=TariffPlan.BASIC, balance=initial, monthly_budget=0,
    )
    target = RouterTarget(
        company_id=principal.company_id, project_id="office", user_id=principal.user_id, flow_id="office",
        model_id="upstream", methods=["chat/completions"], revision="first",
        provider="openrouter" if managed else "custom:lab", provider_model="upstream",
        endpoint=origin + "/v1", egress="direct", maximum_usd=Decimal("0.01") if managed else None,
    )
    access = application_access(target, frontend_di, control)
    if managed:
        access.llm.openrouter = OpenRouterProviderConfig(api_key="provider-key", base_url=target.endpoint)
    else:
        await attach_chat_provider(frontend_client, principal.headers, target)
    monkeypatch.setattr(frontend_di.router_http, "access", access)
    client = LLMClient(
        model=target.model_id, api_key="must-not-reach-provider", base_url=target.endpoint,
        llm_provider="openrouter" if managed else CUSTOM_PROVIDER_SLUG,
        cooldowns=CandidateCooldownStore(platform_redis_client), billing_service=control.billing,
        billing=LLMClientBilling(cost_origin=target.cost_origin),
    )
    first = FlowTurn(
        url=application_url, company_id=principal.company_id, initiator=principal.user_id,
        executor=principal.user_id, flow_id="office", branch_id="main", session_id="office:ctx",
        task_id="task", context_id="ctx", execution_branch="run", schedule=1,
        node_id="chat", activity_id="first", iteration=1, summary=False,
    )

    async def send(turn: FlowTurn) -> None:
        events = [event async for event in client.stream(
            [text_message("question")], flow_turn=turn, task_id=turn.task_id, context_id=turn.context_id,
        )]
        assert len(events) > 1

    since = utcnow()
    async with principal.context():
        await send(first)
        with pytest.raises(httpx2.HTTPStatusError) as repeated:
            await send(first)
        assert repeated.value.response.status_code == 409
        with pytest.raises(httpx2.HTTPStatusError) as denied:
            await send(replace(first, flow_id="other", session_id="other:ctx"))
        assert denied.value.response.status_code == 403
        request: JsonObject = {"model": "upstream", "stream": True, "messages": [{"role": "user", "content": "hello"}]}
        _, headers = replace(first, iteration=2).authorize(
            request, provider=client.llm_provider, model=client.model, source="explicit",
            cost_origin=target.cost_origin, key_index=0, attempt=0, endpoint=target.endpoint,
        )
        request["messages"] = [{"role": "user", "content": "changed"}]
        async with httpx2.AsyncClient(trust_env=False) as http:
            altered = await http.post(application_url + "/chat/completions", headers=headers, json=request)
            assert altered.status_code == 401
    assert sends == ["Bearer provider-key" if managed else "Bearer client-key"]
    rows = await UsageRecord.list_unordered_since(principal.company_id, since)
    assert len(rows) == 1
    row = rows[0]
    assert row.span_id and row.rule_id == "router:inference" and row.metadata["cost_origin"] == target.cost_origin
    operation = await RouterOperation.get(row.span_id)
    assert operation and operation.usage_id == row.usage_id
    assert operation.held_rub == 0 and operation.charged_rub == (Decimal("0.0001") if managed else 0)
    company = await Company.get(principal.company_id)
    assert company and company.balance == (9.9999 if managed else 0)
