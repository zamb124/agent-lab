"""An issued public search turn must survive dispatch and reach an autonomous Router."""

import httpx2
import pytest
from fastapi import FastAPI

from apps.flows.di import FlowsDi
from apps.flows.src.channels import base
from apps.flows.src.models.flow_dispatch import FlowDispatch
from apps.flows.src.tasks.flow_tasks import process_flow_task
from apps.frontend.di import FrontendDi
from core.ai.router_control import RouterControl
from core.ai.router_publication import RoutePublisher
from core.ai.router_routes import FlowPoolGrant, PublicFlowGrant, RouterDeployment
from core.clients.llm import runtime
from core.clients.redis_client import RedisClient
from core.identity.embed_sessions import public_embed_execution
from core.models.router_operation import RouterOperation
from core.search.guest_quota import SearchReservation
from core.types import parse_json_object, require_json_object
from core.utils.tokens import get_token_service
from tests.fixtures.clients import asgi_client
from tests.fixtures.platform_redis_stores import FreeCatalog
from tests.flows._flow_ui_session import a2a_send, a2a_send_error, text_message
from tests.flows.fixtures.public_search import (
    assert_completed,
    assert_search_resume,
    ingest_runet_marker,
    quick_session,
    sync_search_tools,
    task_response_text,
)
from tests.router.client import Router, wait_publication_ready
from tests.router.free import setup_pool, wait_free_window
from tests.search.integration.snippet_support import strip_snippet_highlight


@pytest.mark.timeout(180, func_only=True)
@pytest.mark.usefixtures(
    "search_worker_prerequisites", "search_system_context", "search_service", "rag_service",
    "rag_worker", "inference_service", "enable_serp_rerank",
)
@pytest.mark.parametrize("admission_gateway", ["isolated"], indirect=True)
async def test_anonymous_search_to_receipt(
    frontend_app: FastAPI, frontend_di: FrontendDi, flows_client: httpx2.AsyncClient, di: FlowsDi,
    rag_client: httpx2.AsyncClient, auth_headers_system: dict[str, str], system_user_id: str,
    platform_free_cache_key: str, free_catalog: FreeCatalog, platform_redis_client: RedisClient,
    router_control_url: Router, control: RouterControl, admission_gateway: tuple[str, RoutePublisher | None],
    publication_release: str, monkeypatch: pytest.MonkeyPatch, unique_id: str,
) -> None:
    marker = f"guest_router_{unique_id}"
    query = await ingest_runet_marker(rag_client, auth_headers_system, unique_id, marker)
    await sync_search_tools(di)
    origin = "http://testserver"
    async with asgi_client(frontend_app, peer_id=unique_id, origin=origin, follow_redirects=True) as web:
        issued = await quick_session(web, origin, unique_id)
    assert issued.status_code == 200
    session = parse_json_object(issued.content)
    bearer = session["token"]
    assert isinstance(bearer, str)
    token = get_token_service().validate_token(bearer)
    assert token is not None
    scope = public_embed_execution(token)
    assert scope and scope.company_id == "system" and scope.visitor_id != system_user_id
    assert scope.flow_id == "public_search" and scope.branch_id == "quick"
    reservation_id = token.metadata["search_reservation_id"]
    assert isinstance(reservation_id, str)
    reservation = await SearchReservation.get(reservation_id)
    assert reservation and not reservation.spent

    url, publisher = admission_gateway
    assert publisher is not None
    upstream, sends, _ = router_control_url
    pool = FlowPoolGrant(
        company_id=scope.company_id, user_id=system_user_id, flow_id=scope.flow_id,
        project_id="inference", egress="direct",
    )
    grant = PublicFlowGrant(
        embed_id=scope.embed_id, issuer=scope.issuer, flow_id=scope.flow_id, branch_id=scope.branch_id,
        company_id=pool.company_id, user_id=system_user_id, project_id=pool.project_id,
        payment="free", local_search_rerank=True,
    )
    await wait_free_window("requesty")
    factory = await setup_pool(
        pool, "requesty", upstream, platform_free_cache_key, free_catalog, frontend_di, control,
        platform_redis_client, url, monkeypatch, context_length=65536,
    )
    access = frontend_di.router_http.access
    assert access is not None
    access.publisher = publisher
    access.catalog_revision = publication_release
    access.deployment = RouterDeployment(
        service_token=access.deployment.service_token, network="test", inference_project=pool.project_id,
        flow_pools=[pool], public_flows=[grant],
    )
    assert await access.publish_pool(pool) == 1
    async with httpx2.AsyncClient(trust_env=False) as http:
        await wait_publication_ready(http, url)

    # Deliver the committed outbox item to the actual handler in this process so
    # only this worker uses the temporary gateway. It claims the stored FlowRun.
    delivered: list[str] = []

    async def deliver(dispatch: FlowDispatch) -> None:
        delivered.append(dispatch.dispatch_id)
        outcome = await process_flow_task.original_func(
            session_id=dispatch.session_id, dispatch_id=dispatch.dispatch_id, di=di,
        )
        assert outcome["task_state"] == "completed"

    monkeypatch.setattr(base, "deliver_turn", deliver)
    monkeypatch.setattr(runtime, "_is_testing", lambda: False)
    monkeypatch.setattr(di.llm_runtime, "_client_factory", factory)
    monkeypatch.setattr(factory.server, "router_turns_url", url.removesuffix("/v1"))
    path = f"embed/{scope.embed_id}"
    headers = {"Authorization": f"Bearer {bearer}", "Origin": origin}
    message = text_message(context_id=f"guest-{unique_id}", text=query, task_id=f"task-{unique_id}")
    task = await a2a_send(flows_client, flow_id=path, message=message, auth_headers=headers)
    assert_completed(task)
    assert task["id"] == message["taskId"]
    answer = parse_json_object(task_response_text(task))
    results = answer["results"]
    assert answer["answer"] == "ok" and isinstance(results, list) and results
    snippet = require_json_object(results[0])["snippet"]
    assert isinstance(snippet, str) and marker in strip_snippet_highlight(snippet)
    activity = RouterOperation.objects.filter(company_id=scope.company_id, user_id=scope.visitor_id)
    rows = await activity.all()
    [chat] = [row for row in rows if row.endpoint == "chat/completions"]
    assert any(row.endpoint == "rerank" for row in rows)
    assert chat.tariff == {"source": "platform_free", "provider": "requesty"}
    assert (chat.network_path or {}).get("settlement_digest")
    assert all(
        row.state == "settled" and row.receipt and row.pending_receipt is None
        and row.project_id == pool.project_id and row.held_rub == row.charged_rub == 0
        for row in rows
    )
    await assert_search_resume(flows_client, path, headers, task)
    error = await a2a_send_error(flows_client, flow_id=path, message=message, auth_headers=headers)
    assert error["code"] == -32000
    spent = await SearchReservation.get(reservation_id)
    assert spent and spent.spent and spent.units == 1
    assert len(delivered) == 1 and sends == ["Bearer free-key"]
    assert {row.operation_id for row in await activity.all()} == {row.operation_id for row in rows}
