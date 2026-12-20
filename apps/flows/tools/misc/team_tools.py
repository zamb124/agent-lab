"""Company directory tools for assigning work."""

from apps.flows.src.tools.sandbox_tool import sandbox_tool
from core.identity.team_operations import TeamListMembersArgs, TeamResolveUserArgs

_TAGS = ["misc"]


team_list_members = sandbox_tool(
    name="team_list_members",
    description=(
        "Lists members of the active company (people and flow employees). "
        "Use before assigning a WorkItem to a person or adding someone to a work queue. "
        "Returns items[] with user_id, name, email, roles, is_flow_employee, flow_id. "
        "Not queue membership — that is work_queue_list_members."
    ),
    tags=_TAGS,
    parameters_model=TeamListMembersArgs,
    effects=["read"],
)


team_resolve_user = sandbox_tool(
    name="team_resolve_user",
    description=(
        "Finds company members by name/email substring (active company only). "
        "Use when the user says a display name like «Ivan» before work_item_assign/create. "
        "If matches length is 0 or >1 — ask_user to disambiguate; never invent user_id. "
        "Returns matches[] with user_id, name, email, is_flow_employee, flow_id."
    ),
    tags=_TAGS,
    parameters_model=TeamResolveUserArgs,
    effects=["read"],
)
