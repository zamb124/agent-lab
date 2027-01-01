"""Каталог Agent Skills: один `op_*` на verb для REST и WS RPC."""

from __future__ import annotations

from apps.flows.di import Di
from apps.flows.realtime.operations import (
    company_scope,
    require_company_member,
)
from apps.flows.src.models.agent_skill import (
    AgentSkill,
    AgentSkillDeletedResponse,
    AgentSkillEnsureSeedResponse,
    AgentSkillIdPayload,
    AgentSkillImportRequest,
    AgentSkillListPayload,
    AgentSkillUpdatePayload,
    parse_skill_md,
)
from apps.flows.src.models.tool_reference import ToolReference
from apps.flows.src.services.platform_assistant_skills import (
    seed_platform_assistant_skills,
)
from core.authz.errors import AuthzDenied
from core.models.identity_models import User
from core.pagination import OffsetPage
from core.websocket import (
    EmptyPayload,
    raise_conflict,
    raise_forbidden,
    raise_invalid,
    raise_not_found,
)


async def op_flows_agent_skills_list(
    payload: AgentSkillListPayload,
    *,
    user: User,
    di: Di,
) -> OffsetPage[AgentSkill]:
    _ = user
    _ = await require_company_member(di)
    items = await AgentSkill.list_by_agent_skill_id_asc(
        limit=payload.limit, offset=payload.offset
    )
    total = await AgentSkill.count_skills()
    return OffsetPage[AgentSkill](
        items=items,
        total=total,
        limit=payload.limit,
        offset=payload.offset,
    )


async def op_flows_agent_skills_item(
    payload: AgentSkillIdPayload,
    *,
    user: User,
    di: Di,
) -> AgentSkill:
    _ = user
    _ = await require_company_member(di)
    try:
        return await AgentSkill.require_by_agent_skill_id(payload.agent_skill_id)
    except LookupError as exc:
        raise_not_found(exc)


async def _resolve_skill_tools(refs: list[ToolReference], di: Di) -> None:
    """Authorize only new selections. Reopening a saved copy never requires library access."""
    selected = await AgentSkill.resolve_tool_refs(refs)
    if selected:
        scope = company_scope()
        visible = await di.flow_access_service.filter_viewable_tool_ids(
            sorted(selected), user_id=scope.user_id, company_id=scope.company_id,
        )
        if selected.difference(visible):
            raise_forbidden(AuthzDenied("Tool unavailable"))


async def op_flows_agent_skills_create(
    payload: AgentSkill,
    *,
    user: User,
    di: Di,
) -> AgentSkill:
    _ = user
    _ = await require_company_member(di)
    existing = await AgentSkill.get(AgentSkill.skill_row_id_for_active_company(payload.agent_skill_id))
    if existing is not None:
        raise_conflict(ValueError(f"AgentSkill already exists: {payload.agent_skill_id}"))
    try:
        await _resolve_skill_tools(payload.tool_refs, di)
        return await AgentSkill.create(payload)
    except ValueError as exc:
        raise_invalid(exc)


async def op_flows_agent_skills_update(
    payload: AgentSkillUpdatePayload,
    *,
    user: User,
    di: Di,
) -> AgentSkill:
    _ = user
    _ = await require_company_member(di)
    try:
        await _resolve_skill_tools(payload.tool_refs, di)
        return await AgentSkill.update(payload)
    except LookupError as exc:
        raise_not_found(exc)
    except ValueError as exc:
        raise_invalid(exc)


async def op_flows_agent_skills_remove(
    payload: AgentSkillIdPayload,
    *,
    user: User,
    di: Di,
) -> AgentSkillDeletedResponse:
    _ = user
    _ = await require_company_member(di)
    try:
        await AgentSkill.delete_by_agent_skill_id(payload.agent_skill_id)
    except LookupError as exc:
        raise_not_found(exc)
    return AgentSkillDeletedResponse(status="deleted", agent_skill_id=payload.agent_skill_id)


async def op_flows_agent_skills_import(
    payload: AgentSkillImportRequest,
    *,
    user: User,
    di: Di,
) -> AgentSkill:
    try:
        parsed = parse_skill_md(payload.markdown, agent_skill_id=payload.agent_skill_id)
        if payload.persist:
            return await op_flows_agent_skills_create(parsed, user=user, di=di)
        _ = await require_company_member(di)
        await _resolve_skill_tools(parsed.tool_refs, di)
        await parsed.validate_dependencies()
        return parsed
    except ValueError as exc:
        raise_invalid(exc)


async def op_flows_agent_skills_ensure_seed(
    payload: EmptyPayload,
    *,
    user: User,
    di: Di,
) -> AgentSkillEnsureSeedResponse:
    _ = payload
    _ = user
    scope = await require_company_member(di)
    seeded = await seed_platform_assistant_skills(
        di.files_service,
        scope.company_id,
    )
    return AgentSkillEnsureSeedResponse(seeded=seeded)
