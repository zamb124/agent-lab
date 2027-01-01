"""Builtin tools WorkItem для flow-employee и Lara (зеркало WorkItemService / REST)."""

from __future__ import annotations

from typing import Literal, Self

from pydantic import Field, model_validator

from apps.flows.src.tools.sandbox_tool import sandbox_tool
from core.models import StrictBaseModel

_TAGS = ["worktracker"]


AssigneeType = Literal["unassigned", "self", "user", "queue", "flow_employee"]


TerminalCompleteState = Literal["done", "failed"]


PriorityLiteral = Literal["low", "normal", "high", "urgent"]


KindLiteral = Literal["generic", "agent_job", "operator_handoff", "networkle_activity"]


class _Assignment(StrictBaseModel):
    assignee_type: AssigneeType = Field(
        default="unassigned",
        description=(
            "Кому назначить: unassigned | self (flow_employee текущего session flow) | "
            "user (нужен assignee_user_id из team_resolve_user/team_list_members) | "
            "queue (нужен assignee_queue_slug) | flow_employee (нужен assignee_flow_id). "
        ),
    )
    assignee_flow_id: str | None = Field(
        default=None,
        description="flow_id сотрудника-flow при assignee_type=flow_employee. Не выдумывай.",
    )
    assignee_user_id: str | None = Field(
        default=None,
        description=(
            "user_id человека или flow_employee_* при assignee_type=user. "
            "Бери только из team_list_members / team_resolve_user / UI context."
        ),
    )
    assignee_queue_slug: str | None = Field(
        default=None,
        description="work_queue_slug при assignee_type=queue. Сначала work_queue_list / get_by_slug.",
    )

    @model_validator(mode="after")
    def require_target(self) -> Self:
        if self.assignee_type == "flow_employee" and not self.assignee_flow_id:
            raise ValueError("assignee_flow_id is required for flow_employee")
        if self.assignee_type == "user" and not self.assignee_user_id:
            raise ValueError("assignee_user_id is required for user")
        if self.assignee_type == "queue" and not self.assignee_queue_slug:
            raise ValueError("assignee_queue_slug is required for queue")
        return self


class WorkItemCreateArgs(_Assignment):
    title: str = Field(
        ...,
        min_length=1,
        description="Краткий заголовок WorkItem. Не выдумывай work_item_id.",
    )
    description: str = Field(
        default="",
        description="Markdown-описание задачи. По умолчанию пустая строка.",
    )
    priority: PriorityLiteral = Field(
        default="normal",
        description="Приоритет: low | normal | high | urgent.",
    )
    blocking: bool = Field(
        default=False,
        description="true — блокирующая; false — fire-and-forget. По умолчанию false.",
    )
    kind: KindLiteral | None = Field(
        default=None,
        description=(
            "WorkItemKind. Omit — auto: agent_job для self/flow_employee, иначе generic. "
            "operator_handoff обычно создаёт hitl_operator_task, не этот тул."
        ),
    )
    namespace: str | None = Field(
        default=None,
        description="Namespace пространства. Omit/null — без namespace; не подставляй default сам.",
    )
    board_id: str | None = Field(
        default=None,
        description="board_id. Omit — ensure_generic_board (как UI create_manual_task).",
    )
    board_column_id: str | None = Field(
        default=None,
        description="Колонка доски. Omit — placement сервиса.",
    )
    due_date: str | None = Field(
        default=None,
        description="Дедлайн ISO 8601. Omit/null — без due.",
    )
    labels: list[str] = Field(default_factory=list, description="Метки. По умолчанию [].")
    attachment_file_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Явный список file_id вложений. Не копирует state.files молча — передай ids осознанно."
        ),
    )


class WorkItemCompleteArgs(StrictBaseModel):
    work_item_id: str = Field(
        ...,
        min_length=1,
        description="work_item_id из list_mine/list/get/create. Не выводи из title.",
    )
    resolution_text: str = Field(
        default="",
        description="Текст итога (resolution). По умолчанию пустая строка.",
    )
    terminal_state: TerminalCompleteState = Field(
        default="done",
        description="Терминал: done | failed. Для отмены — work_item_cancel.",
    )
    resolution_file_ids: list[str] = Field(
        default_factory=list,
        description="file_id вложений к итогу. Пустой — без файлов (не берёт state.files молча).",
    )


class WorkItemListArgs(StrictBaseModel):
    state_filter: str | None = Field(
        default=None,
        description="Фильтр state: open|in_progress|blocked|done|cancelled|failed. Omit — любой.",
    )
    kind: str | None = Field(
        default=None,
        description="Фильтр kind: generic|agent_job|operator_handoff|networkle_activity.",
    )
    board_id: str | None = Field(default=None, description="Фильтр по board_id.")
    namespace: str | None = Field(default=None, description="Фильтр по namespace.")
    work_queue_id: str | None = Field(default=None, description="Одна очередь (work_queue_id).")
    work_queue_ids: list[str] | None = Field(
        default=None,
        description="Несколько очередей. Для inbox unclaimed — с queue_unclaimed_only.",
    )
    work_item_id: str | None = Field(default=None, min_length=1, max_length=64, description="Одна задача в выборке.")
    before_work_item_id: str | None = Field(default=None, min_length=1, max_length=64, description="Продолжить после этой задачи от новых к старым.")
    created_by_me: bool = Field(default=False, description="Только задачи, созданные мной, независимо от исполнителя.")
    assignee_user_id: str | None = Field(
        default=None,
        description=(
            "Фильтр assignee. Для «мои задачи» НЕ используй этот тул — зови work_item_list_mine."
        ),
    )
    assignee_flow_id: str | None = Field(
        default=None,
        description="Фильтр по flow_id исполнителя-employee.",
    )
    exclude_terminal: bool = Field(
        default=False,
        description="true — скрыть done|cancelled|failed.",
    )
    queue_unclaimed_only: bool = Field(
        default=False,
        description="true — только unclaimed queue items (нужны work_queue_ids).",
    )
    limit: int = Field(default=50, ge=1, le=200, description="Максимум записей (1–200).")
    offset: int = Field(default=0, ge=0, description="Смещение пагинации.")


class WorkItemListMineArgs(StrictBaseModel):
    include_terminal: bool = Field(
        default=False,
        description="false (default) — только non-terminal; true — включая терминальные.",
    )
    state_filter: str | None = Field(
        default=None,
        description="Опциональный фильтр одного state поверх mine-scope.",
    )
    limit: int = Field(default=50, ge=1, le=200, description="Максимум записей (1–200).")
    offset: int = Field(default=0, ge=0, description="Смещение пагинации.")


class WorkItemGetArgs(StrictBaseModel):
    work_item_id: str = Field(
        ...,
        min_length=1,
        description="work_item_id из list_mine/list/create/context. Не выдумывай.",
    )


class WorkItemUpdateArgs(StrictBaseModel):
    work_item_id: str = Field(..., min_length=1, description="work_item_id для PATCH полей.")
    title: str | None = Field(default=None, description="Новый заголовок. Omit — не менять.")
    description: str | None = Field(default=None, description="Новое описание. Omit — не менять.")
    priority: PriorityLiteral | None = Field(
        default=None,
        description="Новый приоритет. Omit — не менять.",
    )
    due_date: str | None = Field(
        default=None,
        description="ISO 8601 due_date. Omit — не менять.",
    )
    labels: list[str] | None = Field(
        default=None,
        description="Полная замена labels. Omit — не менять.",
    )


class WorkItemAssignArgs(_Assignment):
    work_item_id: str = Field(..., min_length=1, description="work_item_id non-terminal задачи.")
    assignee_type: AssigneeType = Field(..., description="unassigned, self, user, queue или flow_employee.")


class WorkItemMoveArgs(StrictBaseModel):
    work_item_id: str = Field(..., min_length=1, description="work_item_id для move.")
    board_column_id: str | None = Field(
        default=None,
        description="Колонка доски (из work_board_get). Меняет state колонки.",
    )
    item_state: str | None = Field(
        default=None,
        description="Явный WorkItemState без колонки: open|in_progress|blocked.",
    )


class WorkItemClaimArgs(StrictBaseModel):
    work_item_id: str = Field(
        ...,
        min_length=1,
        description="Queue-assigned work_item_id. Текущий user должен быть member очереди.",
    )


class WorkItemCancelArgs(StrictBaseModel):
    work_item_id: str = Field(
        ...,
        min_length=1,
        description="work_item_id для cancel (terminal cancelled).",
    )


class WorkItemCommentAddArgs(StrictBaseModel):
    work_item_id: str = Field(..., min_length=1, description="work_item_id activity thread.")
    text: str = Field(
        ...,
        min_length=1,
        description=(
            "Текст внутренней заметки команды (WorkItemComment). "
            "Не HITL-диалог с внешним пользователем."
        ),
    )


class WorkItemCommentsListArgs(StrictBaseModel):
    work_item_id: str = Field(..., min_length=1, description="work_item_id для list comments.")


class WorkItemMineSummaryArgs(StrictBaseModel):
    """Без аргументов — summary для текущего JWT user."""


work_item_create = sandbox_tool(
    name="work_item_create",
    description=(
        "Creates a WorkItem on the generic board (UI create_manual_task semantics). "
        "Use for new work for self, a person (user_id from team tools), a queue slug, "
        "or another flow employee. Default assignee_type=unassigned places the card on the board "
        "without assignee. Do not invent work_item_id. Returns work_item_id, state, board_id."
    ),
    tags=_TAGS,
    parameters_model=WorkItemCreateArgs,
    file_ids_argument="attachment_file_ids",
    effects=["create"],
    confirmation_floor="preview",
)


work_item_complete = sandbox_tool(
    name="work_item_complete",
    description=(
        "Completes a WorkItem with terminal_state done or failed and optional resolution text. "
        "Use after work_item_get when the work is finished. "
        "Do not use for cancel — call work_item_cancel. "
        "Requires exact work_item_id from a prior tool. Returns work_item_id and state."
    ),
    tags=_TAGS,
    parameters_model=WorkItemCompleteArgs,
    file_ids_argument="resolution_file_ids",
    effects=["update"],
    confirmation_floor="preview",
)


work_item_list = sandbox_tool(
    name="work_item_list",
    description=(
        "Filtered company WorkItem list (board/queue/admin). "
        "Do NOT use for «my tasks» — call work_item_list_mine instead. "
        "Pass explicit filters (created_by_me for authored items, work_item_id, state_filter, board_id, work_queue_id(s), assignee_user_id, "
        "exclude_terminal). Returns items[] with brief fields including work_item_id."
    ),
    tags=_TAGS,
    parameters_model=WorkItemListArgs,
    effects=["read"],
)


work_item_list_mine = sandbox_tool(
    name="work_item_list_mine",
    description=(
        "Returns WorkItems assigned to the current actor (JWT user_id — flow employee or human). "
        "First step after assignment wake-up or when asked «what is on me». "
        "Default excludes terminal states. Do not use work_item_list for this. "
        "Returns items[] with work_item_id, title, state, priority, due_date, assignment."
    ),
    tags=_TAGS,
    parameters_model=WorkItemListMineArgs,
    effects=["read"],
)


work_item_get = sandbox_tool(
    name="work_item_get",
    description=(
        "Loads one WorkItem by work_item_id (full detail: description, links, variables, "
        "attachments, resolution). Call before update/complete/comment when list brief is insufficient. "
        "Never invent work_item_id."
    ),
    tags=_TAGS,
    parameters_model=WorkItemGetArgs,
    effects=["read"],
)


work_item_mine_summary = sandbox_tool(
    name="work_item_mine_summary",
    description=(
        "Inbox counters for the current user: assigned_open_count, queue_inbox_count, "
        "and work_queue_ids the user belongs to. Use for badges / deciding whether to list "
        "queue unclaimed items. Does not replace work_item_list_mine."
    ),
    tags=_TAGS,
    parameters_model=WorkItemMineSummaryArgs,
    effects=["read"],
)


work_item_update = sandbox_tool(
    name="work_item_update",
    description=(
        "Patches WorkItem fields (title, description, priority, due_date, labels). "
        "Omit fields you do not change. Requires work_item_id from get/list. "
        "Returns updated brief."
    ),
    tags=_TAGS,
    parameters_model=WorkItemUpdateArgs,
    effects=["update"],
    confirmation_floor="preview",
)


work_item_assign = sandbox_tool(
    name="work_item_assign",
    description=(
        "Reassigns a non-terminal WorkItem (user/queue/self/flow_employee/unassigned). "
        "For people: resolve user_id via team_resolve_user first — never guess ids from names. "
        "Returns updated assignment summary."
    ),
    tags=_TAGS,
    parameters_model=WorkItemAssignArgs,
    effects=["update"],
    confirmation_floor="preview",
)


work_item_move = sandbox_tool(
    name="work_item_move",
    description=(
        "Moves a WorkItem on the board (board_column_id) and/or sets non-terminal item_state. "
        "Get columns from work_board_get. Terminal done/cancelled/failed — use complete/cancel."
    ),
    tags=_TAGS,
    parameters_model=WorkItemMoveArgs,
    effects=["update"],
    confirmation_floor="preview",
)


work_item_claim = sandbox_tool(
    name="work_item_claim",
    description=(
        "Claims a queue-assigned WorkItem for the current user. "
        "Requires membership in the work queue. Use after listing unclaimed inbox items. "
        "Returns updated assignment with claimed_by_user_id."
    ),
    tags=_TAGS,
    parameters_model=WorkItemClaimArgs,
    effects=["update"],
    confirmation_floor="preview",
)


work_item_cancel = sandbox_tool(
    name="work_item_cancel",
    description=(
        "Cancels a WorkItem (terminal state=cancelled). "
        "Do not use work_item_complete for cancel. Returns work_item_id and state."
    ),
    tags=_TAGS,
    parameters_model=WorkItemCancelArgs,
    effects=["update"],
    confirmation_floor="approval",
)


work_item_add_comment = sandbox_tool(
    name="work_item_add_comment",
    description=(
        "Adds an internal activity comment (WorkItemComment) on a WorkItem. "
        "Team-only notes — not the HITL customer conversation. "
        "Author is the current user; role=agent for flow-employee actors."
    ),
    tags=_TAGS,
    parameters_model=WorkItemCommentAddArgs,
    effects=["create"],
    confirmation_floor="preview",
)


work_item_list_comments = sandbox_tool(
    name="work_item_list_comments",
    description=(
        "Lists internal activity comments for a WorkItem (not HITL conversation turns). "
        "Returns items[] with comment_id, text, role, author, created_at."
    ),
    tags=_TAGS,
    parameters_model=WorkItemCommentsListArgs,
    effects=["read"],
)
