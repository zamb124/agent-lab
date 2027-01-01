"""Builtin tools WorkQueue для flow-employee / Lara."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from apps.flows.src.tools.sandbox_tool import sandbox_tool
from core.models import StrictBaseModel

_TAGS = ["worktracker"]


class WorkQueueListArgs(StrictBaseModel):
    """Без фильтров — все очереди компании."""


class WorkQueueGetBySlugArgs(StrictBaseModel):
    work_queue_slug: str = Field(
        ...,
        min_length=1,
        description="Slug очереди (уникален в компании). Не выдумывай — бери из list.",
    )


class WorkQueueCreateArgs(StrictBaseModel):
    name: str = Field(..., min_length=1, description="Отображаемое имя очереди.")
    work_queue_slug: str = Field(
        ...,
        min_length=1,
        description="Уникальный slug (латиница/цифры/_). Станет work_queue_slug.",
    )
    description: str | None = Field(
        default=None,
        description="Описание очереди. Omit/null — без описания.",
    )


class WorkQueueUpdateArgs(StrictBaseModel):
    work_queue_id: str = Field(..., min_length=1, description="work_queue_id из list/get.")
    name: str | None = Field(default=None, description="Новое имя. Omit — не менять.")
    description: str | None = Field(
        default=None,
        description="Новое описание. Omit — не менять.",
    )


class WorkQueueMembersListArgs(StrictBaseModel):
    work_queue_id: str = Field(
        ...,
        min_length=1,
        description="work_queue_id. Это участники ОЧЕРЕДИ, не команда компании (team_list_members).",
    )


class WorkQueueMemberAddArgs(StrictBaseModel):
    work_queue_id: str = Field(..., min_length=1, description="work_queue_id очереди.")
    user_id: str = Field(
        ...,
        min_length=1,
        description=(
            "user_id человека или flow_employee_* из team_list_members / team_resolve_user. "
            "Не выдумывай."
        ),
    )
    role: Literal["member", "owner"] = Field(
        default="member",
        description="Роль в очереди: member | owner.",
    )


class WorkQueueMemberRemoveArgs(StrictBaseModel):
    work_queue_id: str = Field(..., min_length=1, description="work_queue_id очереди.")
    user_id: str = Field(
        ...,
        min_length=1,
        description="user_id участника для удаления из очереди.",
    )


work_queue_list = sandbox_tool(
    name="work_queue_list",
    description=(
        "Lists WorkQueues in the active company. "
        "Use before assign-to-queue or to discover work_queue_slug / work_queue_id. "
        "Returns items[] with work_queue_id, name, work_queue_slug, description."
    ),
    tags=_TAGS,
    parameters_model=WorkQueueListArgs,
    effects=["read"],
)


work_queue_get_by_slug = sandbox_tool(
    name="work_queue_get_by_slug",
    description=(
        "Resolves a WorkQueue by work_queue_slug. "
        "Use when the user names a queue slug before create/assign/claim. "
        "Returns work_queue_id, name, work_queue_slug, description or found=false if absent."
    ),
    tags=_TAGS,
    parameters_model=WorkQueueGetBySlugArgs,
    effects=["read"],
)


work_queue_create = sandbox_tool(
    name="work_queue_create",
    description=(
        "Creates a WorkQueue and adds the current user as owner member. "
        "Slug must be unique in the company. Returns the created queue summary."
    ),
    tags=_TAGS,
    parameters_model=WorkQueueCreateArgs,
    effects=["create"],
    confirmation_floor="preview",
)


work_queue_update = sandbox_tool(
    name="work_queue_update",
    description=(
        "Updates WorkQueue name and/or description by work_queue_id. "
        "Omit fields you do not change. Returns updated queue summary."
    ),
    tags=_TAGS,
    parameters_model=WorkQueueUpdateArgs,
    effects=["update"],
    confirmation_floor="preview",
)


work_queue_list_members = sandbox_tool(
    name="work_queue_list_members",
    description=(
        "Lists members of a WorkQueue (who may claim queue tasks). "
        "Not the company roster — use team_list_members for company people. "
        "Returns items[] with user_id (member_ref), role."
    ),
    tags=_TAGS,
    parameters_model=WorkQueueMembersListArgs,
    effects=["read"],
)


work_queue_add_member = sandbox_tool(
    name="work_queue_add_member",
    description=(
        "Adds a company user or flow_employee to a WorkQueue. "
        "Resolve user_id via team_list_members / team_resolve_user first. "
        "Returns work_queue_id, user_id, role."
    ),
    tags=_TAGS,
    parameters_model=WorkQueueMemberAddArgs,
    effects=["update"],
    confirmation_floor="approval",
)


work_queue_remove_member = sandbox_tool(
    name="work_queue_remove_member",
    description=(
        "Removes a member from a WorkQueue by user_id. "
        "Returns removed=true when the member existed."
    ),
    tags=_TAGS,
    parameters_model=WorkQueueMemberRemoveArgs,
    effects=["update"],
    confirmation_floor="approval",
)
