"""Сценарии документации консоли компании (сервис frontend) и инструментов
оболочки (сервис platform): приглашения, профиль, почта, календарь, поиск,
переменные, оплата, API-ключи, расписания, встраиваемые виджеты, доступы,
голосовые провайдеры и произношение, выбор компании, вход в платформу,
приём приглашения, настройки компании и страница поддержки,
создание компании, личные настройки (тема/язык), каталог сервисов
и публичные страницы сайта.

Каждый сценарий — реальный маршрут: навигация по консоли, открытие модалки или
страницы и действие, которое сделал бы обычный пользователь. Показанные данные
настоящие (ящик и письмо посеяны в общей БД, приглашение настоящее, ключ API
настоящий): никаких подставных состояний.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

import httpx2
import pytest
from playwright.async_api import Page, ViewportSize, expect

from tests.fixtures.auth import Principal
from tests.search.builders import ingest_runet_document
from tests.ui.e2e.platform_menu import (
    open_profile,
    open_received_agreement,
    open_user_menu,
    select_language,
    select_settings_section,
)
from tests.ui.e2e_worker import ui_e2e_scope_headers
from tests.ui.harness import AppUI, dismiss_cookie_banner, ui_form_submit, ui_set_platform_field
from tests.ui.scenario_doc import ScenarioRecorder

_DESKTOP = ViewportSize(width=1440, height=900)


async def _prepare_clean_page(page: Page) -> None:
    """Вьюпорт + состояние «вернувшийся пользователь»: PWA-промпт уже скрыт."""
    await page.set_viewport_size(_DESKTOP)
    await page.add_init_script("localStorage.setItem('platform:core:pwa_banner_dismissed', 'true')")


async def _open_console(frontend_ui: AppUI, page: Page, path: str = "/dashboard") -> Page:
    await _prepare_clean_page(page)
    await page.goto(f"{frontend_ui.origin}{path}", wait_until="domcontentloaded")
    if path == "/dashboard":
        await expect(page.locator("platform-user button.user-button")).to_be_visible(timeout=30000)
    return page


async def _seed_mailbox_with_message(frontend_di, unique_id: str) -> None:
    """ACTIVE-ящик (default) + INBOX-папка + одно письмо в общей БД (почта local-first)."""
    from core.mail.models import MailboxBinding, StoredMailboxFolder, StoredMailMessage
    from core.mail.models.contracts import MailFolderRole
    from tests.ui.e2e.flows_e2e_helpers import flows_seed_ui_mail_mailbox

    binding = await flows_seed_ui_mail_mailbox(frontend_di, unique_id=unique_id)
    binding.is_default = True
    _ = await binding.save()
    if binding.user_id is None:
        raise ValueError("user mailbox binding requires user_id")
    await MailboxBinding.clear_defaults_for_user(
        binding.company_id, binding.user_id, except_binding_id=binding.mailbox_binding_id
    )
    now = datetime.now(timezone.utc)
    _ = await StoredMailboxFolder.objects.create(
        instance=StoredMailboxFolder(
            mailbox_binding_id=binding.mailbox_binding_id,
            folder_name="INBOX",
            company_id=binding.company_id,
            role=MailFolderRole.INBOX,
            message_count=1,
            unseen_count=1,
            sort_index=0,
        )
    )
    _ = await StoredMailMessage.upsert_by_binding_folder_uid(
        StoredMailMessage(
            mail_message_id=f"mm_doc_{unique_id}",
            company_id=binding.company_id,
            mailbox_binding_id=binding.mailbox_binding_id,
            user_id=binding.user_id,
            folder="INBOX",
            uid=11,
            message_id=f"<doc-{unique_id}@example.com>",
            thread_id=f"th_doc_{unique_id}",
            subject="Подтверждение заказа 1042 — счёт во вложении",
            from_address="client@rossisrl.example.com",
            to_addresses=[binding.email_address],
            date_at=now,
            unread=True,
            snippet="Добрый день, подтверждаем заказ 1042. Подписанный счёт во вложении.",
            body_text="Добрый день,\n\nподтверждаем заказ 1042 с доставкой в пятницу. Подписанный счёт во вложении.\n\nС уважением,\nотдел закупок Rossi Srl",
            synced_at=now,
            created_at=now,
        )
    )


@pytest.mark.scenario(
    service="frontend",
    tag="general",
    doc_slug="invite-team-member",
    title="Пригласить коллегу по ссылке",
    title_en="Invite a colleague with a link",
    description=(
        "**Для чего:** Выберите роль коллеги и отправьте ему ссылку для входа в компанию.\n\n"
        "**Какие проблемы решает:** у нового сотрудника ещё нет аккаунта; по ссылке он регистрируется "
        "сам и входит с выбранной ролью.\n\n"
        "**Результат:** ссылка-приглашение скопирована в буфер обмена и готова к отправке коллеге."
    ),
    description_en=(
        "**Purpose:** Choose a colleague’s role and send a link to join the company.\n\n"
        "**Problems solved:** the new hire has no account yet; with the link they sign up on their "
        "own and join with the role you picked.\n\n"
        "**Result:** an invite link copied to the clipboard, ready to send."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_frontend_invite_team_member(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_system: Page
) -> None:
    page = await _open_console(frontend_ui, ui_page_system, "/team")
    await expect(page.locator("frontend-team-page")).to_be_visible(timeout=30000)
    await expect(page.locator(".invite-toolbar .btn-invite")).to_be_visible(timeout=30000)
    await scenario.step(
        "Откройте страницу «Команда»",
        page,
        screenshot_name="team-page",
        label_en="Open the Team page",
        details="В консоли откройте «Команда»: таблица показывает всех сотрудников компании и их роли (владелец, админ, разработчик, наблюдатель). Над списком — строка приглашения.",
        details_en="In the console open «Team»: the table lists every company member with their roles (owner, admin, developer, viewer). Above the list is the invite row.",
        focus=page.locator(".invite-toolbar .btn-invite"),
    )
    await scenario.step(
        "Проверьте роли коллег",
        page,
        label_en="Compare team roles",
        screenshot_name="starting-screen",
        details=(
            "В таблице найдите сотрудника с похожими обязанностями. Его роль поможет выбрать права для "
            "новичка."
        ),
        details_en=(
            "Find someone with similar responsibilities in the table. Use their role as a starting point "
            "for the new hire."
        ),
        focus=None,
    )
    await ui_set_platform_field(page.locator(".invite-toolbar .invite-role"), "viewer")
    await scenario.step(
        "Выберите роль нового коллеги",
        page,
        screenshot_name="invite-role",
        label_en="Pick the new colleague's role",
        details="Слева выберите, с какой ролью войдёт человек по ссылке: «наблюдатель» смотрит без изменений, «разработчик» работает, «админ» управляет. Здесь выбираем «наблюдатель» — самый осторожный вариант для новичка.",
        details_en="On the left pick the role whoever uses the link will get: «viewer» can look but not change, «developer» works, «admin» manages. Here we choose «viewer», the safest for someone starting out.",
        focus=page.locator(".invite-toolbar .btn-invite"),
    )
    await page.locator(".invite-toolbar .btn-invite").click()
    toast = (
        page.locator("glass-toast")
        .filter(has_text=re.compile("скопир|copied|приглаш|invite", re.I))
        .first
    )
    await expect(toast).to_be_visible(timeout=30000)
    await scenario.step(
        "Нажмите «Копировать приглашение» и отправьте ссылку",
        page,
        screenshot_name="invite-copied",
        label_en="Press «Copy invite» and send the link",
        details="**Демонстрация результата.** Кнопка создаёт ссылку (в первый раз) и копирует её в буфер обмена: сообщение подтверждает, что ссылка готова. Вставьте её в письмо или в чат: открывший её человек регистрируется и входит в компанию с выбранной ролью.\n\n**Итог.** Приглашение готово: пароль сообщать не нужно, коллега делает всё сам по ссылке.",
        details_en="**Result demonstration.** The button creates the link (first time) and copies it to the clipboard: the message confirms the link is ready. Paste it into an email or chat: whoever opens it signs up and joins the company with the chosen role.\n\n**Summary.** Invite ready: no password to share, the colleague does everything from the link.",
        focus=None,
    )


@pytest.mark.scenario(
    service="platform",
    tag="tools",
    doc_slug="profile-and-settings",
    title="Ваш профиль и настройки компании",
    title_en="Your profile and company settings",
    description=(
        "**Для чего:** Исправьте личные данные и найдите настройки, общие для компании.\n\n"
        "**Какие проблемы решает:** имя, которое видят коллеги, неправильное или неполное; либо нужно "
        "узнать тариф и статус подписки.\n\n"
        "**Результат:** профиль сохранён, страница настроек открыта на вкладке компании."
    ),
    description_en=(
        "**Purpose:** Edit your profile and locate company-wide settings.\n\n"
        "**Problems solved:** the name shown to colleagues is wrong or incomplete, or you need the "
        "subscription plan and status.\n\n"
        "**Result:** profile saved and the settings page open on the company tab."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_platform_profile_and_settings(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_system: Page
) -> None:
    page = await _open_console(frontend_ui, ui_page_system)
    menu = await open_user_menu(page)
    await menu.locator("[data-menu-action='profile']").click()
    modal = page.locator("platform-user-info-modal")
    await expect(modal).to_be_visible(timeout=30000)
    await expect(modal.get_by_role("textbox").first).to_be_visible(timeout=30000)
    await scenario.step(
        "В меню пользователя откройте «Профиль»",
        page,
        screenshot_name="profile-modal",
        label_en="From the user menu open «Profile»",
        details="Нажмите на своё имя справа вверху и выберите «Профиль»: окно показывает имя, фамилию, email и язык. Это карточка, которую коллеги видят рядом с вашим именем.",
        details_en="Click your name at the top right, then «Profile»: the window shows first name, last name, email and language. This is the card colleagues see next to your name.",
        focus=modal.get_by_role("textbox").first,
    )
    await scenario.step(
        "Сверьте данные профиля",
        page,
        label_en="Check your account",
        screenshot_name="starting-screen",
        details="Убедитесь, что открыли нужную учётную запись. Найдите поле, которое хотите изменить.",
        details_en="Make sure this is the right account and locate the field you want to change.",
        focus=None,
    )
    await (
        modal.locator("platform-button")
        .filter(has_text=re.compile("Сохранить|Save", re.I))
        .first.click()
    )
    toast = page.locator("glass-toast").filter(has_text=re.compile("сохран|saved", re.I)).first
    await expect(toast).to_be_visible(timeout=30000)
    await scenario.step(
        "Исправьте и нажмите «Сохранить»",
        page,
        screenshot_name="profile-saved",
        label_en="Fix and press «Save»",
        details="Если что-то не так (имя сокращено, язык не тот) — исправьте поле и нажмите «Сохранить»: сообщение подтверждает, что профиль обновлён, и коллеги сразу видят новое имя.",
        details_en="If something is off (shortened name, wrong language) fix the field and press «Save»: the message confirms the profile is updated and colleagues immediately see the new name.",
        focus=toast,
    )
    await expect(modal).not_to_be_visible(timeout=15000)
    await page.goto(f"{frontend_ui.origin}/settings", wait_until="domcontentloaded")
    await expect(page.locator("frontend-settings-page")).to_be_visible(timeout=30000)
    await expect(page.locator("section").first).to_be_visible(timeout=30000)
    await scenario.step(
        "Настройки компании: вкладка «Компания»",
        page,
        screenshot_name="settings-company",
        label_en="Company settings: the «Company» tab",
        details="**Демонстрация результата.** На странице «Настройки» вверху вкладки; «Компания» показывает идентификатор, статус, владельца и тариф. Остальные вкладки (безопасность, интеграции, хранилища) нужны администратору.\n\n**Итог.** Теперь вы знаете, где исправить свой профиль и где прочитать данные подписки компании.",
        details_en="**Result demonstration.** The «Settings» page has tabs on top; «Company» shows identifier, status, owner and tariff plan. The other tabs (security, integrations, storage) are for the administrator.\n\n**Summary.** You know where to fix your profile and where to read the company subscription details.",
        focus=None,
    )


@pytest.mark.scenario(
    service="platform",
    tag="tools",
    doc_slug="mail-connect-and-inbox",
    title="Почта компании в меню пользователя",
    title_en="Company mail from the user menu",
    description=(
        "**Для чего:** Подключите почтовый ящик и прочитайте письмо во входящих.\n\n"
        "**Какие проблемы решает:** рабочие письма приходят на адрес компании; из меню пользователя "
        "их можно читать там же, где работаете.\n\n"
        "**Результат:** ящик открыт, входящие письма видны, письмо прочитано в области чтения."
    ),
    description_en=(
        "**Purpose:** Connect a mailbox and read an incoming message.\n\n"
        "**Problems solved:** work mail arrives on a company address; from the user menu you read it "
        "where you already work.\n\n"
        "**Result:** the mailbox open with incoming messages and a message read in the reading pane."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_platform_mail_inbox(
    scenario: ScenarioRecorder,
    frontend_ui: AppUI,
    frontend_di,
    ui_page_system: Page,
    unique_id: str,
) -> None:
    await _seed_mailbox_with_message(frontend_di, unique_id)
    page = await _open_console(frontend_ui, ui_page_system)
    menu = await open_user_menu(page)
    await menu.locator("[data-menu-action='mail']").click()
    modal = page.locator("platform-mail-modal")
    await expect(modal).to_be_visible(timeout=30000)
    row = modal.locator(".msg-row").filter(has_text="Подтверждение заказа 1042").first
    await expect(row).to_be_visible(timeout=60000)
    await scenario.step(
        "В меню пользователя откройте «Почту»",
        page,
        screenshot_name="mail-inbox",
        label_en="From the user menu open «Mail»",
        details="Нажмите на своё имя справа вверху и выберите «Почта»: слева папки (входящие, отправленные, черновики, корзина), в центре — список писем. Жирным выделено ещё не прочитанное.",
        details_en="Click your name at the top right, then «Mail»: folders on the left (inbox, sent, drafts, trash), the message list in the middle. Bold messages are unread.",
        focus=row,
    )
    await scenario.step(
        "Найдите свой ящик",
        page,
        label_en="Find your mailbox",
        screenshot_name="starting-screen",
        details="Если писем нет, проверьте, подключён ли почтовый ящик.",
        details_en="If the message list is empty, check that you have connected a mailbox.",
        focus=None,
    )
    await scenario.step(
        "Выберите письмо по теме",
        page,
        label_en="Identify the message",
        screenshot_name="main-controls",
        details="Сравните отправителя и тему. Если писем с одной темой несколько, проверьте дату.",
        details_en="Match the sender and subject. Check the date if several messages have the same subject.",
        focus=None,
    )
    await row.click()
    await expect(modal.locator(".mail-thread, .mail-reader, .mail-message").first).to_be_visible(
        timeout=30000
    )
    await expect(modal).to_contain_text("Подписанный счёт", timeout=30000)
    await scenario.step(
        "Нажмите на письмо, чтобы прочитать",
        page,
        screenshot_name="mail-read",
        label_en="Click the message to read it",
        details="**Демонстрация результата.** Один клик открывает письмо справа: отправитель, тема и полный текст. Отсюда можно ответить или переслать; папка обновляется сама, когда приходит новая почта.\n\n**Итог.** Почта компании читается и обрабатывается внутри платформы, в том же окне, что и другие инструменты.",
        details_en="**Result demonstration.** One click opens the message on the right: sender, subject and full body. From here you reply or forward; the folder updates itself when new mail arrives.\n\n**Summary.** Company mail is read and managed inside the platform, in the same window as the other tools.",
        focus=None,
    )


@pytest.mark.scenario(
    service="platform",
    tag="tools",
    doc_slug="calendar-modal",
    title="Календарь из меню пользователя",
    title_en="The calendar from the user menu",
    description=(
        "**Для чего:** Откройте календарь из меню аккаунта и проверьте время встречи.\n\n"
        "**Какие проблемы решает:** во время работы нужен быстрый взгляд на день или неделю без "
        "потери открытой страницы.\n\n"
        "**Результат:** календарь открыт поверх работы, готов к просмотру и закрытию."
    ),
    description_en=(
        "**Purpose:** Open the calendar from your account menu and check a meeting time.\n\n"
        "**Problems solved:** while working you need a quick glance at the day or week without losing "
        "the page you are on.\n\n"
        "**Result:** the calendar open over your work, ready to consult and close."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_platform_calendar_modal(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_system: Page
) -> None:
    page = await _open_console(frontend_ui, ui_page_system)
    menu = await open_user_menu(page)
    await menu.locator("[data-menu-action='calendar']").click()
    modal = page.locator("platform-calendar-modal")
    await expect(modal).to_be_visible(timeout=30000)
    await expect(modal.locator(".calendar-shell")).to_be_visible(timeout=30000)
    await expect(
        modal.locator(".month-grid, .week-grid, .day-timeline").first
    ).to_be_visible(timeout=30000)
    await scenario.step(
        "В меню пользователя откройте «Календарь»",
        page,
        screenshot_name="calendar-open",
        label_en="From the user menu open «Calendar»",
        details="Нажмите на своё имя справа вверху и выберите «Календарь»: окно открывается поверх работы без смены страницы. Текущий месяц показывает встречи недели.",
        details_en="Click your name at the top right, then «Calendar»: the window opens over your work without changing page. The current month shows the week's appointments.",
        focus=modal.locator(".calendar-shell"),
    )
    await scenario.step(
        "Выберите день",
        page,
        label_en="Choose a date",
        screenshot_name="starting-screen",
        details="Сверьте месяц и число в календаре, особенно если встреча приходится на начало следующего месяца.",
        details_en="Check the month as well as the day, especially for meetings early next month.",
        focus=None,
    )
    await scenario.step(
        "Сверьте время встречи",
        page,
        label_en="Check the meeting time",
        screenshot_name="main-controls",
        details="Найдите встречу по названию и проверьте, на какое время она назначена.",
        details_en="Find the meeting by name and read its scheduled start time.",
        focus=None,
    )
    await scenario.step(
        "Посмотрите и закройте",
        page,
        screenshot_name="calendar-view",
        label_en="Consult and close",
        details="**Демонстрация результата.** Календарь общий с почтой компании: события из писем и встречи появляются здесь. Когда закончили — закройте окно и вернитесь туда, где были.\n\n**Итог.** Повестка всегда в одном клике, без лишних окон.",
        details_en="**Result demonstration.** The calendar is shared with company mail: events from emails and appointments appear here. When done, close the window and get back to where you were.\n\n**Summary.** Agenda always one click away, no extra windows.",
        focus=None,
    )


@pytest.mark.scenario(
    service="frontend",
    tag="general",
    doc_slug="search-everything",
    title="Поиск встроенным движком платформы",
    title_en="Search with the platform engine",
    description=(
        "**Для чего:** Сформулируйте вопрос своими словами и найдите связанные материалы компании.\n\n"
        "**Какие проблемы решает:** нужен быстрый ответ, не открывая другой сайт: поиск показывает "
        "использованные источники и результаты.\n\n"
        "**Результат:** поиск выполнен, результаты и источники видны под строкой запроса."
    ),
    description_en=(
        "**Purpose:** Ask a question in your own words to find related company resources.\n\n"
        "**Problems solved:** you need a quick answer without opening another site: search shows the "
        "sources used and the results.\n\n"
        "**Result:** a search run with results and sources listed below the box."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
@pytest.mark.sandbox_vm
async def test_frontend_search_everything(
    scenario: ScenarioRecorder,
    frontend_ui: AppUI,
    rag_client_http: httpx2.AsyncClient,
    system_admin_page_token: str,
    ui_page_system: Page,
    search_worker_prerequisites: None,
    unique_id: str,
) -> None:
    _ = search_worker_prerequisites
    await ingest_runet_document(
        rag_client_http, Principal(system_admin_page_token).headers,
        text="Налоговая инспекция работает в будние дни с 9:00 до 18:00, в субботу — с 10:00 до 15:00, воскресенье — выходной. Приём без записи, электронная очередь в зале обслуживания.",
        name=f"nalog-hours-{unique_id}.md", url=f"https://nalog.example/{unique_id}/hours",
    )
    page = await _open_console(frontend_ui, ui_page_system, "/search")
    search_page = page.locator("public-search-page, frontend-search-page")
    await expect(search_page).to_be_visible(timeout=30000)
    await dismiss_cookie_banner(page)
    box = page.locator("input[type='search']").first
    await expect(box).to_be_visible(timeout=30000)
    await scenario.step(
        "Откройте страницу «Поиск»",
        page,
        screenshot_name="search-home",
        label_en="Open the «Search» page",
        details="В консоли откройте «Поиск»: одна строка по центру, как у привычных поисковиков. Ниже — источники, которые будет использовать движок.",
        details_en="In the console open «Search»: a single box in the middle, like the engines you already know. Below it lists the sources the engine will use.",
        focus=box,
    )
    await scenario.step(
        "Определите, что хотите найти",
        page,
        label_en="Pick a search term",
        screenshot_name="starting-screen",
        details=(
            "Вспомните название проекта или имя клиента. По этим словам проще отличить нужный документ от "
            "похожих."
        ),
        details_en="A project or customer name can help distinguish similar documents.",
        focus=None,
    )
    await scenario.step(
        "Сформулируйте вопрос",
        page,
        label_en="Draft a question",
        screenshot_name="main-controls",
        details="Вместо одного слова «доставка» попробуйте «Как оформить доставку в другой город?»",
        details_en="Try a specific question such as “How do I arrange delivery to another city?”",
        focus=None,
    )
    await box.fill("часы работы налоговой инспекции")
    await box.press("Enter")
    source = search_page.locator("article.source-card a.source-title").first
    failure = search_page.locator(".answer-error-title")
    await expect(source.or_(failure).first).to_be_visible(timeout=120_000)
    if await failure.is_visible():
        details = await search_page.locator(".answer-error-code").all_text_contents()
        raise AssertionError(f"{await failure.inner_text()}: {details}")
    await expect(source).to_have_attribute("href", re.compile(r"^https?://"))
    await scenario.step(
        "Напишите вопрос и нажмите Enter",
        page,
        screenshot_name="search-results",
        label_en="Type the question and press Enter",
        details="**Демонстрация результата.** Написали вопрос и нажали Enter — результаты появляются под строкой: заголовок, адрес источника и выдержка. Один клик открывает оригинальную страницу.\n\n**Итог.** Поиск внутри консоли: движок отвечает, источники читаются не выходя.",
        details_en="**Result demonstration.** Once the question is typed and Enter pressed, results arrive below the box with title, source address and an excerpt. One click opens the original page.\n\n**Summary.** Search lives inside the console: query the engine and read the sources without leaving.",
        focus=None,
    )


@pytest.mark.scenario(
    service="frontend",
    tag="general",
    doc_slug="company-variables",
    title="Переменные компании",
    title_en="Company variables",
    description=(
        "**Для чего:** Создайте переменную, чтобы использовать одно значение в нескольких сценариях.\n\n"
        "**Какие проблемы решает:** значение, используемое во многих местах, изменилось: исправляете "
        "один раз — все агенты берут новое.\n\n"
        "**Результат:** переменная создана и видна в списке."
    ),
    description_en=(
        "**Purpose:** Create a variable to reuse a value across workflows.\n\n"
        "**Problems solved:** a value used in many places changes: fix it once and every agent uses "
        "the new one.\n\n"
        "**Result:** a variable created and visible in the list."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_frontend_company_variables(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_system: Page, unique_id: str
) -> None:
    page = await _open_console(frontend_ui, ui_page_system, "/company-variables")
    await expect(page.locator("frontend-company-variables-page")).to_be_visible(timeout=30000)
    panel = page.locator("platform-company-variables-panel")
    await expect(panel).to_be_visible(timeout=30000)
    await scenario.step(
        "Откройте «Переменные компании»",
        page,
        screenshot_name="variables-page",
        label_en="Open «Company variables»",
        details="Страница перечисляет уже заданные переменные: ключ, название и кто их видит. Справа — справка, которая объясняет, для чего они нужны.",
        details_en="The page lists the variables already defined: key, title and who can see them. On the right a guide explains what they are for.",
        focus=panel,
    )
    await scenario.step(
        "Проверьте, свободно ли имя",
        page,
        label_en="Check existing keys",
        screenshot_name="starting-screen",
        details=(
            "Сравните будущий ключ с уже созданными переменными. Если значение общее для нескольких "
            "сценариев, договоритесь об одном имени."
        ),
        details_en=(
            "Compare your key with the existing variables. Agree on one name for values shared by several "
            "workflows."
        ),
        focus=None,
    )
    await panel.locator("page-header platform-button").first.click()
    editor = page.locator("platform-company-variable-editor-modal")
    await expect(editor).to_be_visible(timeout=30000)
    await ui_set_platform_field(
        editor.locator("platform-field").first, f"DOC_{unique_id[:10].upper()}"
    )
    await editor.locator("platform-variable-value-editor").evaluate(
        "el => el.dispatchEvent(new CustomEvent('change', {\n            detail: { value_kind: 'static', value: 'Пн–Пт 9:00–18:00',\n                      expression: '' }, bubbles: true, composed: true }))"
    )
    await scenario.step(
        "Нажмите «Создать» и заполните ключ и значение",
        page,
        screenshot_name="variable-editor",
        label_en="Press «Create» and fill key and value",
        details="В окне укажите ключ (техническое имя, например CHASY_RABOTY) и значение. «Секретные» переменные остаются скрытыми даже здесь — в безопасности.",
        details_en="In the window set the key (the technical name, e.g. WORK_HOURS) and the value. «Secret» variables stay hidden even here, kept safe.",
        focus=editor,
    )
    await ui_form_submit(editor).click()
    await expect(editor).not_to_be_visible(timeout=30000)
    row = panel.locator("tr, .variable-row").filter(has_text=f"DOC_{unique_id[:10].upper()}").first
    await expect(row).to_be_visible(timeout=30000)
    await scenario.step(
        "Переменная в списке",
        page,
        screenshot_name="variable-created",
        label_en="The variable in the list",
        details="**Демонстрация результата.** После сохранения переменная появляется в таблице: её видно всем агентам компании, и изменение значения здесь сразу действует везде.\n\n**Итог.** Одна правка — и все автоматизации используют новое значение.",
        details_en="**Result demonstration.** After saving, the variable appears in the table: all company agents see it, and editing the value here takes effect everywhere at once.\n\n**Summary.** One edit — and every automation uses the new value.",
        focus=None,
    )


@pytest.mark.scenario(
    service="frontend",
    tag="general",
    doc_slug="billing-and-limits",
    title="Баланс, стоимость услуг и история пополнений",
    title_en="Balance, service prices and top-up history",
    description=(
        "**Для чего:** Проверьте, сколько осталось на счёте и на что ушли деньги за месяц.\n\n"
        "**Какие проблемы решает:** Помогает отличить стоимость операций от сумм, которые вы внесли на счёт.\n\n"
        "**Результат:** Вы знаете, где сверить цену услуги, расходы команды и статус пополнения."
    ),
    description_en=(
        "**Purpose:** Check the balance and see how much the team has spent this month.\n\n"
        "**Problems solved:** Distinguish usage charges from the amounts you added to your balance.\n\n"
        "**Result:** You can find a service price, check team spending and see the status of a top-up."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_frontend_billing_and_limits(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_system: Page
) -> None:
    page = await _open_console(frontend_ui, ui_page_system, "/billing")
    billing = page.locator("frontend-billing-page")
    await expect(billing).to_be_visible(timeout=30000)
    await expect(billing.locator("platform-metric-card").first).to_be_visible(timeout=30000)
    await scenario.step(
        "Сверьте тариф и баланс",
        page,
        screenshot_name="billing-overview",
        label_en="Check your plan and balance",
        details="Вверху видны тариф, остаток на счёте, расход за месяц и расчётный период.",
        details_en="See the plan, remaining balance, spending this month and billing period at the top.",
        focus=billing.locator("platform-metric-card").nth(1),
    )
    prices = billing.locator(".price-grid")
    await expect(prices.locator("platform-price-chip").first).to_be_visible()
    await prices.scroll_into_view_if_needed()
    await scenario.step(
        "Уточните стоимость операции",
        page,
        screenshot_name="billing-prices",
        label_en="Check the price of an operation",
        details="Найдите нужную услугу. Наведите указатель на её цену или коснитесь метки, чтобы посмотреть условия расчёта.",
        details_en="Find the service you use. Hover over its price or tap the label to see how the charge is calculated.",
        focus=prices,
    )
    usage = billing.locator("section").filter(has=page.locator("platform-metric-card")).first
    await usage.scroll_into_view_if_needed()
    await scenario.step(
        "Посмотрите расход за месяц",
        page,
        screenshot_name="billing-usage",
        label_en="Review monthly usage",
        details="Сверьте число вызовов и общую стоимость. Ниже видно, какими сервисами пользовалась команда.",
        details_en="Check total calls and cost. The breakdown below shows the services your team used.",
        focus=usage.locator("h3"),
    )
    history = billing.locator("section").last
    await history.scroll_into_view_if_needed()
    await expect(history.locator("platform-empty-state, table").first).to_be_visible()
    await scenario.step(
        "Проверьте историю пополнений",
        page,
        screenshot_name="billing-history",
        label_en="Check top-up history",
        details=(
            "**Демонстрация результата.** В истории можно сверить дату, сумму и статус платежа. "
            "До первого пополнения список пуст.\n\n"
            "**Итог.** Пополнения показывают, сколько денег поступило на счёт. Расходы за месяц смотрите в статистике."
        ),
        details_en=(
            "**Result demonstration.** The history shows the date, amount and status of each payment. "
            "The list stays empty until your first top-up.\n\n"
            "**Summary.** Top-ups show money added to your account. The usage section shows monthly spending."
        ),
        focus=history.locator("h3"),
    )


@pytest.mark.scenario(
    service="frontend",
    tag="general",
    doc_slug="api-keys-create",
    title="Создать ключ API",
    title_en="Create an API key",
    description=(
        "**Для чего:** Создайте ключ API с нужными правами и сохраните секрет при первом показе.\n\n"
        "**Какие проблемы решает:** технари или поставщик просят «ключ» для подключения своего ПО: "
        "здесь он создаётся и передаётся один раз.\n\n"
        "**Результат:** новый ключ с выбранными правами, секрет скопирован (показывается один раз)."
    ),
    description_en=(
        "**Purpose:** Create an API key with the required permissions and save its secret when it "
        "appears.\n\n"
        "**Problems solved:** the tech office or the supplier asks for «the key» to connect their "
        "software: here you generate and hand it over once.\n\n"
        "**Result:** a new key with the chosen permissions and the secret copied (shown only once)."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_frontend_api_keys_create(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_system: Page, unique_id: str
) -> None:
    page = await _open_console(frontend_ui, ui_page_system, "/api-keys")
    keys_page = page.locator("frontend-api-keys-page")
    await expect(keys_page).to_be_visible(timeout=30000)
    await scenario.step(
        "Откройте «Ключи API»",
        page,
        screenshot_name="api-keys-page",
        label_en="Open «API keys»",
        details="Страница перечисляет активные ключи: имя, префикс, права и дата. Рамка вверху напоминает: секрет виден только при создании.",
        details_en="The page lists active keys with name, prefix, scopes and date. The banner on top reminds you the secret is shown only at creation.",
        focus=keys_page,
    )
    await scenario.step(
        "Определите права приложения",
        page,
        label_en="Decide what access is needed",
        screenshot_name="starting-screen",
        details=(
            "Составьте список нужных операций. Если приложение только читает данные, оставьте запись "
            "выключенной."
        ),
        details_en="List the operations your app needs. Leave write access off for a read-only app.",
        focus=None,
    )
    await (
        keys_page.locator("button.btn")
        .filter(has_text=re.compile("Создать|Create|Новый|New", re.I))
        .first.click()
    )
    modal = page.locator("frontend-create-api-key-modal")
    await expect(modal).to_be_visible(timeout=30000)
    await ui_set_platform_field(modal.locator("platform-field").first, f"doc-{unique_id[:8]}")
    scope = modal.get_by_role("switch", name=re.compile("NetWorkle: чтение|NetWorkle: read", re.I))
    await scope.click()
    await expect(scope).to_be_checked()
    await modal.locator(".modal-content").evaluate("el => el.scrollTop = 0")
    await scenario.step(
        "Имя и права ключа",
        page,
        screenshot_name="api-key-form",
        label_en="Key name and permissions",
        details="В окне напишите имя, по которому понятно, кто будет пользоваться (например «учётная система»), и отметьте только нужные права: чем меньше ключ умеет, тем он безопаснее.",
        details_en="In the window write a name that recalls who will use it (e.g. «erp») and tick only the permissions needed: the less a key can do, the safer it is.",
        focus=scope,
    )
    await modal.locator('.form-footer platform-button[variant="primary"]').click()
    banner = keys_page.locator(".secret-banner")
    await expect(banner).to_be_visible(timeout=30000)
    await expect(banner.locator("code")).to_be_visible(timeout=30000)
    await scenario.step(
        "Скопируйте секрет: он показывается один раз",
        page,
        screenshot_name="api-key-secret",
        label_en="Copy the secret: shown only once",
        details="**Демонстрация результата.** Зелёная рамка показывает только что созданный секрет: скопируйте и сразу передайте тому, кто будет им пользоваться. После закрытия его не восстановить — если потерян, ключ отзывается и создаётся новый.\n\n**Итог.** Внешняя программа подключена; список помнит ключ, и его можно отозвать в один клик.",
        details_en="**Result demonstration.** The green banner shows the just-created secret: copy it and hand it to whoever will use it right away. After closing it can't be recovered — if lost, revoke the key and create another.\n\n**Summary.** The external program is connected; the list keeps track of the key and it can be revoked in one click.",
        focus=None,
    )


@pytest.mark.scenario(
    service="frontend",
    tag="general",
    doc_slug="scheduler-tasks",
    title="Запланированные операции",
    title_en="Scheduled operations",
    description=(
        "**Для чего:** Найдите задание в расписании и проверьте состояние его запусков.\n\n"
        "**Какие проблемы решает:** понять, запустилась ли автоматическая операция, стоит ли на паузе "
        "или отменена — без обращения в поддержку.\n\n"
        "**Результат:** список расписаний со статусом и действиями (пауза, запустить сейчас, "
        "отменить) на виду."
    ),
    description_en=(
        "**Purpose:** Find a scheduled job and review its run status.\n\n"
        "**Problems solved:** know whether an automatic operation ran, is paused or was cancelled "
        "without calling support.\n\n"
        "**Result:** the schedule list with status and actions (pause, run now, cancel) visible."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_frontend_scheduler_tasks(
    scenario: ScenarioRecorder,
    frontend_ui: AppUI,
    ui_page_system: Page,
    scheduler_client_http,
    auth_headers_system: dict[str, str],
) -> None:
    create = await scheduler_client_http.post(
        "/scheduler/api/v1/schedules",
        json={
            "target_service": "idle",
            "task_name": "calendar_sync_tick",
            "queue_name": "idle",
            "schedule_type": "cron",
            "cron": "0 6 * * *",
            "timezone": "UTC",
            "payload": {},
        },
        headers={"Host": "linnex.io", **auth_headers_system},
    )
    assert create.status_code == 200, create.text
    page = await _open_console(frontend_ui, ui_page_system, "/scheduler-tasks")
    sched = page.locator("frontend-scheduler-tasks-page")
    await expect(sched).to_be_visible(timeout=30000)
    row = sched.locator("tr").filter(has_text="calendar_sync_tick").first
    await expect(row).to_be_visible(timeout=30000)
    await expect(row.locator(".status-tag.pending")).to_be_visible(timeout=30000)
    await scenario.step(
        "Откройте «Расписания»",
        page,
        screenshot_name="scheduler-page",
        label_en="Open «Schedules»",
        details="Страница перечисляет запланированные операции: имя, следующий запуск и статус. Фильтры вверху сужают список по типу или статусу, когда он длинный.",
        details_en="The page lists scheduled operations: name, next run and status. The filters on top narrow by type or status when the list is long.",
        focus=row.locator(".status-tag.pending"),
    )
    await scenario.step(
        "Найдите задание по названию",
        page,
        label_en="Identify the job",
        screenshot_name="starting-screen",
        details="Сравните названия заданий с тем, что должно запускаться по расписанию.",
        details_en="Match the job name to the operation you want to run on a schedule.",
        focus=None,
    )
    await scenario.step(
        "Проверьте периодичность",
        page,
        label_en="Review the schedule",
        screenshot_name="main-controls",
        details="Сверьте расписание с рабочими днями и временем, когда нужен результат.",
        details_en="Compare the planned runs with your working days and the time you need the result.",
        focus=None,
    )
    await row.locator("button").filter(has_text=re.compile("Пауза|Pause", re.I)).first.click()
    await expect(row.locator(".status-tag.paused")).to_be_visible(timeout=30000)
    await scenario.step(
        "Статус и действия каждой строки",
        page,
        screenshot_name="scheduler-actions",
        label_en="Status and actions on each row",
        details="**Демонстрация результата.** Нажали «Пауза» — статус работы сменился на «paused»: она не запустится, пока её не вернуть кнопкой «Возобновить». Рядом — «Запустить сейчас» и «Отменить».\n\n**Итог.** Автоматические операции под контролем: вы их видите и можете остановить или запустить сами.",
        details_en="**Result demonstration.** Pressing «Pause» flips the job status to «paused»: it will not fire until «Resume» brings it back. Next to it are «Run now» and «Cancel».\n\n**Summary.** Automatic operations are under control: you see them, and you can stop or start them yourself.",
        focus=None,
    )


@pytest.mark.scenario(
    service="frontend",
    tag="general",
    doc_slug="embed-widget",
    title="Чат с агентом на вашем сайте",
    title_en="Agent chat on your site",
    description=(
        "**Для чего:** Выберите агента для виджета и получите код для размещения на сайте.\n\n"
        "**Какие проблемы решает:** посетители сайта сразу спрашивают агента — без регистрации и "
        "установки чего-либо.\n\n"
        "**Результат:** готовый фрагмент кода для вставки и виджет в общем списке."
    ),
    description_en=(
        "**Purpose:** Choose a widget agent and get the code to add to your website.\n\n"
        "**Problems solved:** site visitors ask the agent right away — no signup, nothing to install.\n\n"
        "**Result:** a ready-to-paste code snippet and the widget in the shared list."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_frontend_embed_widget(
    scenario: ScenarioRecorder,
    frontend_ui: AppUI,
    flows_ui: AppUI,
    ui_page_system: Page,
    auth_token_system: str,
    unique_id: str,
) -> None:
    from tests.ui.e2e.flows_e2e_helpers import flows_api_create_flow, flows_llm_payload

    flow_id = f"doc_widget_agent_{unique_id[:8]}"
    await flows_api_create_flow(
        flows_ui.origin,
        auth_token_system,
        flows_llm_payload(
            flow_id,
            name="Помощник сайта",
            prompt="Отвечай посетителям сайта о компании и продуктах.",
        ),
    )
    page = await _open_console(frontend_ui, ui_page_system, "/embed-configs")
    widgets_page = page.locator("frontend-embed-configs-page")
    await expect(widgets_page).to_be_visible(timeout=30000)
    await scenario.step(
        "Откройте «Встраиваемые виджеты»",
        page,
        screenshot_name="embed-widgets-page",
        label_en="Open «Embed widgets»",
        details="Страница перечисляет виджеты компании: название, идентификатор, привязанный агент и статус. Кнопка «Создать виджет» открывает настройки нового окна чата.",
        details_en="The page lists company widgets: name, identifier, the bound agent and status. The «Create widget» button opens the new chat window settings.",
        focus=widgets_page,
    )
    await scenario.step(
        "Выберите агента для сайта",
        page,
        label_en="Choose a website agent",
        screenshot_name="starting-screen",
        details="Уточните, какой агент отвечает посетителям. Сначала проверьте его ответы в чате.",
        details_en="Decide which agent will greet visitors and try its replies in chat first.",
        focus=None,
    )
    await (
        widgets_page.locator("button")
        .filter(has_text=re.compile("Создать виджет|Create widget", re.I))
        .first.click()
    )
    modal = page.locator("frontend-create-embed-modal")
    await expect(modal).to_be_visible(timeout=30000)
    await ui_set_platform_field(
        modal.locator("platform-field").first, f"doc-widget-{unique_id[:8]}"
    )
    flow_field = modal.locator("platform-field[type='enum']").first
    await flow_field.locator("input").first.click()
    option = page.locator("li.enum-option").filter(has_text="Помощник сайта").first
    await expect(option).to_be_visible(timeout=30000)
    await option.click()
    share_field = modal.locator("platform-field[type='boolean']").nth(-2)
    await share_field.locator("platform-switch").click()
    await modal.locator(".modal-content").evaluate("el => el.scrollTop = 0")
    await scenario.step(
        "Имя, агент и тумблеры виджета",
        page,
        screenshot_name="embed-widget-form",
        label_en="Widget name, agent and toggles",
        details="В окне напишите понятное название (например «чат на сайте») и выберите агента, который будет отвечать посетителям. Тумблеры ниже включают голос и сохранение диалога для посетителя — включайте только нужное.",
        details_en="In the window write a clear name (e.g. «site chat») and pick the agent that will answer visitors. The toggles below enable voice and conversation restore for the visitor — turn on only what you need.",
        focus=share_field.locator("platform-switch"),
    )
    await modal.locator('.form-footer platform-button[variant="primary"]').click()
    row = widgets_page.locator("tr").filter(has_text=f"doc-widget-{unique_id[:8]}").first
    await expect(row).to_be_visible(timeout=30000)
    await (
        row.locator("button")
        .filter(has_text=re.compile("Получить код|Get code", re.I))
        .first.click()
    )
    code_modal = page.locator("frontend-embed-code-modal")
    await expect(code_modal).to_be_visible(timeout=30000)
    await expect(code_modal.locator("pre").first).to_be_visible(timeout=30000)
    await scenario.step(
        "Вставьте код на сайт",
        page,
        screenshot_name="embed-widget-code",
        label_en="Paste the code into your site",
        details="**Демонстрация результата.** Виджет создан и появился в списке, а кнопка «Получить код» показывает готовый фрагмент: скопируйте его и отдайте тому, кто занимается сайтом — чат с агентом появится в углу страницы.\n\n**Итог.** Посетители сайта говорят с вашим агентом; виджет можно изменить или удалить в этом же списке.",
        details_en="**Result demonstration.** The widget is created and listed, and «Get code» shows a ready snippet: copy it and hand it to whoever maintains the site — the agent chat appears in the page corner.\n\n**Summary.** Site visitors talk to your agent; the widget can be edited or deleted right in this list.",
        focus=None,
    )


@pytest.mark.scenario(
    service="frontend",
    tag="general",
    doc_slug="access-explorer",
    title="Проверить, кто и почему имеет доступ",
    title_en="Check who has access and why",
    description=(
        "**Для чего:** Проверьте, откуда у сотрудника появилось конкретное право доступа.\n\n"
        "**Какие проблемы решает:** коллега не видит проект или, наоборот, видит лишнее — здесь видно "
        "все его права и причину каждого.\n\n"
        "**Результат:** выбран сотрудник, показан список его прав и понятное объяснение, откуда "
        "каждое право взялось."
    ),
    description_en=(
        "**Purpose:** Trace a colleague’s permission back to its source.\n\n"
        "**Problems solved:** a colleague cannot see a project — or sees too much; here you see all "
        "their grants and the reason for each one.\n\n"
        "**Result:** an employee selected, their grant list shown with a clear explanation of where "
        "each grant comes from."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_frontend_access_explorer(
    scenario: ScenarioRecorder,
    frontend_ui: AppUI,
    ui_page_system: Page,
    ui_user_system,
    frontend_di,
    unique_id: str,
) -> None:
    from core.authz.models import AuthzObject, AuthzSubject, AuthzTuple
    from core.authz.types import AuthzRelation
    from tests.ui.e2e_worker import ui_e2e_company_id

    user_id = ui_user_system.user_id
    if not user_id:
        raise AssertionError("ui_user_system.user_id required")
    namespace = f"sales_team_{unique_id[:8]}"
    await frontend_di.authz_service.write(
        [
            AuthzTuple(
                subject=AuthzSubject.user(user_id),
                relation=AuthzRelation.VIEWER,
                obj=AuthzObject.platform_namespace(ui_e2e_company_id(), namespace),
            )
        ]
    )
    page = await _open_console(frontend_ui, ui_page_system, "/access")
    access_page = page.locator("frontend-access-page")
    await expect(access_page).to_be_visible(timeout=30000)
    member_row = access_page.locator(".picker-item").filter(
        has=page.locator(f"platform-user-chip[user-id='{user_id}']")
    )
    await expect(member_row).to_be_visible(timeout=30000)
    await scenario.step(
        "Откройте «Доступы» и выберите сотрудника",
        page,
        screenshot_name="access-members",
        label_en="Open «Access» and pick an employee",
        details="Слева — список сотрудников компании. Нажмите на человека, чьи права хотите проверить: справа появятся все его доступы — к проектам, документам и другим частям платформы.",
        details_en="The employee list is on the left. Click the person whose permissions you want to check: all their grants appear on the right — projects, documents and other platform areas.",
        focus=member_row,
    )
    await scenario.step(
        "Сверьте имя сотрудника",
        page,
        label_en="Verify the person",
        screenshot_name="starting-screen",
        details="Проверьте, для кого открыли список. У коллег с одинаковыми именами могут быть разные роли.",
        details_en="Check whose permissions you are viewing. People with the same name may have different roles.",
        focus=None,
    )
    await member_row.click()
    grant_row = access_page.locator(".grant-row").filter(has_text=namespace)
    await expect(grant_row).to_be_visible(timeout=30000)
    type_chip = access_page.locator(".summary .chip").filter(
        has_text=re.compile("(Workspace|Пространство)\\s*·")
    )
    await expect(type_chip).to_be_visible(timeout=30000)
    await type_chip.click()
    await expect(access_page.locator(".grant-row").filter(has_text="mailbind")).to_have_count(0)
    await scenario.step(
        "Посмотрите список прав сотрудника",
        page,
        screenshot_name="access-grants",
        label_en="Review the employee grants",
        details="Каждая строка — одно право: к чему оно относится и какую роль даёт (просмотр, редактирование и т.д.). Названия написаны обычными словами, без технических кодов.",
        details_en="Each row is one grant: what it applies to and which role it gives (view, edit, etc.). Names are written in plain words, without technical codes.",
        focus=grant_row,
    )
    await grant_row.click()
    why = access_page.locator(".why-drawer")
    await expect(why).to_be_visible(timeout=15000)
    await expect(why).to_contain_text(re.compile("Выдан напрямую|Granted directly"))
    await why.scroll_into_view_if_needed()
    await scenario.step(
        "Узнайте, откуда взялось право",
        page,
        screenshot_name="access-why",
        label_en="See where the grant comes from",
        details="**Демонстрация результата.** Нажатие на строку открывает панель «Почему»: она объясняет, как человек получил это право — например «Выдан напрямую» — и кем.\n\n**Итог.** Если права лишние или их не хватает — это настраивается в разделах «Команда» и в самих проектах; здесь вы только проверяете.",
        details_en="**Result demonstration.** Clicking a row opens the «Why» panel: it explains how the person got this grant — e.g. «Granted directly» — and by whom.\n\n**Summary.** If a grant is excessive or missing, it is managed in «Team» and inside the projects themselves; this page is for checking.",
        focus=None,
    )


@pytest.mark.scenario(
    service="frontend",
    tag="general",
    doc_slug="voice-providers",
    title="Настроить голос и произношение",
    title_en="Set up voice providers and pronunciation",
    description=(
        "**Для чего:** Добавьте правило произношения и проверьте его на короткой фразе.\n\n"
        "**Какие проблемы решает:** агент неправильно читает «МФЦ» или название компании; для региона "
        "нужен другой голосовой сервис.\n\n"
        "**Результат:** добавлено правило произношения и проверено на реальном тексте — видно, как "
        "фраза прозвучит."
    ),
    description_en=(
        "**Purpose:** Add a pronunciation rule and test it on a short sentence.\n\n"
        "**Problems solved:** the agent misreads «LLC» or your company name; a region needs a "
        "different voice service.\n\n"
        "**Result:** a pronunciation rule added and tested on real text — you can see how the phrase "
        "will sound."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_frontend_voice_providers(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_system: Page
) -> None:
    page = await _open_console(frontend_ui, ui_page_system, "/company-voice-providers")
    voice_page = page.locator("frontend-company-voice-providers-page")
    await expect(voice_page).to_be_visible(timeout=30000)
    await expect(voice_page.locator(".card").nth(1)).to_be_visible(timeout=30000)
    await scenario.step(
        "Откройте «Провайдеры речи»",
        page,
        screenshot_name="voice-providers-cards",
        label_en="Open «Voice providers»",
        details="Две карточки: «Распознавание речи» (слышит клиента) и «Синтез речи» (каким голосом отвечает агент). По умолчанию работают настройки платформы — менять нужно, только если компании требуется свой сервис.",
        details_en="Two cards: «Speech recognition» (hears the customer) and «Speech synthesis» (the voice the agent answers with). Platform defaults work out of the box — change them only if your company needs its own service.",
        focus=voice_page.locator(".card").nth(1),
    )
    await scenario.step(
        "Найдите слово для проверки",
        page,
        label_en="Pick a word to test",
        screenshot_name="starting-screen",
        details="Подготовьте фразу с названием компании или аббревиатурой, которую голос читает неправильно.",
        details_en="Prepare a sentence with a brand name or abbreviation the voice mispronounces.",
        focus=None,
    )
    pron_tab = voice_page.locator(".tab-btn").filter(
        has_text=re.compile("Произношение|Pronunciation", re.I)
    )
    await pron_tab.click()
    form_card = voice_page.locator(".pron-card").first
    await expect(form_card).to_be_visible(timeout=30000)
    pattern_field = form_card.locator("platform-field[type='string']").nth(0)
    replacement_field = form_card.locator("platform-field[type='string']").nth(1)
    language_field = form_card.locator("platform-field[type='string']").nth(2)
    await ui_set_platform_field(pattern_field, "МФЦ")
    await ui_set_platform_field(replacement_field, "эм-эф-цэ")
    await ui_set_platform_field(language_field, "ru")
    await scenario.step(
        "Добавьте правило произношения",
        page,
        screenshot_name="voice-pronunciation-form",
        label_en="Add a pronunciation rule",
        details="На вкладке «Произношение» напишите, какое слово подменять и на что: например «МФЦ» → «эм-эф-цэ», чтобы агент читал аббревиатуру по буквам. Поле «Язык» ограничивает правило одним языком (ru, en) — оставьте пустым для всех.",
        details_en="On the «Pronunciation» tab write which word to replace and with what: e.g. «LLC» → «ell-ell-cee» so the agent spells the abbreviation. The «Language» field limits the rule to one language (ru, en) — leave empty for all.",
        focus=form_card,
    )
    await (
        form_card.locator("glass-button")
        .filter(has_text=re.compile("Добавить|Add", re.I))
        .first.click()
    )
    rule_item = voice_page.locator(".rule-item").filter(has_text="МФЦ")
    await expect(rule_item).to_be_visible(timeout=30000)
    test_card = voice_page.locator(".pron-card").nth(2)
    await ui_set_platform_field(
        test_card.locator("platform-field[type='text']").first, "Ваше заявление принято в МФЦ"
    )
    await (
        test_card.locator("glass-button")
        .filter(has_text=re.compile("Проверить|Test|Check", re.I))
        .first.click()
    )
    result = test_card.locator(".test-result")
    await expect(result).to_be_visible(timeout=30000)
    await expect(result).to_contain_text("эм-эф-цэ")
    await result.scroll_into_view_if_needed()
    await scenario.step(
        "Проверьте правило на тексте",
        page,
        screenshot_name="voice-pronunciation-test",
        label_en="Test the rule on real text",
        details="**Демонстрация результата.** Правило появилось в списке, а блок «Проверка правил» показывает до и после: «Ваше заявление принято в МФЦ» → «…в эм-эф-цэ». Именно так фраза прозвучит для клиента.\n\n**Итог.** Словарь применяется ко всем голосовым ответам компании; правило можно изменить или удалить в списке.",
        details_en="**Result demonstration.** The rule is now listed, and the «Rule check» block shows before and after: «Ваше заявление принято в МФЦ» → «…в эм-эф-цэ». That is exactly how the phrase will sound to the customer.\n\n**Summary.** The dictionary applies to all company voice replies; a rule can be edited or removed in the list.",
        focus=None,
    )


@pytest.mark.scenario(
    service="frontend",
    tag="general",
    doc_slug="select-company",
    title="Выбрать компанию для работы",
    title_en="Choose which company to work in",
    description=(
        "**Для чего:** Найдите компанию, в которую вас пригласили, и откройте её рабочее "
        "пространство.\n\n"
        "**Какие проблемы решает:** вы вошли, но видите чужие данные — значит активна не та компания; "
        "здесь она меняется одним нажатием.\n\n"
        "**Результат:** выбрана нужная компания — консоль показывает именно её проекты, команду и "
        "настройки."
    ),
    description_en=(
        "**Purpose:** Find the company you were invited to and open its workspace.\n\n"
        "**Problems solved:** you signed in but see someone else's data — the wrong company is "
        "active; switch it in one click here.\n\n"
        "**Result:** the right company selected — the console shows its projects, team and settings."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_frontend_select_company(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_system: Page
) -> None:
    page = await _open_console(frontend_ui, ui_page_system, "/select-company")
    await dismiss_cookie_banner(page)
    select_page = page.locator("select-company-page")
    await expect(select_page).to_be_visible(timeout=30000)
    await expect(select_page.locator(".company-card").first).to_be_visible(timeout=30000)
    await scenario.step(
        "Откройте страницу выбора компании",
        page,
        screenshot_name="select-company-cards",
        label_en="Open the company picker",
        details="Каждая карточка — компания, где вы состоите. Активная подсвечена рамкой: именно её данные вы сейчас видите в консоли. Если компаний несколько — просто нажмите на нужную карточку.",
        details_en="Each card is a company you belong to. The active one is highlighted: its data is what you currently see in the console. With several companies just click the card you need.",
        focus=select_page.locator(".company-card").first,
    )
    await scenario.step(
        "Найдите компанию по названию",
        page,
        label_en="Match the company name",
        screenshot_name="starting-screen",
        details="Сравните название на карточке с названием из приглашения.",
        details_en="Compare the name on the card with the one in your invitation.",
        focus=None,
    )
    await scenario.step(
        "Проверьте список компаний",
        page,
        label_en="Check your memberships",
        screenshot_name="main-controls",
        details="Если нужной компании нет, проверьте, под какой учётной записью вы вошли.",
        details_en="If the company is missing, check which account you signed in with.",
        focus=None,
    )
    await scenario.step(
        "Нажмите карточку или создайте компанию",
        page,
        screenshot_name="select-company-active",
        label_en="Click a card or create a company",
        details="**Демонстрация результата.** Активная компания отмечена цветной рамкой — нажатие на другую карточку переключит консоль на неё. Кнопка «Создать пространство» заводит новую организацию: для отдельного бизнеса или клиента.\n\n**Итог.** Переключение занимает секунду; вернуться можно так же — через эту страницу или меню пользователя.",
        details_en="**Result demonstration.** The active company is marked with a colored border — clicking another card switches the console to it. «Create company» registers a new organisation: for a separate business or a client.\n\n**Summary.** Switching takes a second; switch back the same way — via this page or the user menu.",
        focus=None,
    )


@pytest.mark.scenario(
    service="frontend",
    tag="general",
    doc_slug="sign-in",
    title="Войти в платформу",
    title_en="Sign in to the platform",
    description=(
        "**Для чего:** Выберите способ входа, которым пользовались при регистрации.\n\n"
        "**Какие проблемы решает:** для входа не нужно запоминать ещё один пароль.\n\n"
        "**Результат:** вы вошли в свой аккаунт и можете выбрать компанию или принять приглашение."
    ),
    description_en=(
        "**Purpose:** Sign in using the method you chose when you registered.\n\n"
        "**Problems solved:** you can sign in without a separate platform password.\n\n"
        "**Result:** you are signed in and can select a company or accept an invitation."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_frontend_sign_in(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_anonymous: Page
) -> None:
    page = ui_page_anonymous
    await _prepare_clean_page(page)
    _ = await page.goto(f"{frontend_ui.origin}/login", wait_until="domcontentloaded")
    auth_modal = page.locator("auth-modal")
    await expect(auth_modal).to_be_visible(timeout=30000)
    await expect(page.locator("cookie-consent-banner .panel")).to_be_hidden()
    await expect(
        auth_modal.locator(".provider-button:not(.provider-button--skeleton)").first
    ).to_be_visible(timeout=30000)
    await scenario.step(
        "Откройте страницу входа",
        page,
        screenshot_name="sign-in-modal",
        label_en="Open the sign-in page",
        details="Откройте страницу входа по ссылке вашей команды. В окне появятся доступные способы входа, например Яндекс и VK ID.",
        details_en="Open the sign-in link from your team. The dialog lists available sign-in options, such as Yandex and VK ID.",
        focus=auth_modal.locator(".provider-button:not(.provider-button--skeleton)").first,
    )
    await scenario.step(
        "Проверьте адрес сайта",
        page,
        label_en="Verify the website",
        screenshot_name="starting-screen",
        details="Перед входом сверьте адрес в браузере со ссылкой, которую получила ваша команда.",
        details_en="Before signing in, compare the address in your browser with the link your team received.",
        focus=None,
    )
    await scenario.step(
        "Найдите привычный способ входа",
        page,
        label_en="Find your sign-in option",
        screenshot_name="main-controls",
        details="Выберите тот же способ, которым пользовались при регистрации. Если его нет, обратитесь в поддержку. Вход через другой сервис может создать отдельный профиль.",
        details_en="Use the same method you chose when you registered. If it is missing, contact support. A different method may create a separate profile.",
        focus=None,
    )
    await scenario.step(
        "Выберите способ входа",
        page,
        screenshot_name="sign-in-providers",
        label_en="Pick a sign-in method",
        details="**Демонстрация результата.** Подтвердите вход в выбранном сервисе. Откроется консоль или страница выбора компании. Если вы перешли по приглашению, проверьте название компании и роль, затем примите приглашение.\n\n**Итог.** Если вход не удался — проверьте, что в выбранном сервисе вошли под нужной учётной записью, или напишите в поддержку (значок вопроса вверху окна).",
        details_en="**Result demonstration.** Confirm sign-in with your provider. The console or company selection page opens. If you followed an invitation, check the company name and role before accepting it.\n\n**Summary.** If sign-in fails, make sure you authorized with the right account in the chosen service, or contact support (the question icon at the top of the window).",
        focus=None,
    )


@pytest.mark.scenario(
    service="frontend",
    tag="general",
    timeout_seconds=180,
    doc_slug="join-company",
    title="Войти в компанию по приглашению",
    title_en="Join a company via an invite link",
    description=(
        "**Для чего:** Проверьте приглашение и убедитесь, что компания появилась в списке после "
        "принятия.\n\n"
        "**Какие проблемы решает:** не нужно знать адрес компании или просить доступ у "
        "администратора: ссылка сама показывает, куда вы приглашены и на какую роль.\n\n"
        "**Результат:** вы принимаете приглашение и компания появляется в вашем списке — можно "
        "переключиться и работать."
    ),
    description_en=(
        "**Purpose:** Review an invitation and check that the company appears after you accept.\n\n"
        "**Problems solved:** no separate registration needed — the invitation link leads through a "
        "clear acceptance screen; before joining you see which company invites you and who invited "
        "you.\n\n"
        "**Result:** the company appeared in your list — you are on the team."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_frontend_join_company(
    scenario: ScenarioRecorder,
    frontend_ui: AppUI,
    ui_page_anonymous: Page,
    ui_page_company2: Page,
    auth_token_system: str,
) -> None:
    async with httpx2.AsyncClient(
        base_url=frontend_ui.origin,
        cookies={"auth_token": auth_token_system},
        headers=ui_e2e_scope_headers(),
        timeout=60.0,
    ) as client:
        generated = await client.post("/frontend/api/invites/generate", json={"role": "viewer"})
    assert generated.status_code == 200, generated.text
    invite_url = generated.json()["invite_url"]
    short_code = invite_url.rstrip("/").split("/")[-1]
    join_url = f"{frontend_ui.origin}/join?c={short_code}"
    anon = ui_page_anonymous
    await _prepare_clean_page(anon)
    await anon.goto(join_url, wait_until="domcontentloaded")
    anon_join = anon.locator("join-page")
    await expect(anon_join).to_be_visible(timeout=30000)
    await expect(anon_join.locator(".invite-preview")).to_be_visible(timeout=30000)
    await expect(anon_join.locator(".provider-button").first).to_be_visible(timeout=30000)
    await dismiss_cookie_banner(anon)
    await scenario.step(
        "Откройте ссылку-приглашение",
        anon,
        screenshot_name="join-invite-preview",
        label_en="Open the invite link",
        details="В карточке видны компания, ваша роль и имя отправителя. Если требуется вход, выберите привычный способ из доступных под карточкой. После подтверждения вы вернётесь к приглашению.",
        details_en="The invitation shows the company, your role and who invited you. If you need to sign in, choose your usual method from the options below the card. You will return to the invitation after signing in.",
        focus=anon_join.locator(".provider-button").first,
    )
    member = ui_page_company2
    await _prepare_clean_page(member)
    await member.goto(join_url, wait_until="domcontentloaded")
    member_join = member.locator("join-page")
    await expect(member_join).to_be_visible(timeout=30000)
    await expect(member_join.locator(".logged-in platform-user-chip")).to_be_visible(timeout=30000)
    await expect(member_join.locator(".btn")).to_be_visible(timeout=30000)
    await dismiss_cookie_banner(member)
    await scenario.step(
        "Проверьте и примите приглашение",
        member,
        screenshot_name="join-accept-card",
        label_en="Review and accept the invite",
        details="Сверьте компанию, роль и учётную запись. Нажмите «Посмотреть условия». До подтверждения вы ещё не участник.",
        details_en="Check the company, role and account. Open the terms to review them before joining.",
        focus=member_join.locator(".btn"),
    )
    accept = member_join.locator("button.btn-primary")
    await accept.click()
    consent = member_join.locator(".agreement")
    await expect(consent).to_be_visible()
    await expect(accept).to_be_disabled()
    await consent.locator("summary").click()
    await expect(consent.locator(".agreement-text")).to_contain_text("Linnex")
    await consent.locator("summary").click()
    await consent.locator(".bool-row").click()
    await expect(accept).to_be_enabled()
    await expect(accept).to_be_in_viewport(ratio=1)
    await scenario.step(
        "Прочитайте правила участия",
        member,
        screenshot_name="join-agreement",
        label_en="Read the membership terms",
        details="Откройте и прочитайте условия. Если вам уже исполнилось 18 лет и вы согласны, подтвердите возраст и нажмите «Принять правила и войти». Вы принимаете правила от своего имени. Договор организации остаётся без изменений.",
        details_en="Read the terms. If you are 18 or older and agree, confirm your age and accept the rules to join. You accept them for yourself. The organisation’s contract stays unchanged.",
        focus=accept,
    )
    await accept.click()
    await member.wait_for_url("**/dashboard", wait_until="domcontentloaded", timeout=30_000)
    await expect(member.locator("platform-user button.user-button")).to_be_visible(timeout=30_000)
    await scenario.step(
        "Компания появилась в вашем списке",
        member,
        screenshot_name="join-accepted",
        label_en="The company is now in your list",
        details="**Демонстрация результата.** Приглашение принято — компания добавлена в ваш список. Переключиться на неё можно через страницу выбора компании или меню аккаунта.\n\n**Итог.** После принятия правил вы вошли в пространство команды. Отдельных паролей и заявок администратору не нужно.",
        details_en="**Result demonstration.** The invite is accepted — the company is added to your list. Switch to it via the company picker or the account menu.\n\n**Summary.** You enter the team workspace after accepting the rules. No separate passwords or admin requests needed.",
        focus=None,
    )


@pytest.mark.scenario(
    service="frontend",
    tag="general",
    timeout_seconds=180,
    doc_slug="company-settings",
    title="Настройки компании: имя, бюджет и подключения",
    title_en="Company settings: name, budget and connections",
    description=(
        "**Для чего:** Найдите настройки моделей и подключённых сервисов своей компании.\n\n"
        "**Какие проблемы решает:** владельцу и администратору не нужно искать параметры по разным "
        "разделам — профиль компании, AI-провайдеры и интеграции на одной странице.\n\n"
        "**Результат:** вы видите данные компании, понимаете, где менять название и месячный бюджет, "
        "и где подключать сервисы."
    ),
    description_en=(
        "**Purpose:** Locate your company’s model and integration settings.\n\n"
        "**Problems solved:** all settings are organized in tabs — no need to hunt across services; "
        "AI provider state is visible at once: what is connected and ready.\n\n"
        "**Result:** settings reviewed and understood, the company is ready to work."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_frontend_company_settings(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_system: Page
) -> None:
    page = await _open_console(frontend_ui, ui_page_system, "/settings")
    settings = page.locator("frontend-settings-page")
    await expect(settings).to_be_visible(timeout=30000)
    await expect(settings.locator(".info-grid")).to_be_visible(timeout=30000)
    await scenario.step(
        "Откройте «Настройки»",
        page,
        screenshot_name="settings-company-tab",
        label_en="Open Settings",
        details="Раздел «Настройки» в консоли компании. Первый экран — профиль: название, тариф, владелец и поле месячного бюджета — предел трат на платные функции. Вкладки сверху ведут к остальным разделам.",
        details_en="The Settings section of the company console. The first screen is the profile: name, plan, owner and the monthly budget field — the spending cap for paid features. The tabs above lead to the remaining sections.",
        focus=settings.locator(".info-grid"),
    )
    await scenario.step(
        "Проверьте выбранную компанию",
        page,
        label_en="Confirm the company",
        screenshot_name="starting-screen",
        details=(
            "Параметры действуют для всей компании. Если у вас несколько рабочих пространств, сверьте "
            "название перед изменениями."
        ),
        details_en=(
            "Settings apply across the company. Check its name before making changes if you work with "
            "several teams."
        ),
        focus=None,
    )
    await select_settings_section(settings, "AI-провайдеры")
    await expect(settings.locator(".capability-card").first).to_be_visible(timeout=30000)
    await scenario.step(
        "Посмотрите AI-провайдеров",
        page,
        screenshot_name="settings-ai-providers",
        label_en="Review AI providers",
        details="Вкладка «AI-провайдеры» показывает, какие умные функции включены: чат, поиск, распознавание речи. По умолчанию работают настройки платформы — менять их нужно только для своих ключей и моделей.",
        details_en="The AI providers tab shows which smart features are on: chat, search, speech recognition. Platform defaults work out of the box — change them only for your own keys and models.",
        focus=settings.locator(".capability-card").first,
    )
    await select_settings_section(settings, "Интеграции")
    await expect(settings.locator(".integration-card").first).to_be_visible(timeout=30000)
    await scenario.step(
        "Откройте вкладку «Интеграции»",
        page,
        screenshot_name="settings-integrations",
        label_en="Open the Integrations tab",
        details="**Демонстрация результата.** «Интеграции» — каталог подключений компании: почта, календарь, внешние сервисы. Кнопка «Подключить» ведёт в нужный раздел.\n\n**Итог.** Теперь вы знаете, где лежат настройки компании: профиль и бюджет — на первой вкладке, умные функции — в AI-провайдерах, подключения — в интеграциях.",
        details_en="**Result demonstration.** Integrations is the company's connections catalogue: mail, calendar, external services. The Connect button leads to the right section.\n\n**Summary.** Now you know where company settings live: profile and budget on the first tab, smart features in AI providers, connections in integrations.",
        focus=None,
    )


@pytest.mark.scenario(
    service="frontend",
    tag="general",
    timeout_seconds=180,
    doc_slug="support",
    title="Написать в поддержку",
    title_en="Contact support",
    description=(
        "**Для чего:** Напишите в Sync или подготовьте письмо без входа.\n\n"
        "**Какие проблемы решает:** Поддержка доступна, даже если вы не можете войти.\n\n"
        "**Результат:** Вы знаете, где продолжить переписку и как отправить письмо из своей почты."
    ),
    description_en=(
        "**Purpose:** Contact support in Sync or prepare an email without signing in.\n\n"
        "**Problems solved:** You can reach support even if you are locked out.\n\n"
        "**Result:** You know where to continue the conversation or send an email from your mail app."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_frontend_support_page(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_anonymous: Page
) -> None:
    page = ui_page_anonymous
    await _prepare_clean_page(page)
    _ = await page.goto(f"{frontend_ui.origin}/support", wait_until="domcontentloaded")
    support = page.locator("support-page")
    await expect(support).to_be_visible(timeout=30000)
    await expect(support.locator("platform-field").first).to_be_visible(timeout=30000)
    chat = support.locator("a.support-chat")
    await expect(chat).to_be_visible()
    await expect(chat).to_have_attribute("target", "_blank")
    await expect(chat).to_have_attribute("rel", "noopener noreferrer")
    await expect(support.locator('platform-button[icon="copy"] button')).to_have_count(2)
    await expect(support.locator(".open-draft button")).to_be_enabled()
    await expect(support.locator(".copy-draft button")).to_be_disabled()
    await expect(support.locator(".manual")).to_have_count(0)
    await dismiss_cookie_banner(page)
    await scenario.step(
        "Откройте страницу поддержки",
        page,
        screenshot_name="support-page",
        label_en="Open the support page",
        details="Страница поддержки доступна по прямой ссылке даже без входа в консоль. Вверху — почта команды, ниже — форма обращения.",
        details_en="The support page is reachable by a direct link even without signing in to the console. The team email is on top, the contact form below.",
        focus=support.locator("platform-field").first,
    )
    await scenario.step(
        "Назовите раздел с ошибкой",
        page,
        label_en="Identify the affected product",
        screenshot_name="starting-screen",
        details="Запишите, в каком продукте возникла проблема и какое действие её вызвало.",
        details_en="Note the product and the action that led to the problem.",
        focus=None,
    )
    await scenario.step(
        "Подготовьте пример",
        page,
        label_en="Prepare an example",
        screenshot_name="main-controls",
        details="Опишите, чего ожидали и что произошло. Уберите пароли и ключи доступа со снимков экрана.",
        details_en="Describe what you expected and what happened. Remove passwords and access keys from screenshots.",
        focus=None,
    )
    fields = support.locator("platform-field")
    await ui_set_platform_field(fields.nth(0), "anna@example.com")
    await ui_set_platform_field(fields.nth(1), "Не приходит письмо-приглашение")
    await ui_set_platform_field(
        fields.nth(2),
        "Добрый день! Пригласили нового сотрудника Анну, но письмо ей не пришло. Помогите, пожалуйста.",
    )
    await expect(support.locator(".copy-draft button")).to_be_enabled()
    await support.locator(".manual summary").click()
    preview = support.locator(".manual pre")
    await expect(preview).to_be_visible()
    for part in ("anna@example.com", "Не приходит письмо-приглашение", "Помогите, пожалуйста."):
        await expect(preview).to_contain_text(part)
    await scenario.step(
        "Заполните форму обращения",
        page,
        screenshot_name="support-form-filled",
        label_en="Fill in the contact form",
        details="**Демонстрация результата.** Введите адрес для ответа, тему и вопрос. Откройте черновик в почтовой программе или скопируйте текст в свою почту.\n\n**Итог.** Проверьте адрес и нажмите «Отправить» в почте. Ответ придёт туда же.",
        details_en="**Result demonstration.** Enter your reply address, subject and question. Open a draft in your email app or copy the text into webmail.\n\n**Summary.** Verify the address and send the email from your mail app. Check your inbox for the reply.",
        focus=None,
    )


@pytest.mark.asyncio
@pytest.mark.e2e
async def test_public_support_draft_recovery(frontend_ui: AppUI, ui_page_anonymous: Page) -> None:
    """Без обработчика mailto и при запрете записи в буфер черновик остаётся у гостя."""
    page = ui_page_anonymous
    await _prepare_clean_page(page)
    # Chromium предоставляет Clipboard API на localhost, даже без тестового TLS.
    origin = f"http://localhost:{frontend_ui.spec.port}"
    await page.context.clear_permissions()
    await page.context.grant_permissions([], origin=origin)
    _ = await page.goto(f"{origin}/en/support", wait_until="domcontentloaded")
    assert await page.evaluate("navigator.permissions.query({name:'clipboard-write'}).then(p => p.state)") == "denied"
    support = page.locator("support-page")
    fields = support.locator("platform-field")
    await expect(fields.first).to_be_visible(timeout=30000)
    await dismiss_cookie_banner(page)
    await expect(page.locator('link[rel="canonical"]')).to_have_attribute("href", re.compile(r"/en/support$"))
    await ui_set_platform_field(fields.nth(0), "reply@example.test")
    await ui_set_platform_field(fields.nth(1), "Вопрос & детали")
    await ui_set_platform_field(fields.nth(2), "Письмо не пришло")
    await support.locator(".open-draft button").click()
    status = support.locator(".marketing-form-status")
    await expect(status).to_have_text("If your mail app did not open, copy the draft or select the text manually.")
    copy = support.locator(".copy-draft button")
    await copy.click()
    await expect(page.locator("glass-toast").filter(has_text="Could not copy")).to_be_visible()
    await support.locator(".manual summary").click()
    preview = support.locator(".manual pre")
    await expect(preview).to_be_visible()
    prefix = "Вопрос & детали\n\nReply-To contact: reply@example.test\n\n"
    assert await preview.text_content() == prefix + "Письмо не пришло"
    await ui_set_platform_field(fields.nth(2), "Приглашение для Анны")
    await expect(status).to_be_empty()
    await page.context.clear_permissions()
    await page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=origin)
    await copy.click()
    await expect(page.locator("glass-toast").filter(has_text="Copied")).to_be_visible()
    assert await page.evaluate("navigator.clipboard.readText()") == prefix + "Приглашение для Анны"
    await expect(support.locator("a.support-chat")).to_be_visible()


@pytest.mark.scenario(
    service="frontend",
    tag="general",
    timeout_seconds=240,
    doc_slug="create-company",
    title="Создать пространство для себя или организации",
    title_en="Create a workspace for yourself or an organisation",
    description=(
        "**Для чего:** Создайте рабочее пространство и сохраните свою копию договора.\n\n"
        "**Какие проблемы решает:** Для личного пространства ИНН не нужен. Если вы представляете организацию, "
        "укажите её название, ИНН и основание, по которому вы действуете.\n\n"
        "**Результат:** В меню появится новое пространство, а в профиле останется принятая редакция договора."
    ),
    description_en=(
        "**Purpose:** Create a workspace and keep a copy of your agreement.\n\n"
        "**Problems solved:** Personal use requires no tax ID. For an organisation, enter its tax ID and "
        "registered name and indicate how you represent it.\n\n"
        "**Result:** Your workspace appears in the menu. Your profile keeps the exact agreement you accepted."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_frontend_create_company(
    scenario: ScenarioRecorder,
    frontend_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
) -> None:
    page = await _open_console(frontend_ui, ui_page_system)
    menu = await open_user_menu(page)
    await menu.locator("[data-menu-action='company-selector']").click()
    await expect(menu.locator(".company-create-item")).to_be_visible(timeout=30000)
    await scenario.step(
        "Откройте меню аккаунта и список компаний",
        page,
        screenshot_name="company-menu",
        label_en="Open the account menu and the company list",
        details="Нажмите на своё имя внизу слева, затем на строку с текущей компанией — откроется список ваших компаний и кнопка «Создать пространство».",
        details_en="Click your name at the bottom left, then the row with the current company — the list of your companies and the Create workspace button opens.",
        focus=menu.locator(".company-create-item"),
    )
    await menu.locator(".company-create-item").click()
    modal = page.locator("company-modal")
    await expect(modal).to_be_visible(timeout=30000)
    company_name = f"Северный Сад {unique_id[:6]}"
    await modal.locator("platform-field input").first.fill(company_name)
    slug_input = modal.locator("platform-field input").nth(1)
    await expect(slug_input).to_have_value(re.compile("[a-z0-9-]+"), timeout=30000)
    await expect(ui_form_submit(modal)).to_be_disabled()
    await modal.locator('[data-option="company"]').click()
    await expect(modal.locator("platform-field input").nth(2)).to_be_visible()
    await expect(ui_form_submit(modal)).to_be_disabled()
    await scenario.step(
        "Если договор заключает организация",
        page,
        screenshot_name="company-authority",
        label_en="If you represent an organisation",
        details=(
            "Проверьте название и адрес пространства. Выберите «Юридическое лицо», укажите, на каком основании "
            "вы действуете. Введите ИНН из 10 цифр и название организации по ЕГРЮЛ. Нажмите «Дальше» "
            "и переходите к условиям договора. Если вы действуете от своего имени, пропустите этот шаг."
        ),
        details_en=(
            "Check the workspace address. Select the organisation option, indicate your authority and "
            "enter its 10-digit tax ID and registered name. Continue to the terms. "
            "Skip this step if you are acting for yourself."
        ),
        focus=modal.locator(".choices").nth(1),
    )
    await modal.locator('[data-option="personal"]').click()
    await expect(modal.locator("platform-field input")).to_have_count(2)
    await expect(ui_form_submit(modal)).to_be_enabled()
    await scenario.step(
        "Если вы создаёте пространство для себя",
        page,
        screenshot_name="create-company-modal",
        label_en="If you are acting for yourself",
        details="Напишите название и проверьте предложенный адрес. Выберите, от чьего имени создаёте пространство. Для личного пространства выберите «Физическое лицо». Указывать ИНН не нужно. Нажмите «Дальше».",
        details_en="Enter a name and check the suggested address. Choose who the agreement is for. In this example you act for yourself. Continue to the terms.",
        focus=modal.locator('[data-option="personal"]'),
    )
    await ui_form_submit(modal).click()
    agreement = modal.locator(".agreement")
    await expect(agreement).to_be_visible()
    await expect(ui_form_submit(modal)).to_be_disabled()
    await agreement.locator("summary").click()
    await expect(agreement.locator(".agreement-text")).to_contain_text("Linnex")
    await agreement.locator(".bool-row").click()
    await expect(ui_form_submit(modal)).to_be_enabled()
    await scenario.step(
        "Проверьте условия и подтвердите возраст",
        page,
        screenshot_name="company-terms",
        label_en="Review the terms and confirm your age",
        details="Проверьте название пространства и заказчика. Откройте и прочитайте договор. Если вам исполнилось 18 лет, подтвердите возраст. Представителю организации нужно также подтвердить право заключать договор. Если вы согласны, нажмите «Принять условия и создать».",
        details_en="Check the workspace name and the customer. Read the agreement. Confirm that you are at least 18 and, for an organisation, that you can act on its behalf. If you agree, accept the terms and create the workspace.",
        focus=ui_form_submit(modal),
    )
    await ui_form_submit(modal).click()
    await expect(modal).not_to_be_visible(timeout=60000)
    await expect(page.locator("platform-user button.user-button")).to_be_visible(timeout=60000)
    menu = await open_user_menu(page)
    await menu.locator("[data-menu-action='company-selector']").click()
    await expect(menu.locator(".company-item").filter(has_text=company_name)).to_be_visible(
        timeout=30000
    )
    await scenario.step(
        "Проверьте новое пространство в списке",
        page,
        screenshot_name="company-created",
        label_en="Find the new workspace in the list",
        details="Найдите созданное пространство по названию. Из этого списка можно перейти в другую компанию.",
        details_en="Find the workspace by name. You can switch companies from this list.",
        focus=None,
    )
    profile = await open_profile(page, menu=menu)
    entry = await open_received_agreement(profile, company_name)
    download = entry.locator("button.save")
    await expect(download).to_be_visible()
    await download.scroll_into_view_if_needed()
    await scenario.step(
        "Найдите свою копию договора",
        page,
        screenshot_name="company-agreement",
        label_en="Find your agreement",
        details=(
            "**Демонстрация результата.** В профиле откройте «Мои документы и заказы». "
            "Выберите договор по названию пространства и проверьте дату принятия.\n\n"
            "**Итог.** Кнопка под текстом сохраняет договор и подтверждение в одном файле. "
            "Если условия изменятся, у вас останется принятая редакция."
        ),
        details_en=(
            "**Result demonstration.** Open My documents and orders in your profile. "
            "Find the agreement by workspace name and check when you accepted it.\n\n"
            "**Summary.** The button below the terms saves the agreement and receipt in one file. "
            "You keep the version you accepted even if the terms change."
        ),
        focus=download,
    )


@pytest.mark.scenario(
    service="frontend",
    tag="general",
    timeout_seconds=180,
    doc_slug="user-menu-preferences",
    title="Меню аккаунта: тема, язык и выход",
    title_en="Account menu: theme, language and sign-out",
    description=(
        "**Для чего:** Измените тему и язык интерфейса для своего аккаунта.\n\n"
        "**Какие проблемы решает:** не нужно искать настройки по разделам — тёмная тема и английский "
        "язык включаются в два клика.\n\n"
        "**Результат:** интерфейс выглядит и говорит так, как удобно вам."
    ),
    description_en=(
        "**Purpose:** Change the theme and language for your account.\n\n"
        "**Problems solved:** everything personal is collected in one menu — no need to hunt settings "
        "across services; theme and language apply instantly, no reload.\n\n"
        "**Result:** the interface looks and speaks the way you prefer."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_frontend_user_menu_preferences(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_system: Page
) -> None:
    page = await _open_console(frontend_ui, ui_page_system)
    menu = await open_user_menu(page)
    await expect(menu.locator("[data-menu-action='theme']")).to_be_visible(timeout=30000)
    await scenario.step(
        "Откройте меню аккаунта",
        page,
        screenshot_name="user-menu",
        label_en="Open the account menu",
        details="Нажмите на своё имя внизу слева: здесь профиль, список компаний, почта, календарь, документация, язык, тема и выход из аккаунта.",
        details_en="Click your name at the bottom left: profile, company list, mail, calendar, documentation, language, theme and sign-out live here.",
        focus=menu.locator("[data-menu-action='theme']"),
    )
    await scenario.step(
        "Найдите настройки оформления",
        page,
        label_en="Locate appearance settings",
        screenshot_name="starting-screen",
        details="Посмотрите, какая тема выбрана сейчас. Здесь же можно вернуть прежнее оформление.",
        details_en="Check which theme is active. You can return here to switch back.",
        focus=None,
    )
    await menu.locator("[data-menu-action='theme']").click()
    await expect(page.locator("html[data-theme='dark']")).to_be_attached(timeout=30000)
    await page.keyboard.press("Escape")
    await scenario.step(
        "Включите тёмную тему",
        page,
        screenshot_name="theme-dark",
        preserve_theme=True,
        label_en="Switch on the dark theme",
        details="Пункт «Тёмная тема» переключает оформление всей консоли — привычнее работать вечером. Повторный клик возвращает светлую.",
        details_en="The Dark theme item re-skins the whole console — easier on the eyes in the evening. Click again to go back to light.",
        focus=None,
    )
    menu = await open_user_menu(page)
    await menu.locator("[data-menu-action='theme']").click()
    await expect(page.locator("html[data-theme='light']")).to_be_attached(timeout=30000)
    await select_language(menu, "ru")
    await expect(
        page.locator("platform-user [data-menu-action='documentation'] .menu-item-label")
    ).to_have_text("Документация", timeout=30000)
    await scenario.step(
        "Переключите язык интерфейса",
        page,
        screenshot_name="language-switch",
        label_en="Switch the interface language",
        details=(
            "**Демонстрация результата.** Кнопки en|ru в строке «Language» переводят меню и интерфейс — "
            "на кадре меню уже по-русски. Язык запоминается: при следующем входе консоль уже на нём.\n\n"
            "**Итог.** Тема и язык — личные настройки: на других сотрудников они не влияют."
        ),
        details_en=(
            "**Result demonstration.** The en|ru buttons in the Language row translate the menu and the "
            "interface — the shot shows the menu in Russian. The choice is remembered: the console opens "
            "in it next time.\n\n"
            "**Summary.** Theme and language are personal: they do not affect your colleagues."
        ),
        focus=None,
    )
    await select_language(menu, "en")
    await expect(
        page.locator("platform-user [data-menu-action='documentation'] .menu-item-label")
    ).to_have_text("Documentation", timeout=30000)


@pytest.mark.scenario(
    service="frontend",
    tag="general",
    timeout_seconds=240,
    doc_slug="services-hub",
    title="Каталог сервисов: открыть другой продукт",
    title_en="Services hub: open another product",
    description=(
        "**Для чего:** Найдите нужный продукт в каталоге сервисов и откройте его.\n\n"
        "**Какие проблемы решает:** не нужно помнить адреса и выходить в меню браузера — все продукты "
        "собраны в одной сетке со статусами.\n\n"
        "**Результат:** вы внутри нужного продукта и понимаете, как туда попадать снова."
    ),
    description_en=(
        "**Purpose:** Find a product in the service catalog and open it.\n\n"
        "**Problems solved:** no need to remember addresses — all products are shown as a showcase "
        "with icons and names; jumping to the needed service takes one click.\n\n"
        "**Result:** you can open any platform service from the catalog."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_frontend_services_hub(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_system: Page
) -> None:
    page = await _open_console(frontend_ui, ui_page_system)
    menu = await open_user_menu(page)
    await menu.locator("[data-menu-action='apps']").click()
    services_modal = page.locator("platform-services-modal")
    await expect(services_modal).to_be_visible(timeout=30000)
    tasks_tile = services_modal.locator("[data-service-id='worktracker']")
    await expect(tasks_tile).to_be_visible(timeout=30000)
    await scenario.step(
        "Откройте каталог сервисов",
        page,
        screenshot_name="services-hub",
        label_en="Open the services hub",
        details="Кнопка с логотипом вверху боковой панели (или пункт Apps в меню аккаунта) открывает сетку всех продуктов платформы с их статусами.",
        details_en="The logo button at the top of the sidebar (or the Apps item in the account menu) opens a grid of every platform product with its status.",
        focus=tasks_tile,
    )
    await scenario.step(
        "Определите задачу",
        page,
        label_en="Choose a task",
        screenshot_name="starting-screen",
        details="Для работы с файлами выберите «Документы», для инструкций и заметок команды — Wiki.",
        details_en="Use Documents to work on files or Wiki to write team guides and notes.",
        focus=None,
    )
    await scenario.step(
        "Найдите карточку продукта",
        page,
        label_en="Find the product card",
        screenshot_name="main-controls",
        details="Сверьте название на карточке с сервисом, в который хотите перейти.",
        details_en="Match the card title to the service you want to open.",
        focus=None,
    )
    await page.context.route(
        re.compile("://[^/]+:8021/"),
        lambda route: route.fulfill(
            status=302, headers={"location": route.request.url.replace(":8021", ":9021")}
        ),
    )
    async with page.expect_popup() as popup_info:
        await tasks_tile.click()
    popup = await popup_info.value
    await expect(popup.locator("worktracker-app")).to_be_visible(timeout=60000)
    await expect(services_modal).not_to_be_visible(timeout=30000)
    await scenario.step(
        "Откройте продукт из каталога",
        popup,
        screenshot_name="service-opened",
        label_en="Open a product from the hub",
        details="**Демонстрация результата.** Плитка «Tasks» открыла приложение задач — так же запускаются Flows, Документы, Чат и остальные продукты.\n\n**Итог.** Вход в каждый продукт — из каталога сервисов или из дашборда.",
        details_en="**Result demonstration.** The Tasks tile opened the tasks app — Flows, Documents, Chat and the rest launch the same way.\n\n**Summary.** Every product opens from the services hub or the dashboard.",
        focus=None,
    )


@pytest.mark.scenario(
    service="frontend",
    tag="general",
    timeout_seconds=180,
    doc_slug="public-pages",
    title="Публичные страницы: продукты, блог, о компании",
    title_en="Public pages: products, blog, about",
    description=(
        "**Для чего:** Найдите описание продукта, статьи и документы на сайте платформы.\n\n"
        "**Какие проблемы решает:** можно спокойно изучить платформу до регистрации и поделиться "
        "ссылкой с коллегой.\n\n"
        "**Результат:** вы знаете, что смотреть на публичном сайте и где лежат условия и политики."
    ),
    description_en=(
        "**Purpose:** Find product information, articles and documents on the public site.\n\n"
        "**Problems solved:** you can explore platform capabilities before registration; the blog "
        "tells about new features and work practices.\n\n"
        "**Result:** you know where to read about the platform's products and news."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_frontend_public_pages(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_anonymous: Page
) -> None:
    page = ui_page_anonymous
    await _prepare_clean_page(page)
    _ = await page.goto(f"{frontend_ui.origin}/products/agents", wait_until="domcontentloaded")
    product_page = page.locator("product-agents-page")
    await expect(product_page).to_be_visible(timeout=30000)
    await dismiss_cookie_banner(page)
    await scenario.step(
        "Откройте страницу продукта",
        page,
        screenshot_name="product-page",
        label_en="Open a product page",
        details="Раздел «Продукты» в шапке сайта рассказывает о каждом продукте платформы: агенты, задачи, документы, NetWorkle, магазин и другие — всё без входа.",
        details_en="The Products section in the site header describes every platform product: agents, tasks, documents, NetWorkle, shop and more — all without signing in.",
        focus=product_page,
    )
    await scenario.step(
        "Посмотрите примеры работы",
        page,
        label_en="Review product examples",
        screenshot_name="starting-screen",
        details="Сравните описание продукта со снимками экрана. Найдите функцию, которая нужна вашей команде.",
        details_en="Compare the description with the screenshots and look for a feature your team needs.",
        focus=None,
    )
    _ = await page.goto(f"{frontend_ui.origin}/blog", wait_until="domcontentloaded")
    await expect(page.locator("blog-list-page")).to_be_visible(timeout=30000)
    await scenario.step(
        "Загляните в блог",
        page,
        screenshot_name="blog-page",
        label_en="Look into the blog",
        details="Блог публикует новости платформы и разборы сценариев использования — удобно следить за обновлениями.",
        details_en="The blog posts platform news and usage walkthroughs — a handy way to track updates.",
        focus=page.locator("blog-list-page"),
    )
    _ = await page.goto(f"{frontend_ui.origin}/about", wait_until="domcontentloaded")
    await expect(page.locator("about-page")).to_be_visible(timeout=30000)
    await scenario.step(
        "Откройте «О компании» и документы",
        page,
        screenshot_name="about-page",
        label_en="Open About and the legal pages",
        details="**Демонстрация результата.** На «О компании» — контакты и описание платформы; в футере — условия использования, политика конфиденциальности и роадмап.\n\n**Итог.** Всё публичное доступно без входа; после регистрации эти страницы остаются по тем же адресам.",
        details_en="**Result demonstration.** About holds contacts and the platform description; the footer links terms, privacy policy and the roadmap.\n\n**Summary.** Everything public works without signing in; after registering the same URLs stay available.",
        focus=None,
    )
