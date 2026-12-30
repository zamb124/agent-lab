"""Разные адреса у одноимённых компаний, общая и личная аудитории в одних сессиях."""

from contextlib import AsyncExitStack
from uuid import uuid4

import pytest

from core.context.command import (
    command_reply_requirements,
    reset_command_event_id,
    set_command_event_id,
)
from core.identity.flow_employee import deactivate_flow_employee, ensure_flow_employee
from core.models.identity_models import Company, User
from core.utils.tokens import get_token_service
from core.worktracker.events import operator_requirement
from core.worktracker.models import UserActor
from tests.sync.conftest import require_sync_di
from tests.worktracker.helpers.applicant import (
    add_applicant,
    applicant_headers,
    create_applicant,
    release_applicant,
)


@pytest.mark.asyncio
@pytest.mark.timeout(120)
async def test_two_north_companies_keep_distinct_customer_and_operator_histories(
    sync_client, sync_database, worktracker_di,
) -> None:
    _ = sync_database
    di = require_sync_di()
    authz = di.authz_service
    service = worktracker_di.work_item_service
    queue = await service.ensure_support_queue()
    prefix = uuid4().hex[:12]
    path = "/sync/api/v1/support"
    a, b = f"north-a-{prefix}", f"north-b-{prefix}"
    for slug in (a, b):
        _ = await Company.set(Company(company_id=f"org-{slug}", subdomain=slug, name="Север", balance=1000.0))

    async def find(headers: dict[str, str], scope: str, text: str) -> set[str]:
        found = await sync_client.post(
            f"{path}/search", headers=headers, json={"scope": scope, "text": text, "limit": 20},
        )
        page = found.raise_for_status().json()
        assert not page["has_more"]
        return {row["root_message_id"] for row in page["items"]}

    async with AsyncExitStack() as stack:
        async def person(label: str, company_id: str) -> User:
            user = await create_applicant(authz, prefix + label, company_id)
            stack.push_async_callback(release_applicant, authz, user, company_id)
            return user

        author = await person("author", f"org-{a}")
        await add_applicant(authz, author, f"org-{b}")
        stack.push_async_callback(release_applicant, authz, author, f"org-{b}", delete=False)
        colleague = applicant_headers(await person("peer", f"org-{a}"), f"org-{a}")
        bystander = applicant_headers(await person("staff", "system"), "system")
        owner = {"Authorization": "Bearer " + get_token_service().create_token(queue.owner_user_id, company_id="system")}
        operators = []
        for label in ("one", "two"):
            operator = await person(label, "system")
            actor = UserActor(user_id=operator.user_id)
            await service.add_queue_member(
                company_id="system", work_queue_id=queue.work_queue_id, member=actor, actor_user_id=queue.owner_user_id,
            )
            stack.push_async_callback(
                service.remove_queue_member, company_id="system", work_queue_id=queue.work_queue_id,
                member=actor, actor_user_id=queue.owner_user_id,
            )
            operators.append(applicant_headers(operator, "system"))

        employee = await ensure_flow_employee(
            authz, flow_id=prefix, name="Flow", company_id="system", roles=["member"],
            curator_user_ids=[queue.owner_user_id],
        )
        stack.push_async_callback(User.delete_by_id, employee.user_id)
        stack.push_async_callback(deactivate_flow_employee, authz, flow_id=prefix, company_id="system")
        with pytest.raises(ValueError, match="Support operators"):
            _ = await service.add_queue_member(
                company_id="system", work_queue_id=queue.work_queue_id,
                member=UserActor(user_id=employee.user_id), actor_user_id=queue.owner_user_id,
            )
        assert (await sync_client.post(f"{path}/resolve")).status_code == 401
        assert (await sync_client.post(
            f"{path}/resolve", headers=applicant_headers(employee, "system"), json={"private": True},
        )).status_code == 403
        assert (await sync_client.post(
            f"{path}/search", headers=bystander, json={"scope": "desk", "text": prefix},
        )).status_code == 403

        roots: dict[tuple[str, bool], str] = {}
        channels: set[str] = set()
        for slug in (a, b):
            cid = f"org-{slug}"
            customer = applicant_headers(author, cid)
            assert not await find(customer, "mine", prefix)
            for private in (False, True):
                result = await sync_client.post(f"{path}/resolve", headers=customer, json={"private": private})
                row = result.raise_for_status().json()
                assert row["owner_company_name"] == "Север" and row["owner_company_subdomain"] == slug
                assert row["company_id"] == cid and row["channel_id"] not in channels
                assert row.get("support_requester_id") == (author.user_id if private else None)
                channels.add(row["channel_id"])
                messages = f"/sync/api/v1/channels/{row['channel_id']}/messages"
                empty = await sync_client.get(messages, headers=customer)
                assert empty.raise_for_status().json()["items"] == []
                sent = await sync_client.post(messages, headers=customer, json={
                    "contents": [{"type": "text/plain", "order": 0, "data": {"body": f"Вопрос {prefix}"}}],
                    "local_id": uuid4().hex,
                })
                roots[slug, private] = sent.raise_for_status().json()["message_id"]
                for headers, allowed in ((colleague, slug == a and not private), (bystander, not private)):
                    read = await sync_client.get(messages, headers=headers)
                    assert read.status_code == (200 if allowed else 403)
                    assert (roots[slug, private] in read.text) is allowed
        for slug in (b, a):
            customer = applicant_headers(author, f"org-{slug}")
            assert await find(customer, "company", prefix) == {roots[slug, False]}
            assert await find(customer, "mine", prefix) == {roots[slug, False], roots[slug, True]}
            for staff in (owner, *operators):
                assert await find(staff, "desk", "@" + slug.upper()) == {roots[slug, False], roots[slug, True]}
        assert await find(colleague, "company", prefix) == {roots[a, False]}
        assert not await find(colleague, "mine", prefix)
        token = set_command_event_id(uuid4().hex)
        try:
            page = await di.channel_service.search_questions(
                scope="desk", company_id="system", user_id=queue.owner_user_id,
                text="#" + roots[a, False], limit=1, offset=0,
            )
            assert [item.root_message_id for item in page.items] == [roots[a, False]]
            assert operator_requirement(queue.work_queue_id) in command_reply_requirements()
        finally:
            reset_command_event_id(token)
