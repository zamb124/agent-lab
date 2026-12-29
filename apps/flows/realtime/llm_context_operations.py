"""Parent LLM context policy: один `op_*` для REST и WS RPC."""

from __future__ import annotations

from apps.flows.di import Di
from apps.flows.realtime.operations import (
    require_company_member,
)
from apps.flows.realtime.registry_operations import op_flows_registry_providers_list
from apps.flows.src.models.llm_context_api import (
    LlmContextResolveParentRequest,
    LlmContextResolveParentResponse,
)
from apps.flows.src.models.registry_contracts import RegistryProvidersPayload
from apps.flows.src.runtime.llm_context_resource import resolve_llm_context_resource_patch
from core.config import get_settings
from core.llm_context import LLMContextPatch
from core.llm_context.preview import ContextEstimate, ContextSample, estimate_context
from core.llm_context.resolver import (
    context_editor_parent,
    resolve_company_llm_context_patch,
)
from core.logging import get_logger
from core.models.identity_models import User
from core.websocket import (
    raise_invalid,
)

logger = get_logger(__name__)


async def op_flows_llm_context_resolve_parent(
    payload: LlmContextResolveParentRequest,
    *,
    user: User,
    di: Di,
) -> LlmContextResolveParentResponse:
    _ = await require_company_member(di)
    settings = get_settings().llm_context
    company_patch = payload.company_draft or resolve_company_llm_context_patch()
    resource_patch: LLMContextPatch | None = None
    key = payload.llm_context_resource_key.strip() if payload.llm_context_resource_key else ""
    if key or payload.flow_resources or payload.node_resources:
        try:
            resource_patch = await resolve_llm_context_resource_patch(
                llm_context_resource_key=key,
                flow_resources=payload.flow_resources,
                skill_resources=None,
                node_resources_raw=payload.node_resources,
            )
        except ValueError as exc:
            raise_invalid(exc)

    try:
        resolved_public = context_editor_parent(
            settings, company=company_patch, flow_id=payload.flow_id, resource=resource_patch,
        )
    except ValueError as exc:
        raise_invalid(exc)
    logger.info("flows.llm_context", key=key if key else '-', has_resource=resource_patch is not None)
    catalog = await op_flows_registry_providers_list(
        RegistryProvidersPayload(capability="llm_summarize", include_models=True), user=user, di=di,
    )
    return LlmContextResolveParentResponse(
        resolved=resolved_public,
        model_locked=bool(company_patch and company_patch.lock_summary_model),
        summary_models=[group.model_dump(mode="json", exclude_none=True) for group in catalog.items],
        profiles=list(settings.profiles.keys()),
        budgets=list(settings.budgets.keys()),
    )


async def op_flows_llm_context_estimate(
    payload: ContextSample, *, user: User, di: Di,
) -> ContextEstimate:
    _ = user
    _ = await require_company_member(di)
    try:
        return await estimate_context(payload)
    except ValueError as exc:
        raise_invalid(exc)
