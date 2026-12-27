"""Приёмка кода, изменённого через Lara, и выпуска по расписанию."""

from __future__ import annotations

import asyncio
import json
import re
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from a2a.types import TaskState
from croniter import croniter
from playwright.async_api import Page, expect

from apps.flows.di import FlowsDi
from apps.flows.src.models.a2a_projection.task_projection import A2ATaskProjection
from apps.flows.src.services.flows_client import FlowsClient
from apps.flows.src.services.lara_facade import flow_config_from_flow_api_response
from apps.flows.src.state import ExecutionState
from apps.flows.src.tasks.cron_trigger_tasks import cron_trigger_run_id, dispatch_cron_trigger
from apps.flows.src.triggers.owner_identity import flow_owner_user
from core.clients.scheduler_client import SchedulerClient
from core.context import reset_context, set_context
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.types import JsonObject, parse_json_object, require_json_object
from core.utils.time import utcnow
from tests.flows._flow_ui import conversation_blocks
from tests.flows.fixtures.state import workflow_state
from tests.ui.e2e.flows_e2e_helpers import flows_chat_wait_ready, flows_open_chat_page
from tests.ui.harness import AppUI
from tests.ui.personas import UiTestUser

_CRON = "0 9 * * 1"
_ZONE = "Europe/Moscow"


async def _read_flow(page: Page, url: str) -> JsonObject:
    response = await page.request.get(url)
    assert response.ok, response.status
    return parse_json_object(await response.body(), "director.flow")


async def report_code(page: Page, url: str) -> str:
    nodes = require_json_object((await _read_flow(page, url))["nodes"], "nodes")
    source = require_json_object(nodes["weekly_sales"], "weekly_sales")["code"]
    assert isinstance(source, str)
    return source


def _owner_context(owner: UiTestUser) -> Context:
    assert owner.user_id and owner.company_id and owner.token
    return Context(
        user=User(user_id=owner.user_id, name="System User 1"),
        active_company=Company(company_id=owner.company_id, name="Director"),
        auth_token=owner.token, channel="test", active_namespace="default", metadata={"user_id": owner.user_id},
    )


def _lara_client(di: FlowsDi) -> FlowsClient:
    return FlowsClient(
        lara_facade=di.lara_facade,
        service_client=di.service_client,
    )


async def prepare_review(
    di: FlowsDi, page: Page, url: str, flow_id: str, context_id: str, owner: UiTestUser,
) -> tuple[str, str]:
    context = _owner_context(owner)
    previous = set_context(context)
    try:
        # Save the imported bundle through the editor before Lara snapshots
        # the node. First save normalizes the imported node configuration.
        await _save_review_page(page, url)
        original, edited = await _report_edit(page, url)
        client = _lara_client(di)
        state = workflow_state(
            flow_id="lara",
            task_id=f"edit-{flow_id}",
            context_id=context_id,
            user_id=context.user.user_id,
        )
        for _index in range(2):
            result = await client.propose_node_patch(
                flow_id=flow_id, node_id="weekly_sales", patch_json=json.dumps({"code": edited}), state=state,
            )
            assert result["success"] is True
        await _save_review_page(page, url, state)
        assert await report_code(page, url) == original
        return original, edited
    finally:
        reset_context(previous)


async def _save_review_page(page: Page, url: str, state: ExecutionState | None = None) -> None:
    """Установить выпущенные Lara блоки на страницу отдельного тестового агента через API редактора."""
    config = flow_config_from_flow_api_response(await _read_flow(page, url))
    if state is not None:
        config.interface.pages[0].blocks[:0] = conversation_blocks(state)
    body = require_json_object(config.model_dump(mode="json"), "review.flow")
    body["base_version"] = config.version
    saved = await page.request.put(url, data=body)
    assert saved.ok, saved.status


async def _review_in_chat(
    page: Page, url: str, flow_id: str, context_id: str, original: str,
) -> None:
    origin = url.split("/flows/api/", 1)[0]
    _ = await page.goto(f"{origin}/flows/{flow_id}/session/{flow_id}%3A{context_id}")
    await flows_chat_wait_ready(page)
    cards = page.locator('[data-card="action_preview"]')
    await expect(cards).to_have_count(2)
    await expect(cards.first).not_to_contain_text("pending_action_id")
    await cards.first.locator("summary").click()
    await expect(cards.first.locator("pre")).to_contain_text("Сводка директора")
    await cards.first.locator("summary").click()
    decisions = (
        ("reject", re.compile(r"^(Отклонено\. Данные не изменились\.|Declined\. Nothing was changed\.)$")),
        ("apply", re.compile(r"^(Изменения применены|Changes applied)$")),
    )
    for index, (choice, expected) in enumerate(decisions):
        async with page.expect_response(lambda response: response.url.endswith(f"/pending-actions/{choice}")) as receipt:
            await page.locator(f'button[data-action="{choice}_pending_action"]').first.click()
        result = await receipt.value
        assert result.ok, (result.status, await result.text())
        await expect(cards.nth(index).get_by_role("status").filter(has_text=expected)).to_be_visible()
        if choice == "reject":
            assert await report_code(page, url) == original
    await expect(page.locator('button[data-action="apply_pending_action"]')).to_have_count(0)


async def _report_edit(page: Page, url: str) -> tuple[str, str]:
    original = await report_code(page, url)
    edited = original.replace("# Продажи за", "# Сводка директора за")
    assert edited != original
    return original, edited


async def _edit_report(
    di: FlowsDi, page: Page, flow_id: str, url: str, user_id: str,
) -> None:
    original, edited = await _report_edit(page, url)
    client = _lara_client(di)
    state = workflow_state(
        flow_id="lara", task_id=f"edit-{flow_id}", context_id=f"review-{flow_id}", user_id=user_id
    )
    declined = await client.propose_node_patch(
        flow_id=flow_id, node_id="weekly_sales", patch_json=json.dumps({"code": edited}), state=state,
    )
    decision_url = f"{url.rsplit('/flows/', 1)[0]}/lara/pending-actions"
    rejected = {"pending_action_id": declined["pending_action_id"], "context_id": state.context_id}
    response = await page.request.post(f"{decision_url}/reject", data=rejected)
    assert response.ok, response.status
    assert parse_json_object(await response.body(), "lara.reject")["status"] == "rejected"
    refused = await page.request.post(f"{decision_url}/apply", data=rejected)
    assert refused.status in (400, 422)
    assert await report_code(page, url) == original
    proposal = await client.propose_node_patch(
        flow_id=flow_id, node_id="weekly_sales", patch_json=json.dumps({"code": edited}), state=state,
    )
    pending = proposal["pending_action_id"]
    assert proposal["success"] is True and isinstance(pending, str)
    assert await report_code(page, url) == original
    allowed = {"pending_action_id": pending, "context_id": state.context_id}
    approved = await page.request.post(f"{decision_url}/apply", data=allowed)
    assert approved.ok, approved.status
    assert parse_json_object(await approved.body(), "lara.apply")["status"] == "applied"
    assert await report_code(page, url) == edited


async def _await_delivery(
    di: FlowsDi, company_id: str, flow_id: str, schedule_id: str, cron: str, automatic: bool,
) -> tuple[str, datetime]:
    scheduler = SchedulerClient(di.service_client)
    entry = await scheduler.get_schedule(schedule_id)
    assert entry.cron == cron and entry.timezone == _ZONE
    assert entry.next_run_at is not None
    local = entry.next_run_at.astimezone(ZoneInfo(_ZONE))
    stored = await scheduler.get_schedule_redis_snapshot(schedule_id)
    assert stored.exists_in_redis and stored.cron == cron and stored.cron_offset == _ZONE
    if automatic:
        tick = local
    else:
        assert (local.weekday(), local.hour, local.minute) == (0, 9, 0)
        run = await scheduler.run_schedule_now(schedule_id)
        assert run.last_run_at is not None
        tick = croniter(cron, run.last_run_at.astimezone(ZoneInfo(_ZONE))).get_prev(datetime)
    run_id = cron_trigger_run_id(
        company_id=company_id, flow_id=flow_id, trigger_id="weekly",
        schedule_task_id=schedule_id, logical_tick_at=tick.isoformat(),
    )
    async with asyncio.timeout(150):
        while True:
            task = await A2ATaskProjection.any_task_for_context(
                company_id=company_id, flow_id=flow_id, context_id=run_id, task_id=run_id,
            )
            if task and task.status.state in (TaskState.TASK_STATE_COMPLETED, TaskState.TASK_STATE_FAILED):
                assert task.status.state == TaskState.TASK_STATE_COMPLETED
                break
            await asyncio.sleep(0.5)
    repeat = await dispatch_cron_trigger(
        company_id=company_id, schedule_task_id=schedule_id, flow_id=flow_id, trigger_id="weekly", di=di,
    )
    assert repeat["status"] == "duplicate" and repeat["task_id"] == run_id
    return run_id, tick


async def verify_scheduled_report(
    di: FlowsDi, page: Page, flows_ui: AppUI, flow_id: str, owner: UiTestUser, source: str,
    *, automatic: bool = False,
) -> None:
    context = _owner_context(owner)
    assert context.active_company
    company_id = context.active_company.company_id
    previous = set_context(context)
    url = f"{flows_ui.origin}/flows/api/v1/flows/{flow_id}"
    table = None
    try:
        # A later edit also records its author. Check the installed copy first.
        installer = await flow_owner_user(di.authz_service, company_id=company_id, flow_id=flow_id)
        assert installer.user_id == context.user.user_id
        if automatic:
            await _edit_report(di, page, flow_id, url, context.user.user_id)
        else:
            context_id = f"review-{flow_id}"
            original, edited = await prepare_review(di, page, url, flow_id, context_id, owner)
            await _review_in_chat(page, url, flow_id, context_id, original)
            assert await report_code(page, url) == edited
        cron = _CRON
        content = source
        if automatic:
            table = await di.files_service.get_or_create_flow_asset(
                flow_id=flow_id, original_name=f"{flow_id}.csv", data=source.encode(),
                content_type="text/csv", is_public=False,
            )
            content = f"{flows_ui.origin}/documents/edit/{table.file_id}"
            due = datetime.now(ZoneInfo(_ZONE)) + timedelta(seconds=85)
            cron = f"{due.minute} {due.hour} * * *"
        registered_after = utcnow()
        response = await page.request.post(
            f"{url}/triggers", data={
                "trigger_id": "weekly", "name": "Отчёт директора", "type": "cron", "enabled": True,
                "config": {"cron": cron, "timezone": _ZONE, "initial_content": content},
            },
        )
        assert response.ok, response.status
        try:
            triggers = require_json_object((await _read_flow(page, url))["triggers"], "triggers")
            weekly = require_json_object(triggers["weekly"], "weekly")
            schedule_id = weekly["schedule_id"]
            assert weekly["status"] == "active" and isinstance(schedule_id, str)
            if table is not None:
                # The report must read the revision saved after the schedule was created.
                revised = await di.files_service.replace_content(
                    table, source.replace("2026-01", "2026-02").encode(),
                    content_type="text/csv", expected_checksum=table.checksum,
                )
                assert revised.file_id == table.file_id
            run_id, tick = await _await_delivery(di, company_id, flow_id, schedule_id, cron, automatic)
            await flows_open_chat_page(page, flows_ui, flow_id)
            await flows_chat_wait_ready(page)
            panel = page.locator("flow-ui-workspace")
            toggle = panel.locator("button.toggle")
            if await toggle.get_attribute("aria-expanded") == "false":
                await toggle.click()
            session = panel.locator("button.session").first
            await expect(session).to_have_attribute(
                "title", f"Отчёт директора · {tick.astimezone(UTC):%Y-%m-%d %H:%M}", timeout=20_000,
            )
            activity = await session.locator("time").get_attribute("datetime")
            assert activity and registered_after <= datetime.fromisoformat(activity) <= utcnow()
            await session.click()
            report = page.locator(f'article.task[data-task-id="{run_id}"]')
            await expect(report).to_have_count(1, timeout=20_000)
            await expect(report.locator("a.fu-file")).to_have_count(3)
            last_day = "2026-02-14" if automatic else "2026-01-14"
            await expect(report.locator("a.fu-file").filter(has_text=last_day)).to_have_count(3)
            await expect(report.get_by_text("Сводка директора за", exact=False).first).to_be_visible()
        finally:
            deleted = await page.request.delete(f"{url}/triggers/weekly")
            assert deleted.ok, deleted.status
    finally:
        try:
            if table is not None:
                _ = await di.files_service.delete(table.file_id)
        finally:
            reset_context(previous)
