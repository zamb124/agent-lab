"""Single-use model grants for scheduled Flows turns and authenticated proxy requests."""

import hashlib
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, replace
from typing import ClassVar, Literal, override

from pydantic import ConfigDict, Field

from core.ai.free_pool import PLATFORM_FREE_MODEL_SOURCE
from core.ai.platform_config import require_ai_platform
from core.billing.router import Digest, Identifier
from core.capabilities.models import CapabilityCallRequest
from core.capabilities.tokens import (
    CapabilityExecutionTokenClaims,
    SignedClaims,
    execution_identity_digest,
    execution_token_exp,
    issue_execution_token,
    verify_execution_claims,
    verify_execution_context,
)
from core.context import require_context
from core.models.base import StrictBaseModel
from core.models.billing_models import BillingCostOrigin
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.types import JsonObject

FLOW_PREFIX = "lnxf_"
_PROXY_PREFIX = FLOW_PREFIX + "proxy_"


def router_api_url() -> str:
    return require_ai_platform().server.get_service_url("router").rstrip("/") + "/v1"


type CapabilityJob = Literal["sandbox_codegen", "text_transform", "image_transform"]
type SystemJob = Literal["tool_catalog", "crawl_enrichment"]
_SYSTEM_CHANNELS: dict[str, str] = {"tool_catalog": "system", "crawl_enrichment": "search"}


class ProxyScope(StrictBaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True)

    kind: Literal["office_editor", "execution", "evaluation", "note_markdown", "provider_probe", "file_vision"] | SystemJob | CapabilityJob
    namespace: Identifier
    resource_id: Identifier

    @property
    def system_channel(self) -> str | None:
        return _SYSTEM_CHANNELS.get(self.kind)


def _digest(values: list[str | int | None]) -> Digest:
    return hashlib.sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest()


def endpoint_digest(endpoint: str) -> Digest:
    return hashlib.sha256(endpoint.rstrip("/").encode()).hexdigest()


def turn_body_digest(body: bytes) -> str:
    digest = hashlib.sha256()
    for segment in (b"router-flow-body-v1", body):
        digest.update(len(segment).to_bytes(8, "big"))
        digest.update(segment)
    return digest.hexdigest()


type TurnMethod = Literal["chat/completions", "images/generations", "generateContent"]


class SignedRoute(StrictBaseModel):
    method: TurnMethod
    image_index: int = Field(default=0, ge=0, le=3)
    endpoint_digest: Digest
    provider: Identifier
    model: Identifier
    cost_origin: BillingCostOrigin
    connection: Digest
    free_pool: bool = Field(strict=True)
    attempt: int = Field(ge=0)


class ProxyClaims(SignedClaims):
    route: SignedRoute
    audience: Literal["router.proxy"]
    company_id: Identifier
    user_id: Identifier
    scope: ProxyScope
    request_digest: Digest
    approved_argument_hash: Digest

    @property
    def executor(self) -> str:
        return self.user_id

    @property
    def principal(self) -> str:
        scope = self.scope
        return f"{scope.kind}:" + _digest([self.user_id, scope.namespace, scope.resource_id])

    def idempotency(self, attempt: int) -> Digest:
        return _digest(["proxy-v1", self.principal, self.request_digest, attempt])


type FlowPurpose = Literal["chat", "summary", "reflection", "image"]


class FlowClaims(CapabilityExecutionTokenClaims):
    route: SignedRoute
    executor: Identifier
    turn: int = Field(ge=0)
    purpose: FlowPurpose

    @property
    def principal(self) -> str:
        return f"flows:{self.flow_id}"

    @classmethod
    def authenticate(cls, token: str) -> "FlowClaims":
        claims = verify_execution_claims(token.removeprefix(FLOW_PREFIX), cls)
        if (claims.audience != "router.flows" or not claims.user_id or not claims.source_node_id
                or not claims.durable_execution_branch_id or claims.durable_node_schedule_sequence is None
                or not claims.request_id or claims.session_id != f"{claims.flow_id}:{claims.context_id}"):
            raise ValueError("Invalid Router execution context")
        return claims

    def idempotency(self, attempt: int) -> Digest:
        # A changed prompt, candidate order, newly issued token or payer must not
        # create another first attempt. A summary has its own durable input.
        return _digest([
            "flows-v1", self.flow_id, self.session_id, self.task_id, self.durable_execution_branch_id,
            self.source_node_id, self.durable_node_schedule_sequence, self.purpose, self.turn,
            self.request_id if self.purpose == "summary" else None, attempt,
        ])


def turn_idempotency(claims: FlowClaims | ProxyClaims, attempt: int) -> Digest:
    key = claims.idempotency(attempt)
    return _digest([key, "image", claims.route.image_index]) if claims.route.image_index else key


def authenticate_turn(token: str, digest: str | None) -> FlowClaims | ProxyClaims:
    if not token.startswith(FLOW_PREFIX) or not digest:
        raise ValueError("Missing Router turn grant or digest")
    claims = (
        verify_execution_claims(token.removeprefix(_PROXY_PREFIX), ProxyClaims)
        if token.startswith(_PROXY_PREFIX) else FlowClaims.authenticate(token)
    )
    if digest != claims.approved_argument_hash or (claims.route.free_pool and claims.route.cost_origin != "platform"):
        raise ValueError("Invalid Router turn context")
    return claims


@dataclass(frozen=True, slots=True)
class RouterTurn(ABC):
    url: str
    company_id: str
    initiator: str

    def authorize(
        self, body: JsonObject, *, model: str, provider: str, source: str,
        cost_origin: str, connection: Digest, attempt: int, endpoint: str, method: TurnMethod = "chat/completions",
        image_index: int = 0,
    ) -> tuple[bytes, dict[str, str]]:
        native = method == "generateContent"
        if (cost_origin not in ("platform", "company")
                or (source == PLATFORM_FREE_MODEL_SOURCE and cost_origin != "platform")
                or (not native and (body.get("model") != model or image_index != 0))
                or (native and ("model" in body or provider != "google"))
                or (method == "chat/completions" and body.get("stream") is not True)
                or (method != "chat/completions" and (
                    "stream" in body or source == PLATFORM_FREE_MODEL_SOURCE
                ))):
            raise ValueError("Invalid Router turn request")
        encoded = json.dumps(body, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
        route = SignedRoute(
            method=method, model=model, provider=provider, cost_origin=cost_origin, image_index=image_index,
            connection=connection, free_pool=source == PLATFORM_FREE_MODEL_SOURCE,
            endpoint_digest=endpoint_digest(endpoint), attempt=attempt,
        )
        token = self._token(route, turn_body_digest(encoded))
        return encoded, {"Content-Type": "application/json", "Authorization": f"Bearer {token}"}

    @abstractmethod
    def _token(self, route: SignedRoute, digest: Digest) -> str: ...


@dataclass(frozen=True, slots=True)
class ProxyTurn(RouterTurn):
    scope: ProxyScope
    request_digest: Digest

    def part(self, index: int) -> "ProxyTurn":
        """Stable identity per file, chunk or attempt under the same authorization."""
        if index < 0:
            raise ValueError("Negative Router part index")
        return replace(self, request_digest=_digest([self.request_digest, index]))

    @classmethod
    def for_capability(cls, request: CapabilityCallRequest, *, kind: CapabilityJob) -> "ProxyTurn":
        execution = request.context
        _ = verify_execution_context(execution)
        actor = require_context()
        if actor.active_company is None or actor.active_company.company_id != execution.company_id or (
            actor.user.user_id != execution.user_id
        ):
            raise PermissionError("Router actor differs from the signed execution context")
        return cls.for_request(
            company_id=execution.company_id, user_id=actor.user.user_id,
            scope=ProxyScope(kind=kind, namespace=actor.active_namespace, resource_id=execution.flow_id),
            request_id=_digest([execution_identity_digest(execution), request.name]),
        )

    @classmethod
    def for_system_job(cls, *, kind: SystemJob, resource_id: str, request_id: str) -> "ProxyTurn":
        ctx = require_context()
        scope = ProxyScope(kind=kind, namespace=ctx.active_namespace, resource_id=resource_id)
        if (scope.system_channel is None or ctx.channel != scope.system_channel
                or ctx.active_company is None or ctx.active_company.company_id != SYSTEM_COMPANY_ID):
            raise ValueError(f"{kind} requires the system job context")
        return cls.for_request(
            company_id=ctx.active_company.company_id, user_id=ctx.user.user_id, scope=scope, request_id=request_id,
        )

    @classmethod
    def for_request(cls, *, company_id: str, user_id: str, scope: ProxyScope, request_id: str) -> "ProxyTurn":
        if not request_id.strip():
            raise ValueError("Router requires a nonempty request ID")
        return cls(
            url=router_api_url(), company_id=company_id, initiator=user_id, scope=scope,
            request_digest=hashlib.sha256(request_id.encode("utf-8")).hexdigest(),
        )

    @override
    def _token(self, route: SignedRoute, digest: Digest) -> str:
        claims = ProxyClaims(
            route=route, exp=execution_token_exp(180), audience="router.proxy", company_id=self.company_id, user_id=self.initiator,
            scope=self.scope, request_digest=self.request_digest, approved_argument_hash=digest,
        )
        return _PROXY_PREFIX + issue_execution_token(claims)


@dataclass(frozen=True, slots=True)
class FlowTurn(RouterTurn):
    executor: str
    flow_id: str
    branch_id: str
    session_id: str
    task_id: str
    context_id: str
    execution_branch: str
    schedule: int
    node_id: str
    activity_id: str
    iteration: int
    purpose: FlowPurpose

    @override
    def _token(self, route: SignedRoute, digest: Digest) -> str:
        claims = FlowClaims(
            route=route, exp=execution_token_exp(180), company_id=self.company_id, user_id=self.initiator, executor=self.executor,
            flow_id=self.flow_id, branch_id=self.branch_id, session_id=self.session_id, task_id=self.task_id,
            context_id=self.context_id, channel="flows", request_id=self.activity_id,
            durable_execution_branch_id=self.execution_branch, durable_node_schedule_sequence=self.schedule,
            source_node_id=self.node_id, audience="router.flows",
            restrict_capabilities=True, max_calls=1, approved_argument_hash=digest,
            turn=self.iteration, purpose=self.purpose,
        )
        return FLOW_PREFIX + issue_execution_token(claims)


@dataclass(slots=True)
class FlowAttempt:
    turn: RouterTurn
    cost_origin: str
    connection: Digest
    number: int
    operation_id: str | None = None
    first_output_ms: float | None = None
