"""Регистрация WS command-handler'ов worktracker в `core.websocket`."""

from __future__ import annotations

from apps.worktracker.di import WorktrackerDi
from apps.worktracker.realtime.operations import (
    BoardIdPayload,
    BoardsListPayload,
    BoardUpdatePayload,
    WorkItemAssignPayload,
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
    op_work_items_update,
    op_work_queues_create,
    op_work_queues_delete,
    op_work_queues_list,
    op_work_queues_member_add,
    op_work_queues_member_remove,
    op_work_queues_members_list,
    op_work_queues_update,
)
from core.websocket import Operation, RegisteredOperation
from core.worktracker.requests import (
    BoardCreateRequest,
    WorkItemCreateRequest,
    WorkItemListRequest,
    WorkQueueCreateRequest,
)

WORKTRACKER_CAPABILITIES: dict[str, RegisteredOperation[WorktrackerDi]] = {}


def publish(
    method: str, operation: RegisteredOperation[WorktrackerDi],
) -> RegisteredOperation[WorktrackerDi]:
    name = f"worktracker.{method}"
    if name in WORKTRACKER_CAPABILITIES:
        raise ValueError(f"Duplicate capability {name}")
    WORKTRACKER_CAPABILITIES[name] = operation
    return operation


WORKTRACKER_OPERATIONS: dict[str, RegisteredOperation[WorktrackerDi]] = {
    "worktracker/work_items/list_requested": publish("list", Operation(
        payload_model=WorkItemListRequest, fn=op_work_items_list
    )),
    "worktracker/work_items/mine_summary_requested": publish("mine_summary", Operation(
        payload_model=WorkItemsMineSummaryPayload, fn=op_work_items_mine_summary
    )),
    "worktracker/work_items/item_requested": publish("get", Operation(
        payload_model=WorkItemIdPayload, fn=op_work_items_get
    )),
    "worktracker/work_items/create_requested": publish("create_manual_task", Operation(
        payload_model=WorkItemCreateRequest, fn=op_work_items_create
    )),
    "worktracker/work_items/update_requested": publish("update", Operation(
        payload_model=WorkItemUpdatePayload, fn=op_work_items_update
    )),
    "worktracker/work_items/assign_requested": publish("reassign", Operation(
        payload_model=WorkItemAssignPayload, fn=op_work_items_assign
    )),
    "worktracker/work_items/move_requested": publish("move", Operation(
        payload_model=WorkItemMovePayload, fn=op_work_items_move
    )),
    "worktracker/work_items/claim_requested": publish("claim", Operation(
        payload_model=WorkItemIdPayload, fn=op_work_items_claim
    )),
    "worktracker/work_items/comment_requested": publish("add_comment", Operation(
        payload_model=WorkItemCommentPayload, fn=op_work_items_comment
    )),
    "worktracker/work_items/comments_list_requested": publish("list_comments", Operation(
        payload_model=WorkItemIdPayload, fn=op_work_items_comments_list
    )),
    "worktracker/work_items/complete_requested": publish("complete", Operation(
        payload_model=WorkItemCompletePayload, fn=op_work_items_complete
    )),
    "worktracker/work_items/cancel_requested": publish("cancel", Operation(
        payload_model=WorkItemIdPayload, fn=op_work_items_cancel
    )),
    "worktracker/boards/list_requested": publish("list_boards", Operation(
        payload_model=BoardsListPayload, fn=op_boards_list
    )),
    "worktracker/boards/item_requested": publish("get_board", Operation(
        payload_model=BoardIdPayload, fn=op_boards_get
    )),
    "worktracker/boards/create_requested": publish("create_board", Operation(
        payload_model=BoardCreateRequest, fn=op_boards_create
    )),
    "worktracker/boards/update_requested": publish("update_board", Operation(
        payload_model=BoardUpdatePayload, fn=op_boards_update
    )),
    "worktracker/work_queues/list_requested": publish("list_queues", Operation(
        payload_model=WorkQueuesListPayload, fn=op_work_queues_list
    )),
    "worktracker/work_queues/create_requested": publish("create_queue", Operation(
        payload_model=WorkQueueCreateRequest, fn=op_work_queues_create
    )),
    "worktracker/work_queues/update_requested": publish("update_queue", Operation(
        payload_model=WorkQueueUpdatePayload, fn=op_work_queues_update
    )),
    "worktracker/work_queues/remove_requested": Operation(
        payload_model=WorkQueueIdPayload, fn=op_work_queues_delete
    ),
    "worktracker/work_queues/members_list_requested": publish("list_queue_members", Operation(
        payload_model=WorkQueueIdPayload, fn=op_work_queues_members_list
    )),
    "worktracker/work_queues/member_add_requested": publish("add_queue_member", Operation(
        payload_model=WorkQueueMemberAddPayload, fn=op_work_queues_member_add
    )),
    "worktracker/work_queues/member_remove_requested": publish("remove_queue_member", Operation(
        payload_model=WorkQueueMemberRemovePayload, fn=op_work_queues_member_remove
    )),
}
