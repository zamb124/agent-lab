"""Worktracker owns the same operations for the UI, tools and program SDKs."""

from apps.worktracker.di import Di
from apps.worktracker.realtime.command_router import WORKTRACKER_CAPABILITIES
from apps.worktracker.realtime.operations import (
    WorkItemCancelPayload,
    WorkItemCommentPayload,
    WorkItemCompletePayload,
    cancel_work_item,
    complete_work_item,
    op_work_items_comment,
    op_work_items_create,
)
from core.authz.models import AuthzObject
from core.capabilities import CapabilityCallRequest, CapabilityCallResponse
from core.capabilities.operations import DomainOperation, invoke_operation
from core.context.capability import capability_context
from core.errors.boundary import InvalidOperationArguments, PlatformNotFoundError
from core.identity.flow_employee import flow_employee_user_id, is_flow_employee_user_id
from core.types import JsonValue
from core.worktracker.models import WorkItemCommentRole, build_generic_board_columns
from core.worktracker.requests import WorkItemCreateRequest
from core.worktracker.service import WorkQueueNotFound


async def execute_operation(command: DomainOperation, di: Di) -> CapabilityCallResponse:
    grant = command.request.name

    async def invoke(request: CapabilityCallRequest) -> JsonValue:
        async with capability_context(request.context) as actor:
            user = actor.user
            company_id = request.context.company_id
            args = request.kwargs.copy()
            if grant.startswith("tools."):
                if request.name == "worktracker.get_queue_by_slug" or "assignee_queue_slug" in args:
                    lookup = request.name == "worktracker.get_queue_by_slug"
                    slug = args.pop("work_queue_slug" if lookup else "assignee_queue_slug", None)
                    if not isinstance(slug, str) or not slug.strip():
                        raise InvalidOperationArguments("Expected a queue slug")
                    try:
                        queue = await di.work_item_service.get_queue_by_slug(company_id, slug)
                    except WorkQueueNotFound as exc:
                        if lookup:
                            return {"found": False}
                        raise PlatformNotFoundError("Queue not found") from exc
                    await di.authz_service.require_can_view(
                        AuthzObject.work_queue(queue.work_queue_id), user_id=user.user_id
                    )
                    if lookup:
                        return queue.model_dump(mode="json")
                    args["assignment"] = {"assignee_kind": "queue", "work_queue_id": queue.work_queue_id}
                if request.name in {"worktracker.create_manual_task", "worktracker.reassign"}:
                    employee = args.pop("assignee_flow_id", None)
                    if isinstance(employee, str):
                        args["assignment"] = {
                            "assignee_kind": "users", "user_ids": [flow_employee_user_id(employee)],
                        }
                    if request.name == "worktracker.create_manual_task":
                        item = await op_work_items_create(
                            WorkItemCreateRequest.model_validate(args), user=user, di=di, manual=True,
                        )
                        return item.model_dump(mode="json")
                if request.name == "worktracker.update_board" and args.get("columns") == []:
                    args["columns"] = [c.model_dump(mode="json") for c in build_generic_board_columns()]
                if request.name in {"worktracker.complete", "worktracker.cancel"}:
                    completion = (
                        await complete_work_item(WorkItemCompletePayload.model_validate(args), user=user, di=di)
                        if request.name == "worktracker.complete"
                        else await cancel_work_item(WorkItemCancelPayload.model_validate(args), user=user, di=di)
                    )
                    return {
                        "work_item_id": completion.work_item.work_item_id,
                        "state": completion.work_item.state.value,
                        "newly_terminal": completion.newly_terminal,
                    }
                if request.name == "worktracker.add_comment":
                    role = WorkItemCommentRole.AGENT if is_flow_employee_user_id(user.user_id) else WorkItemCommentRole.USER
                    comment = await op_work_items_comment(
                        WorkItemCommentPayload.model_validate(args), user=user, di=di, role=role,
                    )
                    return comment.model_dump(mode="json")
            entry = WORKTRACKER_CAPABILITIES.get(request.name)
            if entry is None:
                raise PlatformNotFoundError("Unknown Worktracker capability")
            result = await entry.operation.run(args, user=user, di=di)
            if request.name == "worktracker.remove_queue_member":
                return {"removed": True}
            return result

    return await invoke_operation(command.target(), di.redis_client, invoke)
