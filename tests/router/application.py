"""Console-backed Router test setup."""
from datetime import timedelta
from uuid import uuid4

from httpx2 import AsyncClient
from pydantic import SecretStr

from apps.frontend.di import FrontendDi
from core.ai.router_access import RouterApplicationAccess
from core.ai.router_control import RouterControl
from core.ai.router_routes import RouterDeployment, RouterTarget
from core.config.models import (
    LLMConfig,
    OpenAIProviderConfig,
    ProxyConfig,
)
from core.models.api_key import ApiKeyRecord
from core.models.router_key import ROUTER_SCOPE, RouterKeyPolicy
from core.types import JsonObject
from core.utils.time import format_instant, utcnow
from tests.fixtures.auth import Principal
from tests.router.client import SERVICE_TOKEN

KEYS = "/frontend/api/api-keys"
CONTROL = "/frontend/api/internal/router"
CUSTOM = "/frontend/api/settings/ai-providers/custom"


async def attach_chat_provider(
    frontend_client: AsyncClient, auth_headers: dict[str, str], target: RouterTarget, *, capability: str = "llm_chat",
    key: str = "client-key",
) -> None:
    slug = target.provider.removeprefix("custom:") if target.provider.startswith("custom:") else "lab"
    saved = await frontend_client.post(CUSTOM, headers=auth_headers, json={
        "id": slug, "label": slug.title(), "base_url": target.endpoint, "api_key": key,
        "capabilities": [capability], "model_by_capability": {capability: "upstream"},
    })
    assert saved.status_code == 200


def application_access(target: RouterTarget, di: FrontendDi, control: RouterControl) -> RouterApplicationAccess:
    deployment = RouterDeployment(service_token=SecretStr(SERVICE_TOKEN), network="test", routes=[target])
    llm = LLMConfig(openai=OpenAIProviderConfig(api_key="provider-key", base_url=target.endpoint))
    return RouterApplicationAccess(di.authz_service, control, deployment, llm, ProxyConfig())


def policy(mode: str) -> JsonObject:
    return {
        "project_id": "support", "billing_mode": mode,
        "grants": {"test/chat": ["chat/completions"]}, "expires_at": format_instant(utcnow() + timedelta(hours=1)),
    }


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
