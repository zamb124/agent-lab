"""On-demand, company-scoped view of registered actions reachable through branch skills."""

from apps.flows.src.models.agent_skill import AgentSkill
from apps.flows.src.models.flow_config import FlowConfig
from apps.flows.src.resources.merge import branch_nodes
from apps.flows.src.services.client_tool_dispatch import ClientToolPresenceStore
from apps.flows.src.tools.authz_gate import check_tool_permission, permission_groups
from apps.flows.src.tools.registry import ToolRegistry
from core.types import require_json_array
from core.ui_document.interface import FlowSkillActions, FlowSkillCatalog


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
                tool = registry.get(ref.tool_id)
                if tool is None or ref.code:
                    unresolved += 1
                    continue
                permissions = permission_groups(tool.permission)
                if permissions not in allowed:
                    allowed[permissions] = await check_tool_permission(permissions, user_id, tool.name) is None
                if allowed[permissions]:
                    actions.add(tool.name)
                else:
                    restricted += 1
            groups.append(FlowSkillActions(
                name=skill.name, actions=sorted(actions), restricted=restricted, unresolved=unresolved,
            ))
    devices = await presence.live_devices(company_id=company_id, user_id=user_id)
    return FlowSkillCatalog(
        skills=sorted(groups, key=lambda group: group.name), missing=missing, desktop_online=bool(devices),
    )
