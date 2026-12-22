"""Signed execution context for one durable Flows chat turn."""

import hashlib
import json
from dataclasses import dataclass
from typing import Literal

from pydantic import Field

from core.ai.free_pool import PLATFORM_FREE_MODEL_SOURCE
from core.billing.router import Digest, Identifier
from core.capabilities.tokens import (
    CapabilityExecutionTokenClaims,
    execution_token_exp,
    issue_execution_token,
    verify_execution_claims,
)
from core.models.billing_models import BillingCostOrigin
from core.types import JsonObject

FLOW_PREFIX = "lnxf_"


def endpoint_digest(endpoint: str) -> Digest:
    return hashlib.sha256(endpoint.rstrip("/").encode()).hexdigest()


def _body_hash(body: bytes) -> str:
    digest = hashlib.sha256()
    for segment in (b"router-flow-body-v1", body):
        digest.update(len(segment).to_bytes(8, "big"))
        digest.update(segment)
    return digest.hexdigest()


class FlowClaims(CapabilityExecutionTokenClaims):
    executor: Identifier
    endpoint_digest: Digest
    provider: Identifier
    model: Identifier
    cost_origin: BillingCostOrigin
    free_pool: bool
    key_index: int = Field(ge=0)
    attempt: int = Field(ge=0)
    turn: int = Field(ge=0)
    purpose: Literal["chat", "summary"]

    @classmethod
    def authenticate(cls, token: str, digest: str | None) -> "FlowClaims":
        claims = verify_execution_claims(token.removeprefix(FLOW_PREFIX), cls)
        if (claims.audience != "router.flows" or not claims.user_id or not claims.source_node_id
                or not claims.durable_execution_branch_id or claims.durable_node_schedule_sequence is None
                or not claims.request_id or not digest or digest != claims.approved_argument_hash
                or claims.session_id != f"{claims.flow_id}:{claims.context_id}"
                or (claims.free_pool and claims.cost_origin != "platform")):
            raise ValueError("Invalid Router execution context")
        return claims

    def idempotency(self, attempt: int) -> Digest:
        # A changed prompt, candidate order, newly issued token or payer must not
        # create another first attempt. A summary has its own durable input.
        values = [
            "flows-v1", self.flow_id, self.session_id, self.task_id, self.durable_execution_branch_id,
            self.source_node_id, self.durable_node_schedule_sequence, self.purpose, self.turn,
            self.request_id if self.purpose == "summary" else None, attempt,
        ]
        return hashlib.sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class FlowTurn:
    url: str
    company_id: str
    initiator: str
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
    summary: bool

    def authorize(
        self, body: JsonObject, *, model: str, provider: str, source: str,
        cost_origin: str, key_index: int, attempt: int, endpoint: str,
    ) -> tuple[bytes, dict[str, str]]:
        if (cost_origin not in ("platform", "company") or body.get("model") != model
                or body.get("stream") is not True):
            raise ValueError("Invalid Router chat request")
        encoded = json.dumps(body, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
        claims = FlowClaims(
            company_id=self.company_id, user_id=self.initiator, executor=self.executor,
            flow_id=self.flow_id, branch_id=self.branch_id, session_id=self.session_id, task_id=self.task_id,
            context_id=self.context_id, channel="flows", request_id=self.activity_id,
            durable_execution_branch_id=self.execution_branch, durable_node_schedule_sequence=self.schedule,
            source_node_id=self.node_id, audience="router.flows", exp=execution_token_exp(180),
            restrict_capabilities=True, max_calls=1, approved_argument_hash=_body_hash(encoded),
            model=model, provider=provider, cost_origin=cost_origin, key_index=key_index,
            endpoint_digest=endpoint_digest(endpoint),
            free_pool=source == PLATFORM_FREE_MODEL_SOURCE, attempt=attempt, turn=self.iteration,
            purpose="summary" if self.summary else "chat",
        )
        return encoded, {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {FLOW_PREFIX}{issue_execution_token(claims)}",
        }


@dataclass(slots=True)
class FlowAttempt:
    turn: FlowTurn
    cost_origin: str
    key_index: int
    number: int
    operation_id: str | None = None
