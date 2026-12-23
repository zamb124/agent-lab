"""Console-backed Router test setup."""
from datetime import timedelta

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
from core.types import JsonObject, parse_json_object
from core.utils.time import format_instant, utcnow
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
        "project_id": "support", "billing_mode": mode, "models": ["test/chat"],
        "methods": ["chat/completions"], "expires_at": format_instant(utcnow() + timedelta(hours=1)),
    }


async def issue_application_key(
    frontend_client: AsyncClient, auth_headers: dict[str, str], grant: JsonObject,
) -> tuple[ApiKeyRecord, str]:
    response = await frontend_client.post(KEYS, headers=auth_headers, json={
        "name": "Application", "scopes": ["router:invoke"], "router_policy": grant,
    })
    assert response.status_code == 200
    key = parse_json_object(response.content)
    secret = key["secret"]
    assert isinstance(secret, str)
    record = await ApiKeyRecord.get(str(key["key_id"]))
    assert record
    return record, secret
