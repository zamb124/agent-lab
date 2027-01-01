"""Документационный сценарий NetWorkle: первое пространство и первая запись.

Маршрут пользователя: создать пространство из готового шаблона, открыть его
и завести первую карточку — выбрать тип записи и заполнить имя.
"""

from __future__ import annotations

import re

import pytest
from playwright.async_api import Page, ViewportSize, expect

from tests.ui.harness import AppUI, ui_form_submit, ui_set_platform_field
from tests.ui.scenario_doc import ScenarioRecorder

_DESKTOP = ViewportSize(width=1440, height=900)


@pytest.mark.scenario(
    service="networkle",
    tag="getting-started",
    doc_slug="networkle-first-entity",
    title="Первое пространство и первая запись",
    title_en="First space and first record",
    description=(
        "**Для чего:** Создайте пространство по шаблону и заполните первую карточку клиента.\n\n"
        "**Какие проблемы решает:** клиенты в разрозненных таблицах и заметках. Здесь вы увидите, как "
        "появляется структурированная картотека с нужными типами записей.\n\n"
        "**Результат:** пространство с типами Лид, Клиент и Сделка — и первая карточка клиента "
        "внутри."
    ),
    description_en=(
        "**Purpose:** Create a space from a template and add your first customer record.\n\n"
        "**Problems solved:** customers scattered across spreadsheets and notes. Here you will see a "
        "structured card index with the right record types appear.\n\n"
        "**Result:** a space with Lead, Account and Deal types — and the first customer record "
        "inside."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120, func_only=True)
async def test_networkle_first_entity(
    networkle_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
    scenario: ScenarioRecorder,
) -> None:
    page = ui_page_system
    space_name = f"sales_dept_{unique_id[:6].lower()}"
    entity_name = f"ООО «Ромашка» {unique_id[:4]}"

    await networkle_ui.open(page)
    await page.set_viewport_size(_DESKTOP)

    await page.goto(f"{networkle_ui.origin}/networkle/namespaces", wait_until="domcontentloaded")
    await expect(page.locator("networkle-namespaces-page")).to_be_visible(timeout=60_000)
    await scenario.step(
        "Список пространств компании",
        page,
        screenshot_name="namespaces-list",
        focus=None,
        label_en="Company spaces list",
        details=(
            "Откройте NetWorkle — раздел «Пространства» показывает все "
            "рабочие области компании. Пространство — это отдельная "
            "картотека со своими типами записей. Нажмите «Создать "
            "пространство»."
        ),
        details_en=(
            "Open NetWorkle — the Spaces section shows all company work "
            "areas. A space is a separate card index with its own record "
            "types. Click Create space."
        ),
    )

    create_btn = page.locator("networkle-namespaces-page page-header platform-button[icon=plus]").first
    await create_btn.click()
    modal = page.locator("networkle-namespace-modal")
    await expect(modal).to_be_visible(timeout=15_000)

    sales_template = modal.locator(".picker-grid platform-picker-card button", has_text="B2B")
    await expect(sales_template).to_be_visible(timeout=15_000)
    await sales_template.click()
    name_field = modal.locator("platform-field").first
    await ui_set_platform_field(name_field, space_name)
    await scenario.step(
        "Выбираем шаблон и имя",
        page,
        screenshot_name="namespace-template",
        focus=None,
        label_en="Pick a template and a name",
        details=(
            "Шаблон — это готовый набор типов записей. «B2B-продажи» уже "
            "содержит Лидов, Клиентов и Сделки — ничего настраивать не "
            "нужно. Имя пространства пишется латиницей в одно слово, "
            "например «sales_dept» — так системе проще с ним работать."
        ),
        details_en=(
            "A template is a ready-made set of record types. B2B sales "
            "already includes Leads, Accounts and Deals — nothing to "
            "configure. The space name is a single lowercase latin word "
            "like sales_dept."
        ),
    )

    save_btn = ui_form_submit(modal)
    await expect(save_btn).to_be_enabled(timeout=10_000)
    await save_btn.click()
    await expect(modal).to_be_hidden(timeout=30_000)
    ns_card = page.locator("networkle-namespaces-page platform-picker-card").filter(has_text=space_name)
    await expect(ns_card).to_be_visible(timeout=30_000)
    await scenario.step(
        "Пространство создано",
        page,
        screenshot_name="namespace-created",
        focus=None,
        label_en="Space created",
        details=(
            f"Пространство «{space_name}» появилось в списке — внутри "
            "уже есть типы записей из шаблона. Нажмите на карточку, чтобы "
            "войти в него."
        ),
        details_en=(
            f"The space {space_name} appeared in the list — it already "
            "has record types from the template. Select the card to enter it."
        ),
    )

    open_btn = ns_card.locator(".picker-card").last
    await expect(open_btn).to_be_visible(timeout=15_000)
    await open_btn.click()

    await page.goto(f"{networkle_ui.origin}/networkle/entities", wait_until="domcontentloaded")
    entities_page = page.locator("networkle-entities-page")
    await expect(entities_page).to_be_visible(timeout=60_000)
    await scenario.step(
        "Картотека пространства",
        page,
        screenshot_name="entities-empty",
        focus=None,
        label_en="Space records",
        details=(
            "Раздел «Записи» — сама картотека. Пока она пустая: нажмите "
            "кнопку создания, чтобы завести первую запись."
        ),
        details_en=(
            "The Records section is the card index itself. It is empty "
            "for now: click the create button to add the first record."
        ),
    )

    create_entity = entities_page.locator(".cta-btn").first
    await expect(create_entity).to_be_visible(timeout=15_000)
    await create_entity.click()

    create_page = page.locator("networkle-entity-create-page")
    await expect(create_page).to_be_visible(timeout=30_000)
    contact_type = create_page.get_by_role("button", name=re.compile(r"^(Контакт|Contact)(?:\s|$)", re.IGNORECASE))
    await expect(contact_type).to_be_visible(timeout=30_000)
    await scenario.step(
        "Выбираем тип записи",
        page,
        screenshot_name="entity-type-pick",
        focus=None,
        label_en="Pick a record type",
        details=(
            "Сначала выберите, что за записью стоит: контакт, компания, "
            "сделка или лид. У каждого типа — свой набор полей. Берём "
            "«Контакт»."
        ),
        details_en=(
            "First pick what the record is about: a contact, a company, "
            "a deal or a lead. Each type has its own fields. We pick "
            "Contact."
        ),
    )
    await contact_type.click()

    entity_name_field = create_page.locator("networkle-entity-card platform-field").first
    await ui_set_platform_field(entity_name_field, entity_name)
    await scenario.step(
        "Заполняем карточку",
        page,
        screenshot_name="entity-form",
        focus=None,
        label_en="Fill in the card",
        details=(
            "Введите имя — этого достаточно для первой записи. Остальные "
            "поля можно заполнить позже прямо в карточке. Нажмите "
            "«Создать»."
        ),
        details_en=(
            "Enter a name — that is enough for the first record. Other "
            "fields can be filled later right in the card. Click Create."
        ),
    )

    save_entity = create_page.locator('page-header platform-button[variant="primary"] button')
    await expect(save_entity).to_be_enabled(timeout=10_000)
    await save_entity.click()
    await expect(page.locator("networkle-entity-detail-page")).to_be_visible(timeout=30_000)
    await scenario.step(
        "Первая запись готова",
        page,
        screenshot_name="entity-detail",
        focus=None,
        label_en="First record is ready",
        details=(
            "**Демонстрация результата.** В картотеке нового пространства откройте созданную запись и "
            "сверьте поля.\n\n"
            "**Итог.** В этом пространстве можно вести остальные записи по тому же шаблону."
        ),
        details_en=(
            "**Result demonstration.** Open your first record in the new space and verify its fields.\n\n"
            "**Summary.** Use the same template for the rest of your records."
        ),
    )


@pytest.mark.scenario(
    service="networkle",
    tag="getting-started",
    doc_slug="networkle-namespaces-tour",
    title="Что живёт внутри пространства: обзор разделов",
    title_en="What lives inside a space: sections tour",
    description=(
        "**Для чего:** Проследите путь от заметки о встрече до связанных записей в NetWorkle.\n\n"
        "**Какие проблемы решает:** Если вы только что создали пространство, начните с заметки. Связи "
        "между клиентами и сделками удобнее смотреть на графе.\n\n"
        "**Результат:** вы знаете карту разделов пространства и можете сознательно выбрать, где вести "
        "свою работу."
    ),
    description_en=(
        "**Purpose:** Follow a meeting note through to the linked records in NetWorkle.\n\n"
        "**Problems solved:** In a new space, start with a note. Use the graph to see how customers "
        "and deals connect.\n\n"
        "**Result:** you know the space section map and can consciously pick where to do your work."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120, func_only=True)
async def test_networkle_namespaces_tour(
    networkle_ui: AppUI,
    ui_page_system: Page,
    scenario: ScenarioRecorder,
) -> None:
    page = ui_page_system

    await networkle_ui.open(page)
    await page.set_viewport_size(_DESKTOP)

    await page.goto(f"{networkle_ui.origin}/networkle/notes", wait_until="domcontentloaded")
    await expect(page.locator("networkle-daily-notes-page")).to_be_visible(timeout=60_000)
    await expect(page.locator("networkle-daily-notes-page .cards-scroll")).to_have_attribute(
        "aria-busy", "false", timeout=30_000,
    )
    await scenario.step(
        "Заметки дня",
        page,
        screenshot_name="daily-notes",
        focus=None,
        label_en="Daily notes",
        details=(
            "Раздел «Заметки» — рабочий дневник: короткие записи по "
            "клиентам, звонкам и делам. Заметку можно привязать к записи, "
            "и она останется в истории клиента навсегда."
        ),
        details_en=(
            "The Notes section is a working diary: short entries about "
            "customers, calls and tasks. A note can be linked to a record "
            "and stays in the customer history forever."
        ),
    )

    await page.goto(f"{networkle_ui.origin}/networkle/entities", wait_until="domcontentloaded")
    await expect(page.locator("networkle-entities-page")).to_be_visible(timeout=60_000)
    await scenario.step(
        "Записи картотеки",
        page,
        screenshot_name="entities",
        focus=None,
        label_en="Records",
        details=(
            "Раздел «Записи» — картотека: клиенты, сделки, лиды. Записи "
            "можно искать, фильтровать по типам и раскладывать по "
            "карточкам или таблице."
        ),
        details_en=(
            "The Records section is the card index: customers, deals, "
            "leads. Records can be searched, filtered by type and viewed "
            "as cards or a table."
        ),
    )

    await page.goto(f"{networkle_ui.origin}/networkle/graph", wait_until="domcontentloaded")
    await expect(page.locator("networkle-graph-page")).to_be_visible(timeout=60_000)
    await scenario.step(
        "Граф связей",
        page,
        screenshot_name="graph",
        focus=None,
        label_en="Relation graph",
        details=(
            "«Граф» рисует связи между записями: кто в какой компании "
            "работает, какая сделка к какому клиенту относится. Удобно "
            "увидеть картину целиком, а не по одной карточке."
        ),
        details_en=(
            "The Graph draws links between records: who works at which "
            "company, which deal belongs to which customer. A convenient "
            "way to see the whole picture instead of single cards."
        ),
    )

    await page.goto(f"{networkle_ui.origin}/networkle/suggests", wait_until="domcontentloaded")
    await expect(page.locator("networkle-suggests-page")).to_be_visible(timeout=60_000)
    await scenario.step(
        "AI-предложения",
        page,
        screenshot_name="suggests",
        focus=None,
        label_en="AI suggestions",
        details=(
            "**Демонстрация результата.** В разделе предложений проверьте, какие изменения предлагает ИИ.\n\n"
            "**Итог.** Начните с заметки, проверьте предложения, а связи между записями посмотрите на "
            "графе."
        ),
        details_en=(
            "**Result demonstration.** Review the changes listed under AI suggestions.\n\n"
            "**Summary.** Start with a note, review the suggestions and explore the links in the graph."
        ),
    )
