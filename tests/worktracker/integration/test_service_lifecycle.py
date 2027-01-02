"""WorkItemService: lifecycle, state machine, delete."""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest

from core.authz.company_sync import remove_company_member, sync_company_member_roles
from core.identity.flow_employee import flow_employee_user_id
from core.utils.time import utcnow
from core.worktracker.models import (
    BoardColumn,
    QueueAssignment,
    SyncMessageLink,
    SystemActor,
    UserActor,
    UsersAssignment,
    WorkItem,
    WorkItemResolution,
    WorkItemState,
    WorkItemToWorkItemLink,
)
from core.worktracker.models.response import QueueResponse, ResponsePolicy
from core.worktracker.service import WorkItemService, WorkItemTitleConflict

pytestmark = pytest.mark.asyncio


async def test_update_each_field_independently(worktracker_service, unique_id: str) -> None:
    item = await worktracker_service.create_manual_task(
        company_id="system",
        title=f"upd-{unique_id}",
        created_by=UserActor(user_id=f"user_{unique_id}"),
    )
    updated = await worktracker_service.update(
        company_id="system",
        work_item_id=item.work_item_id,
        title=f"new-{unique_id}",
        description="desc",
        labels=["x"],
    )
    assert updated.title == f"new-{unique_id}"
    assert updated.description == "desc"
    assert updated.labels == ["x"]


async def test_title_undo_does_not_replace_a_concurrent_edit(
    worktracker_service: WorkItemService, unique_id: str,
) -> None:
    item = await worktracker_service.create_manual_task(
        company_id="system", title="Original", created_by=UserActor(user_id=f"user_{unique_id}"),
    )
    task_id = item.work_item_id
    _ = await worktracker_service.update(company_id="system", work_item_id=task_id, title="Proposed", description="User text")
    restored = await worktracker_service.update(company_id="system", work_item_id=task_id, expected_title="Proposed", title="Original")
    assert restored.title == "Original" and restored.description == "User text"
    _ = await worktracker_service.update(company_id="system", work_item_id=task_id, title="Newer")
    with pytest.raises(WorkItemTitleConflict):
        _ = await worktracker_service.update(company_id="system", work_item_id=task_id, expected_title="Proposed", title="Original")
    assert (await WorkItem.require_in_company("system", item.work_item_id)).title == "Newer"


async def test_delete_in_company(worktracker_service, unique_id: str) -> None:
    item = await worktracker_service.create(
        company_id="system",
        title=f"del-{unique_id}",
        created_by=SystemActor(),
    )
    deleted = await WorkItem.delete_in_company("system", item.work_item_id)
    assert deleted is True
    with pytest.raises(ValueError):
        await WorkItem.require_in_company("system", item.work_item_id)


async def test_reassign_terminal_forbidden(worktracker_service, unique_id: str) -> None:
    item = await worktracker_service.create(
        company_id="system",
        title=f"term-{unique_id}",
        created_by=SystemActor(),
    )
    await worktracker_service.complete(company_id="system", work_item_id=item.work_item_id)
    with pytest.raises(ValueError):
        await worktracker_service.reassign(
            company_id="system",
            work_item_id=item.work_item_id,
            assignment=UsersAssignment(user_ids=[flow_employee_user_id("flow_x")]),
        )


async def test_complete_idempotent(worktracker_service, unique_id: str) -> None:
    item = await worktracker_service.create(
        company_id="system",
        title=f"idem-{unique_id}",
        created_by=SystemActor(),
    )
    first = await worktracker_service.complete(
        company_id="system",
        work_item_id=item.work_item_id,
        resolution=WorkItemResolution(text="ok"),
    )
    assert first.newly_terminal is True
    second = await worktracker_service.complete(company_id="system", work_item_id=item.work_item_id)
    assert second.newly_terminal is False


async def test_cancel_and_reject_terminal_states(worktracker_service, unique_id: str) -> None:
    to_cancel = await worktracker_service.create(
        company_id="system",
        title=f"cancel-{unique_id}",
        created_by=SystemActor(),
    )
    cancelled = await worktracker_service.cancel(
        company_id="system", work_item_id=to_cancel.work_item_id
    )
    assert cancelled.work_item.state is WorkItemState.CANCELLED

    to_reject = await worktracker_service.create(
        company_id="system",
        title=f"reject-{unique_id}",
        created_by=SystemActor(),
    )
    rejected = await worktracker_service.reject(
        company_id="system",
        work_item_id=to_reject.work_item_id,
        reason="bad",
    )
    assert rejected.work_item.state is WorkItemState.FAILED


async def test_move_syncs_state_from_column(worktracker_service: WorkItemService, unique_id: str) -> None:
    board = await worktracker_service.create_board(
        company_id="system",
        name=f"board-{unique_id}",
        columns=[
            BoardColumn(
                board_column_id="todo",
                label="To do",
                state=WorkItemState.OPEN,
                position=0,
            ),
            BoardColumn(
                board_column_id="doing",
                label="Doing",
                state=WorkItemState.IN_PROGRESS,
                position=1,
            ),
        ],
    )
    item = await worktracker_service.create(
        company_id="system",
        title=f"mv-{unique_id}",
        created_by=SystemActor(),
        board_id=board.board_id,
        board_column_id="todo",
    )
    moved = await worktracker_service.move(
        company_id="system",
        work_item_id=item.work_item_id,
        board_column_id="doing",
    )
    assert moved.state is WorkItemState.IN_PROGRESS
    for state, column_id in ((WorkItemState.OPEN, "todo"), (WorkItemState.IN_PROGRESS, "doing")):
        changed = await worktracker_service.move(company_id="system", work_item_id=item.work_item_id, state=state)
        assert changed.state == state and changed.board_column_id == column_id


async def test_claim_only_unclaimed_queue_item(
    worktracker_service,
    unique_id: str,
) -> None:
    member = f"user_{unique_id}"
    queue = await worktracker_service.create_queue(
        company_id="system",
        name="Ops",
        slug=f"ops-{unique_id}",
        creator=UserActor(user_id=member),
    )
    item = await worktracker_service.create(
        company_id="system",
        title=f"claim-{unique_id}",
        created_by=SystemActor(),
        assignment=QueueAssignment(work_queue_id=queue.work_queue_id),
    )
    claimed = await worktracker_service.claim(
        company_id="system",
        work_item_id=item.work_item_id,
        user_id=member,
    )
    assert claimed.assignment.claimed_by_user_id == member
    assert claimed.state is WorkItemState.IN_PROGRESS


async def test_two_operators_one_claim_and_replay_after_close(worktracker_service, authz_service, unique_id: str) -> None:
    owner, peer = f"owner_{unique_id}", f"peer_{unique_id}"
    for uid in (owner, peer):
        await sync_company_member_roles(authz_service, company_id="system", user_id=uid, roles=["user"])
    queue = await worktracker_service.create_queue(
        company_id="system", name="Inbox", slug=f"in-{unique_id}", creator=UserActor(user_id=owner)
    )
    await worktracker_service.add_queue_member(
        company_id="system", work_queue_id=queue.work_queue_id,
        member=UserActor(user_id=peer), actor_user_id=owner,
    )

    async def register() -> WorkItem:
        return await worktracker_service.create(
            company_id="system", title="Request", created_by=SystemActor(),
            assignment=QueueAssignment(work_queue_id=queue.work_queue_id),
            source=SyncMessageLink(channel_id=unique_id, message_id=f"m_{unique_id}"),
        )

    first, second = await asyncio.gather(register(), register())
    assert first.work_item_id == second.work_item_id
    assert first.queue_only
    outsider = f"outsider_{unique_id}"
    for uid, expected in ((owner, 1), (peer, 1), (outsider, 0)):
        page = await WorkItem.list_page_by_created_desc(
            "system", limit=10, offset=0, work_item_id=first.work_item_id,
            operator_queue_ids=await worktracker_service.operator_queue_ids(uid)
        )
        assert page.total == len(page.items) == expected
    with pytest.raises(ValueError, match="not found"):
        await worktracker_service.require_visible("system", first.work_item_id, outsider)

    async def claim(uid: str) -> WorkItem:
        return await worktracker_service.claim(
            company_id="system", work_item_id=first.work_item_id, user_id=uid
        )

    outcomes = await asyncio.gather(claim(owner), claim(peer), return_exceptions=True)
    successes = [result for result in outcomes if isinstance(result, WorkItem)]
    assert len(successes) == 1
    assert sum(isinstance(result, ValueError) for result in outcomes) == 1
    assignment = successes[0].assignment
    assert isinstance(assignment, QueueAssignment)
    winner = assignment.claimed_by_user_id
    assert winner is not None
    assert (await claim(winner)).updated_at == successes[0].updated_at
    for uid, reason in ((outsider, "not found"), (peer if owner == winner else owner, "claim")):
        with pytest.raises(ValueError, match=reason):
            await worktracker_service.cancel(company_id="system", work_item_id=first.work_item_id, actor_user_id=uid)
    with pytest.raises(ValueError, match="immutable"):
        await worktracker_service.update(company_id="system", work_item_id=first.work_item_id, actor_user_id=winner, links=[])

    task = await worktracker_service.create_manual_task(
        company_id="system", title="Investigate import", created_by=UserActor(user_id=winner),
    )
    link = WorkItemToWorkItemLink(work_item_id=task.work_item_id)

    async def attach(related):
        return await worktracker_service.update(
            company_id="system", work_item_id=first.work_item_id, actor_user_id=winner,
            links=[*first.links, *related],
        )

    with pytest.raises(ValueError, match="Choose"):
        await attach([WorkItemToWorkItemLink(work_item_id=first.work_item_id)])
    updated = await attach([link])
    assert updated.links == [*first.links, link]
    assert (await register()).links == updated.links
    assert (await worktracker_service.require_visible("system", task.work_item_id, outsider)).links == []
    with pytest.raises(ValueError, match="one related"):
        await attach([link, link])
    assert (await attach([])).links == first.links
    assert await worktracker_service.require_visible("system", task.work_item_id, winner) == task

    async def release(uid: str) -> WorkItem:
        return await worktracker_service.reassign(
            company_id="system", work_item_id=first.work_item_id, actor_user_id=uid,
            assignment=QueueAssignment(work_queue_id=queue.work_queue_id),
        )

    next_owner = peer if winner == owner else owner
    with pytest.raises(ValueError, match="claim"):
        await release(next_owner)
    async def transfer(actor: str, to: str) -> WorkItem:
        return await worktracker_service.reassign(
            company_id="system", work_item_id=first.work_item_id, actor_user_id=actor,
            assignment=QueueAssignment(work_queue_id=queue.work_queue_id, claimed_by_user_id=to),
        )
    with pytest.raises(ValueError, match="active operators"):
        await transfer(winner, outsider)
    assigned = await transfer(winner, next_owner)
    assert isinstance(assigned.assignment, QueueAssignment)
    assert assigned.state is WorkItemState.IN_PROGRESS and assigned.assignment.claimed_by_user_id == next_owner
    with pytest.raises(ValueError, match="claim"):
        await release(winner)
    for uid, expected in ((winner, 0), (next_owner, 1)):
        mine = await WorkItem.list_page_by_created_desc(
            "system", limit=10, offset=0, work_queue_id=queue.work_queue_id,
            assignee_user_id=uid, operator_queue_ids=[queue.work_queue_id],
        )
        assert len(mine.items) == mine.total == expected
    _ = await transfer(next_owner, winner)
    returned = await release(winner)
    assert returned.state is WorkItemState.OPEN
    assert isinstance(returned.assignment, QueueAssignment) and returned.assignment.claimed_by_user_id is None
    assert (await claim(peer)).state is WorkItemState.IN_PROGRESS
    assert await worktracker_service.release_inactive_claims("system", queue.work_queue_id) == 0
    await remove_company_member(authz_service, company_id="system", user_id=peer)
    assert await worktracker_service.release_inactive_claims("system", queue.work_queue_id) == 1
    assert await worktracker_service.release_inactive_claims("system", queue.work_queue_id) == 0
    recovered = await worktracker_service.require_visible("system", first.work_item_id, owner)
    assert recovered.state is WorkItemState.OPEN and recovered.assignment.claimed_by_user_id is None
    await sync_company_member_roles(authz_service, company_id="system", user_id=peer, roles=["user"])
    winner = next_owner
    assert (await claim(winner)).state is WorkItemState.IN_PROGRESS
    await worktracker_service.complete(company_id="system", work_item_id=first.work_item_id, actor_user_id=winner)
    with pytest.raises(ValueError, match="terminal"):
        await release(winner)
    with pytest.raises(ValueError, match="terminal"):
        _ = await claim(winner)
    assert (await register()).state is WorkItemState.DONE
    for uid in (owner, peer):
        await remove_company_member(authz_service, company_id="system", user_id=uid)
        with pytest.raises(ValueError, match="not found"):
            await worktracker_service.require_visible("system", first.work_item_id, uid)


async def test_response_dispatch_replay_and_schedule_change(worktracker_service, authz_service, unique_id: str) -> None:
    owner, peer = f"duty_owner_{unique_id}", f"on_call_{unique_id}"
    for uid in (owner, peer):
        await sync_company_member_roles(authz_service, company_id="system", user_id=uid, roles=["user"])
    queue = await worktracker_service.create_queue(
        company_id="system", name="Duty", slug=f"duty-{unique_id}", creator=UserActor(user_id=owner)
    )
    await worktracker_service.add_queue_member(
        company_id="system", work_queue_id=queue.work_queue_id, member=UserActor(user_id=peer), actor_user_id=owner,
    )
    policy = ResponsePolicy(
        enabled=True, timezone="UTC", starts="00:00", ends="00:00", weekdays=list(range(7)),
        first_minutes=60, next_minutes=30, operator_ids=[peer],
    )

    async def configure() -> None:
        await worktracker_service.update_queue(
            company_id="system", work_queue_id=queue.work_queue_id, response_policy=policy, actor_user_id=owner,
        )

    await configure()
    start = utcnow() + timedelta(days=1)
    item = await worktracker_service.create(
        company_id="system", title="Request", created_by=SystemActor(),
        assignment=QueueAssignment(work_queue_id=queue.work_queue_id),
        source=SyncMessageLink(channel_id=unique_id, message_id=f"duty_{unique_id}"),
        response=QueueResponse(activity_at=start, waiting_since=start),
    )
    async def filtered(view, *, allowed=True, offset=0):
        page = await WorkItem.list_page_by_created_desc(
            "system", limit=1, offset=offset, work_queue_id=queue.work_queue_id, response_filter=view,
            operator_queue_ids=[queue.work_queue_id] if allowed else [],
        )
        assert len(page.items) == max(0, page.total - offset)
        return page.total

    assert await filtered("waiting") == 1
    assert await filtered("waiting", offset=1) == 1
    assert await filtered("waiting", allowed=False) == 0
    assert await filtered("overdue") == await filtered("answered") == await filtered("closed") == 0
    assert item.due_date == start + timedelta(hours=1)
    deliveries = []

    async def emit(_item, recipients, escalation, event_id):
        deliveries.append((recipients, escalation, event_id))

    async def wake(minutes):
        await worktracker_service.check_response_alarm(
            "system", item.work_item_id, start + timedelta(minutes=minutes), emit
        )

    await wake(-1)
    assert not deliveries
    unacknowledged: list[str] = []

    async def lost_receipt(_item: WorkItem, recipients: list[str], escalation: bool, event_id: str) -> None:
        assert recipients == [peer] and not escalation
        unacknowledged.append(event_id)
        raise TimeoutError("Delivery receipt unavailable")

    with pytest.raises(TimeoutError, match="Delivery receipt unavailable"):
        await worktracker_service.check_response_alarm("system", item.work_item_id, start, lost_receipt)
    pending = await WorkItem.get(item.work_item_id)
    assert pending and pending.response and not pending.response.notified
    assert pending.state == item.state and pending.links == item.links
    assert pending.response_alert_at == start and pending.due_date == item.due_date
    assert await filtered("waiting") == 1
    await asyncio.gather(wake(0), wake(0))
    assert len(deliveries) == 1 and deliveries[0][:2] == ([peer], False)
    assert unacknowledged == [deliveries[0][2]]
    later = start + timedelta(minutes=1)
    await worktracker_service.record_response(
        "system", item.work_item_id, QueueResponse(activity_at=later, waiting_since=start)
    )
    policy.first_minutes = 75
    await configure()
    await wake(60)
    assert len(deliveries) == 1
    await asyncio.gather(wake(75), wake(76))
    assert len(deliveries) == 2 and deliveries[1][:2] == ([owner], True)
    assert deliveries[0][2] != deliveries[1][2]
    answer = start + timedelta(minutes=80)
    await worktracker_service.record_response(
        "system", item.work_item_id, QueueResponse(activity_at=answer, waiting_since=None, first_answered_at=answer)
    )
    stale = await worktracker_service.record_response(
        "system", item.work_item_id, QueueResponse(activity_at=start, waiting_since=start)
    )
    assert stale.due_date is stale.response_alert_at is None
    assert await filtered("answered") == 1
    assert await filtered("waiting") == 0
    next_question = answer + timedelta(minutes=5)
    resumed = await worktracker_service.record_response(
        "system", item.work_item_id,
        QueueResponse(activity_at=next_question, waiting_since=next_question, first_answered_at=answer),
    )
    assert resumed.due_date == next_question + timedelta(minutes=30)
    await worktracker_service.claim(company_id="system", work_item_id=item.work_item_id, user_id=owner)
    await wake(85)
    assert deliveries[-1][:2] == ([owner], False)
    with pytest.raises(ValueError, match="latest reply"):
        await worktracker_service.complete(
            company_id="system", work_item_id=item.work_item_id, actor_user_id=owner, expected_activity_at=answer,
        )
    await worktracker_service.complete(
        company_id="system", work_item_id=item.work_item_id, actor_user_id=owner, expected_activity_at=next_question,
    )
    assert await filtered("waiting") == await filtered("answered") == 0
    assert await filtered("closed") == 1
    await wake(120)
    assert len(deliveries) == 3

    for author, recipient, escalate in ((peer, owner, True), (owner, peer, False)):
        other = await worktracker_service.create(
            company_id="system", title="Operator as customer", created_by=SystemActor(),
            assignment=QueueAssignment(work_queue_id=queue.work_queue_id),
            source=SyncMessageLink(channel_id=unique_id, message_id=f"ask_{author}", requester_user_id=author),
            response=QueueResponse(activity_at=start, waiting_since=start),
        )
        await worktracker_service.check_response_alarm("system", other.work_item_id, start, emit)
        assert deliveries[-1][:2] == ([recipient], escalate)
    assert len(deliveries) == 5
