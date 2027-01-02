"""Console-backed Router test setup."""
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from httpx2 import AsyncClient
from pydantic import SecretStr

from apps.frontend.di import FrontendDi
from core.ai.router_access import RouterApplicationAccess
from core.ai.router_control import RouterControl
from core.ai.router_identity import ApplicationIdentity, InvalidRouterKey
from core.ai.router_routes import RouterDeployment, RouterTarget
from core.billing.router import RouterProjectActivity
from core.config.models import (
    LLMConfig,
    OpenAIProviderConfig,
    ProxyConfig,
)
from core.models.api_key import ApiKeyRecord
from core.models.billing_resource_price import BillingResourcePrice
from core.models.router_key import ROUTER_SCOPE, RouterKeyPolicy
from core.types import JsonObject
from core.utils.time import format_instant, utcnow
from scripts.testing.router_console import project_pair
from tests.fixtures.auth import Principal
from tests.fixtures.financial import post_test_movement
from tests.fixtures.router_identity import active_router_key
from tests.fixtures.test_database_env import TEST_ROUTER_CONTROL_TOKEN

KEYS = "/frontend/api/api-keys"
CONTROL = "/frontend/api/internal/router"
CUSTOM = "/frontend/api/settings/ai-providers/custom"


async def attach_chat_provider(
    frontend_client: AsyncClient, auth_headers: dict[str, str], target: RouterTarget, *, capability: str = "llm_chat",
    key: str = "client-key", model: str | None = "upstream",
) -> None:
    slug = target.provider.removeprefix("custom:") if target.provider.startswith("custom:") else "lab"
    saved = await frontend_client.post(CUSTOM, headers=auth_headers, json={
        "id": slug, "label": slug.title(), "base_url": target.endpoint, "api_key": key,
        "capabilities": [capability], "model_by_capability": {capability: model} if model else {},
    })
    assert saved.status_code == 200


def application_access(target: RouterTarget, di: FrontendDi, control: RouterControl) -> RouterApplicationAccess:
    deployment = RouterDeployment(service_token=SecretStr(TEST_ROUTER_CONTROL_TOKEN), network="test", routes=[target])
    llm = LLMConfig(openai=OpenAIProviderConfig(api_key="provider-key", base_url=target.endpoint))
    return RouterApplicationAccess(di.authz_service, control, deployment, llm, ProxyConfig())


def policy(mode: str) -> JsonObject:
    return {
        "project_id": "support", "billing_mode": mode,
        "grants": {"test/chat": ["chat/completions"]}, "expires_at": format_instant(utcnow() + timedelta(hours=1)),
    }


async def check_project_receipt(
    http: AsyncClient, headers: dict[str, str], target: RouterTarget, request_id: str, *, llm_multiplier: Decimal,
) -> None:
    history = await http.get(f"{KEYS}/project-activity", headers=headers, params={
        "operation_id": request_id, "project_id": target.project_id,
    })
    assert history.status_code == 200
    entry, = RouterProjectActivity.model_validate_json(history.content).items
    assert entry.request_id == request_id and entry.model_id == target.model_id and entry.state == "settled"
    if target.binding is not None:
        assert entry.model_selection
        assert entry.model_selection.version == target.binding.version
        assert entry.model_selection.provider == target.provider and entry.model_selection.position == 2
    else:
        assert entry.model_selection is None
    own = target.cost_origin == "company"
    assert entry.billing_mode == ("byok" if own else "managed")
    # Emulator reports 100 input (including cache) + 5 output. Count each token once.
    expected = Decimal(0) if own else Decimal("0.001") * 105 * llm_multiplier
    assert entry.charged_rub == expected, (entry.charged_rub, expected)


async def seed_application_key(
    headers: dict[str, str], grant: JsonObject, *, name: str = "Application",
) -> tuple[ApiKeyRecord, str]:
    """Persist a pre-existing grant for tests that change or remove its deployment."""
    owner = Principal(headers["Authorization"].removeprefix("Bearer "))
    async with owner.context():
        return await ApiKeyRecord.issue(
            company_id=owner.company_id, created_by=owner.user_id, name=name, scopes=[ROUTER_SCOPE],
            router_policy=RouterKeyPolicy.model_validate(grant), router_issuance_id=uuid4(),
        )

async def application_identity(access: RouterApplicationAccess, secret: str) -> ApplicationIdentity:
    """Supply the validated principal for tests starting inside a control transaction."""
    record = await active_router_key(secret)
    if record is None:
        raise InvalidRouterKey
    grants = await access.authz.check_company_grants(
        record.company_id, {record.created_by}, admin_id=record.created_by,
    )
    return ApplicationIdentity(record, False, grants)


async def publish_application(
    principal: Principal, di: FrontendDi, control: RouterControl, origin: str, mode: str,
    release: str, http: AsyncClient, patch: pytest.MonkeyPatch,
) -> tuple[RouterApplicationAccess, ApiKeyRecord, str]:
    own, paid = project_pair(principal.company_id, principal.user_id, origin + "/v1")
    if mode == "byok":
        await attach_chat_provider(http, principal.headers, own)
        target = own
    else:
        _ = await post_test_movement(principal.company_id, 10)
        await BillingResourcePrice.replace_catalog(principal.company_id, {"llm": {"*": 0.001}})
        target = paid
    access = application_access(target, di, control)
    access.catalog_revision = release
    patch.setattr(di.router_http, "access", access)
    key, secret = await seed_application_key(principal.headers, {**policy(mode), "project_id": target.project_id})
    await access.publish_catalog(key.key_id)
    return access, key, secret
