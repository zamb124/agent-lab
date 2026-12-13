"""Прерывание Google Workspace и продолжение на локальном HTTP-эмуляторе."""

from datetime import timedelta

import pytest

from apps.flows.src.models import FlowConfig
from apps.flows.src.state import ExecutionState
from apps.flows.src.state.interrupt import OAuthInterrupt
from core.config import get_settings
from core.config.models import AuthProviderConfig
from core.context import require_context, reset_context, set_context
from core.integrations.models import IntegrationCredential, IntegrationProvider
from core.utils.time import utcnow
from tests.flows.durable_runtime_harness import run_flow


@pytest.fixture
def workspace_user(unique_id, monkeypatch, google_api_emulator):
    settings = get_settings()
    provider = AuthProviderConfig(
        client_id="test-client-id",
        client_secret="test-secret",
        auth_url=f"{google_api_emulator.base_url}/authorize",
        token_url=google_api_emulator.api_bases.token_uri,
    )
    monkeypatch.setitem(settings.auth.providers, "google", provider)
    ctx = require_context().model_copy(deep=True)
    ctx.user.user_id = f"oauth-{unique_id}"
    token = set_context(ctx)
    try:
        yield ctx
    finally:
        reset_context(token)


@pytest.mark.asyncio
async def test_workspace_interrupt_then_resume_creates_one_document(
    di, mock_llm_with_queue, unique_id, google_api_emulator, workspace_user,
):
    title = f"Resume Doc {unique_id}"
    mock_llm_with_queue([
        {"type": "tool_call", "tool": "gdocs_create_document", "args": {"title": title}},
        {"type": "tool_call", "tool": "gdocs_create_document", "args": {"title": title}},
        "Документ создан",
    ])
    flow_id = f"oauth-resume-{unique_id}"
    config = FlowConfig(
        flow_id=flow_id, name="Workspace", entry="main",
        nodes={"main": {
            "node_type": "llm_node",
            "prompt": "Создай документ с помощью gdocs_create_document.",
            "tools": [{"tool_id": "gdocs_create_document"}],
        }},
        edges=[{"from_node": "main", "to_node": None}],
    )
    flow = await di.flow_factory.create_flow(config, tool_registry=di.tool_registry)
    assert workspace_user.active_company is not None
    company_id = workspace_user.active_company.company_id
    user_id = workspace_user.user.user_id
    state = ExecutionState(
        task_id=f"task-{unique_id}", context_id=f"ctx-{unique_id}", user_id=user_id,
        session_id=f"{flow_id}:ctx-{unique_id}", content=f"Создай документ {title}",
    )
    paused = await run_flow(di=di, flow=flow, state=state)
    assert paused.interrupt is not None
    body = paused.interrupt.body
    assert isinstance(body, OAuthInterrupt)
    assert body.provider == "google" and body.service == "workspace"
    assert body.auth_url.startswith(f"{google_api_emulator.base_url}/authorize")
    assert not google_api_emulator.store.documents

    now = utcnow()
    credential = IntegrationCredential(
        credential_id=f"cred-oauth-{unique_id}", company_id=company_id, user_id=user_id,
        provider=IntegrationProvider.GOOGLE, service="workspace",
        access_token=google_api_emulator.oauth_token, refresh_token="test-refresh-token",
        expires_at=now + timedelta(hours=1), created_at=now, updated_at=now,
    )
    await IntegrationCredential.upsert_by_credential_id(credential)
    try:
        paused.content = "oauth_completed:google:workspace"
        resumed = await run_flow(di=di, flow=flow, state=paused)
        assert resumed.interrupt is None
        assert resumed.response == "Документ создан"
        assert [doc.title for doc in google_api_emulator.store.documents.values()] == [title]
    finally:
        await IntegrationCredential.delete_by_user_provider_service(
            company_id=company_id, user_id=user_id, provider=IntegrationProvider.GOOGLE, service="workspace",
        )
