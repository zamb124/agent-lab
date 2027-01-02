"""Approved application routes. Provider credentials remain with their existing owners."""

import hashlib
import hmac
import json
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from itertools import groupby
from typing import Literal, Self

from linnex_native import trusted_router_url
from pydantic import Field, PrivateAttr, SecretStr, StrictBool, StrictInt, model_validator

from core.ai.company_settings import decrypt_secret
from core.ai.company_settings.schema import (
    CUSTOM_PROVIDER_REF_PREFIX,
    CUSTOM_PROVIDER_SLUG,
    CompanyAIProviders,
    CompanyLLMOverride,
    task_connection_id,
)
from core.ai.llm_config import llm_connection_error, router_connection_id
from core.ai.providers import (
    LLM_CAPABILITIES,
    LLM_PROVIDER_DEFAULT_BASE_URLS,
    PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS,
    AICapability,
)
from core.ai.router_flow import ProxyScope
from core.billing.router import Digest, Identifier, Money
from core.config import LLMConfig
from core.config.llm_openai_compat import (
    collect_provider_api_keys,
    llm_provider_block,
    resolve_provider_openai_v1_base_url,
)
from core.config.models import FreeProviderQuota
from core.models.base import StrictBaseModel
from core.models.billing_models import BillingCostOrigin
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.models.router_key import (
    ROUTER_METHOD_CAPABILITIES,
    ModelName,
    RouterChatProfile,
    RouterMethod,
    RouterProjectId,
    RouterPublication,
    RouterRecipientChoice,
)
from core.search.public import PUBLIC_SEARCH_FLOW_ID, PUBLIC_SEARCH_SESSION_ISSUER
from core.types import JsonObject
from core.utils.time import Instant, utcnow

type RouterAdapter = Literal["openai_compatible", "openrouter", "requesty", "anthropic", "gemini", "caila"]

_COMPATIBLE_METHODS: set[RouterMethod] = {
    "chat/completions", "responses", "embeddings", "images/generations", "images/edits",
    "rerank", "audio/transcriptions", "audio/speech",
}

_METHODS: dict[RouterAdapter, set[RouterMethod]] = {
    "openai_compatible": _COMPATIBLE_METHODS,
    "caila": _COMPATIBLE_METHODS,
    "openrouter": {"chat/completions", "responses", "embeddings", "rerank", "images/generations", "images/edits"},
    "requesty": {"chat/completions"},
    "anthropic": {"messages"},
    "gemini": {"generateContent", "streamGenerateContent"},
}


type InternalScope = str | ProxyScope


class RouteOwner(StrictBaseModel):
    company_id: Identifier
    user_id: Identifier
    project_id: RouterProjectId
    flow_id: Identifier | None = None
    proxy_scope: ProxyScope | None = None
    egress: Literal["direct", "proxy"]

    @property
    def internal_scope(self) -> InternalScope | None:
        return self.proxy_scope or self.flow_id

    @model_validator(mode="after")
    def single_owner(self) -> Self:
        if self.flow_id is not None and self.proxy_scope is not None:
            raise ValueError("Ambiguous Router principal")
        if self.proxy_scope and self.company_id != SYSTEM_COMPANY_ID and (
            self.proxy_scope.system_channel is not None or self.proxy_scope.kind == "provider_probe"
        ):
            raise ValueError(f"{self.proxy_scope.kind} requires the system company")
        return self


class FlowPoolGrant(RouteOwner):
    """A workflow may use the current free catalog, never an arbitrary destination."""

    @model_validator(mode="after")
    def require_owner(self) -> Self:
        if self.internal_scope is None:
            raise ValueError("Free pool requires an internal principal")
        return self


class ModelBinding(StrictBaseModel):
    """Operator attestation for this specific version, endpoint and chat profile."""

    version: ModelName
    profile: RouterChatProfile
    evidence: Identifier
    verified_revision: Identifier
    verified_at: Instant
    valid_until: Instant
    priority: StrictInt = Field(ge=1, le=65535)

    @model_validator(mode="after")
    def check_version(self) -> Self:
        if self.version.lower() in {"auto", "latest", "default", "free"} or self.valid_until <= self.verified_at:
            raise ValueError("Invalid model version or verification window")
        return self

    def covers(self, revision: str) -> bool:
        return revision == self.verified_revision and self.verified_at <= utcnow() < self.valid_until


class RouterTarget(RouteOwner):
    """Trusted deployment grant, never constructed from a public model request."""

    model_id: ModelName
    methods: list[RouterMethod] = Field(min_length=1)
    revision: Identifier
    binding: ModelBinding | None = None
    provider: Identifier
    custom_adapter: RouterAdapter | None = None
    byok_task: AICapability | None = None
    connection_ref: ModelName | None = None
    provider_model: ModelName
    endpoint: Identifier
    maximum_usd: Money | None = None
    maximum_token_rub: Money | None = None

    @property
    def cost_origin(self) -> BillingCostOrigin:
        return "company" if self.byok_task or self.provider.startswith(CUSTOM_PROVIDER_REF_PREFIX) else "platform"

    @property
    def publication_ref(self) -> str:
        """Opaque reference to this exact deployment grant, independent of list order."""
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()

    @property
    def catalog_id(self) -> str | None:
        return None if self.provider.startswith(CUSTOM_PROVIDER_REF_PREFIX) else f"{self.provider}:{self.provider_model}"

    @property
    def runtime_provider(self) -> str:
        return CUSTOM_PROVIDER_SLUG if self.provider.startswith(CUSTOM_PROVIDER_REF_PREFIX) else self.provider

    @property
    def adapter(self) -> RouterAdapter:
        if self.provider == "google" and self.methods == ["generateContent"]:
            return "gemini"
        if self.provider == "openrouter":
            return "openrouter"
        if self.provider == "requesty":
            return "requesty"
        if self.provider == "caila":
            return "caila"
        return self.custom_adapter or "openai_compatible"

    @model_validator(mode="after")
    def validate_route(self) -> Self:
        if self.connection_ref is not None and (
            self.binding is None or self.byok_task != AICapability.LLM_CHAT
        ):
            raise ValueError("A company connection requires a verified BYOK chat publication")
        if self.binding is not None and (
            self.internal_scope is not None or self.methods != ["chat/completions"]
            or self.adapter not in ("openai_compatible", "caila") or self.byok_task not in (None, AICapability.LLM_CHAT)
        ):
            raise ValueError("Model publications require the public OpenAI-compatible chat profile")
        if not trusted_router_url(self.endpoint) or self.endpoint != self.endpoint.strip().rstrip("/"):
            raise ValueError("Invalid Router endpoint")
        if self.byok_task is not None:
            if self.adapter == "gemini":
                if (self.internal_scope is None or self.provider != "google" or self.custom_adapter is not None
                        or self.byok_task not in (AICapability.IMAGE_GEN, AICapability.IMAGE_EDIT)):
                    raise ValueError("Invalid native Google image task")
            elif (isinstance(self, VerifiedPoolTarget) or self.provider not in LLM_PROVIDER_DEFAULT_BASE_URLS
                    or self.provider == "yandex" or self.byok_task not in LLM_CAPABILITIES
                    or self.custom_adapter is not None or any(
                        method != "chat/completions" and ROUTER_METHOD_CAPABILITIES[method] != self.byok_task
                        for method in self.methods
                    )):
                raise ValueError("Invalid built-in BYOK task")
        if self.custom_adapter == "caila":
            raise ValueError("The Caila adapter requires a built-in Caila grant")
        if self.cost_origin != "company" and self.custom_adapter is not None:
            raise ValueError("Only BYOK accepts a custom adapter")
        if len(set(self.methods)) != len(self.methods) or not set(self.methods) <= _METHODS[self.adapter]:
            raise ValueError("Unsupported Router adapter method")
        if self.adapter == "gemini" and any(
            value in {".", ".."} or not re.fullmatch(r"[a-zA-Z0-9_.-]+", value)
            for value in (self.provider_model, self.model_id)
        ):
            raise ValueError("Invalid Gemini model segment")
        if isinstance(self, VerifiedPoolTarget):
            if (self.provider not in PLATFORM_FREE_MODEL_CANDIDATE_PROVIDER_SLUGS or self.internal_scope is None
                    or self.methods != ["chat/completions"] or self.maximum_usd is not None
                    or self.maximum_token_rub is not None):
                raise ValueError("Invalid free pool target")
        elif self.proxy_scope and self.proxy_scope.kind in ("crawl_enrichment", "provider_probe"):
            raise ValueError(f"{self.proxy_scope.kind} requires the verified free pool")
        elif self.cost_origin == "company":
            if (
                not self.provider.removeprefix(CUSTOM_PROVIDER_REF_PREFIX)
                or self.maximum_usd is not None or self.maximum_token_rub is not None
            ):
                raise ValueError("Invalid BYOK route")
        elif self.provider == "openrouter":
            if self.maximum_usd is None or self.maximum_token_rub is not None:
                raise ValueError("Invalid OpenRouter route")
        elif self.adapter == "gemini":
            if self.internal_scope is None or self.maximum_token_rub is None or self.maximum_usd is not None:
                raise ValueError("Google image generation requires an internal token grant")
        elif (
            self.provider not in LLM_PROVIDER_DEFAULT_BASE_URLS or self.provider == "yandex"
            or self.maximum_token_rub is None or self.maximum_usd is not None
            or not set(self.methods) <= {"chat/completions", "responses"}
        ):
            raise ValueError("Unsupported Managed token route")
        return self


class VerifiedPoolTarget(RouterTarget):
    """Ephemeral target resolved from the verified snapshot, never a deployment grant."""

    free_quota: FreeProviderQuota | None = None


type RouteScope = tuple[str, str, str, BillingCostOrigin]
type FlowIndex = dict[tuple[str, str, InternalScope, BillingCostOrigin, str, str, str], tuple[RouterTarget, ...]]
type PoolIndex = dict[tuple[str, str, InternalScope], FlowPoolGrant]


@dataclass(frozen=True, slots=True)
class PublishedRoutes:
    """Compiled once per deployment. A scope can narrow a grant but never extend it."""

    publication: RouterPublication
    recipients: dict[str, tuple[str, str | None]]

    def permits(self, choice: str | None, target: RouterTarget) -> bool:
        if choice == self.publication.publication_id:
            return True
        pin = self.recipients.get(choice) if choice else None
        return pin is not None and pin[0] == target.provider and (pin[1] is None or pin[1] == target.connection_ref)

    def preview(self, candidates: tuple["RouterConnection", ...]) -> RouterPublication:
        labels = {(c.target.provider, c.target.connection_ref): c.provider_label for c in candidates}
        choices = [
            RouterRecipientChoice(
                choice_id=choice, provider=provider, connection_label=labels[provider, ref] if ref else None,
            )
            for choice, (provider, ref) in self.recipients.items()
        ]
        return self.publication.model_copy(update={"choices": choices})


class PublicFlowGrant(StrictBaseModel):
    """Delegate a subset of a single existing workflow grant to one publication."""

    embed_id: Identifier
    issuer: Identifier
    branch_id: Identifier
    company_id: Identifier
    flow_id: Identifier
    user_id: Identifier
    project_id: RouterProjectId
    payment: Literal["free", "platform", "company"]
    local_search_rerank: StrictBool = False


class RouterDeployment(StrictBaseModel):
    service_token: SecretStr | None = Field(default=None, repr=False, min_length=32)
    offer_key: SecretStr | None = Field(default=None, repr=False, min_length=32)
    network: Identifier
    draining: StrictBool = False
    inference_project: RouterProjectId | None = None
    routes: list[RouterTarget] = Field(default_factory=list)
    flow_pools: list[FlowPoolGrant] = Field(default_factory=list)
    public_flows: list[PublicFlowGrant] = Field(default_factory=list)
    _embeds: dict[tuple[str, str], PublicFlowGrant] = PrivateAttr(default_factory=dict)
    _pools: PoolIndex = PrivateAttr(default_factory=dict)
    _flows: FlowIndex = PrivateAttr(default_factory=dict)

    def allows_local_rerank(self, grant: PublicFlowGrant) -> bool:
        return (grant.local_search_rerank and grant.company_id == SYSTEM_COMPANY_ID
                and grant.issuer == PUBLIC_SEARCH_SESSION_ISSUER and grant.flow_id == PUBLIC_SEARCH_FLOW_ID
                and grant.project_id == self.inference_project)

    def public_flow(self, embed_id: str, issuer: str) -> PublicFlowGrant | None:
        return self._embeds.get((embed_id, issuer))

    def free_pool(self, company: str, user: str, flow: InternalScope) -> FlowPoolGrant | None:
        return self._pools.get((company, user, flow))

    def flow_routes(
        self, company: str, user: str, flow: InternalScope, payer: BillingCostOrigin, provider: str, model: str, method: str,
    ) -> tuple[RouterTarget, ...]:
        return self._flows.get((company, user, flow, payer, provider, model, method), ())

    _index: dict[RouteScope, dict[str, dict[str, RouterTarget]]] = PrivateAttr(default_factory=dict)
    _publications: dict[tuple[RouteScope, str], PublishedRoutes] = PrivateAttr(default_factory=dict)

    def published_routes(self, scope: RouteScope, model: str) -> PublishedRoutes | None:
        return self._publications.get((scope, model))

    def publication(self, scope: RouteScope, model: str) -> RouterPublication | None:
        group = self.published_routes(scope, model)
        return group.publication if group else None

    @staticmethod
    def _publish(members: list[RouterTarget]) -> PublishedRoutes:
        # Configuration order is immaterial. A priority belongs to exactly one recipient.
        contracts: set[tuple[str, RouterChatProfile]] = {
            (item.binding.version, item.binding.profile) for item in members if item.binding
        }
        ranked = {item.binding.priority: item for item in members if item.binding}
        if (len(contracts) != 1 or len(ranked) != len(members) or len(members) > 16
                or (len(members) == 1 and members[0].connection_ref is None)
                or len({item.maximum_token_rub for item in members}) != 1):
            raise ValueError("Conflicting Router model publication")
        members[:] = [ranked[priority] for priority in sorted(ranked)]
        providers: list[str] = []
        pins: list[tuple[str, str | None]] = []
        for provider, group in groupby(members, lambda item: item.provider):
            targets = list(group)
            refs = [target.connection_ref for target in targets]
            if (provider in providers or len(set(refs)) != len(refs)
                    or (len(refs) > 1 and None in refs)
                    or len({(t.provider_model, t.endpoint, t.egress) for t in targets}) != 1):
                raise ValueError("Ambiguous Router provider connections")
            providers.append(provider)
            pins.append((provider, None))
            pins.extend((provider, ref) for ref in refs if ref)
        # Never include credentials. A technical key rotation preserves the approved set.
        # Pin the attested revision in binding. A different live revision removes
        # that member from dispatch without invalidating the other approvals.
        terms = json.dumps(
            [item.model_dump(mode="json", exclude={"revision"} if item.connection_ref else {"revision", "connection_ref"})
             for item in members],
            sort_keys=True, separators=(",", ":"),
        )
        (version, profile), = contracts
        if profile == "vision_chat_v1" and any(target.cost_origin != "company" for target in members):
            raise ValueError("Vision publications require BYOK until the image price is covered by admission")
        publication = RouterPublication(
            publication_id=hashlib.sha256(terms.encode()).hexdigest(), version=version,
            profile=profile, providers=providers,
        )
        return PublishedRoutes(publication, {
            hashlib.sha256(json.dumps([publication.publication_id, *pin]).encode()).hexdigest(): pin
            for pin in pins
        })

    def projects_for(self, company_id: str, user_id: str) -> list[str]:
        return sorted({project for owner, issuer, project, _ in self._index if (owner, issuer) == (company_id, user_id)})

    def for_scope(
        self, scope: RouteScope, models: Sequence[str] | None = None, *, references: dict[str, str] | None = None,
    ) -> Iterator[RouterTarget]:
        routes = self._index.get(scope)
        if not routes:
            return
        for model in routes if models is None else models:
            if not (members := routes.get(model)):
                continue
            if references is None:
                yield from members.values()
            elif (ref := references.get(model)) and (target := members.get(ref)) and target.publication_ref == ref:
                # Reject an in-place change to the grant since this deployment was indexed.
                yield target

    def offer_secret(self) -> SecretStr:
        secret = self.offer_key or self.service_token
        if not secret:
            raise ValueError("Missing Router offer key")
        return secret

    @model_validator(mode="after")
    def validate_deployment(self) -> Self:
        if self.service_token is not None and self.offer_key is not None:
            raise ValueError("Publisher-only mode must not have a control token")
        value = self.offer_secret().get_secret_value()
        if not value.isascii() or not value.isprintable() or any(ch.isspace() for ch in value):
            raise ValueError("Invalid Router service token or offer key")
        index: dict[RouteScope, dict[str, list[RouterTarget]]] = {}
        if not self.routes and not self.flow_pools and not self.inference_project:
            raise ValueError("Missing Router grants")
        flows: FlowIndex = {}
        pools: PoolIndex = {}
        projects: dict[tuple[str, str, InternalScope], str] = {}
        for pool in self.flow_pools:
            if (scope_id := pool.internal_scope) is None:
                raise ValueError("Missing Router pool principal")
            owner = (pool.company_id, pool.user_id, scope_id)
            if owner in pools:
                raise ValueError("Ambiguous Router pool")
            pools[owner] = pool
            projects[owner] = pool.project_id
        for target in self.routes:
            if isinstance(target, VerifiedPoolTarget):
                raise ValueError("A free pool target must be resolved at admission")
            if (scope_id := target.internal_scope) is not None:
                owner = (target.company_id, target.user_id, scope_id)
                if (not set(target.methods) <= {"chat/completions", "images/generations", "generateContent"}
                        or ("generateContent" in target.methods and target.provider != "google")
                        or target.model_id != target.provider_model
                        or projects.setdefault(owner, target.project_id) != target.project_id):
                    raise ValueError("Ambiguous Router workflow grant")
                for method in target.methods:
                    key = (*owner, target.cost_origin, target.runtime_provider, target.provider_model, method)
                    group = flows.get(key, ())
                    if any(item.provider == target.provider and item.byok_task == target.byok_task for item in group):
                        raise ValueError("Ambiguous Router workflow grant")
                    flows[key] = (*group, target)
                continue
            scope = (target.company_id, target.user_id, target.project_id, target.cost_origin)
            siblings = index.setdefault(scope, {}).setdefault(target.model_id, [])
            if target.binding is None and any(not set(target.methods).isdisjoint(other.methods) for other in siblings):
                raise ValueError("Ambiguous Router route")
            siblings.append(target)
        publications = {
            (scope, model): self._publish(members)
            for scope, routes in index.items() for model, members in routes.items()
            if any(item.binding is not None for item in members)
        }
        embeds: dict[tuple[str, str], PublicFlowGrant] = {}
        for grant in self.public_flows:
            if grant.local_search_rerank and not self.allows_local_rerank(grant):
                raise ValueError("Local rerank requires the System public search publication and inference project")
            binding = (grant.embed_id, grant.issuer)
            owner = (grant.company_id, grant.user_id, grant.flow_id)
            if binding in embeds or projects.get(owner) != grant.project_id:
                raise ValueError("Missing or ambiguous public workflow principal")
            if grant.payment == "free":
                if owner not in pools:
                    raise ValueError("Public workflow requires an explicit Free grant")
            elif not any(key[:3] == owner and key[3] == grant.payment and key[6] == "chat/completions"
                         for key in flows):
                raise ValueError("Public workflow has no matching chat grant")
            embeds[binding] = grant
        self._embeds = embeds
        self._flows = flows
        self._pools = pools
        self._publications = publications
        # _publish has already put each group in its verified priority order.
        self._index = {
            scope: {model: {member.publication_ref: member for member in members} for model, members in routes.items()}
            for scope, routes in index.items()
        }
        return self


@dataclass(frozen=True, slots=True)
class RouterConnection:
    target: RouterTarget
    methods: tuple[RouterMethod, ...]
    credential: SecretStr
    provider_label: str | None = None

    @property
    def revision(self) -> str:
        """Bind an admitted operation to the exact connection generation across replicas."""
        target = self.target
        identity = json.dumps([
            "router-connection-v1", target.company_id, target.project_id, target.provider,
            target.endpoint, target.provider_model, target.egress, target.revision, target.adapter,
            *([target.byok_task] if target.byok_task else []),
            *([target.connection_ref] if target.connection_ref else []),
        ], separators=(",", ":")).encode()
        # BYOK uses the stored ciphertext. Never decrypt a secret to compare revisions.
        return hmac.digest(self.credential.get_secret_value().encode(), identity, "sha256").hex()

    @property
    def turn_connection(self) -> str:
        key = self.credential.get_secret_value()
        if task := self.target.byok_task:
            return task_connection_id(AICapability(task), self.target.provider, key)
        return router_connection_id(self.target.provider, key)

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
            case "openrouter" | "requesty" | "openai_compatible" | "caila":
                return {"kind": "authorization", "value": f"Bearer {value}"}


def resolve_connection(
    target: RouterTarget, providers: CompanyAIProviders, llm: LLMConfig, *, connection: Digest | None = None,
) -> RouterConnection | None:
    """Resolve an explicit reference, never pick a replacement key from another payer."""
    if (target.internal_scope is not None) != (connection is not None):
        return None
    return _resolve(target, providers, llm, connection)


def publication_connection(
    target: RouterTarget, providers: CompanyAIProviders, llm: LLMConfig,
) -> RouterConnection | None:
    """Only the out-of-band publisher may discover the active signed-turn generation."""
    if target.internal_scope is None or isinstance(target, VerifiedPoolTarget):
        raise ValueError("Expected an explicit internal Router grant")
    return _resolve(target, providers, llm, None)


def _resolve(
    target: RouterTarget, providers: CompanyAIProviders, llm: LLMConfig, connection: Digest | None,
) -> RouterConnection | None:
    if target.connection_ref is not None:
        saved = providers.connections.get(target.connection_ref)
        if (saved is None or saved.provider != target.provider or target.binding is None
                or target.byok_task != AICapability.LLM_CHAT or connection is not None):
            return None
        endpoint = saved.base_url or resolve_provider_openai_v1_base_url(llm, target.provider)
        if endpoint.rstrip("/") != target.endpoint:
            return None
        return RouterConnection(target, tuple(target.methods), SecretStr(saved.api_key_encrypted), saved.label)
    if target.byok_task is not None:
        task = AICapability(target.byok_task)
        override = providers.get_capability_override(task)
        if (not isinstance(override, CompanyLLMOverride) or override.provider != target.provider
                or override.model != target.provider_model or not override.api_key_encrypted
                or override.extra_request_headers or override.folder_id):
            return None
        if target.adapter == "gemini":
            endpoint = override.base_url or (llm.google.native_base_url if llm.google else "")
        else:
            endpoint = override.base_url or resolve_provider_openai_v1_base_url(llm, target.provider)
        if endpoint.rstrip("/") != target.endpoint:
            return None
        if connection is not None and not hmac.compare_digest(override.connection_id(task) or "", connection):
            return None
        return RouterConnection(target, tuple(target.methods), SecretStr(override.api_key_encrypted))
    if target.cost_origin == "company":
        try:
            custom = providers.find_custom(target.provider.removeprefix(CUSTOM_PROVIDER_REF_PREFIX))
        except KeyError:
            return None
        if (custom.base_url.rstrip("/") != target.endpoint or not custom.api_key_encrypted
                or llm_connection_error(custom.extra_request_headers, custom.extra_request_body)):
            return None
        methods: tuple[RouterMethod, ...] = tuple(method for method in target.methods if (
            ROUTER_METHOD_CAPABILITIES[method] in custom.capabilities
            and custom.model_by_capability.get(ROUTER_METHOD_CAPABILITIES[method]) == target.provider_model
            and (method != "rerank" or custom.rerank_path in (None, "/rerank"))
        ))
        if not methods:
            return None
        if connection is not None and not hmac.compare_digest(
            router_connection_id(target.provider, custom.api_key_encrypted), connection,
        ):
            return None
        return RouterConnection(target, methods, SecretStr(custom.api_key_encrypted), custom.label)

    block = llm_provider_block(llm, target.provider)
    if block is None:
        return None
    if target.adapter == "gemini":
        if llm.google is None:
            return None
        url = llm.google.native_base_url
    else:
        url = block.base_url or LLM_PROVIDER_DEFAULT_BASE_URLS[target.provider]
    if url.rstrip("/") != target.endpoint:
        return None
    keys = collect_provider_api_keys(block)
    if connection is not None:
        if not isinstance(target, VerifiedPoolTarget) or (target.proxy_scope is not None and target.proxy_scope.kind == "provider_probe"):
            keys = keys[:1]
        keys = [key for key in keys if hmac.compare_digest(router_connection_id(target.provider, key), connection)]
    if not keys:
        return None
    return RouterConnection(target, tuple(target.methods), SecretStr(keys[0]))
