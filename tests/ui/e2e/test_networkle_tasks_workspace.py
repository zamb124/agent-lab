"""UI E2E: Networkle /networkle/tasks workspace на WorkItem(networkle_activity)."""

from __future__ import annotations

import re

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.networkle_activity_tasks_helpers import (
    networkle_api_create_activity_task,
    networkle_api_list_activity_tasks,
)
from tests.ui.e2e.ui_gallery import OUT, VIEWPORTS, capture_screen
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder


@pytest.mark.scenario(
    service="networkle",
    tag="tasks",
    doc_slug="tasks-in-networkle",
    title="Задачи внутри NetWorkle",
    title_en="Tasks inside NetWorkle",
    description=(
        "**Для чего:** Посмотрите задачи клиента и добавьте напоминание о следующем звонке.\n\n"
        "**Какие проблемы решает:** менеджер видит список задач компании в одном месте: статус, "
        "приоритет и постановщик — без перехода в отдельный таск-трекер.\n\n"
        "**Результат:** задача создана и видна в списке «Задачи» NetWorkle, из списка открывается "
        "форма новой задачи."
    ),
    description_en=(
        "**Purpose:** Review a customer’s tasks and add a reminder for your next call.\n\n"
        "**Problems solved:** a manager sees the company task list in one place: status, priority and "
        "creator — without switching to a separate tracker.\n\n"
        "**Result:** the task is created and visible in the NetWorkle Tasks list, and the new-task "
        "form opens from the list."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180, func_only=True)
async def test_networkle_tasks_in_networkle_scenario(
    scenario: ScenarioRecorder,
    networkle_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
) -> None:
    namespace = "default"
    title = f"Позвонить клиенту {unique_id}"
    created = await networkle_api_create_activity_task(
        networkle_ui.origin,
        auth_token_system,
        title=title,
        namespace=namespace,
        priority="high",
    )
    work_item = created.get("work_item")
    assert isinstance(work_item, dict) and work_item.get("work_item_id")

    await networkle_ui.open(ui_page_system)
    await ui_page_system.goto(
        f"{networkle_ui.origin}/networkle/tasks",
        wait_until="domcontentloaded",
    )
    page_root = ui_page_system.locator("networkle-tasks-page")
    await expect(page_root).to_be_visible(timeout=60_000)
    await scenario.step(
        "Откройте раздел «Задачи»",
        ui_page_system,
        screenshot_name="tasks-page",
        focus=None,
        label_en="Open the Tasks section",
        details=(
            "В боковом меню NetWorkle выберите «Задачи». Откроется общий список "
            "поручений компании: здесь видны статус, приоритет и исполнитель."
        ),
        details_en=(
            "In the NetWorkle sidebar choose Tasks. The company task list "
            "opens: status, priority and assignee are visible here."
        ),
    )

    row = page_root.locator("platform-work-item-row").filter(has_text=title)
    await expect(row).to_be_visible(timeout=60_000)
    await row.first.click()
    await expect(page_root.locator("platform-work-item-detail")).to_be_visible(timeout=30_000)
    await scenario.step(
        "Откройте карточку задачи",
        ui_page_system,
        screenshot_name="task-detail-panel",
        focus=None,
        label_en="Open the task card",
        details=(
            "Каждая строка — отдельная задача: название, статус и приоритет. "
            "Клик по строке открывает карточку справа: описание, исполнитель, "
            "срок и чат с заказчиком."
        ),
        details_en=(
            "Each row is a separate task: title, status and priority. Clicking "
            "a row opens the card on the right: description, assignee, due "
            "date and the customer chat."
        ),
    )

    create_btn = page_root.get_by_role("button", name=re.compile(r"Создать задачу|Create task"))
    await expect(create_btn.first).to_be_visible(timeout=30_000)
    await create_btn.first.click()
    modal = ui_page_system.locator("networkle-activity-task-create-modal")
    await expect(modal).to_be_visible(timeout=30_000)
    await expect(modal.get_by_text(re.compile(r"Новая задача|New task"))).to_be_visible(
        timeout=15_000
    )
    await scenario.step(
        "Проверьте данные задачи",
        ui_page_system,
        focus=None,
        screenshot_name="checkpoint-1",
        label_en="Review the task details",
        details="Перед сохранением проверьте название, исполнителя и срок. Так задача появится у нужного сотрудника с понятным контекстом.",
        details_en="Before saving, review the title, assignee and due date. The task will then reach the right person with clear context.",
    )
    await scenario.step(
        "Создайте задачу из списка",
        ui_page_system,
        screenshot_name="task-create-modal",
        focus=None,
        label_en="Create a task from the list",
        details=(
            "**Демонстрация результата.** Кнопка «Создать задачу» открывает форму: название, приоритет, "
            "исполнитель и срок. После сохранения задача появляется в списке и в разделе «Задачи» "
            "платформы.\n\n"
            "**Итог.** Поручения по клиентам ведутся прямо в NetWorkle."
        ),
        details_en=(
            "**Result demonstration.** The Create task button opens a form: title, priority, assignee and "
            "due date. After saving, the task appears in the list and in the platform Tasks section.\n\n"
            "**Summary.** Customer assignments are managed right inside NetWorkle."
        ),
    )


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120, func_only=True)
async def test_networkle_tasks_page_lists_activity_task_from_api(
    networkle_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
) -> None:
    namespace = "default"
    title = f"Согласовать договор поставки · {unique_id[:6]}"
    created = await networkle_api_create_activity_task(
        networkle_ui.origin,
        auth_token_system,
        title=title,
        namespace=namespace,
        priority="high",
    )
    work_item = created.get("work_item")
    assert isinstance(work_item, dict)
    work_item_id = work_item.get("work_item_id")
    assert isinstance(work_item_id, str) and work_item_id

    listed = await networkle_api_list_activity_tasks(
        networkle_ui.origin,
        auth_token_system,
        namespace=namespace,
    )
    assert any(row.get("work_item_id") == work_item_id for row in listed)

    await networkle_ui.open(ui_page_system)
    await ui_page_system.goto(
        f"{networkle_ui.origin}/networkle/tasks",
        wait_until="domcontentloaded",
    )
    page_root = ui_page_system.locator("networkle-tasks-page")
    await expect(page_root).to_be_visible(timeout=60_000)
    await expect(page_root.get_by_text(title, exact=False)).to_be_visible(timeout=60_000)
    row = page_root.locator("platform-work-item-row").filter(has_text=title)
    await expect(row).to_be_visible(timeout=30_000)
    buttons = page_root.locator("page-header platform-button[aria-pressed] button")
    await expect(buttons).to_have_count(2)
    await expect(buttons.first).to_have_attribute("aria-pressed", "true")
    await buttons.last.click()
    await expect(buttons.last).to_have_attribute("aria-pressed", "true")
    board = page_root.locator("platform-work-item-board")
    action = board.locator("platform-work-item-row").filter(has_text=title).locator(".row-action")
    await expect(action).to_be_visible()
    page = ui_page_system
    output = OUT / "networkle"
    output.mkdir(parents=True, exist_ok=True)
    await action.focus()
    await capture_screen(page, output / "board-start.png")
    await action.press("Enter")
    detail = page_root.locator("platform-work-item-detail")
    await expect(detail.locator(".title-block")).to_be_visible(timeout=15_000)
    await expect(detail).to_have_attribute("work-item-id", work_item_id)
    await capture_screen(page, output / "board-detail.png")
    await page.set_viewport_size(VIEWPORTS["tablet"])
    await expect(detail).to_be_visible()
    await capture_screen(page, output / "board-tablet.png")
    await page.keyboard.press("Escape")
    await expect(detail).to_be_hidden()
    await expect(buttons.last).to_have_attribute("aria-pressed", "true")
    await expect(action).to_be_focused()
    await capture_screen(page, output / "board-return.png")


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120, func_only=True)
async def test_networkle_tasks_create_modal_and_empty_cta(
    networkle_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
) -> None:
    _ = unique_id
    await networkle_ui.open(ui_page_system)
    await ui_page_system.goto(
        f"{networkle_ui.origin}/networkle/tasks",
        wait_until="domcontentloaded",
    )
    page_root = ui_page_system.locator("networkle-tasks-page")
    await expect(page_root).to_be_visible(timeout=60_000)

    create_btn = page_root.get_by_role("button", name=re.compile(r"Создать задачу|Create task"))
    await expect(create_btn.first).to_be_visible(timeout=30_000)
    await create_btn.first.click()

    modal = ui_page_system.locator("networkle-activity-task-create-modal")
    await expect(modal).to_be_visible(timeout=30_000)
    await expect(modal.get_by_text(re.compile(r"Новая задача|New task"))).to_be_visible(
        timeout=15_000
    )


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120, func_only=True)
async def test_networkle_sidebar_tasks_route_opens_tasks_workspace(
    networkle_ui: AppUI,
    ui_page_system: Page,
) -> None:
    await networkle_ui.open(ui_page_system)
    await ui_page_system.goto(f"{networkle_ui.origin}/networkle/", wait_until="domcontentloaded")
    await expect(ui_page_system.locator("networkle-app")).to_be_visible(timeout=60_000)

    tasks_nav = ui_page_system.locator(
        "platform-bottom-nav [data-route-key='tasks']:visible, "
        "networkle-sidebar [data-route-key='tasks']:visible"
    ).first
    await expect(tasks_nav).to_be_visible(timeout=30_000)
    await tasks_nav.click()

    await expect(ui_page_system).to_have_url(re.compile(r"/networkle/tasks"), timeout=60_000)
    await expect(ui_page_system.locator("networkle-tasks-page")).to_be_visible(timeout=60_000)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120, func_only=True)
async def test_note_unlink_keeps_work_item(
    networkle_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
) -> None:
    page = ui_page_system
    title = f"Проверить оттиски {unique_id}"
    await networkle_ui.open(page)
    await page.goto(f"{networkle_ui.origin}/networkle/notes/new", wait_until="domcontentloaded")
    card = page.locator("networkle-note-card-view")
    await card.locator(".title-input").fill(f"Пробный тираж {unique_id}", timeout=30_000)
    await card.locator("button.pill-btn").click()
    composer = card.locator(".task-add-input input")
    await expect(composer).to_be_visible(timeout=30_000)
    await composer.fill(title)
    await composer.press("Enter")
    row = card.locator(".task-row").filter(has_text=title)
    await expect(row).to_be_visible(timeout=30_000)
    task_button = row.locator(".task-text")
    bounds = await task_button.bounding_box()
    assert bounds and bounds["width"] >= 120 and bounds["height"] < 120, bounds
    before = await networkle_api_list_activity_tasks(
        networkle_ui.origin, auth_token_system, namespace="default"
    )
    ids = [task.get("work_item_id") for task in before if task.get("title") == title]
    assert len(ids) == 1 and ids[0]
    await page.screenshot(path=OUT / "networkle" / "note-linked-task.png", animations="disabled")
    await task_button.click()
    detail = page.locator("platform-work-item-modal")
    await expect(detail).to_be_visible(timeout=15_000)
    await expect(detail.locator(".title-block platform-field")).to_have_js_property(
        "value", title, timeout=15_000
    )
    due = detail.locator('platform-field[type="datetime"]')
    trigger = due.locator(".trigger")
    await expect(trigger).to_contain_text(re.compile("Указать срок|Set due date"))
    await expect(due.locator(".clock-zone")).to_have_count(0)
    await page.screenshot(path=OUT / "networkle" / "note-task-detail.png", animations="disabled")
    await trigger.click()
    zone = due.locator(".time-zone")
    await expect(zone).to_be_visible()
    assert "/" not in await zone.inner_text()
    await page.screenshot(path=OUT / "networkle" / "note-task-calendar.png", animations="disabled")
    await due.locator(".day-btn.today").click()
    await due.locator(".footer-actions .text-btn").last.click()
    await expect(zone).to_be_hidden()
    await expect(trigger).to_contain_text(re.compile(r"\d{2}:\d{2}"))
    await page.screenshot(path=OUT / "networkle" / "note-task-due.png", animations="disabled")
    await page.keyboard.press("Escape")
    await expect(detail).to_be_hidden()
    await row.locator(".task-unlink").click()
    await expect(row).to_have_count(0, timeout=20_000)
    await page.reload(wait_until="domcontentloaded")
    await expect(composer).to_be_visible(timeout=30_000)
    await expect(row).to_have_count(0)
    after = await networkle_api_list_activity_tasks(
        networkle_ui.origin, auth_token_system, namespace="default"
    )
    assert [task.get("work_item_id") for task in after if task.get("title") == title] == ids
