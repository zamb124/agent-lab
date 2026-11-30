"""UI E2E сценарии Worktracker: операторский цикл HITL и «Мои задачи» сотрудника.

Сквозной пример «Зелёный сад» — см. docs/scenarios/flows/CATALOG.md (блок 4a, B1–B5).
"""

from __future__ import annotations

import os

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.flows_e2e_helpers import (
    GREEN_GARDEN_OPERATOR,
    GREEN_GARDEN_RETURNS_QUEUE,
    GREEN_GARDEN_SUPPORT_QUEUE,
    flows_doc_flow_id,
    flows_open_chat_page,
)
from tests.ui.e2e.hitl_e2e_bridge import (
    EXAMPLE_GRAPH_ID,
    GREEN_GARDEN_HITL_MESSAGE,
    GREEN_GARDEN_OPERATOR_REPLY,
    GREEN_GARDEN_TAKEOVER_MESSAGE,
    HITL_BRANCH_NODE,
    hitl_api_assert_turn_role,
    hitl_assert_work_item_terminal,
    hitl_open_react_branch_chat,
    hitl_trigger_deterministic,
    hitl_wait_chat_resume,
)
from tests.ui.e2e.worktracker_e2e_helpers import (
    worktracker_api_create_board,
    worktracker_api_create_queue,
    worktracker_api_create_work_item,
    worktracker_api_reassign_work_item,
    worktracker_claim_task,
    worktracker_create_queue_ui,
    worktracker_hitl_chat_send,
    worktracker_hitl_complete_takeover_click,
    worktracker_hitl_single_reply_complete,
    worktracker_open_inbox,
    worktracker_open_queues,
    worktracker_open_task_page,
)
from tests.ui.harness import AppUI, ui_set_platform_field
from tests.ui.personas import UiTestUser
from tests.ui.scenario_doc import ScenarioRecorder

_ = os.environ.setdefault("UI_E2E_USE_LVH_ME", "1")

OPERATOR_FOLLOWUP = "Уточните, пожалуйста, номер заказа для возврата."


@pytest.mark.scenario(
    service="worktracker",
    tag="operators",
    timeout_seconds=180,
    doc_slug="setup-operator-queue",
    title="Готовим очередь поддержки для агента",
    description=(
        "**Для чего:** эта инструкция поможет собрать очередь, в которую агенты будут "
        "передавать сложные обращения покупателей.\n\n"
        "**Какие проблемы решает:** без очереди и назначенных людей задачи от агента "
        "просто некому разбирать.\n\n"
        "**Результат:** создана очередь «Поддержка клиентов», и в ней появляется раздел "
        "входящих, куда будут попадать задачи от агента."
    ),
    title_en="Set up a support queue for the agent",
    description_en=(
        "**What for:** this guide helps you build a queue where agents route complex "
        "customer requests.\n\n"
        "**Problems it solves:** without a queue and assigned people, there's no one to "
        "handle the agent's tasks.\n\n"
        "**Result:** the Customer Support queue is created and shows an inbox section "
        "where agent tasks will arrive."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_worktracker_setup_operator_queue(
    scenario: ScenarioRecorder,
    worktracker_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
) -> None:
    page = ui_page_system
    await worktracker_open_queues(page, worktracker_ui)
    await scenario.step(
        "Откройте раздел очередей",
        page,
        screenshot_name="queues-page",
        focus=None,
        label_en="Open the queues section",
        details=(
            "В сервисе задач откройте раздел очередей. Очередь — это общий ящик задач, из "
            "которого операторы разбирают обращения. Сюда агент будет складывать сложные "
            "случаи."
        ),
        details_en=(
            "In the tasks service, open the queues section. A queue is a shared task "
            "inbox operators pull from. This is where the agent will drop complex cases."
        ),
    )

    slug = flows_doc_flow_id("support", unique_id).replace("_", "-")
    await worktracker_create_queue_ui(page, name=GREEN_GARDEN_SUPPORT_QUEUE, slug=slug)
    queue_row = (
        page.locator("worktracker-queues-page button.queue-row")
        .filter(has_text=GREEN_GARDEN_SUPPORT_QUEUE)
        .first
    )
    await expect(queue_row).to_be_visible(timeout=30_000)
    await scenario.step(
        "Создайте очередь поддержки",
        page,
        screenshot_name="queue-created",
        focus=None,
        label_en="Create the support queue",
        details=(
            "Нажмите создание очереди, укажите название «Поддержка клиентов» и короткий "
            "идентификатор. После сохранения очередь появляется в списке."
        ),
        details_en=(
            "Click create queue, enter the name Customer Support and a short identifier. "
            "After saving, the queue appears in the list."
        ),
    )

    await queue_row.click()
    detail = page.locator("worktracker-queue-detail-page").first
    await expect(detail).to_be_visible(timeout=30_000)
    await scenario.step(
        "Проверьте параметры очереди",
        page,
        focus=None,
        screenshot_name="checkpoint-1",
        label_en="Review the queue settings",
        details="Перед открытием очереди проверьте её название и короткий идентификатор. По ним оператор отличает поддержку от других потоков.",
        details_en="Before opening the queue, review its name and short identifier. They help operators distinguish support from other flows.",
    )
    await scenario.step(
        "Откройте очередь и её входящие",
        page,
        screenshot_name="queue-detail",
        focus=None,
        label_en="Open the queue and its inbox",
        details=(
            "**Демонстрация результата.** Откройте очередь — внутри есть раздел входящих и "
            "список участников. Сюда попадут задачи от агента, и здесь добавляют "
            "операторов, например Марину.\n\n"
            "**Демонстрация результата.** На экране виден итог выполненного действия.\n\n"
            "**Итог.** Теперь у вас есть очередь поддержки, готовая принимать обращения от "
            "агента."
        ),
        details_en=(
            "**Result demonstration.** Open the queue — inside there is an inbox section "
            "and a members list. Agent tasks land here, and this is where you add "
            "operators such as Marina.\n\n"
            "**Result demonstration.** The completed result is visible on screen.\n\n"
            "**Summary.** You now have a support queue ready to receive requests from the "
            "agent."
        ),
    )
    _ = GREEN_GARDEN_OPERATOR
    _ = UiTestUser


@pytest.mark.scenario(
    service="worktracker",
    tag="operators",
    timeout_seconds=60,
    doc_slug="operator-inbox-single-reply",
    title="Оператор берёт задачу и отвечает один раз",
    description=(
        "**Для чего:** эта инструкция покажет базовый цикл: агент передал обращение — "
        "оператор Марина ответила — диалог с покупателем продолжился.\n\n"
        "**Какие проблемы решает:** оператор не понимает, откуда приходят задачи агента "
        "и как вернуть ответ в чат покупателю.\n\n"
        "**Результат:** Марина взяла задачу из очереди «Поддержка клиентов», ответила и "
        "закрыла её — агент продолжил диалог."
    ),
    title_en="Operator claims a task and replies once",
    description_en=(
        "**What for:** this guide shows the basic loop: the agent handed off — operator "
        "Marina replied — the customer dialog continued.\n\n"
        "**Problems it solves:** operators are unsure where agent tasks come from and how "
        "to return an answer to the customer chat.\n\n"
        "**Result:** Marina claimed a task from the Customer Support queue, replied, closed "
        "it, and the agent continued the dialog."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(300)
async def test_worktracker_operator_inbox_single_reply(
    scenario: ScenarioRecorder,
    flows_ui: AppUI,
    worktracker_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    hitl_demo_ready: str,
    flows_service,
    taskiq_worker,
    worktracker_http_service,
) -> None:
    _ = hitl_demo_ready, flows_service, taskiq_worker, worktracker_http_service
    page = ui_page_system
    # example_graph HITL (single_reply) — тот же канон, что test_worktracker_hitl_single_reply_complete.
    await flows_open_chat_page(page, flows_ui, EXAMPLE_GRAPH_ID)
    work_item_id = await hitl_trigger_deterministic(page, GREEN_GARDEN_HITL_MESSAGE)

    wt_page = await page.context.new_page()
    try:
        await worktracker_open_inbox(wt_page, worktracker_ui)
        await scenario.step(
            "Откройте входящие оператора",
            wt_page,
            screenshot_name="operator-inbox-opened",
            focus=None,
            label_en="Open the operator inbox",
            details=(
                "Перейдите в раздел задач и откройте входящие. В блоке очереди появится "
                "задача от «Помощника Зелёного сада» — сюда попадают сложные обращения "
                "покупателей."
            ),
            details_en=(
                "Go to tasks and open inbox. The queue section shows a task from the Green "
                "Garden Assistant; complex customer requests land here."
            ),
        )

        await worktracker_open_task_page(wt_page, worktracker_ui, work_item_id)
        editor = wt_page.locator(f"work-item-detail-editor[work-item-id='{work_item_id}']").first
        await worktracker_claim_task(wt_page, editor)
        await scenario.step(
            "Возьмите задачу себе",
            wt_page,
            screenshot_name="operator-task-claimed",
            focus=None,
            label_en="Claim the task",
            details=(
                "**Демонстрация результата.** На экране виден результат этого этапа и его связь с пользовательской целью.\n\n"
                "**Итог.** Этап завершён; переходите к следующему действию инструкции."
            ),
            details_en=(
                "**Result demonstration.** The outcome of this stage and its connection to the user goal are visible on screen.\n\n"
                "**Summary.** This stage is complete; continue to the next action in the guide."
            ),
        )

        await worktracker_hitl_single_reply_complete(editor, GREEN_GARDEN_OPERATOR_REPLY)
    finally:
        await wt_page.close()

    await hitl_wait_chat_resume(page, expect_operator_text=GREEN_GARDEN_OPERATOR_REPLY)
    await scenario.step(
        "Проверьте контекст обращения",
        page,
        focus=None,
        screenshot_name="checkpoint-2",
        label_en="Review the request context",
        details="Перед ответом прочитайте исходное сообщение покупателя в карточке. Это помогает дать точный ответ и не потерять контекст передачи.",
        details_en="Before replying, read the customer message in the task card. This helps provide an accurate answer without losing handoff context.",
    )
    await scenario.step(
        "Завершите задачу с ответом покупателю",
        page,
        screenshot_name="customer-chat-resumed",
        focus=None,
        label_en="Complete the task with a customer reply",
        details=(
            "**Демонстрация результата.** Закройте задачу с текстом ответа. В чате "
            "покупателя появляется сообщение Марины из поддержки — агент продолжает "
            "диалог с учётом ответа оператора.\n\n"
            "**Демонстрация результата.** На экране виден итог выполненного действия.\n\n"
            "**Итог.** Теперь вы знаете путь задачи: из чата агента во входящие, взять, "
            "ответить один раз и вернуть результат покупателю."
        ),
        details_en=(
            "**Result demonstration.** Close the task with the reply text. Marina's support "
            "message appears in the customer chat; the agent continues with the operator "
            "answer.\n\n"
            "**Result demonstration.** The completed result is visible on screen.\n\n"
            "**Summary.** You now know the task path: from agent chat to inbox, claim, "
            "reply once, and return the result to the customer."
        ),
    )
    _ = GREEN_GARDEN_OPERATOR


@pytest.mark.scenario(
    service="worktracker",
    tag="operators",
    timeout_seconds=60,
    doc_slug="operator-takeover-dialog",
    title="Оператор ведёт живой диалог с покупателем",
    description=(
        "**Для чего:** эта инструкция покажет режим «перехват диалога», когда оператору "
        "Марине нужен не один ответ, а переписка с покупателем.\n\n"
        "**Какие проблемы решает:** по спорному возврату одного сообщения мало — нужно "
        "уточнять детали в живом диалоге.\n\n"
        "**Результат:** Марина ведёт переписку в задаче, завершает её — агент подхватывает "
        "итог и продолжает с покупателем."
    ),
    title_en="Operator takes over the live dialog",
    description_en=(
        "**What for:** this guide shows dialog takeover mode when operator Marina needs "
        "a conversation, not a single reply.\n\n"
        "**Problems it solves:** for a disputed return one message is not enough; details "
        "must be clarified in a live dialog.\n\n"
        "**Result:** Marina chats in the task, completes it, and the agent picks up the "
        "outcome and continues with the customer."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(360)
async def test_worktracker_operator_takeover_dialog(
    scenario: ScenarioRecorder,
    flows_ui: AppUI,
    worktracker_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    hitl_demo_ready: str,
    flows_service,
    taskiq_worker,
    worktracker_http_service,
    unique_id: str,
) -> None:
    _ = hitl_demo_ready, flows_service, taskiq_worker, worktracker_http_service
    followup = f"{OPERATOR_FOLLOWUP} ({unique_id})"
    page = ui_page_system
    await flows_open_chat_page(page, flows_ui, EXAMPLE_GRAPH_ID)
    work_item_id = await hitl_trigger_deterministic(page, GREEN_GARDEN_TAKEOVER_MESSAGE)

    wt_page = await page.context.new_page()
    try:
        editor = await worktracker_open_task_page(wt_page, worktracker_ui, work_item_id)
        await scenario.step(
            "Откройте задачу режима перехвата",
            wt_page,
            screenshot_name="takeover-task-opened",
            focus=None,
            label_en="Open the takeover-mode task",
            details=(
                "В чате демо-агента напишите про перехват — создаётся задача с полным "
                "перехватом диалога. Откройте её в разделе задач: в центре тот же чат, "
                "что у покупателя."
            ),
            details_en=(
                "In the demo agent chat, type takeover trigger text; a full dialog "
                "takeover task is created. Open it in Tasks: the center shows the same "
                "chat the customer has."
            ),
        )

        await worktracker_claim_task(wt_page, editor)
        await worktracker_hitl_chat_send(editor, followup)
        await hitl_api_assert_turn_role(
            flows_ui.origin,
            auth_token_system,
            work_item_id,
            followup,
            "operator",
        )
        await scenario.step(
            "Напишите покупателю в чате задачи",
            wt_page,
            screenshot_name="operator-followup-sent",
            focus=None,
            label_en="Write to the customer in the task chat",
            details=(
                "Возьмите задачу и отправьте уточнение во встроенном чате — не в "
                "«Активности». В режиме перехвата это живой диалог с покупателем."
            ),
            details_en=(
                "Claim the task and send a follow-up in the embedded chat, not in "
                "Activity. In takeover this is a live dialog with the customer."
            ),
        )

        await worktracker_hitl_complete_takeover_click(editor)
        await hitl_assert_work_item_terminal(worktracker_ui.origin, auth_token_system, work_item_id)
        await scenario.step(
            "Нажмите «Завершить задачу»",
            wt_page,
            screenshot_name="takeover-complete-clicked",
            focus=None,
            label_en="Click Complete task",
            details=(
                "**Демонстрация результата.** На экране виден результат этого этапа и его связь с пользовательской целью.\n\n"
                "**Итог.** Этап завершён; переходите к следующему действию инструкции."
            ),
            details_en=(
                "**Result demonstration.** The outcome of this stage and its connection to the user goal are visible on screen.\n\n"
                "**Summary.** This stage is complete; continue to the next action in the guide."
            ),
        )
    finally:
        await wt_page.close()

    await hitl_wait_chat_resume(page, expect_operator_text=followup)
    await scenario.step(
        "Проверьте, что агент продолжил диалог",
        page,
        screenshot_name="takeover-chat-resumed",
        focus=None,
        label_en="Confirm the agent continued the dialog",
        details=(
            "**Демонстрация результата.** В чате покупателя виден ответ Марины из "
            "встроенного чата. Плашка ожидания исчезла — агент подхватил диалог.\n\n"
            "**Демонстрация результата.** На экране виден итог выполненного действия.\n\n"
            "**Итог.** Вы умеете вести переписку в задаче и завершать перехват "
            "кнопкой, а не комментарием в активности."
        ),
        details_en=(
            "**Result demonstration.** The customer chat shows Marina's reply from "
            "the embedded chat. The waiting banner is gone — the agent picked up.\n\n"
            "**Result demonstration.** The completed result is visible on screen.\n\n"
            "**Summary.** You can chat in the task and end takeover with the button, "
            "not with an Activity comment."
        ),
    )


@pytest.mark.scenario(
    service="worktracker",
    tag="operators",
    timeout_seconds=60,
    doc_slug="route-and-reassign-tasks",
    title="Маршрутизация и переназначение задач",
    description=(
        "**Для чего:** эта инструкция поможет направлять разные обращения в разные очереди "
        "и передавать задачу другому исполнителю.\n\n"
        "**Какие проблемы решает:** возвраты и общие вопросы смешиваются; иногда задачу "
        "нужно отдать коллеге в другую очередь.\n\n"
        "**Результат:** задача из «Поддержка клиентов» переназначена в очередь «Возвраты» "
        "для отдельной обработки."
    ),
    title_en="Route and reassign operator tasks",
    description_en=(
        "**What for:** this guide helps you route different requests to different queues "
        "and pass a task to another assignee.\n\n"
        "**Problems it solves:** returns and general questions get mixed; sometimes a task "
        "must go to a colleague in another queue.\n\n"
        "**Result:** a task from Customer Support is reassigned to the Returns queue for "
        "separate handling."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(300)
async def test_worktracker_route_and_reassign_tasks(
    scenario: ScenarioRecorder,
    flows_ui: AppUI,
    worktracker_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
    hitl_demo_ready: str,
    flows_service,
    taskiq_worker,
    worktracker_http_service,
) -> None:
    _ = hitl_demo_ready, flows_service, taskiq_worker, worktracker_http_service
    support_slug = flows_doc_flow_id("support", unique_id).replace("_", "-")
    returns_slug = flows_doc_flow_id("returns", unique_id).replace("_", "-")
    support_queue = await worktracker_api_create_queue(
        worktracker_ui.origin,
        auth_token_system,
        name=GREEN_GARDEN_SUPPORT_QUEUE,
        slug=support_slug,
    )
    returns_queue = await worktracker_api_create_queue(
        worktracker_ui.origin,
        auth_token_system,
        name=GREEN_GARDEN_RETURNS_QUEUE,
        slug=returns_slug,
    )
    support_queue_id = str(support_queue["work_queue_id"])
    returns_queue_id = str(returns_queue["work_queue_id"])

    page = ui_page_system
    await hitl_open_react_branch_chat(page, flows_ui, branch_id=HITL_BRANCH_NODE)
    work_item_id = await hitl_trigger_deterministic(page, GREEN_GARDEN_HITL_MESSAGE)

    await worktracker_open_queues(page, worktracker_ui)
    support_row = (
        page.locator("worktracker-queues-page button.queue-row")
        .filter(has_text=GREEN_GARDEN_SUPPORT_QUEUE)
        .first
    )
    returns_row = (
        page.locator("worktracker-queues-page button.queue-row")
        .filter(has_text=GREEN_GARDEN_RETURNS_QUEUE)
        .first
    )
    await expect(support_row).to_be_visible(timeout=30_000)
    await expect(returns_row).to_be_visible(timeout=30_000)
    await scenario.step(
        "Создайте очереди поддержки и возвратов",
        page,
        screenshot_name="two-queues-created",
        focus=None,
        label_en="Create support and returns queues",
        details=(
            "В разделе очередей видны «Поддержка клиентов» и «Возвраты». Разные типы "
            "обращений можно направлять в разные ящики, чтобы операторы не смешивали "
            "общие вопросы и спорные возвраты."
        ),
        details_en=(
            "The queues section shows Customer Support and Returns. Different request types "
            "can go to different inboxes so operators do not mix general questions and "
            "disputed returns."
        ),
    )

    await worktracker_api_reassign_work_item(
        worktracker_ui.origin,
        auth_token_system,
        work_item_id,
        {"assignee_kind": "queue", "work_queue_id": returns_queue_id},
    )
    await worktracker_open_task_page(page, worktracker_ui, work_item_id)
    editor = page.locator(f"work-item-detail-editor[work-item-id='{work_item_id}']").first
    await expect(editor).to_be_visible(timeout=30_000)
    await expect(editor).to_contain_text(GREEN_GARDEN_RETURNS_QUEUE, timeout=30_000)
    await scenario.step(
        "Выберите очередь возвратов",
        page,
        focus=None,
        screenshot_name="checkpoint-3",
        label_en="Choose the returns queue",
        details="В назначении выберите очередь «Возвраты». Это отделяет спорный возврат от общих вопросов поддержки.",
        details_en="Choose the Returns queue in assignment. This separates a disputed return from general support questions.",
    )
    await scenario.step(
        "Откройте задачу поддержки",
        page,
        focus=None,
        screenshot_name="checkpoint-4",
        label_en="Open the support task",
        details="Откройте карточку обращения и проверьте текущую очередь. До переназначения в ней должна быть указана общая поддержка.",
        details_en="Open the request card and check its current queue. Before reassignment it should show general support.",
    )
    await scenario.step(
        "Переназначьте задачу в очередь возвратов",
        page,
        screenshot_name="task-reassigned-to-returns",
        focus=None,
        label_en="Reassign the task to the returns queue",
        details=(
            "**Демонстрация результата.** Откройте задачу после переназначения — она "
            "теперь в очереди «Возвраты». Марина или коллега из этой очереди увидят её "
            "во входящих и смогут обработать отдельно от общей поддержки.\n\n"
            "**Демонстрация результата.** На экране виден итог выполненного действия.\n\n"
            "**Итог.** Теперь вы умеете маршрутизировать задачи агента между очередями "
            "«Поддержка клиентов» и «Возвраты»."
        ),
        details_en=(
            "**Result demonstration.** Open the task after reassignment; it is now in the "
            "Returns queue. Marina or a colleague in that queue will see it in inbox and "
            "handle it separately from general support.\n\n"
            "**Result demonstration.** The completed result is visible on screen.\n\n"
            "**Summary.** You can now route agent tasks between Customer Support and "
            "Returns queues."
        ),
    )
    _ = support_queue_id


@pytest.mark.scenario(
    service="worktracker",
    tag="operators",
    timeout_seconds=60,
    doc_slug="track-work-on-board",
    title="Ведём задачи на доске",
    description=(
        "**Для чего:** эта инструкция поможет держать поток обращений под контролем на "
        "канбан-доске, а не только списком входящих.\n\n"
        "**Какие проблемы решает:** список входящих не показывает общий статус всех задач "
        "от агента и операторов.\n\n"
        "**Результат:** на доске видно задачи в колонках «К выполнению» и «В работе»."
    ),
    title_en="Track operator work on a board",
    description_en=(
        "**What for:** this guide helps you keep the request flow under control on a kanban "
        "board, not only as an inbox list.\n\n"
        "**Problems it solves:** the inbox list does not show the overall status of all "
        "agent and operator tasks.\n\n"
        "**Result:** the board shows tasks in To do and In progress columns."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_worktracker_track_work_on_board(
    scenario: ScenarioRecorder,
    worktracker_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
    hitl_demo_ready: str,
    flows_service,
    taskiq_worker,
    worktracker_http_service,
) -> None:
    _ = hitl_demo_ready, flows_service, taskiq_worker, worktracker_http_service
    board_name = f"Поток поддержки ({unique_id})"
    board = await worktracker_api_create_board(
        worktracker_ui.origin,
        auth_token_system,
        name=board_name,
    )
    board_id = str(board["board_id"])
    task_title = f"Проверить остаток саженцев ({unique_id})"
    await worktracker_api_create_work_item(
        worktracker_ui.origin,
        auth_token_system,
        {
            "title": task_title,
            "description": "Фоновое поручение от агента «Зелёного сада»",
            "kind": "generic",
            "board_id": board_id,
            "board_column_id": "todo",
        },
    )

    page = ui_page_system
    await page.goto(
        f"{worktracker_ui.origin}/worktracker/board?board_id={board_id}",
        wait_until="domcontentloaded",
    )
    await expect(page.locator("worktracker-board-page")).to_be_visible(timeout=30_000)
    await scenario.step(
        "Откройте канбан-доску задач",
        page,
        screenshot_name="board-opened",
        focus=None,
        label_en="Open the tasks kanban board",
        details=(
            "В разделе задач откройте доску. Колонки показывают этапы работы: что ждёт "
            "выполнения, что уже в работе у операторов вроде Марины."
        ),
        details_en=(
            "In tasks, open the board. Columns show work stages: what is waiting and what "
            "operators such as Marina are already working on."
        ),
    )

    card = page.locator("worktracker-work-item-card").filter(has_text=task_title).first
    await expect(card).to_be_visible(timeout=60_000)
    await scenario.step(
        "Найдите нужный поток работы",
        page,
        focus=None,
        screenshot_name="checkpoint-5",
        label_en="Locate the relevant work stream",
        details="Просмотрите карточки в колонках и найдите поручения поддержки. Это помогает отделить текущую работу от уже начатой.",
        details_en="Scan the cards in each column and locate support work. This separates pending items from work already started.",
    )
    await scenario.step(
        "Проверьте колонки доски",
        page,
        focus=None,
        screenshot_name="checkpoint-6",
        label_en="Review the board columns",
        details="Убедитесь, что на доске видны этапы «К выполнению» и «В работе». По колонкам команда понимает состояние общего потока.",
        details_en="Make sure the board shows To do and In progress stages. The columns give the team a shared view of flow status.",
    )
    await scenario.step(
        "Найдите задачу агента на доске",
        page,
        screenshot_name="task-on-board",
        focus=None,
        label_en="Find the agent task on the board",
        details=(
            "**Демонстрация результата.** Карточка поручения от «Помощника Зелёного сада» "
            "лежит в колонке «К выполнению». С доски видно весь поток, а не только "
            "последнее входящее.\n\n"
            "**Демонстрация результата.** На экране виден итог выполненного действия.\n\n"
            "**Итог.** Теперь вы умеете смотреть задачи агента и операторов на канбан-доске "
            "и контролировать статус потока поддержки."
        ),
        details_en=(
            "**Result demonstration.** The Green Garden Assistant task card sits in the To do "
            "column. The board shows the whole flow, not only the latest inbox item.\n\n"
            "**Result demonstration.** The completed result is visible on screen.\n\n"
            "**Summary.** You can now view agent and operator tasks on the kanban board and "
            "control support flow status."
        ),
    )
    _ = GREEN_GARDEN_OPERATOR


@pytest.mark.scenario(
    service="worktracker",
    tag="general",
    timeout_seconds=180,
    doc_slug="my-tasks",
    title="Мои задачи: всё, что назначено мне",
    description=(
        "**Для чего:** страница «Мои задачи» показывает список дел, которые "
        "назначили лично вам — коллега, руководитель или агент платформы.\n\n"
        "**Какие проблемы решает:** не нужно спрашивать в чате, что на вас "
        "висит: весь список в одном месте, а свою задачу можно добавить "
        "прямо здесь.\n\n"
        "**Результат:** вы видите свои задачи, открываете любую для деталей "
        "и создаёте личную задачу за минуту."
    ),
    title_en="My tasks: everything assigned to me",
    description_en=(
        "**What for:** the My tasks page lists work assigned personally to "
        "you — by a colleague, a manager or a platform agent.\n\n"
        "**Problems solved:** no need to ask in chat what's on you: the "
        "whole list is in one place, and you can add your own task right "
        "here.\n\n"
        "**Result:** you see your tasks, open any of them for details and "
        "create a personal task in a minute."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_worktracker_my_tasks(
    scenario: ScenarioRecorder,
    worktracker_ui: AppUI,
    ui_page_system: Page,
    ui_user_system: UiTestUser,
    auth_token_system: str,
    unique_id: str,
) -> None:
    user_id = ui_user_system.user_id
    if not isinstance(user_id, str) or user_id == "":
        raise AssertionError("ui_user_system.user_id required")

    seeded_title = f"Сверить остатки рассады ({unique_id})"
    await worktracker_api_create_work_item(
        worktracker_ui.origin,
        auth_token_system,
        {
            "title": seeded_title,
            "description": "Поручение от «Помощника Зелёного сада»",
            "kind": "generic",
            "assignment": {"assignee_kind": "users", "user_ids": [user_id]},
        },
    )

    page = ui_page_system
    await page.set_viewport_size({"width": 1440, "height": 900})
    await page.goto(f"{worktracker_ui.origin}/worktracker/my", wait_until="domcontentloaded")
    my_page = page.locator("worktracker-my-tasks-page")
    await expect(my_page).to_be_visible(timeout=30_000)
    seeded_row = my_page.locator("platform-work-item-row").filter(has_text=seeded_title).first
    await expect(seeded_row).to_be_visible(timeout=30_000)
    await scenario.step(
        "Откройте «Мои задачи»",
        page,
        screenshot_name="my-tasks-list",
        focus=None,
        label_en="Open My tasks",
        details=(
            "В сервисе задач в боковом меню выберите «Мои задачи». Здесь только то, "
            "что назначено лично вам — без чужих поручений и общих очередей."
        ),
        details_en=(
            "In the tasks service, pick My tasks in the side menu. It shows only "
            "work assigned personally to you — no colleagues' errands or shared queues."
        ),
    )

    await seeded_row.click()
    detail_panel = page.locator("work-item-detail-panel")
    await expect(detail_panel).to_be_visible(timeout=30_000)
    await scenario.step(
        "Откройте задачу для деталей",
        page,
        screenshot_name="my-task-detail",
        focus=None,
        label_en="Open a task for details",
        details=(
            "Нажатие на строку открывает карточку задачи справа: описание, статус и "
            "обсуждение. Здесь же задачу можно взять в работу или закрыть."
        ),
        details_en=(
            "Clicking a row opens the task card on the right: description, status "
            "and discussion. You can start the task or close it right here."
        ),
    )

    await page.keyboard.press("Escape")
    await page.locator("worktracker-my-tasks-page worktracker-icon-action[icon='plus']").click()
    create_modal = page.locator("worktracker-work-item-create-modal")
    await expect(create_modal).to_be_visible(timeout=30_000)
    fields = create_modal.locator("platform-field")
    await ui_set_platform_field(fields.nth(0), f"Позвонить поставщику удобрений ({unique_id})")
    await ui_set_platform_field(fields.nth(1), "Уточнить сроки поставки и цены на компост")
    await create_modal.locator(".footer-actions .btn.btn-primary").click()
    created_row = (
        my_page.locator("platform-work-item-row")
        .filter(has_text="Позвонить поставщику удобрений")
        .first
    )
    await expect(created_row).to_be_visible(timeout=30_000)
    await expect(page.locator("glass-toast").last).to_be_visible(timeout=30_000)
    await scenario.step(
        "Проверьте поля новой задачи",
        page,
        focus=None,
        screenshot_name="checkpoint-7",
        label_en="Review the new task fields",
        details="Перед созданием проверьте название и описание личной задачи. По ним вы позже поймёте, что именно нужно сделать.",
        details_en="Before creating, review the personal task title and description. They make the expected action clear when you return later.",
    )
    await scenario.step(
        "Создайте личную задачу",
        page,
        screenshot_name="my-task-created",
        focus=None,
        label_en="Create a personal task",
        details=(
            "**Демонстрация результата.** Кнопка «+» в шапке создаёт задачу, которая "
            "сразу назначается вам и появляется в списке. Так удобно фиксировать "
            "обещания себе: позвонить, проверить, отправить.\n\n"
            "**Демонстрация результата.** На экране виден итог выполненного действия.\n\n"
            "**Итог.** Теперь вы знаете, где живут ваши задачи: список «Мои задачи» "
            "показывает поручения и позволяет добавить своё за секунду."
        ),
        details_en=(
            "**Result demonstration.** The + button in the header creates a task "
            "assigned to you right away — it appears in the list at once. A handy "
            "way to record promises to yourself: call, check, send.\n\n"
            "**Result demonstration.** The completed result is visible on screen.\n\n"
            "**Summary.** Now you know where your work lives: the My tasks list "
            "shows assigned items and lets you add your own in a second."
        ),
    )
