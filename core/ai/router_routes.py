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
    CUSTOM_PROVIDER_SLUG,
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


class FlowPoolGrant(StrictBaseModel):
    """A workflow may use the current free catalog, never an arbitrary destination."""

    company_id: Identifier
    user_id: Identifier
    flow_id: Identifier
    project_id: RouterProjectId
    egress: Literal["direct", "proxy"]


class RouterTarget(StrictBaseModel):
    """Trusted deployment grant, never constructed from a public model request."""

    company_id: Identifier
    project_id: RouterProjectId
    user_id: Identifier
    flow_id: Identifier | None = None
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
    def runtime_provider(self) -> str:
        return CUSTOM_PROVIDER_SLUG if self.cost_origin == "company" else self.provider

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
    routes: list[RouterTarget] = Field(default_factory=list)
    flow_pools: list[FlowPoolGrant] = Field(default_factory=list)
    _pools: dict[tuple[str, str, str], FlowPoolGrant] = PrivateAttr(default_factory=dict)
    _flows: dict[tuple[str, str, str, str, str], RouterTarget] = PrivateAttr(default_factory=dict)

    def free_pool(self, company: str, user: str, flow: str) -> FlowPoolGrant | None:
        return self._pools.get((company, user, flow))

    def flow_route(self, company: str, user: str, flow: str, provider: str, model: str) -> RouterTarget | None:
        return self._flows.get((company, user, flow, provider, model))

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
        if not self.routes and not self.flow_pools:
            raise ValueError("Missing Router grants")
        self._flows = {}
        self._pools = {}
        projects: dict[tuple[str, str, str], str] = {}
        for pool in self.flow_pools:
            owner = (pool.company_id, pool.user_id, pool.flow_id)
            if owner in self._pools:
                raise ValueError("Ambiguous Router pool")
            self._pools[owner] = pool
            projects[owner] = pool.project_id
        for target in self.routes:
            if target.flow_id is not None:
                owner = (target.company_id, target.user_id, target.flow_id)
                key = (*owner, target.runtime_provider, target.provider_model)
                if (key in self._flows or target.methods != ["chat/completions"] or target.model_id != target.provider_model
                        or projects.setdefault(owner, target.project_id) != target.project_id):
                    raise ValueError("Ambiguous Router workflow grant")
                self._flows[key] = target
                continue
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
    target: RouterTarget, providers: CompanyAIProviders, llm: LLMConfig, *, key_index: int = 0,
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
    if not 0 <= key_index < len(keys):
        return None
    return RouterConnection(target, tuple(target.methods), SecretStr(keys[key_index]))
