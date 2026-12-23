"""FGA company/group seed + Context for in-process tool execution (OpenFGA sole PDP)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest

from apps.flows.di import FlowsDi
from core.authz.company_sync import sync_company_member_roles
from core.authz.group_sync import sync_user_groups
from core.authz.models import AuthzObject
from core.config import get_settings
from core.config.models import AuthProviderConfig
from core.context import reset_context, set_context
from core.models.context_models import Context
from core.models.identity_models import Company, User
from tests.fixtures.shared_setup import SharedFixture, SharedSetup

_TOOL_TEST_COMPANY_ID = "system"
_TOOL_TEST_USER_IDS: tuple[str, ...] = (
    "u1",
    "user-1",
    "tool_test_user",
    "test_user",
    "system",
    "test",
    "test-user-1",
    "test-user",
)


def enable_google_oauth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(
        get_settings().auth.providers,
        "google",
        AuthProviderConfig(
            client_id="cid",
            client_secret="csec",
            auth_url="https://accounts.google.com/o/oauth2/v2/auth",
            token_url="https://oauth2.googleapis.com/token",
        ),
    )


@pytest.fixture(autouse=True)
async def flow_tool_authz_context(di: FlowsDi, shared_setup: SharedSetup) -> AsyncIterator[None]:
    """Share OpenFGA membership, keeping the active context local to each test."""
    company = AuthzObject.company(_TOOL_TEST_COMPANY_ID)

    async def seed(user_id: str) -> None:
        await sync_company_member_roles(
            di.authz_service,
            company_id=_TOOL_TEST_COMPANY_ID,
            user_id=user_id,
            roles=["owner", "admin"],
        )
        await sync_user_groups(
            di.authz_service,
            user_id=user_id,
            groups=["admin", "developers"],
            company_ids=[_TOOL_TEST_COMPANY_ID],
            previous_groups=[],
        )
        # Wait for the same consistency level as the tool's first permission check.
        async with asyncio.timeout(10):
            while not await di.authz_service.can_admin(company, user_id=user_id):
                await asyncio.sleep(0.05)

    async def publish() -> None:
        async with asyncio.TaskGroup() as tasks:
            for user_id in _TOOL_TEST_USER_IDS:
                _ = tasks.create_task(seed(user_id), name=f"tool-authz-{user_id}")

    token = set_context(Context(
        user=User(user_id="system", name="System"),
        active_company=Company(company_id=_TOOL_TEST_COMPANY_ID, name="System"),
        session_id="tool-test",
        channel="test",
    ))
    try:
        await shared_setup.once(SharedFixture.flow_tool_authz_context, publish)
        yield
    finally:
        reset_context(token)
