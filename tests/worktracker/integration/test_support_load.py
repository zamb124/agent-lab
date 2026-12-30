"""A25. Сеть, права операторов, реальные компании и общий порядок страниц очереди."""

import asyncio
import json
import time
from contextlib import AsyncExitStack
from uuid import uuid4

import pytest
from oxyde import execute_raw

from apps.sync.authz.tuples import sync_channel_company_link, sync_channel_company_member_tuple
from apps.sync.models.channel import SyncChannel
from apps.sync.models.message import SyncMessage
from apps.sync.models.message_content import SyncMessageContent
from apps.sync.models.threads import SyncThread
from core.models.identity_models import Company
from core.utils.time import utcnow
from core.worktracker.models import (
    QueueAssignment,
    SyncMessageLink,
    SystemActor,
    UserActor,
    WorkItem,
)
from scripts.testing.load_metrics import elapsed, timings
from tests.worktracker.helpers.applicant import (
    applicant_headers,
    create_applicant,
    release_applicant,
)

COMPANIES = 1_000
QUESTIONS = 10_000
OPERATORS = 50
PAGE = 30


async def insert_rows(stack, model, key, values, objects):
    async def cleanup():
        _ = await model.objects.filter(**{key + "__in": values}).delete()

    stack.push_async_callback(cleanup)
    _ = await model.objects.bulk_create(objects, batch_size=400)


@pytest.mark.asyncio
@pytest.mark.timeout(300)
async def test_support_10000_questions_1000_companies_50_operators(
    authz_service, worktracker_service, worktracker_client_http, sync_client_http,
    auth_headers_system_user2, tmp_path,
):
    prefix = "sq" + uuid4().hex[:12]
    tenants = [f"{prefix}{n:04}" for n in range(COMPANIES)]
    channels = [f"ch_{tenant}" for tenant in tenants]
    ids = [f"{prefix}_{n:05}" for n in range(QUESTIONS)]
    queue = await worktracker_service.ensure_support_queue()
    qid = queue.work_queue_id
    clock = utcnow()
    assignment = QueueAssignment(work_queue_id=qid)
    async with AsyncExitStack() as stack:
        operators = []
        for n in range(OPERATORS):
            user = await create_applicant(authz_service, f"{prefix}_{n}", "system")
            stack.push_async_callback(release_applicant, authz_service, user, queue.company_id)
            actor = UserActor(user_id=user.user_id)
            await worktracker_service.add_queue_member(
                company_id="system", work_queue_id=qid, actor_user_id=queue.owner_user_id, member=actor,
            )
            stack.push_async_callback(
                worktracker_service.remove_queue_member,
                company_id=queue.company_id, work_queue_id=qid, actor_user_id=queue.owner_user_id, member=actor,
            )
            operators.append(applicant_headers(user, "system"))
        assert len({header["Authorization"] for header in operators}) == OPERATORS
        await insert_rows(stack, Company, "company_id", tenants, [
            Company(company_id=key, name=f"Компания {n // 2}", subdomain=key) for n, key in enumerate(tenants)
        ])
        await insert_rows(stack, SyncChannel, "channel_id", channels, [
            SyncChannel(
                channel_id=ch, company_id=tenants[n], name="Поддержка", namespace="default",
                created_by_user_id=queue.owner_user_id, channel_type="support",
            ) for n, ch in enumerate(channels)
        ])
        grants = [
            grant for i, channel in enumerate(channels)
            for grant in (sync_channel_company_link(channel, tenants[i]), sync_channel_company_member_tuple(channel, "system"))
        ]
        for start in range(0, len(grants), 100):
            batch = grants[start:start + 100]
            await authz_service.write(batch)
            stack.push_async_callback(authz_service.delete, batch)
        await insert_rows(stack, SyncMessage, "channel_id", channels, [
            SyncMessage(
                message_id=mid, company_id=tenants[n % COMPANIES], channel_id=channels[n % COMPANIES],
                sender_user_id=f"user_{n}", status="sent", sent_at=clock,
            ) for n, mid in enumerate(ids)
        ])
        await insert_rows(stack, SyncMessageContent, "message_id", ids, [
            SyncMessageContent(
                message_id=mid, content_type="text/plain", order_index=0, payload={"body": f"Вопрос {mid}"},
            ) for mid in ids
        ])
        await insert_rows(stack, SyncThread, "channel_id", channels, [
            SyncThread(
                thread_id=mid, company_id=tenants[n % COMPANIES], channel_id=channels[n % COMPANIES],
                root_message_id=mid, created_by_user_id=f"user_{n}", created_at=clock,
                is_support_question=True, registered_at=clock,
            ) for n, mid in enumerate(ids)
        ])
        sources = [SyncMessageLink(channel_id=channels[n % COMPANIES], message_id=mid) for n, mid in enumerate(ids)]
        items = [
            WorkItem(
                work_item_id=worktracker_service.source_id("system", source), company_id="system",
                namespace=prefix, title="Sync", created_by=SystemActor(), assignment=assignment,
                queue_only=True, created_at=clock, updated_at=clock, links=[source],
            ) for source in sources
        ]
        await insert_rows(stack, WorkItem, "namespace", [prefix], items)
        ordered = sorted((item.work_item_id for item in items), reverse=True)
        indexes = await execute_raw(
            """
            SELECT indexrelid::regclass::text AS name FROM pg_index
            WHERE indrelid='public.work_items'::regclass AND indisvalid AND indisready
            AND indexrelid::regclass::text IN ('ix_work_items_pending_reply', 'ix_work_items_response_alarm')
            """, [], using="worktracker",
        )
        assert len(indexes) == 2
        params = {"work_queue_id": qid, "namespace": prefix, "limit": PAGE, "exclude_terminal": True}
        url = "/worktracker/api/v1/work-items"
        denied = await worktracker_client_http.get(url, params=params, headers=auth_headers_system_user2)
        assert denied.raise_for_status().json()["total"] == 0

        async def read_page(headers, offset):
            started = time.monotonic()
            result = await worktracker_client_http.get(url, params={**params, "offset": offset}, headers=headers)
            page = result.raise_for_status().json()
            queue_ms = elapsed(started)
            assert page["total"] == QUESTIONS
            assert [item["work_item_id"] for item in page["items"]] == ordered[offset:offset + PAGE]
            roots = [item["links"][0]["message_id"] for item in page["items"]]
            started = time.monotonic()
            reply = await sync_client_http.post(
                "/sync/api/v1/support/previews", headers=headers, json={"message_ids": roots},
            )
            previews = reply.raise_for_status().json()["previews"]
            assert previews == {key: f"Вопрос {key}" for key in roots}
            return queue_ms, elapsed(started)

        async def search(text, offset=0, headers=operators[0]):
            return await sync_client_http.post(
                "/sync/api/v1/support/search", headers=headers, json={"scope": "desk", "text": text, "offset": offset, "limit": 30},
            )

        assert (await search(prefix, headers=auth_headers_system_user2)).status_code == 403
        beyond = (await search(prefix, PAGE)).raise_for_status().json()
        assert beyond["has_more"]
        assert [hit["root_message_id"] for hit in beyond["items"]] == list(reversed(ids))[PAGE:PAGE * 2]
        domain = (await search(f"@{tenants[-1]}")).raise_for_status().json()
        assert len(domain["items"]) == 10 and not domain["has_more"]
        assert all(hit["channel_id"] == channels[-1] for hit in domain["items"])
        title = (await search(f"Вопрос {ids[0]}")).raise_for_status().json()
        assert [hit["root_message_id"] for hit in title["items"]] == [ids[0]]
        samples = []
        for offset in (0, PAGE, (QUESTIONS // PAGE) * PAGE):
            samples.extend(await asyncio.gather(*(read_page(headers, offset) for headers in operators)))
        report = {
            "operators": OPERATORS, "companies": COMPANIES, "questions": QUESTIONS,
            "requests": len(samples) * 2, "queue_ms": timings([sample[0] for sample in samples]),
            "previews_ms": timings([sample[1] for sample in samples]),
        }
        (tmp_path / "support-load.json").write_text(json.dumps(report), encoding="utf-8")
