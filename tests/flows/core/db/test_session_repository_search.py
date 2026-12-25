"""Тесты поиска сессий через durable workflow runtime."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from tests.fixtures.auth import seed_principal
from tests.flows.fixtures.durable import save_test_state, session_state, set_instance_time


class TestDurableWorkflowSessionSearch:
    @pytest.mark.asyncio
    async def test_search_all_sessions(self, app, unique_id, di, frontend_di):
        _ = app
        owner = await seed_principal(frontend_di, unique_id=unique_id, roles=["owner"])
        session1_id = f"flow1_{unique_id}:session1_{unique_id}"
        session2_id = f"flow2_{unique_id}:session2_{unique_id}"
        async with owner.context():
            await save_test_state(
                session_state(session1_id, f"user1_{unique_id}", first_message="Hello", message_count=5),
                di=di,
            )
            await save_test_state(
                session_state(session2_id, f"user2_{unique_id}", first_message="Hi", message_count=10),
                di=di,
            )
            page = await di.workflow_runtime.search_sessions(limit=500)

        assert page.total == 2
        assert {s.session_id for s in page.items} == {session1_id, session2_id}

    @pytest.mark.asyncio
    async def test_search_by_user_id(self, app, unique_id, di):
        _ = app
        runtime = di.workflow_runtime
        target_user = f"target_user_{unique_id}"

        session1_id = f"flow1_{unique_id}:session1_{unique_id}"
        session2_id = f"flow2_{unique_id}:session2_{unique_id}"

        await save_test_state(session_state(session1_id, target_user), di=di)
        await save_test_state(session_state(session2_id, f"other_user_{unique_id}"), di=di)

        page = await runtime.search_sessions(user_id=target_user, limit=100)

        assert page.total == 1
        assert page.items[0].session_id == session1_id
        assert page.items[0].user_id == target_user

    @pytest.mark.asyncio
    async def test_search_by_flow_id(self, app, unique_id, di):
        _ = app
        runtime = di.workflow_runtime
        target_flow = f"target_flow_{unique_id}"
        other_flow = f"other_flow_{unique_id}"

        session1_id = f"{target_flow}:session1_{unique_id}"
        session2_id = f"{other_flow}:session2_{unique_id}"

        await save_test_state(session_state(session1_id, f"user1_{unique_id}"), di=di)
        await save_test_state(session_state(session2_id, f"user2_{unique_id}"), di=di)

        page = await runtime.search_sessions(flow_id=target_flow, limit=100)

        assert page.total == 1
        assert page.items[0].session_id == session1_id
        assert page.items[0].flow_id == target_flow

    @pytest.mark.asyncio
    async def test_search_by_branch_id(self, app, unique_id, di):
        _ = app
        runtime = di.workflow_runtime
        flow_id = f"branch_flow_{unique_id}"
        target_branch_id = f"branch-a-{unique_id}"
        other_branch_id = f"branch-b-{unique_id}"
        session1_id = f"{flow_id}:session1_{unique_id}"
        session2_id = f"{flow_id}:session2_{unique_id}"

        await save_test_state(
            session_state(session1_id, f"user1_{unique_id}", branch_id=target_branch_id),
        di=di)
        await save_test_state(
            session_state(session2_id, f"user2_{unique_id}", branch_id=other_branch_id),
        di=di)

        page = await runtime.search_sessions(branch_id=target_branch_id, limit=100)

        assert page.total == 1
        assert page.items[0].session_id == session1_id

    @pytest.mark.asyncio
    async def test_search_by_date_range(self, app, unique_id, di):
        _ = app
        runtime = di.workflow_runtime
        base_user = f"date_test_user_{unique_id}"
        now = datetime.now(timezone.utc)
        date_from = now - timedelta(days=2)
        date_to = now - timedelta(days=1)
        date_old = now - timedelta(days=3)
        date_in_range = date_from + timedelta(hours=12)
        date_new = now

        session_old_id = f"flow1_{unique_id}:session_old_{unique_id}"
        session_in_range_id = f"flow2_{unique_id}:session_in_range_{unique_id}"
        session_new_id = f"flow3_{unique_id}:session_new_{unique_id}"

        await save_test_state(session_state(session_old_id, base_user), di=di)
        await save_test_state(session_state(session_in_range_id, base_user), di=di)
        await save_test_state(session_state(session_new_id, base_user), di=di)

        await set_instance_time(session_old_id, date_old)
        await set_instance_time(session_in_range_id, date_in_range)
        await set_instance_time(session_new_id, date_new)

        page = await runtime.search_sessions(
            user_id=base_user,
            date_from=date_from,
            date_to=date_to,
            limit=100,
        )

        assert page.total == 1
        assert page.items[0].session_id == session_in_range_id

    @pytest.mark.asyncio
    async def test_search_combined_filters(self, app, unique_id, di):
        _ = app
        runtime = di.workflow_runtime
        target_user = f"target_user_{unique_id}"
        target_flow = f"target_flow_{unique_id}"

        session1_id = f"{target_flow}:session1_{unique_id}"
        session2_id = f"other_flow_{unique_id}:session2_{unique_id}"
        session3_id = f"{target_flow}:session3_{unique_id}"

        await save_test_state(session_state(session1_id, target_user), di=di)
        await save_test_state(session_state(session2_id, target_user), di=di)
        await save_test_state(session_state(session3_id, f"other_user_{unique_id}"), di=di)

        page = await runtime.search_sessions(
            user_id=target_user,
            flow_id=target_flow,
            limit=100,
        )

        assert page.total == 1
        assert page.items[0].session_id == session1_id

    @pytest.mark.asyncio
    async def test_search_pagination(self, app, unique_id, di):
        _ = app
        runtime = di.workflow_runtime
        base_user = f"user_{unique_id}"
        flow_id = f"flow_{unique_id}"

        for i in range(5):
            await save_test_state(
                session_state(f"{flow_id}:session_{i}_{unique_id}", base_user),
            di=di)

        page1 = await runtime.search_sessions(user_id=base_user, limit=2, offset=0)
        page2 = await runtime.search_sessions(user_id=base_user, limit=2, offset=2)

        assert page1.total == page2.total == 5
        assert len(page1.items) == 2
        assert len(page2.items) == 2
        assert {s.session_id for s in page1.items}.isdisjoint({s.session_id for s in page2.items})

    @pytest.mark.asyncio
    async def test_search_empty_result(self, app, unique_id, di):
        _ = app
        runtime = di.workflow_runtime

        page = await runtime.search_sessions(
            user_id=f"nonexistent_user_{unique_id}",
            limit=100,
        )

        assert page.total == 0
        assert page.items == []

    @pytest.mark.asyncio
    async def test_search_ordering(self, app, unique_id, di):
        _ = app
        runtime = di.workflow_runtime
        base_user = f"user_{unique_id}"
        flow_id = f"flow_{unique_id}"
        now = datetime.now(timezone.utc)

        session1_id = f"{flow_id}:session1_{unique_id}"
        session2_id = f"{flow_id}:session2_{unique_id}"
        session3_id = f"{flow_id}:session3_{unique_id}"

        await save_test_state(session_state(session1_id, base_user), di=di)
        await save_test_state(session_state(session2_id, base_user), di=di)
        await save_test_state(session_state(session3_id, base_user), di=di)

        await set_instance_time(session1_id, now - timedelta(hours=2))
        await set_instance_time(session2_id, now - timedelta(hours=1))
        await set_instance_time(session3_id, now)

        page = await runtime.search_sessions(user_id=base_user, limit=100)

        assert page.total == 3
        assert [s.session_id for s in page.items] == [
            session3_id,
            session2_id,
            session1_id,
        ]
