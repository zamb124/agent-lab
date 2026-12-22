"""Approved application routes. Provider credentials remain with their existing owners."""

import hmac
import json
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Literal, Self

from pydantic import Field, PrivateAttr, SecretStr, StrictBool, model_validator

from core.ai.company_settings.crypto import decrypt_secret
from core.ai.company_settings.schema import (
    CUSTOM_PROVIDER_REF_PREFIX,
    CapabilityLiteral,
    CompanyAIProviders,
)
from core.ai.providers import LLM_PROVIDER_DEFAULT_BASE_URLS
from core.billing.router import Identifier, Money
from core.config import LLMConfig
from core.config.llm_openai_compat import collect_provider_api_keys, llm_provider_block
from core.http.router_egress import trusted_router_url
from core.models.base import StrictBaseModel
from core.models.billing_models import BillingCostOrigin
from core.models.router_key import ModelName, RouterMethod, RouterProjectId
from core.types import JsonObject

type RouterAdapter = Literal["openai_compatible", "openrouter", "anthropic", "gemini"]

_CAPABILITIES: dict[RouterMethod, CapabilityLiteral] = {
    "chat/completions": "llm_chat", "responses": "llm_chat", "embeddings": "embedding",
    "images/generations": "image_gen", "images/edits": "image_edit", "rerank": "rerank",
    "audio/transcriptions": "voice_stt", "audio/speech": "voice_tts",
    "messages": "llm_chat", "generateContent": "llm_chat", "streamGenerateContent": "llm_chat",
}
_METHODS: dict[RouterAdapter, set[RouterMethod]] = {
    "openai_compatible": {
        "chat/completions", "responses", "embeddings", "images/generations", "images/edits",
        "rerank", "audio/transcriptions", "audio/speech",
    },
    "openrouter": {"chat/completions", "responses", "embeddings", "rerank"},
    "anthropic": {"messages"},
    "gemini": {"generateContent", "streamGenerateContent"},
}


class RouterTarget(StrictBaseModel):
    """Trusted deployment grant, never constructed from a public model request."""

    company_id: Identifier
    project_id: RouterProjectId
    user_id: Identifier
    model_id: ModelName
    methods: list[RouterMethod] = Field(min_length=1)
    revision: Identifier
    provider: Identifier
    custom_adapter: RouterAdapter | None = None
    provider_model: ModelName
    endpoint: Identifier
    egress: Literal["direct", "proxy"]
    maximum_usd: Money | None = None
    maximum_token_rub: Money | None = None

    @property
    def cost_origin(self) -> BillingCostOrigin:
        return "company" if self.provider.startswith(CUSTOM_PROVIDER_REF_PREFIX) else "platform"

    @property
    def adapter(self) -> RouterAdapter:
        return "openrouter" if self.provider == "openrouter" else self.custom_adapter or "openai_compatible"

    @model_validator(mode="after")
    def validate_route(self) -> Self:
        if not trusted_router_url(self.endpoint) or self.endpoint != self.endpoint.strip().rstrip("/"):
            raise ValueError("Invalid Router endpoint")
        if self.cost_origin != "company" and self.custom_adapter is not None:
            raise ValueError("Only BYOK accepts a custom adapter")
        if len(set(self.methods)) != len(self.methods) or not set(self.methods) <= _METHODS[self.adapter]:
            raise ValueError("Unsupported Router adapter method")
        if self.adapter == "gemini" and any(
            value in {".", ".."} or not re.fullmatch(r"[a-zA-Z0-9_.-]+", value)
            for value in (self.provider_model, self.model_id)
        ):
            raise ValueError("Invalid Gemini model segment")
        if self.cost_origin == "company":
            if (
                not self.provider.removeprefix(CUSTOM_PROVIDER_REF_PREFIX)
                or self.maximum_usd is not None or self.maximum_token_rub is not None
            ):
                raise ValueError("Invalid BYOK route")
        elif self.provider == "openrouter":
            if self.maximum_usd is None or self.maximum_token_rub is not None:
                raise ValueError("Invalid OpenRouter route")
        elif (
            self.provider not in LLM_PROVIDER_DEFAULT_BASE_URLS or self.provider in {"yandex", "github"}
            or self.maximum_token_rub is None or self.maximum_usd is not None
            or not set(self.methods) <= {"chat/completions", "responses"}
        ):
            raise ValueError("Unsupported Managed token route")
        return self


type RouteScope = tuple[str, str, str, BillingCostOrigin]


class RouterDeployment(StrictBaseModel):
    service_token: SecretStr = Field(repr=False, min_length=32)
    network: Identifier
    draining: StrictBool = False
    routes: list[RouterTarget] = Field(min_length=1)
    _index: dict[RouteScope, dict[str, list[RouterTarget]]] = PrivateAttr(default_factory=dict)

    def projects_for(self, company_id: str, user_id: str) -> list[str]:
        return sorted({project for owner, issuer, project, _ in self._index if (owner, issuer) == (company_id, user_id)})

    def for_scope(self, scope: RouteScope, models: Sequence[str] | None = None) -> Iterator[RouterTarget]:
        routes = self._index.get(scope)
        if routes:
            for model in routes if models is None else models:
                yield from routes.get(model, ())

    @model_validator(mode="after")
    def validate_deployment(self) -> Self:
        value = self.service_token.get_secret_value()
        if not value.isascii() or not value.isprintable() or any(ch.isspace() for ch in value):
            raise ValueError("Invalid Router service token")
        index: dict[RouteScope, dict[str, list[RouterTarget]]] = {}
        for target in self.routes:
            scope = (target.company_id, target.user_id, target.project_id, target.cost_origin)
            siblings = index.setdefault(scope, {}).setdefault(target.model_id, [])
            if any(not set(target.methods).isdisjoint(other.methods) for other in siblings):
                raise ValueError("Ambiguous Router route")
            siblings.append(target)
        self._index = index
        return self


@dataclass(frozen=True, slots=True)
class RouterConnection:
    target: RouterTarget
    methods: tuple[RouterMethod, ...]
    credential: SecretStr

    @property
    def revision(self) -> str:
        """Bind an admitted operation to the exact connection generation across replicas."""
        target = self.target
        identity = json.dumps([
            "router-connection-v1", target.company_id, target.project_id, target.provider,
            target.endpoint, target.provider_model, target.egress, target.revision, target.adapter,
        ], separators=(",", ":")).encode()
        # BYOK uses the stored ciphertext. Never decrypt a secret to compare revisions.
        return hmac.digest(self.credential.get_secret_value().encode(), identity, "sha256").hex()

    def wire_credential(self) -> JsonObject:
        value = self.credential.get_secret_value()
        if self.target.cost_origin == "company":
            value = decrypt_secret(value)
        if not value.isascii() or not value.isprintable() or not value or any(ch.isspace() for ch in value):
            raise ValueError("Invalid provider credential")
        match self.target.adapter:
            case "anthropic":
                return {"kind": "anthropic", "value": value}
            case "gemini":
                return {"kind": "google", "value": value}
            case "openrouter" | "openai_compatible":
                return {"kind": "authorization", "value": f"Bearer {value}"}


def resolve_connection(
    target: RouterTarget, providers: CompanyAIProviders, llm: LLMConfig,
) -> RouterConnection | None:
    """Resolve an explicit reference, never pick a replacement key from another payer."""
    if target.cost_origin == "company":
        try:
            custom = providers.find_custom(target.provider.removeprefix(CUSTOM_PROVIDER_REF_PREFIX))
        except KeyError:
            return None
        if (custom.base_url.rstrip("/") != target.endpoint or not custom.api_key_encrypted
                or custom.extra_request_headers or custom.extra_request_body):
            return None
        methods: tuple[RouterMethod, ...] = tuple(method for method in target.methods if (
            _CAPABILITIES[method] in custom.capabilities
            and custom.model_by_capability.get(_CAPABILITIES[method]) == target.provider_model
            and (method != "rerank" or custom.rerank_path in (None, "/rerank"))
        ))
        if not methods:
            return None
        return RouterConnection(target, methods, SecretStr(custom.api_key_encrypted))

    block = llm_provider_block(llm, target.provider)
    if block is None:
        return None
    url = block.base_url or LLM_PROVIDER_DEFAULT_BASE_URLS[target.provider]
    if url.rstrip("/") != target.endpoint:
        return None
    keys = collect_provider_api_keys(block)
    if not keys:
        return None
    return RouterConnection(target, tuple(target.methods), SecretStr(keys[0]))
