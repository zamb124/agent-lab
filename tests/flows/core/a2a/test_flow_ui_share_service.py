"""FlowUIShareService поверх реального репозитория, workflow runtime и коротких ссылок."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from apps.flows.di import FlowsDi
from core.models.flow_ui_share import FlowUIShareGrant
from core.utils.tokens import TokenType, get_token_service
from tests.fixtures.auth import Principal
from tests.flows._flow_ui_session import load_flow_ui_state
from tests.flows.fixtures.shares import ShareFlow

pytestmark = [pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch]


@pytest.mark.asyncio
async def test_live_share_is_exact_scoped_revocable_and_read_only_by_default(
    share_session: ShareFlow,
    auth_token_system: str,
    di: FlowsDi,
) -> None:
    owner = Principal(auth_token_system)
    owner_user_id, company_id = owner.user_id, owner.company_id
    flow_id, context_id = share_session
    service = di.flow_ui_share_service
    tokens = get_token_service()

    created = await service.create(
        request=share_session.request(redacted_paths=["/secret", "/secret"]),
        company_id=company_id,
        user_id=owner_user_id,
        public_host="linnex.io",
    )
    grant = created.grant
    assert "/l/" in created.share_url
    assert grant.branch_id == "default"
    assert grant.permission == "viewer"
    assert grant.redacted_paths == ["/secret"]

    listed = await service.list_for_owner(
        company_id=company_id,
        user_id=owner_user_id,
        flow_id=flow_id,
        context_id=context_id,
    )
    assert [item.grant_id for item in listed] == [grant.grant_id]

    with pytest.raises(PermissionError, match="read-only"):
        _ = await service.authorize(
            grant_id=grant.grant_id,
            company_id=company_id,
            flow_id=flow_id,
            context_id=context_id,
            require_editor=True,
        )
    with pytest.raises(PermissionError, match="scope mismatch"):
        _ = await service.authorize(
            grant_id=grant.grant_id,
            company_id="other-company",
            flow_id=flow_id,
            context_id=context_id,
        )
    with pytest.raises(PermissionError, match="scope mismatch"):
        _ = await service.authorize(
            grant_id=grant.grant_id,
            company_id=company_id,
            flow_id=flow_id,
            context_id="another-context",
        )

    exchanged = await service.exchange(grant_id=grant.grant_id, origin="https://linnex.io")
    token_data = tokens.validate_token(exchanged.token)
    assert token_data is not None
    assert token_data.token_type == TokenType.FLOW_UI_SHARE
    assert token_data.metadata["flow_ui_share_context_id"] == context_id
    assert token_data.metadata["flow_ui_share_branch_id"] == "default"
    assert token_data.metadata["flow_ui_share_origin"] == "https://linnex.io"
    assert exchanged.permission == "viewer"
    assert exchanged.flow_id == flow_id
    assert exchanged.context_id == context_id
    assert exchanged.redacted_paths == ["/secret"]

    code = created.share_url.rstrip("/").split("/l/")[-1]
    redirect = await di.short_link_service.resolve_absolute_redirect_url(
        code, host="linnex.io"
    )
    assert redirect is not None
    assert f"grant={grant.grant_id}" in redirect
    assert "/flow-session-share" in redirect

    assert await service.revoke(
        grant_id=grant.grant_id, company_id=company_id, user_id=owner_user_id
    )
    with pytest.raises(PermissionError, match="expired or revoked"):
        _ = await service.authorize(
            grant_id=grant.grant_id,
            company_id=company_id,
            flow_id=flow_id,
            context_id=context_id,
        )
    reloaded = await load_flow_ui_state(share_session.session_id, di)
    assert reloaded.branch_id == "default"


@pytest.mark.asyncio
async def test_share_requires_owner_and_tracks_durable_scope_drift(
    share_session: ShareFlow,
    auth_token_system: str,
    di: FlowsDi,
) -> None:
    owner = Principal(auth_token_system)
    owner_user_id, company_id = owner.user_id, owner.company_id
    flow_id, context_id = share_session
    service = di.flow_ui_share_service

    with pytest.raises(ValueError, match="does not exist"):
        _ = await service.create(
            request=ShareFlow(flow_id, "never-started").request(),
            company_id=company_id,
            user_id=owner_user_id,
            public_host="linnex.io",
        )
    with pytest.raises(PermissionError, match="Only the Flow UI session owner"):
        _ = await service.create(
            request=share_session.request(),
            company_id=company_id,
            user_id="not-the-owner",
            public_host="linnex.io",
        )
    with pytest.raises(ValueError, match="system field"):
        _ = await service.create(
            request=share_session.request(redacted_paths=["/task_id"]),
            company_id=company_id,
            user_id=owner_user_id,
            public_host="linnex.io",
        )

    created = await service.create(
        request=share_session.request(permission="editor"),
        company_id=company_id,
        user_id=owner_user_id,
        public_host="linnex.io",
    )
    _ = await service.authorize(
        grant_id=created.grant.grant_id,
        company_id=company_id,
        flow_id=flow_id,
        context_id=context_id,
        require_editor=True,
    )

    state = await load_flow_ui_state(share_session.session_id, di)
    drifted = state.model_copy(update={"branch_id": "other-branch"})
    _ = await di.workflow_runtime.record_state_event(share_session.session_id, drifted)
    with pytest.raises(PermissionError, match="durable identity"):
        _ = await service.authorize(
            grant_id=created.grant.grant_id,
            company_id=company_id,
            flow_id=flow_id,
            context_id=context_id,
        )


@pytest.mark.asyncio
async def test_expired_grant_is_inactive_via_repository(
    share_session: ShareFlow,
    auth_token_system: str,
    unique_id: str,
    di: FlowsDi,
) -> None:
    owner = Principal(auth_token_system)
    owner_user_id, company_id = owner.user_id, owner.company_id
    flow_id, context_id = share_session
    service = di.flow_ui_share_service
    expired = FlowUIShareGrant(
        grant_id=f"expired-grant-{unique_id}-pad-to-24chars",
        company_id=company_id,
        flow_id=flow_id,
        branch_id="default",
        context_id=context_id,
        permission="viewer",
        created_by_user_id=owner_user_id,
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
        created_at=datetime.now(UTC) - timedelta(minutes=10),
    )
    _ = await FlowUIShareGrant.set(expired)
    with pytest.raises(PermissionError, match="expired or revoked"):
        _ = await service.authorize(
            grant_id=expired.grant_id,
            company_id=company_id,
            flow_id=flow_id,
            context_id=context_id,
        )
    assert await FlowUIShareGrant.active_for_grant(expired.grant_id) is None
    with pytest.raises(ValueError, match="grant_id is required"):
        _ = await FlowUIShareGrant.active_for_grant("")
