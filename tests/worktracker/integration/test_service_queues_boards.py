"""WorkItemService: очереди, доски, members."""

from __future__ import annotations

import pytest

from core.identity.flow_employee import flow_employee_user_id
from core.worktracker.models import BoardColumn, UserActor, WorkItemState, WorkQueue
from core.worktracker.service import WorkQueueNotFound

pytestmark = pytest.mark.asyncio


async def test_support_contact_is_internal_and_does_not_grant_access(worktracker_service, unique_id: str) -> None:
    queue = await worktracker_service.ensure_support_queue()
    assert await worktracker_service.support_contact(queue.owner_user_id) == queue.owner_user_id
    assert await worktracker_service.support_contact(unique_id) is None
    assert await worktracker_service.list_queues("system", user_id=unique_id) == []


async def test_support_queue_cannot_be_claimed_by_manual_creation(worktracker_service, unique_id: str) -> None:
    with pytest.raises(ValueError, match="Reserved"):
        await worktracker_service.create_queue(
            company_id="system", name="Inbox", slug=WorkQueue.SUPPORT_SLUG, creator=UserActor(user_id=unique_id)
        )


async def test_create_queue_duplicate_slug_raises(worktracker_service, unique_id: str) -> None:
    slug = f"q-{unique_id}"
    await worktracker_service.create_queue(company_id="system", name="Q", slug=slug)
    with pytest.raises(ValueError):
        await worktracker_service.create_queue(company_id="system", name="Q2", slug=slug)


async def test_get_queue_by_slug(worktracker_service, unique_id: str) -> None:
    slug = f"slug-{unique_id}"
    with pytest.raises(WorkQueueNotFound):
        await worktracker_service.get_queue_by_slug("system", slug)
    created = await worktracker_service.create_queue(
        company_id="system",
        name="Queue",
        slug=slug,
    )
    fetched = await worktracker_service.get_queue_by_slug("system", slug)
    assert fetched.work_queue_id == created.work_queue_id


async def test_queue_members_and_is_member(worktracker_service, unique_id: str) -> None:
    owner_id = f"owner_{unique_id}"
    queue = await worktracker_service.create_queue(
        company_id="system",
        name="Members",
        slug=f"m-{unique_id}",
        creator=UserActor(user_id=owner_id),
    )
    user_id = f"user_{unique_id}"
    member = UserActor(user_id=user_id)
    foreign = f"other-{unique_id}"
    with pytest.raises(WorkQueueNotFound):
        await worktracker_service.add_queue_member(
            company_id=foreign, work_queue_id=queue.work_queue_id, member=member, actor_user_id=owner_id,
        )
    assert not await worktracker_service.is_member(queue.work_queue_id, member)
    await worktracker_service.add_queue_member(
        company_id="system",
        work_queue_id=queue.work_queue_id,
        member=UserActor(user_id=user_id),
        actor_user_id=owner_id,
    )
    assert await worktracker_service.is_member(queue.work_queue_id, UserActor(user_id=user_id))
    members = await worktracker_service.list_queue_members(queue.company_id, queue.work_queue_id)
    assert {m.member.user_id for m in members if isinstance(m.member, UserActor)} == {
        owner_id,
        user_id,
    }

    with pytest.raises(WorkQueueNotFound):
        await worktracker_service.list_queue_members(foreign, queue.work_queue_id)
    with pytest.raises(WorkQueueNotFound):
        await worktracker_service.remove_queue_member(
            company_id=foreign, work_queue_id=queue.work_queue_id, member=member, actor_user_id=owner_id,
        )
    assert await worktracker_service.is_member(queue.work_queue_id, member)
    removed = await worktracker_service.remove_queue_member(
        company_id=queue.company_id, work_queue_id=queue.work_queue_id,
        member=UserActor(user_id=user_id),
        actor_user_id=owner_id,
    )
    assert removed is True
    assert not await worktracker_service.is_member(queue.work_queue_id, UserActor(user_id=user_id))


async def test_add_flow_employee_queue_member(worktracker_service, unique_id: str) -> None:
    owner_id = f"owner_{unique_id}"
    queue = await worktracker_service.create_queue(
        company_id="system",
        name="Agents",
        slug=f"ag-{unique_id}",
        creator=UserActor(user_id=owner_id),
    )
    emp_id = flow_employee_user_id(f"flow_{unique_id}")
    await worktracker_service.add_queue_member(
        company_id="system",
        work_queue_id=queue.work_queue_id,
        member=UserActor(user_id=emp_id),
        actor_user_id=owner_id,
    )
    members = await worktracker_service.list_queue_members(queue.company_id, queue.work_queue_id)
    assert any(
        isinstance(m.member, UserActor) and m.member.user_id == emp_id for m in members
    )


async def test_list_boards_by_namespace(worktracker_service, unique_id: str) -> None:
    namespace = f"ns-{unique_id}"
    board = await worktracker_service.create_board(
        company_id="system",
        name="Board",
        namespace=namespace,
        columns=[
            BoardColumn(
                board_column_id="todo",
                label="To do",
                state=WorkItemState.OPEN,
                position=0,
            )
        ],
    )
    boards = await worktracker_service.list_boards("system", namespace=namespace)
    assert any(b.board_id == board.board_id for b in boards)


async def test_ensure_generic_board_idempotent(worktracker_service) -> None:
    first = await worktracker_service.ensure_generic_board(company_id="system")
    second = await worktracker_service.ensure_generic_board(company_id="system")
    assert first.board_id == second.board_id
