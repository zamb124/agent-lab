"""Explicit user decisions for agent proposals. Only the browser can commit."""

import json
from dataclasses import replace
from datetime import timedelta
from functools import partial
from hashlib import sha256
from time import time
from typing import Literal, final
from uuid import uuid4

from pydantic import BaseModel, Field

from core.capabilities.action_engine import ActionEngine, PendingAction
from core.capabilities.catalog import DOMAINS, PlatformDomains, connected_routes
from core.capabilities.domain import ConnectedMethod, ReviewedMethod, contract_fingerprint
from core.capabilities.models import CapabilityDefinition, DelegatedRead
from core.clients.sandbox_client import SandboxClient
from core.context import require_active_company, require_context
from core.identity.mcp_access import SCOPES, Grant, McpAccess, grant_key, review_path
from core.models.base import StrictBaseModel
from core.types import JsonObject, model_json_object
from core.utils.time import InstantText, format_instant, parse_instant

REVIEW_SECONDS = 600


class ActionLookup(StrictBaseModel):
    pending_action_id: str = Field(pattern=r"^[0-9a-f]{64}$")


class ActionReceipt(ActionLookup):
    status: Literal["pending_approval", "applied", "rejected"]
    review_url: str
    expires_at: InstantText
    result: dict[str, str] | None = None


ACTION_STATUS = CapabilityDefinition(
    name="action.status",
    tool_id="action_status",
    sdk_namespace="action",
    sdk_method="status",
    title="Proposal status",
    description="Check a proposal from this connection. Cannot approve or change it.",
    input_schema=ActionLookup.model_json_schema(),
    output_schema=ActionReceipt.model_json_schema(),
)


def _proposal(definition: CapabilityDefinition, payload: type[BaseModel]) -> CapabilityDefinition:
    return definition.model_copy(
        update={
            "title": "Propose · " + definition.title,
            "description": "Propose only. Share review_url with the user. Only they may approve in Linnex within 10 minutes. Check action.status before reporting success. "
            + (payload.__doc__ or definition.description),
            "input_schema": payload.model_json_schema(),
            "output_schema": ActionReceipt.model_json_schema(),
        }
    )


def review_definitions() -> list[CapabilityDefinition]:
    return [
        _proposal(op.definition, op.review_payload)
        for domain in DOMAINS
        for op in domain
        if op.review_payload is not None
    ]


def _receipt(issuer: str, action: PendingAction) -> JsonObject:
    return model_json_object(
        ActionReceipt.model_validate(
            {
                "pending_action_id": action.pending_action_id,
                "expires_at": format_instant(parse_instant(action.created_at) + timedelta(seconds=REVIEW_SECONDS)),
                "review_url": issuer
                + review_path(action.pending_action_id, str(action.target["namespace"])),
                "status": "pending_approval" if action.status == "previewed" else action.status,
                "result": action.result,
            }
        ),
        exclude_none=True,
    )


@final
class ActionReviews:
    def __init__(
        self, platform_domains: PlatformDomains, action_engine: ActionEngine, mcp_access: McpAccess
    ):
        self._reads = platform_domains.connected
        self._methods = platform_domains.reviewed
        self._engine = action_engine
        self._access = mcp_access
        self.contracts: dict[str, str] = {
            name: route.fingerprint for name, route in connected_routes().items()
        }
        for method in self._methods.values():
            proposal = _proposal(method.definition, method.payload)
            # Adding live result access requires explicit re-consent.
            authority = "review+observe" if method.observe is not None else "review"
            self.contracts[proposal.name] = contract_fingerprint(
                proposal, authority, method.target.field if method.target else None, method.effects
            )

    def catalog(
        self, *, issuer: str, handle: str, allowed: JsonObject, targets: JsonObject, gateway: SandboxClient
    ) -> dict[str, ConnectedMethod]:
        methods = {
            key: ConnectedMethod(
                _proposal(op.definition, op.payload),
                partial(self._propose, issuer, handle, op),
                op.target,
                ("propose",),
            )
            for key, op in self._methods.items()
            if allowed.get(op.definition.name) == self.contracts[op.definition.name]
        }
        methods.update(
            {
                key: replace(op, call=partial(self._read, gateway, issuer, handle, op.definition.name))
                for key, op in self._reads.items()
                if allowed.get(op.definition.name) == self.contracts[op.definition.name]
            }
        )
        for key, action in list(methods.items()):
            domain = action.definition.sdk_namespace
            if domain is None or domain not in targets:
                if action.target and action.target.partition_field:
                    del methods[key]
                continue
            target = targets[domain]
            scoped = action.restricted(target) if isinstance(target, str) else None
            if scoped is None:
                del methods[key]
            else:
                methods[key] = scoped
        if methods.keys() & self._methods.keys():
            methods[ACTION_STATUS.require_tool_id()] = ConnectedMethod(
                ACTION_STATUS, partial(self._status, issuer, handle), None
            )
        return methods

    async def _read(
        self, gateway: SandboxClient, issuer: str, handle: str, operation: str, args: JsonObject
    ) -> JsonObject:
        context = require_context()
        if not context.active_namespace or not context.trace_id:
            raise PermissionError("Missing invocation context")
        request = DelegatedRead(
            operation=operation,
            fingerprint=self.contracts[operation],
            grant_key=grant_key(handle),
            request_id=uuid4().hex,
            issuer=issuer,
            company_id=require_active_company().company_id,
            user_id=context.user.user_id,
            namespace=context.active_namespace,
            trace_id=context.trace_id,
            expires=int(time()) + 60,
            kwargs=args,
        )
        return await gateway.read_connected(request)

    async def _permission(
        self, issuer: str, handle: str, method: ReviewedMethod, payload: JsonObject
    ) -> Grant:
        grant = await self._access.require_grant(handle, issuer)
        context = require_context()
        target = grant.targets.get(method.definition.sdk_namespace or "")
        if method.definition.name == "flows.run_assistant" and (grant.assistants or payload.get("publication_id")):
            if not any(
                item.flow_id == payload.get("flow_id") and item.version == payload.get("version")
                and item.publication_id == payload.get("publication_id")
                for item in grant.assistants
            ):
                raise PermissionError("Assistant outside grant")
        if (
            grant.company_id != require_active_company().company_id
            or grant.user_id != context.user.user_id
            or grant.namespace != context.active_namespace
            or grant.scope != SCOPES
            or grant.contracts.get(method.definition.name) != self.contracts[method.definition.name]
            or (
                target is not None
                and (method.target is None or payload.get(method.target.field) != target)
            )
        ):
            raise PermissionError("Proposal unavailable")
        return grant

    async def _propose(
        self, issuer: str, handle: str, method: ReviewedMethod, args: JsonObject
    ) -> JsonObject:
        payload = model_json_object(method.payload.model_validate(args), exclude_none=True)
        grant = await self._permission(issuer, handle, method, payload)
        preview = await method.describe(payload)
        # File excerpts exist only while the owner renders the protected review page.
        _ = preview.pop("live_body", None)
        operation = method.definition.name
        key = sha256(json.dumps([handle, operation, payload], sort_keys=True).encode()).hexdigest()
        action = await self._engine.preview_action(
            company_id=grant.company_id,
            user_id=grant.user_id,
            context_id="mcp:" + handle,
            capability="external",
            operation=operation,
            target={"namespace": grant.namespace, "client_id": grant.client_id},
            payload=payload,
            preview=preview,
            risk="medium",
            proposal_id=key,
            idempotency_key=key,
            valid_seconds=REVIEW_SECONDS,
        )
        return _receipt(issuer, action)

    async def _status(self, issuer: str, handle: str, args: JsonObject) -> JsonObject:
        lookup = ActionLookup.model_validate(args)
        action, method = await self._lookup(issuer, lookup)
        if action.owner.context_id != "mcp:" + handle:
            raise PermissionError("Another connection")
        if method.observe is not None and action.status == "applied":
            if action.result is None:
                raise ValueError("Missing action result")
            snapshot = await method.observe(action.result)
            _ = await self._validate(issuer, action)
            action = action.model_copy(update={"result": snapshot})
        return _receipt(issuer, action)

    async def inspect(self, issuer: str, proposal: str) -> PendingAction:
        action, method = await self._lookup(issuer, ActionLookup(pending_action_id=proposal))
        if "preview_digest" in action.preview:
            current = await method.describe(action.payload)
            body = current.pop("live_body")
            if current != action.preview:
                raise PermissionError("The reviewed source is unavailable")
            return action.model_copy(update={"preview": {**current, "live_body": body}})
        return action

    async def _lookup(self, issuer: str, lookup: ActionLookup) -> tuple[PendingAction, ReviewedMethod]:
        action = await self._engine.get_action(
            company_id=require_active_company().company_id,
            pending_action_id=lookup.pending_action_id,
        )
        return action, await self._validate(issuer, action)

    async def _validate(self, issuer: str, action: PendingAction) -> ReviewedMethod:
        method = next(
            (op for op in self._methods.values() if op.definition.name == action.operation), None
        )
        if (
            method is None
            or action.capability != "external"
            or not action.owner.context_id.startswith("mcp:")
        ):
            raise PermissionError("Invalid proposal")
        grant = await self._permission(
            issuer, action.owner.context_id.removeprefix("mcp:"), method, action.payload
        )
        if (
            action.target != {"namespace": grant.namespace, "client_id": grant.client_id}
            or action.owner.company_id != grant.company_id
            or action.owner.user_id != grant.user_id
        ):
            raise PermissionError("Proposal changed")
        if method.definition.name == "flows.run_assistant" and action.payload.get("publication_id"):
            _ = await method.describe(action.payload)
        return method

    async def decide(
        self, issuer: str, proposal: str, version: str, *, approve: bool
    ) -> PendingAction:
        action, _ = await self._lookup(issuer, ActionLookup(pending_action_id=proposal))
        owner = action.owner

        async def commit(locked: PendingAction) -> JsonObject:
            method = await self._validate(issuer, locked)
            current = await method.describe(locked.payload)
            _ = current.pop("live_body", None)
            if current != locked.preview:
                raise ValueError("Destination changed")
            return await method.apply(locked.payload, locked.action_id, locked.preview)

        return await self._engine.decide_action(
            company_id=owner.company_id,
            user_id=owner.user_id,
            context_id=owner.context_id,
            pending_action_id=proposal,
            idempotency_key=action.idempotency_key,
            apply_fn=commit if approve else None,
            expected_version=version,
        )
