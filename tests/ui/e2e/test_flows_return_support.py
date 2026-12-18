"""S05. Заявитель и оператор в разных сессиях, две настоящие очереди."""

import asyncio
import re
from contextlib import AsyncExitStack
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Protocol
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.async_api import BrowserContext, Page, Request, expect

from core.authz import AuthzService
from core.models.identity_models import User
from core.types import parse_json_object, require_json_array, require_json_object
from tests.ui.browser_auth import AUTH_TOKEN_COOKIE, add_auth_token_cookie
from tests.ui.desktop.native_chat import FIND, open_native_chat
from tests.ui.desktop.proxy import StreamCut, TcpProxy
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_delete_flow,
    flows_chat_session_url,
    flows_chat_wait_ready,
    flows_click_editor_overflow,
    flows_doc_flow_id,
    flows_open_chat_page,
    flows_open_editor,
)
from tests.ui.e2e.hitl_e2e_bridge import HITL_COMPOSER_SELECTOR, hitl_operator_claim_and_complete
from tests.ui.e2e.worktracker_e2e_helpers import WORKTRACKER_API_PREFIX
from tests.ui.e2e_worker import ui_e2e_company_id, ui_e2e_scope_headers
from tests.ui.harness import AppUI
from tests.ui.personas import UiTestUser
from tests.worktracker.helpers.applicant import add_applicant, applicant_token, create_applicant

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.e2e,
    pytest.mark.no_test_doubles,
    pytest.mark.no_service_client_patch,
    pytest.mark.real_taskiq,
    pytest.mark.timeout(300),
]


async def ensure_queue(page: Page, api: str, slug: str, member: str) -> str:
    url = api + "/work-queues"
    res = await page.request.get(url)
    assert res.ok
    rows = require_json_array(parse_json_object(await res.body())["items"])
    queue = next((row for row in rows if isinstance(row, dict) and row.get("work_queue_slug") == slug), None)
    if not queue:
        created = await page.request.post(url, data={"name": "Возврат · " + slug, "slug": slug})
        assert created.ok, (created.status, (await created.text())[:140])
        queue = parse_json_object(await created.body())
    qid = queue["work_queue_id"]
    assert isinstance(qid, str)
    result = await page.request.post(f"{url}/{qid}/members", data={
        "member": {"actor_kind": "user", "user_id": member}, "role": "member",
    })
    assert result.ok or result.status == 409, result.status
    return qid


async def check_one_handoff(page: Page, api: str, queue: str, case: str, handoff: str) -> None:
    pending = await page.request.get(
        api + "/work-items", params={"kind": "operator_handoff", "work_queue_id": queue},
    )
    assert pending.ok
    handoffs = require_json_array(parse_json_object(await pending.body())["items"])
    assert [h["work_item_id"] for h in handoffs if isinstance(h, dict) and case in str(h["title"])] == [handoff]


async def create_case(page: Page, api: str, title: str) -> str:
    result = await page.request.post(api + "/work-items", data={"title": title})
    assert result.ok, result.status
    wid = parse_json_object(await result.body())["work_item_id"]
    assert isinstance(wid, str)
    return wid


@pytest.mark.usefixtures("sandbox_services", "taskiq_worker", "native_window_slot")
async def test_return_support(
    flows_ui: AppUI, frontend_ui: AppUI, worktracker_ui: AppUI, ui_page_system: Page, ui_page_system_member: Page,
    ui_user_system_member: UiTestUser, unique_id: str, auth_token_system: str, tmp_path: Path, unused_tcp_port: int,
) -> None:
    page, member = ui_page_system, ui_page_system_member
    uid, token = ui_user_system_member.user_id, ui_user_system_member.token
    assert uid and token
    api = worktracker_ui.origin + WORKTRACKER_API_PREFIX
    queues = [await ensure_queue(page, api, slug, uid) for slug in ("returns", "returns_senior")]
    assert queues[0] != queues[1]
    flow_id = flows_doc_flow_id("support", unique_id)
    agent_name = "Поддержка по возвратам " + unique_id
    title = "Повторная оплата " + unique_id
    unselected = "Другая моя задача " + unique_id
    _ = await create_case(page, api, unselected)
    duplicate = "Проверка заказа " + unique_id
    twins = [await create_case(page, api, duplicate) for _ in range(2)]
    for index in range(2):
        _ = await create_case(page, api, f"Заявка {index} · {unique_id}")
    my_case = await create_case(page, api, title)
    secret = "Чужая заявка " + unique_id
    _ = await create_case(member, api, secret)
    flow_url = f"{flows_ui.origin}/flows/api/v1/flows/{flow_id}"

    async def install_version() -> str:
        installed = await page.request.post(
            flow_url + "/reload-from-bundle", data={"bundle_id": "return_support", "name": agent_name},
        )
        assert installed.ok, (installed.status, (await installed.text())[:200])
        config = await page.request.get(flow_url)
        assert config.ok
        version = parse_json_object(await config.body())["version"]
        assert isinstance(version, str) and version
        return version

    initial_version = await install_version()
    commands: list[str] = []

    def observe(request: Request) -> None:
        if request.method == "POST" and urlsplit(request.url).path == f"/flows/api/v1/{flow_id}":
            commands.append(request.url)

    page.on("request", observe)
    try:
        await flows_open_chat_page(page, flows_ui, flow_id)
        await flows_chat_wait_ready(page)
        await expect(page.locator("flow-ui-share-menu details.share")).to_have_count(0)
        for i, amount in enumerate((5000, 5001)):
            if i == 1:
                await page.set_viewport_size({"width": 390, "height": 844})
            if i == 1:
                await expect(page.locator("flows-chat-page .agent-switch")).to_have_attribute("title", agent_name)
                await expect(page.locator("platform-flow-ui .brand")).to_have_count(0)
                tabs = page.locator("platform-flow-ui nav button.page")
                await expect(tabs).to_have_count(2)
                for tab in await tabs.all():
                    await expect(tab).to_be_in_viewport(ratio=1)
                    assert await tab.evaluate("el => el.getBoundingClientRect().height >= 44")
            started = perf_counter()
            await page.get_by_role("button", name="Выбрать задачу", exact=True).click()
            picker = page.locator("platform-work-item-picker")
            row = picker.get_by_role("button").filter(has_text=title)
            await expect(row).to_be_visible(timeout=20_000)
            list_time = perf_counter() - started
            await expect(picker).not_to_contain_text(secret)
            await expect(picker.locator("input")).to_have_count(0)
            await expect(picker.locator("platform-work-item-row")).to_have_count(5)
            await expect(picker).not_to_contain_text(unselected)
            if i == 0:
                for twin in twins:
                    await expect(picker).to_contain_text(twin[-8:])
                _ = await create_case(page, api, "Новая задача " + unique_id)
                await picker.get_by_role("button", name="Дальше", exact=True).click()
                await expect(picker).not_to_contain_text(duplicate)
                await expect(picker).to_contain_text(unselected)
                await expect(row).to_have_count(0)
                await picker.get_by_role("button", name="Назад", exact=True).click()
                await expect(row).to_be_visible()
            _ = await page.screenshot(path=tmp_path / f"support-picker-{i}.png")
            count = len(commands)
            chosen = perf_counter()
            async with page.expect_response(
                lambda res: urlsplit(res.url).path == WORKTRACKER_API_PREFIX + "/work-items"
                and parse_qs(urlsplit(res.url).query).get("work_item_id") == [my_case],
                timeout=10_000,
            ) as receipt:
                await row.press("Enter")
            response = await receipt.value
            assert response.ok and parse_qs(urlsplit(response.url).query)["created_by_me"] == ["true"]
            received = perf_counter()
            review = picker.get_by_role("button", name="Попросить проверку", exact=True)
            await expect(review).to_be_visible(timeout=5_000)
            await expect(review).to_be_enabled()
            visible = perf_counter()
            assert list_time + visible - chosen < 30
            assert len(commands) == count
            _ = (tmp_path / f"status-{i}.txt").write_text(
                f"list={list_time:.3f} read={received - chosen:.3f} render={visible - received:.3f} "
                + f"total={list_time + visible - chosen:.3f} commands={len(commands) - count}\n",
            )
            await expect(picker).to_contain_text(title)
            await expect(picker).to_contain_text("Открыта")
            await expect(picker).to_contain_text("Статус задачи не подтверждает возврат денег.")
            await expect(picker).not_to_contain_text(secret)
            await expect(picker.locator("a[href$='/" + my_case + "']")).to_have_count(1)
            await expect(picker.get_by_role("button", name="Выбрать другую")).to_be_visible()
            await expect(page.locator("input[type=number]")).to_have_count(0)
            await review.scroll_into_view_if_needed()
            _ = await page.screenshot(path=tmp_path / f"support-status-{i}.png")
            await review.click()
            field = page.locator("input[type=number]")
            await expect(field).to_have_value("", timeout=60_000)
            assert len(commands) > count, "Review must contact the flow after the read-only lookup"
            await expect(field).to_be_enabled(timeout=60_000)
            preview = page.locator('[data-action="preview"]')
            if i == 0:
                await field.fill("1.5")
                await preview.click()
                await expect(page.get_by_text("Введите целую сумму", exact=False)).to_be_visible(timeout=60_000)
                await expect(field).to_have_value("1.5")
                await expect(page.locator('[data-action="dispute"]')).to_have_count(0)
            await expect(preview).to_be_enabled(timeout=60_000)
            await field.fill(str(amount))
            await expect(field).to_have_value(str(amount))
            if i == 1:
                # Сжатие окна после фокуса. Реальную клавиатуру проверяем на телефоне отдельно.
                for height in (448, 352):
                    await page.set_viewport_size({"width": 390, "height": height})
                    await expect(field).to_be_focused()
                    await expect(field).to_be_in_viewport(ratio=1)
                    await expect(preview).to_be_in_viewport(ratio=1)
                    await expect(field).to_have_value(str(amount))
                await expect(field).to_have_attribute("inputmode", "numeric")
                assert await field.evaluate("el => parseFloat(getComputedStyle(el).fontSize) >= 16")
                _ = await page.screenshot(path=tmp_path / "support-amount-compact.png")
                await page.set_viewport_size({"width": 390, "height": 844})
                await expect(field).to_have_value(str(amount))
            _ = await page.screenshot(path=tmp_path / f"support-amount-{i}.png")
            await preview.click()
            confirm = page.locator('[data-action="dispute"]')
            await expect(confirm).to_be_visible(timeout=60_000)
            await expect(page.get_by_text(("Первая линия", "Старший специалист")[i], exact=False).last).to_be_visible()
            await expect(page.locator(".input-required-banner")).to_have_count(0)
            await expect(confirm).to_be_enabled(timeout=60_000)
            _ = await page.screenshot(path=tmp_path / f"support-confirm-{i}.png")
            session_url = await flows_chat_session_url(page)
            banner = page.locator(".input-required-banner")
            if i == 0:
                await confirm.dblclick()
            else:
                # Закрываем документ на реальном потоке ответа, пока передача ещё не подтверждена.
                async with page.expect_response(
                    lambda res: res.request.method == "POST"
                    and urlsplit(res.url).path == f"/flows/api/v1/{flow_id}"
                    and "SendStreamingMessage" in (res.request.post_data or ""),
                ) as sending:
                    await confirm.dblclick()
                stream = await sending.value
                assert stream.ok and "text/event-stream" in stream.headers["content-type"]
                assert await banner.count() == 0
                _ = await page.goto("about:blank")
                _ = await page.goto(session_url, wait_until="domcontentloaded")
                await flows_chat_wait_ready(page)
                await expect(page).to_have_url(session_url)
            await expect(banner).to_be_visible(timeout=60_000)
            composer = page.locator(HITL_COMPOSER_SELECTOR)
            await expect(composer).to_be_visible()
            await expect(composer).not_to_be_editable()
            await expect(composer).to_have_attribute("placeholder", "Можно писать после ответа")
            await expect(page.locator(".composer .actions")).to_have_count(0)
            assert await page.locator(".composer").evaluate("el => el.getBoundingClientRect().height <= 60")
            assert await composer.evaluate("el => el.scrollWidth <= el.clientWidth")
            badge = banner.locator("platform-work-item-badge[work-item-id]")
            wid = await badge.get_attribute("work-item-id", timeout=8_000)
            assert wid and wid != my_case
            await expect(page.locator("flow-ui-share-menu details.share")).to_have_count(0)
            await expect(page.locator('[data-action="dispute"]')).to_have_count(0)
            await expect(badge.get_by_role("button", name="Задача оператора", exact=True)).to_be_visible()
            assert await badge.locator(".title").evaluate("el => el.scrollWidth <= el.clientWidth")
            assert await banner.evaluate("el => el.scrollWidth <= el.clientWidth")
            result = await member.request.get(f"{api}/work-items/{wid}")
            assert result.ok, result.status
            item = parse_json_object(await result.body())
            assert require_json_object(item["assignment"])["work_queue_id"] == queues[i]
            assert my_case in str(item["title"]) and str(amount) in str(item["title"])
            assert item["kind"] == "operator_handoff" and item["blocking"]
            assert secret not in str(item) and unselected not in str(item)
            await check_one_handoff(member, api, queues[i], my_case, wid)
            await expect(page.locator(".task-feed")).not_to_contain_text(unselected)
            feed = page.locator(".task-feed")
            await expect(feed.get_by_text(title, exact=True).last).to_be_visible()
            await expect(feed).to_contain_text("Заявка передана специалисту.")
            await expect(feed).not_to_contain_text(my_case)
            await expect(feed).not_to_contain_text("Укажите сумму возврата.")
            await expect(feed).not_to_contain_text("Проверьте сумму и получателя.")
            _ = await page.screenshot(path=tmp_path / f"support-queue-{i}.png")
            if i == 0:
                assert await install_version() == initial_version
                assert await badge.get_attribute("work-item-id") == wid
            answer = f"Проверили обращение на {amount} ₽. Ждём подтверждения банка."
            if i == 1:
                # У пользователя нет активного клиента, когда оператор отвечает.
                _ = await page.goto("about:blank")
            await hitl_operator_claim_and_complete(worktracker_ui.origin, token, wid, answer)
            if i == 1:
                _ = await page.goto(session_url, wait_until="domcontentloaded")
                await flows_chat_wait_ready(page)
                await expect(page).to_have_url(session_url)
            await expect(banner).to_have_count(0, timeout=60_000)
            await expect(composer).to_be_editable()
            await expect(page.locator(".composer .actions")).to_be_visible()
            await expect(page.locator(".task-feed").get_by_text(answer, exact=True)).to_have_count(1, timeout=22_000)
            await expect(page.locator(".bubble.operator .author").last).to_have_text(
                re.compile(r"^(Оператор|Operator)")
            )
        context = await page.locator("flows-chat-page platform-flow-ui").get_attribute("context-id")
        assert context
        app = await open_native_chat(frontend_ui.origin, page, agent_name, tmp_path, unused_tcp_port)
        try:
            async with asyncio.timeout(60):
                while not await app.driver.execute(FIND + """
                    const button = find(document,'button[data-action="resume-session"]:enabled');
                    if (!button || button.querySelector('span[dir=auto]')?.textContent.trim() !== arguments[0]) return false;
                    button.click();
                    return true;
                """, [agent_name]):
                    await asyncio.sleep(.25)
                while not await app.driver.execute(FIND + """
                    if (find(document,'platform-flow-ui')?.getAttribute('context-id') !== arguments[0]) return false;
                    const feed = find(document,'.task-feed');
                    if (feed?.querySelectorAll('.bubble.operator .author').length !== 2) return false;
                    const text = feed.textContent;
                    return [5000,5001].every(n => text?.split('Проверили обращение на ' + n + ' ₽').length === 2);
                """, [context]):
                    await asyncio.sleep(.25)
                assert await app.driver.execute(FIND + """
                    const card = find(document, 'platform-work-item-row[snapshot]')?.shadowRoot;
                    return card?.querySelector('h3')?.textContent === arguments[0]
                        && card?.querySelector('.status')?.textContent.trim() === 'Открыта'
                        && card?.querySelector('a')?.href === arguments[1];
                """, [title, frontend_ui.origin + "/worktracker/tasks/" + my_case])
                _ = (tmp_path / "support-desktop.png").write_bytes(await app.driver.screenshot())
                assert await app.driver.execute(FIND + """
                    const chat = find(document,'platform-flow-ui').shadowRoot;
                    const choose = [...chat.querySelectorAll('nav .page')]
                        .find(tab => tab.textContent.trim() === 'Выбрать задачу');
                    if (!choose) return false;
                    choose.click();
                    return true;
                """)
                while not await app.driver.execute(FIND + """
                    const picker = find(document, 'platform-work-item-picker')?.shadowRoot;
                    if (!picker) return false;
                    const rows = [...picker.querySelectorAll('platform-work-item-row')];
                    return rows.some(row => row.shadowRoot.querySelector('.title')?.textContent === arguments[0])
                        && rows.every(row => !row.shadowRoot.textContent.includes(arguments[1]));
                """, [title, secret]):
                    await asyncio.sleep(.25)
                _ = (tmp_path / "support-desktop-picker.png").write_bytes(await app.driver.screenshot())
                assert await app.driver.execute(FIND + """
                    const picker = find(document,'platform-work-item-picker').shadowRoot;
                    const row = [...picker.querySelectorAll('platform-work-item-row')].find(
                        row => row.shadowRoot.querySelector('.title')?.textContent === arguments[0]);
                    if (!row) return false;
                    row.shadowRoot.querySelector('[role=button]').click();
                    return true;
                """, [title])
                while not await app.driver.execute(FIND + """
                    const picker = find(document,'platform-work-item-picker')?.shadowRoot;
                    const card = picker?.querySelector('platform-work-item-row[snapshot]')?.shadowRoot;
                    return card?.querySelector('h3')?.textContent === arguments[0]
                        && card.querySelector('a')?.href === arguments[1]
                        && card.querySelector('.status')?.textContent.trim() === 'Открыта'
                        && picker.textContent.includes('Попросить проверку');
                """, [title, frontend_ui.origin + "/worktracker/tasks/" + my_case]):
                    await asyncio.sleep(.25)
                _ = (tmp_path / "support-desktop-status.png").write_bytes(await app.driver.screenshot())
        finally:
            await app.close()
    finally:
        page.remove_listener("request", observe)
        _ = await page.screenshot(path=tmp_path / "support-web.png")
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)


async def test_task_picker_access_revoked_and_restored(
    flows_ui: AppUI, frontend_ui: AppUI, worktracker_ui: AppUI, ui_page_system: Page, page: Page,
    authz_service: AuthzService, auth_token_system: str, unique_id: str, tmp_path: Path,
) -> None:
    """Открытый список очищается при отказе. Повторная проверка читает список заново."""
    company_id = ui_e2e_company_id()
    member = await create_applicant(authz_service, unique_id, company_id)
    await add_auth_token_cookie(page.context, applicant_token(member, company_id))
    await page.set_viewport_size({"width": 390, "height": 844})
    title = f"Личное обращение {unique_id}"
    api = worktracker_ui.origin + WORKTRACKER_API_PREFIX
    ref = await create_case(page, api, title)
    cases = [await create_case(page, api, f"Доставка в пункт выдачи · {n}") for n in range(1, 11)]
    flow_id = flows_doc_flow_id("access", unique_id)
    team_url = f"{frontend_ui.origin}/frontend/api/team/members/{member.user_id}"
    installed = await ui_page_system.request.post(
        f"{flows_ui.origin}/flows/api/v1/flows/{flow_id}/reload-from-bundle",
        data={"bundle_id": "return_support", "name": "Поддержка по возвратам"},
    )
    assert installed.ok, installed.status
    try:
        await flows_open_chat_page(page, flows_ui, flow_id)
        await flows_chat_wait_ready(page)
        await page.get_by_role("button", name="Выбрать задачу", exact=True).click()
        picker = page.locator("platform-work-item-picker")
        row = picker.get_by_role("button").filter(has_text=title)
        forward = picker.get_by_role("button", name="Дальше", exact=True)
        previous = picker.get_by_role("button", name="Назад", exact=True)
        start = picker.get_by_role("button", name="К началу", exact=True)
        await expect(forward).to_be_visible(timeout=20_000)
        await expect(previous).to_have_count(0)
        await expect(start).to_have_count(0)
        await forward.press("Enter")
        middle = picker.get_by_role("button").filter(has_text="Доставка в пункт выдачи · 5")
        await expect(middle).to_be_visible()
        await expect(picker.get_by_role("heading", name="Созданные мной задачи Страница 2")).to_be_focused()
        await expect(start).to_have_count(0)
        await expect(picker.locator("platform-work-item-row")).to_have_count(5)
        await expect(previous).to_be_in_viewport(ratio=1)
        await expect(forward).to_be_in_viewport(ratio=1)
        _ = await page.screenshot(path=tmp_path / "picker-middle.png")
        await forward.click()
        await expect(row).to_be_visible()
        await expect(forward).to_have_count(0)
        assert await picker.evaluate("el => el.scrollWidth <= el.clientWidth")
        async with page.expect_response(
            lambda res: urlsplit(res.url).path == WORKTRACKER_API_PREFIX + "/work-items"
            and parse_qs(urlsplit(res.url).query).get("before_work_item_id") == [cases[5]],
        ) as returned:
            await previous.press("Space")
        assert (await returned.value).ok
        await expect(middle).to_be_visible()
        await middle.press("Enter")
        await picker.get_by_role("button", name="Выбрать другую", exact=True).click()
        await expect(middle).to_be_visible()
        await forward.click()
        await start.click()
        await expect(picker.get_by_role("heading", name="Созданные мной задачи Страница 1")).to_be_focused()
        await expect(forward).to_be_visible()
        await expect(previous).to_have_count(0)
        await expect(row).to_have_count(0)
        await forward.click()
        await expect(middle).to_be_visible()
        await forward.click()
        await expect(row).to_be_visible()
        removed = await ui_page_system.request.delete(team_url)
        assert removed.status == 200, (await removed.text())[:220]
        async with page.expect_response(
            lambda res: urlsplit(res.url).path == WORKTRACKER_API_PREFIX + "/work-items"
            and parse_qs(urlsplit(res.url).query).get("work_item_id") == [ref],
        ) as read:
            await row.press("Enter")
        assert (await read.value).status == 403
        alert = picker.get_by_role("alert")
        await expect(alert).to_have_text("Нет доступа к задачам компании")
        await expect(alert).to_be_focused()
        await expect(picker).not_to_contain_text(title)
        await expect(picker.locator("a, platform-work-item-row")).to_have_count(0)
        retry = picker.get_by_role("button", name="Проверить доступ", exact=True)
        await expect(picker.get_by_role("button")).to_have_count(1)
        await expect(retry).to_be_visible()
        switcher = page.get_by_role("button", name=re.compile(r"Сменить агента$"))
        await expect(switcher).to_be_visible()
        await expect(switcher).to_have_accessible_name(re.compile(r"^(Диалог|Поддержка по возвратам)\. Сменить агента$"))
        await expect(switcher).not_to_contain_text(flow_id)
        assert await picker.evaluate("el => el.scrollWidth <= el.clientWidth")
        _ = await page.screenshot(path=tmp_path / "access-denied.png")
        current = await User.get(member.user_id)
        assert current and company_id not in current.companies
        await add_applicant(authz_service, current, company_id)
        async with page.expect_response(
            lambda res: urlsplit(res.url).path == WORKTRACKER_API_PREFIX + "/work-items",
        ) as refreshed:
            await retry.press("Enter")
        response = await refreshed.value
        query = parse_qs(urlsplit(response.url).query)
        assert response.ok and "work_item_id" not in query and "before_work_item_id" not in query
        await expect(forward).to_be_visible()
        await expect(previous).to_have_count(0)
        await expect(start).to_have_count(0)
        await expect(row).to_have_count(0)
        await forward.click()
        await expect(middle).to_be_visible()
        await forward.click()
        await expect(row).to_be_visible()
        await expect(alert).to_have_count(0)
        await row.click()
        await expect(picker.get_by_role("button", name="Попросить проверку")).to_be_visible()

        # Новый состав команды должен быть виден даже при прогретом кэше администратора.
        revoked = await ui_page_system.request.delete(team_url)
        assert revoked.status == 200, await revoked.text()
        stale_update = await ui_page_system.request.patch(team_url, data={"roles": ["viewer"]})
        assert stale_update.status == 404, await stale_update.text()
        current = await User.get(member.user_id)
        assert current and company_id not in current.companies
    finally:
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)
        current = await User.get(member.user_id)
        if current and company_id in current.companies:
            removed = await ui_page_system.request.delete(team_url)
            assert removed.status == 200


async def test_catalog_update_keeps_owner_edits(
    flows_ui: AppUI, ui_page_system: Page, unique_id: str, tmp_path: Path,
) -> None:
    """В отдельной компании браузера закрытый сценарий отсутствует до установки."""
    page = ui_page_system
    flow_id = "return_support"
    url = f"{flows_ui.origin}/flows/api/v1/flows/{flow_id}"
    absent = await page.request.get(url)
    assert absent.status in {403, 404}, absent.status
    name = f"Мои возвраты {unique_id}"
    installed = await page.request.post(url + "/reload-from-bundle", data={"bundle_id": flow_id, "name": name})
    assert installed.ok, await installed.text()
    try:
        before = await page.request.get(url)
        assert before.ok
        snapshot = parse_json_object(await before.body())
        assert snapshot["name"] == name
        await flows_open_editor(page, flows_ui, flow_id)
        await flows_click_editor_overflow(page, "Обновить из каталога")
        notice = page.locator("glass-toast .message")
        await expect(notice).to_have_text(
            "Не удалось обновить агента. Ваша копия сохранена. "
            + "Проверьте различия в следующих разделах — название и описание.",
            timeout=30_000,
        )
        await expect(notice).to_be_visible()
        _ = await page.screenshot(path=tmp_path / "catalog-conflict.png")
        after = await page.request.get(url)
        assert after.ok
        saved = parse_json_object(await after.body())
        assert saved["version"] == snapshot["version"] and saved["name"] == name
    finally:
        removed = await page.request.delete(url)
        assert removed.status == 200, await removed.text()


async def check_offline_reply(page: Page, flow_id: str, tmp_path: Path, proxy: TcpProxy, *, cut_at: StreamCut) -> None:
    """Без связи ввод остаётся доступным, очередь автоматической отправки не создаётся."""
    field = page.locator(HITL_COMPOSER_SELECTOR)
    send = page.locator(".composer button.send")
    status = page.locator("platform-flow-ui .statusbar")
    hint = page.locator(".composer .offline-note")
    draft = "When can I expect a reply?"
    requests: list[str] = []
    sent_ids: list[tuple[str, str, str]] = []

    def observe(request: Request) -> None:
        if request.method == "POST" and urlsplit(request.url).path == f"/flows/api/v1/{flow_id}":
            body = parse_json_object(request.post_data or "")
            method = body["method"]
            assert isinstance(method, str)
            requests.append(method)
            if method == "SendStreamingMessage":
                params = require_json_object(body["params"])
                message = require_json_object(params["message"])
                sent_ids.append((str(message["taskId"]), str(message["contextId"]), str(message["messageId"])))

    page.on("request", observe)
    try:
        await field.fill(draft)
        await expect(send).to_be_enabled()
        other = await page.context.new_page()
        try:
            await other.bring_to_front()
            await page.context.set_offline(True)
            await page.bring_to_front()
        finally:
            await other.close()
        await expect(status).to_have_text("Offline")
        await expect(send).to_be_disabled()
        await expect(field).to_be_editable()
        await expect(field).to_have_value(draft)
        await field.press("Enter")
        await expect(hint).to_have_text("When you’re back online, tap Send.")
        await expect(hint).to_be_in_viewport(ratio=1)
        await expect(field).to_have_value(draft)
        await field.fill(draft + " …")
        _ = await page.screenshot(path=tmp_path / "offline-reply.png")
        await page.context.set_offline(False)
        await expect(status).to_have_text("Live")
        await expect(hint).to_have_count(0)
        await expect(send).to_be_enabled()
        await expect(field).to_have_value(draft + " …")
        assert requests == []
        proxy.hold_next_stream(b'"SendStreamingMessage"', at=cut_at)
        await send.tap()
        _ = await asyncio.wait_for(proxy.intercepted.wait(), timeout=30)
        (task_id, context_id, message_id), = sent_ids
        if cut_at != "before-request":
            task = require_json_object(require_json_object(parse_json_object(proxy.first_event)["result"])["task"])
            assert (task["id"], task["contextId"]) == (task_id, context_id)
            assert [require_json_object(item)["messageId"] for item in require_json_array(task["history"])] == [message_id]
        confirmed = cut_at == "after-first-event"
        if confirmed:
            await expect(page.locator(".composer .stop")).to_be_visible()
        await page.context.set_offline(True)
        proxy.break_network()
        if not confirmed:
            await expect(hint).to_have_text("We’ll check delivery when you’re back online.")
            await expect(send).to_be_disabled()
            await expect(hint).to_be_in_viewport(ratio=1)
            _ = await page.screenshot(path=tmp_path / "delivery-offline.png")
        await field.press("Enter")
        await expect(page.locator(".composer .error")).to_have_count(0)
        assert requests == ["SendStreamingMessage"]
        proxy.heal_network()
        lookup = "SubscribeToTask" if confirmed else "GetTask"
        async with page.expect_response(
            lambda res: urlsplit(res.url).path == f"/flows/api/v1/{flow_id}"
            and parse_json_object(res.request.post_data or "")["method"] == lookup,
        ) as recovery:
            await page.context.set_offline(False)
        response = await recovery.value
        assert require_json_object(parse_json_object(response.request.post_data or "")["params"])["id"] == task_id
        assert requests[:2] == ["SendStreamingMessage", lookup], requests
        if cut_at == "before-request":
            assert "error" in parse_json_object(await response.body())
            await expect(page.locator(".composer .error")).to_be_visible()
            await expect(field).to_have_value(draft + " …")
            await expect(send).to_be_enabled()
            assert requests == ["SendStreamingMessage", "GetTask"]
            await send.tap()
        elif not confirmed:
            result = require_json_object(parse_json_object(await response.body())["result"])
            assert (result["id"], result["contextId"]) == (task_id, context_id)
            history = [require_json_object(item) for item in require_json_array(result["history"])]
            assert [item["messageId"] for item in history if item["role"] == "ROLE_USER"] == [message_id]
        await expect(page.locator("platform-work-item-picker")).to_be_visible(timeout=50_000)
        await expect(hint).to_have_count(0)
        assert requests.count("SendStreamingMessage") == (2 if cut_at == "before-request" else 1), requests
    finally:
        page.remove_listener("request", observe)
        proxy.heal_network()
        await page.context.set_offline(False)


class ViewportSession(Protocol):
    """Playwright оставляет типы словарей CDP открытыми. Здесь нужна только численная шкала."""

    async def send(self, method: str, params: dict[str, float], /) -> object: ...
    async def detach(self) -> None: ...


async def check_mobile_visual_viewport(page: Page, session: ViewportSession) -> None:
    """Уменьшаем видимую область, сохраняя высоту окна. Обычный resize не ловит 100vh поверх :host."""
    try:
        for scale, height in ((1, 660), (1.5, 440), (1, 660)):
            _ = await session.send("Emulation.setPageScaleFactor", {"pageScaleFactor": scale})
            await expect(page.locator("flows-app")).to_have_css("height", f"{height}px")
            assert await page.evaluate("() => [innerHeight, Math.round(visualViewport.height)]") == [660, height]
    finally:
        await session.detach()


class OpenReviewPage(Protocol):
    async def __call__(self) -> Page: ...


async def pending_deliveries(page: Page) -> list[str]:
    state = await page.context.storage_state()
    assert "origins" in state
    return [
        entry["value"] for origin in state["origins"] for entry in origin["localStorage"]
        if entry["name"].startswith("platform:core:flow_ui.delivery:")
    ]


async def check_rejected_turn(page: Page, flow_id: str, token: str) -> None:
    """Отказ до принятия команды не должен блокировать следующий ход после входа."""
    field = page.locator(HITL_COMPOSER_SELECTOR)
    await field.fill("Session expired")
    await page.context.clear_cookies(name=AUTH_TOKEN_COOKIE)
    try:
        async with page.expect_response(
            lambda r: r.request.method == "POST" and urlsplit(r.url).path == f"/flows/api/v1/{flow_id}",
        ) as response:
            await page.locator(".composer button.send").tap()
        assert (await response.value).status in (401, 403)
        await expect(page.locator(".composer .error")).to_have_text("Message not accepted. You can edit it and try again.")
        await expect(field).to_have_value("Session expired")
        assert await pending_deliveries(page) == []
    finally:
        await add_auth_token_cookie(page.context, token)


async def restart_during_review(
    page: Page, proxy: TcpProxy, mobile_ui: AppUI, flow_id: str, cut: StreamCut,
    open_page: OpenReviewPage, tmp_path: Path,
) -> Page:
    """Завершить процесс с удержанным TCP-ответом. В новом процессе открыть агента без session_id."""
    original = await flows_chat_session_url(page)
    path = f"/flows/api/v1/{flow_id}"
    requests: list[str] = []

    def observe(request: Request) -> None:
        if request.method == "POST" and urlsplit(request.url).path == path:
            method = parse_json_object(request.post_data or "")["method"]
            assert isinstance(method, str)
            requests.append(method)

    page.on("request", observe)
    proxy.hold_next_stream(b'"SendStreamingMessage"', at=cut)
    async with page.expect_request(
        lambda req: req.method == "POST" and urlsplit(req.url).path == path
        and parse_json_object(req.post_data or "")["method"] == "SendStreamingMessage",
    ) as sending:
        await page.get_by_role("button", name="Send for review").tap()
    _ = await asyncio.wait_for(proxy.intercepted.wait(), timeout=30)
    body = parse_json_object((await sending.value).post_data or "")
    message = require_json_object(require_json_object(body["params"])["message"])
    (stored,) = await pending_deliveries(page)
    reference = parse_json_object(stored)
    assert set(reference) == {"taskId", "contextId", "messageId", "started"}
    assert all(reference[key] == message[key] for key in ("taskId", "contextId", "messageId"))
    if cut != "before-request":
        task = require_json_object(require_json_object(parse_json_object(proxy.first_event)["result"])["task"])
        assert (task["id"], task["contextId"]) == (message["taskId"], message["contextId"])
        assert any(
            isinstance(item, dict) and item["role"] == "ROLE_USER" and item["messageId"] == message["messageId"]
            for item in require_json_array(task["history"])
        )
    if cut == "after-first-event":
        host = await page.locator("flows-chat-page platform-flow-ui").element_handle()
        assert host
        _ = await page.wait_for_function(
            """([el, task, id]) => el.store.task(task)?.history.some(
                item => item.role === 'ROLE_USER' && item.messageId === id)""",
            arg=[host, message["taskId"], message["messageId"]],
        )
    assert requests == ["SendStreamingMessage"]

    async def restart(current: Page, *, interrupt_read: bool = False) -> Page:
        await current.context.close()
        proxy.break_network()
        proxy.heal_network()
        if interrupt_read:
            proxy.hold_next_stream(b'"ListTasks"', at="before-request")
        fresh = await open_page()
        fresh.on("request", observe)
        await flows_open_chat_page(fresh, mobile_ui, flow_id)
        return fresh

    if cut == "after-first-event":
        page = await restart(page, interrupt_read=True)
        _ = await asyncio.wait_for(proxy.intercepted.wait(), timeout=30)
        assert await pending_deliveries(page) == [stored]
        assert requests == ["SendStreamingMessage", "ListTasks"]
    restored = await restart(page)
    await flows_chat_wait_ready(restored)
    assert await flows_chat_session_url(restored) == original
    assert requests.count("ListTasks") == (2 if cut == "after-first-event" else 1)
    assert "SendMessage" not in requests
    assert requests.count("SendStreamingMessage") == 1
    assert await pending_deliveries(restored) == []
    warning = restored.locator('platform-flow-ui .input-required-banner[role="alert"]')
    if cut == "before-request":
        assert requests.count("GetTask") == 1
        await expect(warning).to_have_text("We couldn’t confirm your last action. Check the details before trying again.")
        await expect(warning).to_be_in_viewport(ratio=1)
        await expect(restored.locator(".input-required-banner platform-work-item-badge")).to_have_count(0)
        _ = await restored.screenshot(path=tmp_path / "restart-unconfirmed.png")
        await restored.get_by_role("button", name="Send for review").tap()
    else:
        assert "GetTask" not in requests
    await expect(restored.locator(".input-required-banner platform-work-item-badge")).to_have_count(1, timeout=60_000)
    await expect(warning).to_have_count(0)
    assert requests.count("SendStreamingMessage") == (2 if cut == "before-request" else 1)
    restored.remove_listener("request", observe)
    return restored


@pytest.mark.usefixtures("sandbox_services", "taskiq_worker")
@pytest.mark.parametrize(("cut_at", "restart_at"), [
    pytest.param("before-request", None, id="before-request"),
    pytest.param("before-headers", None, id="before-headers"),
    pytest.param("before-first-event", None, id="before-first-event"),
    pytest.param("after-first-event", None, id="after-first-event"),
    pytest.param("before-headers", "before-headers", id="restart-accepted"),
    pytest.param("before-headers", "after-first-event", id="restart-first-event"),
    pytest.param("before-headers", "before-request", id="restart-not-sent"),
])
async def test_english_mobile_review(
    cut_at: StreamCut, restart_at: StreamCut | None,
    flows_ui: AppUI, worktracker_ui: AppUI, ui_page_system: Page, unique_id: str,
    auth_token_system: str, tmp_path: Path, ui_user_system_member: UiTestUser,
) -> None:
    browser = ui_page_system.context.browser
    assert browser
    flow_id = flows_doc_flow_id("review", unique_id)
    title = "Duplicate payment " + unique_id
    uid, token = ui_user_system_member.user_id, ui_user_system_member.token
    assert uid and token
    api = worktracker_ui.origin + WORKTRACKER_API_PREFIX
    senior = await ensure_queue(ui_page_system, api, "returns_senior", uid)
    case = await create_case(ui_page_system, api, title)
    installed = await ui_page_system.request.post(
        f"{flows_ui.origin}/flows/api/v1/flows/{flow_id}/reload-from-bundle",
        data={"bundle_id": "return_support", "name": "Поддержка по возвратам"},
    )
    assert installed.ok, installed.status
    proxy = TcpProxy()
    try:
        _ = await proxy.start("127.0.0.1", flows_ui.spec.port)
        mobile_ui = AppUI(replace(flows_ui.spec, port=proxy.port))
        async with AsyncExitStack() as stack:
            profile = stack.enter_context(TemporaryDirectory(dir=tmp_path))

            async def open_page() -> Page:
                context: BrowserContext = await browser.browser_type.launch_persistent_context(
                    profile, channel="chromium", headless=True, viewport={"width": 402, "height": 660},
                    locale="en", color_scheme="dark", has_touch=True, is_mobile=True,
                    extra_http_headers=ui_e2e_scope_headers(),
                )
                _ = stack.push_async_callback(context.close)
                await add_auth_token_cookie(context, auth_token_system)
                await context.add_cookies([{"name": "language", "value": "en", "url": flows_ui.origin}])
                _ = await context.add_init_script("""
                    localStorage.setItem('platform:core:locale', 'en');
                    localStorage.setItem('platform:core:theme', 'dark');
                    localStorage.setItem('platform:core:pwa_banner_dismissed', 'true');
                """)
                return await context.new_page()

            page = await open_page()
            await flows_open_chat_page(page, mobile_ui, flow_id)
            await flows_chat_wait_ready(page)
            await check_mobile_visual_viewport(page, await page.context.new_cdp_session(page))
            if restart_at == "before-request":
                await check_rejected_turn(page, flow_id, auth_token_system)
            await check_offline_reply(page, flow_id, tmp_path, proxy, cut_at=cut_at)
            await expect(page.locator("flows-chat-page .agent-switch")).to_have_attribute("title", "Refund support")
            await page.get_by_role("button", name="Choose a task", exact=True).tap()
            picker = page.locator("platform-work-item-picker")
            await picker.get_by_role("button").filter(has_text=title).tap()
            await expect(picker.locator(".status")).to_have_text("Open")
            await expect(picker.get_by_text("doesn’t confirm")).to_be_visible()
            _ = await page.screenshot(path=tmp_path / "status.png")
            await picker.get_by_role("button", name="Request a review").tap()
            field = page.locator("input[type=number]")
            await expect(field).to_be_enabled(timeout=50_000)
            await field.tap()
            await page.keyboard.type("5001")
            await page.set_viewport_size({"width": 402, "height": 352})
            await expect(field).to_be_focused()
            await expect(field).to_be_in_viewport(ratio=1)
            preview = page.get_by_role("button", name="Check amount")
            await expect(preview).to_be_in_viewport(ratio=1)
            _ = await page.screenshot(path=tmp_path / "amount.png")
            await page.set_viewport_size({"width": 402, "height": 660})
            await expect(field).to_have_value("5001")
            await preview.tap()
            await expect(page.get_by_role("button", name="Send for review")).to_be_enabled(timeout=50_000)
            await expect(page.get_by_text("₽5,001 · Senior specialist")).to_be_visible()
            _ = await page.screenshot(path=tmp_path / "review.png")
            if restart_at:
                page = await restart_during_review(page, proxy, mobile_ui, flow_id, restart_at, open_page, tmp_path)
            else:
                await page.get_by_role("button", name="Send for review").tap()
            feed = page.locator(".task-feed")
            await expect(feed).to_contain_text("Your request has been sent to a specialist.", timeout=60_000)
            await expect(feed.get_by_text("When can I expect a reply? …", exact=True)).to_have_count(1)
            badge = page.locator(".input-required-banner platform-work-item-badge[work-item-id]")
            handoff = await badge.get_attribute("work-item-id", timeout=15_000)
            assert handoff and handoff != case
            response = await page.request.get(f"{api}/work-items/{handoff}")
            assert response.ok
            item = parse_json_object(await response.body())
            assert item["title"] == f"Refund · ₽5001 · {case}"
            assert require_json_object(item["assignment"])["work_queue_id"] == senior
            await check_one_handoff(page, api, senior, case, handoff)
            answer = "We’re checking the duplicate payment with your bank."
            await hitl_operator_claim_and_complete(worktracker_ui.origin, token, handoff, answer)
            # A2A публикует ответ до завершения задачи. Проверяем весь результат в одном окне.
            async with asyncio.timeout(60):
                await expect(page.locator(".input-required-banner")).to_have_count(0, timeout=60_000)
                await expect(page.locator(HITL_COMPOSER_SELECTOR)).to_be_editable()
                await expect(feed.get_by_text(answer, exact=True)).to_have_count(1, timeout=60_000)
    finally:
        await proxy.close()
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)
