"""Регистрация WS command-handler'ов worktracker в `core.websocket`."""

from __future__ import annotations

from dataclasses import dataclass

from apps.worktracker.di import WorktrackerDi
from apps.worktracker.realtime.operations import (
    BoardIdPayload,
    BoardsListPayload,
    BoardUpdatePayload,
    RegisterMailPayload,
    WorkItemAssignPayload,
    WorkItemCancelPayload,
    WorkItemCommentPayload,
    WorkItemCompletePayload,
    WorkItemIdPayload,
    WorkItemMovePayload,
    WorkItemsMineSummaryPayload,
    WorkItemUpdatePayload,
    WorkQueueIdPayload,
    WorkQueueMemberAddPayload,
    WorkQueueMemberRemovePayload,
    WorkQueuesListPayload,
    WorkQueueUpdatePayload,
    op_boards_create,
    op_boards_get,
    op_boards_list,
    op_boards_update,
    op_work_items_assign,
    op_work_items_cancel,
    op_work_items_claim,
    op_work_items_comment,
    op_work_items_comments_list,
    op_work_items_complete,
    op_work_items_create,
    op_work_items_get,
    op_work_items_list,
    op_work_items_mine_summary,
    op_work_items_move,
    op_work_items_register_mail,
    op_work_items_resolve_mail,
    op_work_items_update,
    op_work_queues_create,
    op_work_queues_delete,
    op_work_queues_list,
    op_work_queues_member_add,
    op_work_queues_member_remove,
    op_work_queues_members_list,
    op_work_queues_update,
)
from core.capabilities import CAPABILITY_LANGUAGES, CapabilityDefinition
from core.types import require_json_object
from core.websocket import Operation, RegisteredOperation
from core.worktracker.requests import (
    BoardCreateRequest,
    WorkItemCreateRequest,
    WorkItemListRequest,
    WorkQueueCreateRequest,
)


@dataclass(frozen=True, slots=True)
class PublishedOperation:
    operation: RegisteredOperation[WorktrackerDi]
    title: str
    description: str


WORKTRACKER_CAPABILITIES: dict[str, PublishedOperation] = {}


def publish(
    method: str, operation: RegisteredOperation[WorktrackerDi], *, title: str, description: str,
) -> RegisteredOperation[WorktrackerDi]:
    name = f"worktracker.{method}"
    if name in WORKTRACKER_CAPABILITIES:
        raise ValueError(f"Duplicate capability {name}")
    WORKTRACKER_CAPABILITIES[name] = PublishedOperation(operation, title, description)
    return operation


def capability_definitions() -> list[CapabilityDefinition]:
    """Build SDK schemas from the same payload models that validate commands."""
    return [
        CapabilityDefinition(
            name=name,
            title=entry.title,
            description=entry.description,
            input_schema=require_json_object(entry.operation.payload_model.model_json_schema(), name),
            output_schema={
                "type": "object",
                "description": "JSON from worktracker REST (product-level fields, no HTTP envelope).",
            },
            languages=list(CAPABILITY_LANGUAGES),
            tags=["worktracker"],
            sdk_namespace="worktracker",
            sdk_method=name.removeprefix("worktracker."),
        )
        for name, entry in WORKTRACKER_CAPABILITIES.items()
    ]


WORKTRACKER_OPERATIONS: dict[str, RegisteredOperation[WorktrackerDi]] = {
    "worktracker/work_items/register_mail_requested": Operation(
        payload_model=RegisterMailPayload, fn=op_work_items_register_mail,
    ),
    "worktracker/work_items/resolve_mail_requested": Operation(
        payload_model=WorkItemIdPayload, fn=op_work_items_resolve_mail,
    ),
    "worktracker/work_items/list_requested": publish(
        "list", Operation(payload_model=WorkItemListRequest, fn=op_work_items_list),
        title="List WorkItems",
        description="Lists WorkItems for the active company with optional filters.",
    ),
    "worktracker/work_items/mine_summary_requested": publish(
        "mine_summary", Operation(payload_model=WorkItemsMineSummaryPayload, fn=op_work_items_mine_summary),
        title="WorkItem mine summary",
        description="Open assigned count and queue inbox for the current user.",
    ),
    "worktracker/work_items/item_requested": publish(
        "get", Operation(payload_model=WorkItemIdPayload, fn=op_work_items_get),
        title="Get WorkItem",
        description="Returns one WorkItem by work_item_id.",
    ),
    "worktracker/work_items/create_requested": publish(
        "create_manual_task", Operation(payload_model=WorkItemCreateRequest, fn=op_work_items_create),
        title="Create WorkItem",
        description="Creates a manual WorkItem. company_id and created_by come from execution context.",
    ),
    "worktracker/work_items/update_requested": publish(
        "update", Operation(payload_model=WorkItemUpdatePayload, fn=op_work_items_update),
        title="Update WorkItem",
        description="Patches title, description, priority, due_date, labels, links, variables, attachments.",
    ),
    "worktracker/work_items/assign_requested": publish(
        "reassign", Operation(payload_model=WorkItemAssignPayload, fn=op_work_items_assign),
        title="Reassign WorkItem",
        description="Changes assignment (users / queue / unassigned).",
    ),
    "worktracker/work_items/move_requested": publish(
        "move", Operation(payload_model=WorkItemMovePayload, fn=op_work_items_move),
        title="Move WorkItem",
        description="Moves a WorkItem to a board column and/or state.",
    ),
    "worktracker/work_items/claim_requested": publish(
        "claim", Operation(payload_model=WorkItemIdPayload, fn=op_work_items_claim),
        title="Claim WorkItem",
        description="Claims a queued WorkItem for the current user.",
    ),
    "worktracker/work_items/comment_requested": publish(
        "add_comment", Operation(payload_model=WorkItemCommentPayload, fn=op_work_items_comment),
        title="Add WorkItem comment",
        description="Adds a comment. Author is the current user.",
    ),
    "worktracker/work_items/comments_list_requested": publish(
        "list_comments", Operation(payload_model=WorkItemIdPayload, fn=op_work_items_comments_list),
        title="List WorkItem comments",
        description="Lists comments on a WorkItem.",
    ),
    "worktracker/work_items/complete_requested": publish(
        "complete", Operation(payload_model=WorkItemCompletePayload, fn=op_work_items_complete),
        title="Complete WorkItem",
        description="Completes a WorkItem with optional resolution.",
    ),
    "worktracker/work_items/cancel_requested": publish(
        "cancel", Operation(payload_model=WorkItemCancelPayload, fn=op_work_items_cancel),
        title="Cancel WorkItem",
        description="Cancels a WorkItem.",
    ),
    "worktracker/boards/list_requested": publish(
        "list_boards", Operation(payload_model=BoardsListPayload, fn=op_boards_list),
        title="List boards",
        description="Lists WorkItem boards, optionally filtered by namespace.",
    ),
    "worktracker/boards/item_requested": publish(
        "get_board", Operation(payload_model=BoardIdPayload, fn=op_boards_get),
        title="Get board",
        description="Returns one board by board_id.",
    ),
    "worktracker/boards/create_requested": publish(
        "create_board", Operation(payload_model=BoardCreateRequest, fn=op_boards_create),
        title="Create board",
        description="Creates a board with columns.",
    ),
    "worktracker/boards/update_requested": publish(
        "update_board", Operation(payload_model=BoardUpdatePayload, fn=op_boards_update),
        title="Update board",
        description="Patches board name/columns.",
    ),
    "worktracker/work_queues/list_requested": publish(
        "list_queues", Operation(payload_model=WorkQueuesListPayload, fn=op_work_queues_list),
        title="List work queues",
        description="Lists work queues visible to the current user.",
    ),
    "worktracker/work_queues/create_requested": publish(
        "create_queue", Operation(payload_model=WorkQueueCreateRequest, fn=op_work_queues_create),
        title="Create work queue",
        description="Creates a work queue. Creator is the current user.",
    ),
    "worktracker/work_queues/update_requested": publish(
        "update_queue", Operation(payload_model=WorkQueueUpdatePayload, fn=op_work_queues_update),
        title="Update work queue",
        description="Patches queue name/description.",
    ),
    "worktracker/work_queues/remove_requested": Operation(
        payload_model=WorkQueueIdPayload, fn=op_work_queues_delete
    ),
    "worktracker/work_queues/members_list_requested": publish(
        "list_queue_members", Operation(payload_model=WorkQueueIdPayload, fn=op_work_queues_members_list),
        title="List work queue members",
        description="Lists members of a work queue.",
    ),
    "worktracker/work_queues/member_add_requested": publish(
        "add_queue_member", Operation(payload_model=WorkQueueMemberAddPayload, fn=op_work_queues_member_add),
        title="Add work queue member",
        description="Adds a member to a work queue.",
    ),
    "worktracker/work_queues/member_remove_requested": publish(
        "remove_queue_member", Operation(payload_model=WorkQueueMemberRemovePayload, fn=op_work_queues_member_remove),
        title="Remove work queue member",
        description="Removes a member from a work queue.",
    ),
}
