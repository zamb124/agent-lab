"""On-demand, company-scoped view of registered actions reachable through branch skills."""

from apps.flows.src.models.agent_skill import AgentSkill
from apps.flows.src.models.enums import CodeMode
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.models.tool_reference import ToolReference
from apps.flows.src.resources.merge import branch_nodes
from apps.flows.src.services.client_tool_dispatch import ClientToolPresenceStore
from apps.flows.src.tools.authz_gate import check_tool_permission, permission_groups
from apps.flows.src.tools.programs import direct_operation
from apps.flows.src.tools.registry import ToolRegistry
from core.types import require_json_array
from core.ui_document.interface import FlowSkillActions, FlowSkillCatalog


def skill_operation(ref: ToolReference) -> str | None:
    """Identify exact SDK calls by source. Custom code and MCP are not builtin operations."""
    if ref.code_mode != CodeMode.INLINE_CODE or ref.resources:
        return None
    if ref.code is None:
        return ref.tool_id
    return direct_operation(ref.code, ref.language, ref.entrypoint)


async def flow_skill_catalog(
    config: FlowConfig, branch_id: str, *, registry: ToolRegistry,
    presence: ClientToolPresenceStore, company_id: str, user_id: str,
) -> FlowSkillCatalog:
    pending: set[str] = set()
    for node in branch_nodes(config.nodes, config.branches.get(branch_id)).values():
        for name in require_json_array(node.get("agent_skills") or [], "agent_skills"):
            if isinstance(name, str):
                pending.add(name)
    seen: set[str] = set()
    missing = 0
    groups: list[FlowSkillActions] = []
    # The execution gate depends on the current company and group set. Cache within this request only.
    allowed: dict[tuple[str, ...], bool] = {}
    while pending:
        seen.update(pending)
        batch = await AgentSkill.by_ids(tuple(sorted(pending)))
        missing += len(pending) - len(batch)
        pending = set()
        for skill in batch.values():
            pending.update(child for child in skill.depends_on if child not in seen)
            if not skill.tool_refs:
                continue
            actions: set[str] = set()
            restricted = unresolved = 0
            for ref in skill.tool_refs:
                operation = skill_operation(ref)
                tool = registry.get(operation) if operation else None
                if tool is None:
                    unresolved += 1
                    continue
                # A local binding can restrict access further, never grant it.
                for permissions in (permission_groups(tool.permission), permission_groups(ref.permission)):
                    if permissions not in allowed:
                        allowed[permissions] = await check_tool_permission(permissions, user_id, tool.name) is None
                    if not allowed[permissions]:
                        restricted += 1
                        break
                else:
                    actions.add(tool.name)
            groups.append(FlowSkillActions(
                name=skill.name, actions=sorted(actions), restricted=restricted, unresolved=unresolved,
            ))
    devices = await presence.live_devices(company_id=company_id, user_id=user_id)
    return FlowSkillCatalog(
        skills=sorted(groups, key=lambda group: group.name), missing=missing, desktop_online=bool(devices),
    )
