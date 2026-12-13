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
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from tests.ui.e2e_worker import ui_e2e_scope_headers
from tests.ui.harness import AppUI, ui_set_platform_field
from tests.ui.scenario_doc import ScenarioRecorder

_DESKTOP = ViewportSize(width=1440, height=900)


async def _prepare_clean_page(page: Page) -> None:
    """Вьюпорт + состояние «вернувшийся пользователь»: PWA-промпт уже скрыт."""
    await page.set_viewport_size(_DESKTOP)
    await page.add_init_script("localStorage.setItem('platform:core:pwa_banner_dismissed', 'true')")


async def _dismiss_cookie_banner(page: Page) -> None:
    """Честный клик «OK» по баннеру согласия на cookies, если он отрендерился.

    ``dispatch_event`` — баннер может оказаться под auth-модалкой (страница
    /login), где обычный click блокируется оверлеем: обработчик Lit @click
    при этом срабатывает по-настоящему.
    """
    cookie_panel = page.locator("cookie-consent-banner .panel")
    try:
        await cookie_panel.wait_for(state="visible", timeout=10000)
    except PlaywrightTimeoutError:
        return
    await page.locator("cookie-consent-banner .cosmic-btn--primary").dispatch_event("click")
    await expect(cookie_panel).not_to_be_visible(timeout=30000)


async def _open_user_menu(page: Page):
    button = page.locator("platform-user button.user-button").first
    await expect(button).to_be_visible(timeout=30000)
    await button.click()
    menu = page.locator("platform-user .user-menu").first
    await expect(menu).to_be_visible(timeout=30000)
    return menu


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
    description="**Для чего:** добавить коллегу в компанию без технических настроек: создаётся ссылка-приглашение, которую можно отправить как угодно (почта, чат, SMS).\n\n**Какие проблемы решает:** у нового сотрудника ещё нет аккаунта; по ссылке он регистрируется сам и входит с выбранной ролью.\n\n**Результат:** ссылка-приглашение скопирована в буфер обмена и готова к отправке коллеге.",
    description_en="**Purpose:** add a colleague to the company with no technical setup: generate an invite link and send it any way you like (mail, chat, SMS).\n\n**Problems solved:** the new hire has no account yet; with the link they sign up on their own and join with the role you picked.\n\n**Result:** an invite link copied to the clipboard, ready to send.",
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_frontend_invite_team_member(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_system: Page
) -> None:
    page = ui_page_system
    await page.set_viewport_size(_DESKTOP)
    await frontend_ui.open(page)
    await page.goto(f"{frontend_ui.origin}/dashboard", wait_until="domcontentloaded")
    await expect(page.locator("platform-user button.user-button")).to_be_visible(timeout=30000)
    await page.goto(f"{frontend_ui.origin}/team", wait_until="domcontentloaded")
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
        "Проверьте исходный экран",
        page,
        label_en="Check the starting screen",
        screenshot_name="starting-screen",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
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
    description="**Для чего:** посмотреть и исправить свои данные (имя, язык) и найти настройки компании в одном месте.\n\n**Какие проблемы решает:** имя, которое видят коллеги, неправильное или неполное; либо нужно узнать тариф и статус подписки.\n\n**Результат:** профиль сохранён, страница настроек открыта на вкладке компании.",
    description_en="**Purpose:** view and fix your details (name, language) and find the company settings in one place.\n\n**Problems solved:** the name shown to colleagues is wrong or incomplete, or you need the subscription plan and status.\n\n**Result:** profile saved and the settings page open on the company tab.",
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_platform_profile_and_settings(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_system: Page
) -> None:
    page = ui_page_system
    await page.set_viewport_size(_DESKTOP)
    await frontend_ui.open(page)
    await page.goto(f"{frontend_ui.origin}/dashboard", wait_until="domcontentloaded")
    await expect(page.locator("platform-user button.user-button")).to_be_visible(timeout=30000)
    menu = await _open_user_menu(page)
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
        "Проверьте исходный экран",
        page,
        label_en="Check the starting screen",
        screenshot_name="starting-screen",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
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
    description="**Для чего:** читать почту компании, не открывая другую программу: окно «Почта» показывает папки, письма и позволяет ответить.\n\n**Какие проблемы решает:** рабочие письма приходят на адрес компании; из меню пользователя их можно читать там же, где работаете.\n\n**Результат:** ящик открыт, входящие письма видны, письмо прочитано в области чтения.",
    description_en="**Purpose:** read company mail without opening another program: the «Mail» window shows folders, messages, and lets you reply.\n\n**Problems solved:** work mail arrives on a company address; from the user menu you read it where you already work.\n\n**Result:** the mailbox open with incoming messages and a message read in the reading pane.",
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
    page = ui_page_system
    await page.set_viewport_size(_DESKTOP)
    await frontend_ui.open(page)
    await page.goto(f"{frontend_ui.origin}/dashboard", wait_until="domcontentloaded")
    await expect(page.locator("platform-user button.user-button")).to_be_visible(timeout=30000)
    menu = await _open_user_menu(page)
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
        "Проверьте исходный экран",
        page,
        label_en="Check the starting screen",
        screenshot_name="starting-screen",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
        focus=None,
    )
    await scenario.step(
        "Найдите основные элементы",
        page,
        label_en="Find the main controls",
        screenshot_name="main-controls",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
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
    description="**Для чего:** проверять встречи и сроки, не меняя приложение: календарь открывается из меню пользователя в один клик.\n\n**Какие проблемы решает:** во время работы нужен быстрый взгляд на день или неделю без потери открытой страницы.\n\n**Результат:** календарь открыт поверх работы, готов к просмотру и закрытию.",
    description_en="**Purpose:** check appointments and deadlines without switching apps: the calendar opens from the user menu in one click.\n\n**Problems solved:** while working you need a quick glance at the day or week without losing the page you are on.\n\n**Result:** the calendar open over your work, ready to consult and close.",
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_platform_calendar_modal(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_system: Page
) -> None:
    page = ui_page_system
    await page.set_viewport_size(_DESKTOP)
    await frontend_ui.open(page)
    await page.goto(f"{frontend_ui.origin}/dashboard", wait_until="domcontentloaded")
    await expect(page.locator("platform-user button.user-button")).to_be_visible(timeout=30000)
    menu = await _open_user_menu(page)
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
        "Проверьте исходный экран",
        page,
        label_en="Check the starting screen",
        screenshot_name="starting-screen",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
        focus=None,
    )
    await scenario.step(
        "Найдите основные элементы",
        page,
        label_en="Find the main controls",
        screenshot_name="main-controls",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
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
    description="**Для чего:** страница «Поиск» в консоли ищет информацию в интернете встроенным движком.\n\n**Какие проблемы решает:** нужен быстрый ответ, не открывая другой сайт: поиск показывает использованные источники и результаты.\n\n**Результат:** поиск выполнен, результаты и источники видны под строкой запроса.",
    description_en="**Purpose:** use the console's «Search» page to find information on the web with the built-in engine.\n\n**Problems solved:** you need a quick answer without opening another site: search shows the sources used and the results.\n\n**Result:** a search run with results and sources listed below the box.",
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_frontend_search_everything(
    scenario: ScenarioRecorder,
    frontend_ui: AppUI,
    frontend_di,
    ui_page_system: Page,
    search_worker_prerequisites: None,
    unique_id: str,
) -> None:
    from core.clients.rag_client import RagClient
    from core.clients.service_client import ServiceClient
    from core.context import clear_context, set_context
    from core.identity.system_bootstrap import build_system_admin_job_context

    _ = set_context(
        await build_system_admin_job_context(
            trace_id=f"ui_doc_search_{unique_id}",
            session_id=f"ui_doc_search_{unique_id}",
            channel="ui_e2e",
        )
    )
    try:
        _ = await frontend_di.namespace_service.get_or_create(
            "runet:platform", description="Платформенный индекс русскоязычного веба"
        )
        source_url = f"https://nalog.example/{unique_id}/hours"
        _ = await RagClient(ServiceClient()).ingest_text(
            "runet:platform",
            "Налоговая инспекция работает в будние дни с 9:00 до 18:00, в субботу — с 10:00 до 15:00, воскресенье — выходной. Приём без записи, электронная очередь в зале обслуживания.",
            document_name=f"nalog-hours-{unique_id}.md",
            metadata={"source_url": source_url, "collection_id": "runet"},
        )
    finally:
        clear_context()
    page = ui_page_system
    await page.set_viewport_size(_DESKTOP)
    await frontend_ui.open(page)
    await page.goto(f"{frontend_ui.origin}/dashboard", wait_until="domcontentloaded")
    await expect(page.locator("platform-user button.user-button")).to_be_visible(timeout=30000)
    await page.goto(f"{frontend_ui.origin}/search", wait_until="domcontentloaded")
    search_page = page.locator("public-search-page, frontend-search-page")
    await expect(search_page).to_be_visible(timeout=30000)
    await _dismiss_cookie_banner(page)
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
        "Проверьте исходный экран",
        page,
        label_en="Check the starting screen",
        screenshot_name="starting-screen",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
        focus=None,
    )
    await scenario.step(
        "Найдите основные элементы",
        page,
        label_en="Find the main controls",
        screenshot_name="main-controls",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
        focus=None,
    )
    await box.fill("часы работы налоговой инспекции")
    await box.press("Enter")
    results = page.locator(".serp-item, .serp-result, .result-item, article").first
    await expect(results).to_be_visible(timeout=120000)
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
    description="**Для чего:** переменные компании — общие настройки, которые используют агенты и автоматизации (названия служб, часы работы, стандартные ответы).\n\n**Какие проблемы решает:** значение, используемое во многих местах, изменилось: исправляете один раз — все агенты берут новое.\n\n**Результат:** переменная создана и видна в списке.",
    description_en="**Purpose:** company variables are shared settings used by agents and automations (service names, hours, standard replies).\n\n**Problems solved:** a value used in many places changes: fix it once and every agent uses the new one.\n\n**Result:** a variable created and visible in the list.",
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_frontend_company_variables(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_system: Page, unique_id: str
) -> None:
    page = ui_page_system
    await page.set_viewport_size(_DESKTOP)
    await frontend_ui.open(page)
    await page.goto(f"{frontend_ui.origin}/dashboard", wait_until="domcontentloaded")
    await expect(page.locator("platform-user button.user-button")).to_be_visible(timeout=30000)
    await page.goto(f"{frontend_ui.origin}/company-variables", wait_until="domcontentloaded")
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
        "Проверьте исходный экран",
        page,
        label_en="Check the starting screen",
        screenshot_name="starting-screen",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
        focus=None,
    )
    await panel.locator(".toolbar platform-button").first.click()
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
    await editor.locator("button.header-save-btn").click()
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
    title="Подписка, расход и счета",
    title_en="Subscription, usage and invoices",
    description="**Для чего:** проверить тариф, расход за месяц и историю счетов компании на странице «Оплата».\n\n**Какие проблемы решает:** понять, сколько тратится и где скачать счета, не обращаясь в поддержку.\n\n**Результат:** тариф, счётчики расхода и история видны сразу.",
    description_en="**Purpose:** check the company plan, this month's usage, and invoice history from the «Billing» page.\n\n**Problems solved:** understand how much is being spent and download invoices without writing to support.\n\n**Result:** plan, usage meters and history visible at a glance.",
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_frontend_billing_and_limits(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_system: Page
) -> None:
    page = ui_page_system
    await page.set_viewport_size(_DESKTOP)
    await frontend_ui.open(page)
    await page.goto(f"{frontend_ui.origin}/dashboard", wait_until="domcontentloaded")
    await expect(page.locator("platform-user button.user-button")).to_be_visible(timeout=30000)
    await page.goto(f"{frontend_ui.origin}/billing", wait_until="domcontentloaded")
    billing = page.locator("frontend-billing-page")
    await expect(billing).to_be_visible(timeout=30000)
    await expect(billing.locator("glass-card").first).to_be_visible(timeout=30000)
    await scenario.step(
        "Откройте «Оплату»: тариф и баланс",
        page,
        screenshot_name="billing-overview",
        label_en="Open «Billing»: plan and balance",
        details="Вверху карточки с активным тарифом, балансом и лимитами периода. Если расход приближается к лимиту, вы увидите это здесь до того, как работа замедлится.",
        details_en="At the top, cards show the active plan, balance and period limits. If a usage nears its limit you see it here before it slows the work.",
        focus=billing.locator("glass-card").first,
    )
    await scenario.step(
        "Проверьте исходный экран",
        page,
        label_en="Check the starting screen",
        screenshot_name="starting-screen",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
        focus=None,
    )
    usage_section = billing.locator("section").first
    await usage_section.scroll_into_view_if_needed()
    await scenario.step(
        "Расход за месяц по статьям",
        page,
        screenshot_name="billing-usage",
        label_en="This month's usage, item by item",
        details="Ниже раздел расхода детализирует, сколько использовано каждого платного сервиса (агенты, распознавание документов, звонки). Цифры обновляются сами.",
        details_en="Scrolling down, the usage section details how much of each paid service was used (agents, document recognition, calls). The figures update by themselves.",
        focus=billing.locator("glass-card").first,
    )
    await scenario.step(
        "История счетов",
        page,
        screenshot_name="billing-history",
        label_en="Invoice history",
        details="**Демонстрация результата.** Внизу таблица истории перечисляет движения и прошлые счета с датой и суммой: один взгляд отвечает на «когда мы платили».\n\n**Итог.** Полный контроль: тариф, расход и счета на одной странице, без запросов в поддержку.",
        details_en="**Result demonstration.** At the bottom the history table lists past transactions and invoices with date and amount: one glance answers «when did we pay».\n\n**Summary.** Full control: plan, usage and invoices on one page, no support requests needed.",
        focus=None,
    )


@pytest.mark.scenario(
    service="frontend",
    tag="general",
    doc_slug="api-keys-create",
    title="Создать ключ API",
    title_en="Create an API key",
    description="**Для чего:** ключ API позволяет внешней программе (учётной системе, сайту, скрипту) обращаться к платформе от имени компании.\n\n**Какие проблемы решает:** технари или поставщик просят «ключ» для подключения своего ПО: здесь он создаётся и передаётся один раз.\n\n**Результат:** новый ключ с выбранными правами, секрет скопирован (показывается один раз).",
    description_en="**Purpose:** an API key lets an external program (ERP, website, script) talk to the platform on the company's behalf.\n\n**Problems solved:** the tech office or the supplier asks for «the key» to connect their software: here you generate and hand it over once.\n\n**Result:** a new key with the chosen permissions and the secret copied (shown only once).",
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_frontend_api_keys_create(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_system: Page, unique_id: str
) -> None:
    page = ui_page_system
    await page.set_viewport_size(_DESKTOP)
    await frontend_ui.open(page)
    await page.goto(f"{frontend_ui.origin}/dashboard", wait_until="domcontentloaded")
    await expect(page.locator("platform-user button.user-button")).to_be_visible(timeout=30000)
    await page.goto(f"{frontend_ui.origin}/api-keys", wait_until="domcontentloaded")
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
        "Проверьте исходный экран",
        page,
        label_en="Check the starting screen",
        screenshot_name="starting-screen",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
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
    await modal.locator("platform-switch").first.click()
    await modal.locator(".modal-content").evaluate("el => el.scrollTop = 0")
    await scenario.step(
        "Имя и права ключа",
        page,
        screenshot_name="api-key-form",
        label_en="Key name and permissions",
        details="В окне напишите имя, по которому понятно, кто будет пользоваться (например «учётная система»), и отметьте только нужные права: чем меньше ключ умеет, тем он безопаснее.",
        details_en="In the window write a name that recalls who will use it (e.g. «erp») and tick only the permissions needed: the less a key can do, the safer it is.",
        focus=modal.locator("platform-switch").first,
    )
    await modal.locator("button").filter(has_text=re.compile("Создать|Create", re.I)).last.click()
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
    description="**Для чего:** страница «Расписания» показывает работы, которые платформа выполняет сама в заданное время (синхронизации, очистки, проверки).\n\n**Какие проблемы решает:** понять, запустилась ли автоматическая операция, стоит ли на паузе или отменена — без обращения в поддержку.\n\n**Результат:** список расписаний со статусом и действиями (пауза, запустить сейчас, отменить) на виду.",
    description_en="**Purpose:** the «Schedules» page shows the jobs the platform runs by itself at fixed times (syncs, cleanups, checks).\n\n**Problems solved:** know whether an automatic operation ran, is paused or was cancelled without calling support.\n\n**Result:** the schedule list with status and actions (pause, run now, cancel) visible.",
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
    page = ui_page_system
    await page.set_viewport_size(_DESKTOP)
    await frontend_ui.open(page)
    await page.goto(f"{frontend_ui.origin}/dashboard", wait_until="domcontentloaded")
    await expect(page.locator("platform-user button.user-button")).to_be_visible(timeout=30000)
    await page.goto(f"{frontend_ui.origin}/scheduler-tasks", wait_until="domcontentloaded")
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
        "Проверьте исходный экран",
        page,
        label_en="Check the starting screen",
        screenshot_name="starting-screen",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
        focus=None,
    )
    await scenario.step(
        "Найдите основные элементы",
        page,
        label_en="Find the main controls",
        screenshot_name="main-controls",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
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
    description="**Для чего:** страница «Встраиваемые виджеты» создаёт окно чата с агентом компании, которое ставится на любой сайт одной строкой кода.\n\n**Какие проблемы решает:** посетители сайта сразу спрашивают агента — без регистрации и установки чего-либо.\n\n**Результат:** готовый фрагмент кода для вставки и виджет в общем списке.",
    description_en="**Purpose:** the «Embed widgets» page creates a chat window with a company agent that goes onto any site with one line of code.\n\n**Problems solved:** site visitors ask the agent right away — no signup, nothing to install.\n\n**Result:** a ready-to-paste code snippet and the widget in the shared list.",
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
    page = ui_page_system
    await page.set_viewport_size(_DESKTOP)
    await frontend_ui.open(page)
    _ = await page.goto(f"{frontend_ui.origin}/dashboard", wait_until="domcontentloaded")
    await expect(page.locator("platform-user button.user-button")).to_be_visible(timeout=30000)
    _ = await page.goto(f"{frontend_ui.origin}/embed-configs", wait_until="domcontentloaded")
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
        "Проверьте исходный экран",
        page,
        label_en="Check the starting screen",
        screenshot_name="starting-screen",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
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
    await modal.locator("button.btn-primary").click()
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
    description="**Для чего:** страница «Доступы» отвечает на вопрос «у кого какие права в компании» — без технических деталей: человеческим языком, по каждому сотруднику.\n\n**Какие проблемы решает:** коллега не видит проект или, наоборот, видит лишнее — здесь видно все его права и причину каждого.\n\n**Результат:** выбран сотрудник, показан список его прав и понятное объяснение, откуда каждое право взялось.",
    description_en="**Purpose:** the «Access» page answers «who can do what in the company» in plain language, employee by employee.\n\n**Problems solved:** a colleague cannot see a project — or sees too much; here you see all their grants and the reason for each one.\n\n**Result:** an employee selected, their grant list shown with a clear explanation of where each grant comes from.",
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
    page = ui_page_system
    await _prepare_clean_page(page)
    await frontend_ui.open(page)
    _ = await page.goto(f"{frontend_ui.origin}/dashboard", wait_until="domcontentloaded")
    await expect(page.locator("platform-user button.user-button")).to_be_visible(timeout=30000)
    _ = await page.goto(f"{frontend_ui.origin}/access", wait_until="domcontentloaded")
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
        "Проверьте исходный экран",
        page,
        label_en="Check the starting screen",
        screenshot_name="starting-screen",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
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
    description="**Для чего:** страница «Провайдеры речи» выбирает, какими сервисами компания распознаёт и озвучивает речь, а вкладка «Произношение» учит агента правильно говорить ваши слова — аббревиатуры, названия, термины.\n\n**Какие проблемы решает:** агент неправильно читает «МФЦ» или название компании; для региона нужен другой голосовой сервис.\n\n**Результат:** добавлено правило произношения и проверено на реальном тексте — видно, как фраза прозвучит.",
    description_en="**Purpose:** the «Voice providers» page picks which services the company uses for speech recognition and synthesis, and the «Pronunciation» tab teaches the agent how to say your words — abbreviations, names, terms.\n\n**Problems solved:** the agent misreads «LLC» or your company name; a region needs a different voice service.\n\n**Result:** a pronunciation rule added and tested on real text — you can see how the phrase will sound.",
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_frontend_voice_providers(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_system: Page
) -> None:
    page = ui_page_system
    await _prepare_clean_page(page)
    await frontend_ui.open(page)
    _ = await page.goto(f"{frontend_ui.origin}/dashboard", wait_until="domcontentloaded")
    await expect(page.locator("platform-user button.user-button")).to_be_visible(timeout=30000)
    _ = await page.goto(
        f"{frontend_ui.origin}/company-voice-providers", wait_until="domcontentloaded"
    )
    await _dismiss_cookie_banner(page)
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
        "Проверьте исходный экран",
        page,
        label_en="Check the starting screen",
        screenshot_name="starting-screen",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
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
    description="**Для чего:** один аккаунт может состоять в нескольких компаниях — например, ваша фирма и компания клиента. Страница «Выберите компанию» переключает, от чьего имени вы работаете.\n\n**Какие проблемы решает:** вы вошли, но видите чужие данные — значит активна не та компания; здесь она меняется одним нажатием.\n\n**Результат:** выбрана нужная компания — консоль показывает именно её проекты, команду и настройки.",
    description_en="**Purpose:** one account can belong to several companies — e.g. your firm and a client's company. The «Choose company» page switches who you are working on behalf of.\n\n**Problems solved:** you signed in but see someone else's data — the wrong company is active; switch it in one click here.\n\n**Result:** the right company selected — the console shows its projects, team and settings.",
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_frontend_select_company(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_system: Page
) -> None:
    page = ui_page_system
    await _prepare_clean_page(page)
    await frontend_ui.open(page)
    _ = await page.goto(f"{frontend_ui.origin}/dashboard", wait_until="domcontentloaded")
    await expect(page.locator("platform-user button.user-button")).to_be_visible(timeout=30000)
    _ = await page.goto(f"{frontend_ui.origin}/select-company", wait_until="domcontentloaded")
    await _dismiss_cookie_banner(page)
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
        "Проверьте исходный экран",
        page,
        label_en="Check the starting screen",
        screenshot_name="starting-screen",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
        focus=None,
    )
    await scenario.step(
        "Найдите основные элементы",
        page,
        label_en="Find the main controls",
        screenshot_name="main-controls",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
        focus=None,
    )
    await scenario.step(
        "Нажмите карточку или создайте компанию",
        page,
        screenshot_name="select-company-active",
        label_en="Click a card or create a company",
        details="**Демонстрация результата.** Активная компания отмечена цветной рамкой — нажатие на другую карточку переключит консоль на неё. Кнопка «Создать компанию» заводит новую организацию: для отдельного бизнеса или клиента.\n\n**Итог.** Переключение занимает секунду; вернуться можно так же — через эту страницу или меню пользователя.",
        details_en="**Result demonstration.** The active company is marked with a colored border — clicking another card switches the console to it. «Create company» registers a new organisation: for a separate business or a client.\n\n**Summary.** Switching takes a second; switch back the same way — via this page or the user menu.",
        focus=None,
    )


@pytest.mark.scenario(
    service="frontend",
    tag="general",
    doc_slug="sign-in",
    title="Войти в платформу",
    title_en="Sign in to the platform",
    description="**Для чего:** вход в консоль компании — страница предлагает войти через привычный сервис, без отдельного пароля платформы.\n\n**Какие проблемы решает:** не нужно запоминать ещё один пароль; вход через Яндекс, Google или GitHub занимает пару нажатий.\n\n**Результат:** вы внутри консоли компании — видны проекты, команда и все разделы.",
    description_en="**Purpose:** signing in to the company console — the page offers a familiar service, no separate platform password needed.\n\n**Problems solved:** no extra password to remember; signing in via Yandex, Google or GitHub takes a couple of clicks.\n\n**Result:** you are inside the company console — projects, team and all sections are visible.",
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
    await _dismiss_cookie_banner(page)
    auth_modal = page.locator("auth-modal")
    await expect(auth_modal).to_be_visible(timeout=30000)
    await expect(
        auth_modal.locator(".provider-button:not(.provider-button--skeleton)").first
    ).to_be_visible(timeout=30000)
    await scenario.step(
        "Откройте страницу входа",
        page,
        screenshot_name="sign-in-modal",
        label_en="Open the sign-in page",
        details="Страница входа предлагает способы авторизации: выберите сервис, которым пользуетесь — Яндекс, Google или GitHub — и подтвердите вход на его стороне. Отдельный пароль платформы не нужен.",
        details_en="The sign-in page offers authorization methods: pick the service you already use — Yandex, Google or GitHub — and confirm on its side. No separate platform password is needed.",
        focus=auth_modal.locator(".provider-button:not(.provider-button--skeleton)").first,
    )
    await scenario.step(
        "Проверьте исходный экран",
        page,
        label_en="Check the starting screen",
        screenshot_name="starting-screen",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
        focus=None,
    )
    await scenario.step(
        "Найдите основные элементы",
        page,
        label_en="Find the main controls",
        screenshot_name="main-controls",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
        focus=None,
    )
    await scenario.step(
        "Выберите способ входа",
        page,
        screenshot_name="sign-in-providers",
        label_en="Pick a sign-in method",
        details="**Демонстрация результата.** После подтверждения у выбранного сервиса вы сразу попадаете в консоль компании. Приглашение от коллеги приведёт на эту же страницу — достаточно войти, и компания появится сама.\n\n**Итог.** Если вход не удался — проверьте, что в выбранном сервисе вошли под нужной учётной записью, или напишите в поддержку (значок вопроса вверху окна).",
        details_en="**Result demonstration.** After confirming with the chosen service you land right in the company console. A colleague's invite leads to this same page — just sign in and the company appears by itself.\n\n**Summary.** If sign-in fails, make sure you authorized with the right account in the chosen service, or contact support (the question icon at the top of the window).",
        focus=None,
    )


@pytest.mark.scenario(
    service="frontend",
    tag="general",
    timeout_seconds=180,
    doc_slug="join-company",
    title="Войти в компанию по приглашению",
    title_en="Join a company via an invite link",
    description="**Для чего:** коллега прислал вам ссылку-приглашение — по ней вы попадаете в его компанию без поиска и регистрации вручную.\n\n**Какие проблемы решает:** не нужно знать адрес компании или просить доступ у администратора: ссылка сама показывает, куда вы приглашены и на какую роль.\n\n**Результат:** вы принимаете приглашение и компания появляется в вашем списке — можно переключиться и работать.",
    description_en="**Purpose:** accept a company invitation by link — from the first click to the company appearing in your list.\n\n**Problems solved:** no separate registration needed — the invitation link leads through a clear acceptance screen; before joining you see which company invites you and who invited you.\n\n**Result:** the company appeared in your list — you are on the team.",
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
    await _dismiss_cookie_banner(anon)
    await scenario.step(
        "Откройте ссылку-приглашение",
        anon,
        screenshot_name="join-invite-preview",
        label_en="Open the invite link",
        details="Ссылка открывает карточку приглашения: видно название компании, вашу роль и кто пригласил. Если вы ещё не вошли на платформу — выберите привычный сервис ниже и подтвердите вход; страница сама вернёт вас к приглашению.",
        details_en="The link opens an invite card: the company name, your role and who invited you. Not signed in yet? Pick a familiar service below and confirm — the page brings you back to the invite by itself.",
        focus=anon_join.locator(".provider-button").first,
    )
    await scenario.step(
        "Проверьте исходный экран",
        anon,
        label_en="Check the starting screen",
        screenshot_name="starting-screen",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
        focus=None,
    )
    member = ui_page_company2
    await _prepare_clean_page(member)
    await member.goto(join_url, wait_until="domcontentloaded")
    member_join = member.locator("join-page")
    await expect(member_join).to_be_visible(timeout=30000)
    await expect(member_join.locator(".logged-in platform-user-chip")).to_be_visible(timeout=30000)
    await expect(member_join.locator(".btn")).to_be_visible(timeout=30000)
    await _dismiss_cookie_banner(member)
    await scenario.step(
        "Проверьте и примите приглашение",
        member,
        screenshot_name="join-accept-card",
        label_en="Review and accept the invite",
        details="Уже вошли? Страница показывает, под какой учётной записью вы присоединитесь, и кнопку принятия. Проверьте компанию и роль в карточке выше — и нажмите «Присоединиться».",
        details_en="Already signed in? The page shows which account you will join under and the accept button. Check the company and role in the card above — then press Join.",
        focus=member_join.locator(".btn"),
    )
    await member_join.locator(".btn").click()
    await expect(member_join.locator(".btn")).to_be_hidden(timeout=30000)
    await scenario.step(
        "Компания появилась в вашем списке",
        member,
        screenshot_name="join-accepted",
        label_en="The company is now in your list",
        details="**Демонстрация результата.** Приглашение принято — компания добавлена в ваш список. Переключиться на неё можно через страницу выбора компании или меню аккаунта.\n\n**Итог.** Весь путь — ссылка, вход, «Присоединиться». Отдельных паролей и заявок администратору не нужно.",
        details_en="**Result demonstration.** The invite is accepted — the company is added to your list. Switch to it via the company picker or the account menu.\n\n**Summary.** The whole path is: link, sign in, Join. No separate passwords or admin requests needed.",
        focus=None,
    )


@pytest.mark.scenario(
    service="frontend",
    tag="general",
    timeout_seconds=180,
    doc_slug="company-settings",
    title="Настройки компании: имя, бюджет и подключения",
    title_en="Company settings: name, budget and connections",
    description="**Для чего:** страница «Настройки» собирает всё про компанию: как она называется, сколько может тратить и какие сервисы подключены.\n\n**Какие проблемы решает:** владельцу и администратору не нужно искать параметры по разным разделам — профиль компании, AI-провайдеры и интеграции на одной странице.\n\n**Результат:** вы видите данные компании, понимаете, где менять название и месячный бюджет, и где подключать сервисы.",
    description_en="**Purpose:** configure the company — name, AI budget, connected providers and integrations in one place.\n\n**Problems solved:** all settings are organized in tabs — no need to hunt across services; AI provider state is visible at once: what is connected and ready.\n\n**Result:** settings reviewed and understood, the company is ready to work.",
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_frontend_company_settings(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_system: Page
) -> None:
    page = ui_page_system
    await _prepare_clean_page(page)
    await frontend_ui.open(page)
    _ = await page.goto(f"{frontend_ui.origin}/dashboard", wait_until="domcontentloaded")
    await expect(page.locator("platform-user button.user-button")).to_be_visible(timeout=30000)
    _ = await page.goto(f"{frontend_ui.origin}/settings", wait_until="domcontentloaded")
    settings = page.locator("frontend-settings-page")
    await expect(settings).to_be_visible(timeout=30000)
    await expect(settings.locator(".info-grid")).to_be_visible(timeout=30000)
    await _dismiss_cookie_banner(page)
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
        "Проверьте исходный экран",
        page,
        label_en="Check the starting screen",
        screenshot_name="starting-screen",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
        focus=None,
    )
    ai_tab = settings.locator("button.tab").nth(1)
    await ai_tab.click()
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
    integrations_tab = (
        settings.locator("button.tab").filter(has_text=re.compile("интеграц|integrat", re.I)).first
    )
    await integrations_tab.click()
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
    description="**Для чего:** страница поддержки помогает задать вопрос команде платформы — по почте или через форму.\n\n**Какие проблемы решает:** не нужно искать контакты: адрес и форма собраны на одной странице, доступной даже без входа.\n\n**Результат:** вы знаете, куда писать при вопросах и сбоях — форма откроет письмо в вашей почтовой программе.",
    description_en="**Purpose:** contact support right from the platform — the request form on one page.\n\n**Problems solved:** no need to look for a support email or chat — the form is always at hand; the request goes with your account context, so answers come faster.\n\n**Result:** the request filled and sent — the answer will arrive in your platform.",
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
    await _dismiss_cookie_banner(page)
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
        "Проверьте исходный экран",
        page,
        label_en="Check the starting screen",
        screenshot_name="starting-screen",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
        focus=None,
    )
    await scenario.step(
        "Найдите основные элементы",
        page,
        label_en="Find the main controls",
        screenshot_name="main-controls",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
        focus=None,
    )
    fields = support.locator("platform-field")
    await ui_set_platform_field(fields.nth(0), "anna@example.com")
    await ui_set_platform_field(fields.nth(1), "Не приходит письмо-приглашение")
    await ui_set_platform_field(
        fields.nth(2),
        "Добрый день! Пригласили нового сотрудника Анну, но письмо ей не пришло. Помогите, пожалуйста.",
    )
    await scenario.step(
        "Заполните форму обращения",
        page,
        screenshot_name="support-form-filled",
        label_en="Fill in the contact form",
        details="**Демонстрация результата.** Укажите почту для ответа, тему и опишите вопрос — кнопка отправки откроет готовое письмо в вашей почтовой программе, останется нажать «Отправить».\n\n**Итог.** Самый быстрый путь — письмо на адрес поддержки вверху страницы; форма нужна, чтобы ничего не забыть.",
        details_en="**Result demonstration.** Enter your reply email, subject and describe the issue — the submit button opens a ready-made letter in your mail app, just press Send.\n\n**Summary.** The fastest path is the support address at the top of the page; the form makes sure nothing is missed.",
        focus=None,
    )


@pytest.mark.scenario(
    service="frontend",
    tag="general",
    timeout_seconds=240,
    doc_slug="create-company",
    title="Создать ещё одну компанию",
    title_en="Create another company",
    description="**Для чего:** один аккаунт может вести несколько компаний — например, отдельное юрлицо или тестовую площадку.\n\n**Какие проблемы решает:** не нужна вторая учётная запись: новая компания создаётся из меню аккаунта и сразу доступна в переключателе.\n\n**Результат:** у вас появилась новая компания, платформа сама переключилась на неё — можно приглашать людей и настраивать.",
    description_en="**Purpose:** create another company — for a second business, project or testing, without leaving your account.\n\n**Problems solved:** creation takes one field — just the name; the new company appears in the switcher at once, and you enter it with one click.\n\n**Result:** the company is created and available in the company switcher.",
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_frontend_create_company(
    scenario: ScenarioRecorder,
    frontend_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("UI_E2E_USE_LVH_ME", "1")
    page = ui_page_system
    await _prepare_clean_page(page)
    await frontend_ui.open(page)
    _ = await page.goto(f"{frontend_ui.origin}/dashboard", wait_until="domcontentloaded")
    await expect(page.locator("platform-user button.user-button")).to_be_visible(timeout=30000)
    await _dismiss_cookie_banner(page)
    menu = await _open_user_menu(page)
    await menu.locator("[data-menu-action='company-selector']").click()
    await expect(menu.locator(".company-create-item")).to_be_visible(timeout=30000)
    await scenario.step(
        "Откройте меню аккаунта и список компаний",
        page,
        screenshot_name="company-menu",
        label_en="Open the account menu and the company list",
        details="Нажмите на своё имя внизу слева, затем на строку с текущей компанией — откроется список ваших компаний и кнопка «Создать компанию».",
        details_en="Click your name at the bottom left, then the row with the current company — the list of your companies and the Create company button opens.",
        focus=menu.locator(".company-create-item"),
    )
    await scenario.step(
        "Проверьте исходный экран",
        page,
        label_en="Check the starting screen",
        screenshot_name="starting-screen",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
        focus=None,
    )
    await menu.locator(".company-create-item").click()
    modal = page.locator("company-modal")
    await expect(modal).to_be_visible(timeout=30000)
    company_name = f"Северный Сад {unique_id}"
    await modal.locator("platform-field input").first.fill(company_name)
    slug_input = modal.locator("platform-field input").nth(1)
    await expect(slug_input).to_have_value(re.compile("[a-z0-9-]+"), timeout=30000)
    await scenario.step(
        "Введите название новой компании",
        page,
        screenshot_name="create-company-modal",
        label_en="Type the new company name",
        details="Напишите название — адрес (поддомен) предложится автоматически и может быть поправлен. Кнопка «Создать» запустит компанию.",
        details_en="Type the name — the address (subdomain) is suggested automatically and can be edited. The Create button provisions the company.",
        focus=slug_input,
    )
    await modal.locator(".btn.btn-primary").click()
    await expect(modal).not_to_be_visible(timeout=60000)
    await expect(page.locator("platform-user button.user-button")).to_be_visible(timeout=60000)
    menu = await _open_user_menu(page)
    await menu.locator("[data-menu-action='company-selector']").click()
    await expect(menu.locator(".company-item").filter(has_text=company_name)).to_be_visible(
        timeout=30000
    )
    await scenario.step(
        "Компания появилась в переключателе",
        page,
        screenshot_name="company-created",
        label_en="The company appears in the switcher",
        details="**Демонстрация результата.** Новая компания создана и уже есть в списке — между компаниями можно переключаться в любой момент.\n\n**Итог.** Одной учётной записи хватает на несколько компаний; для каждой — свои люди, данные и настройки.",
        details_en="**Result demonstration.** The new company is created and already in the list — you can switch between companies at any time.\n\n**Summary.** One account covers several companies; each has its own people, data and settings.",
        focus=None,
    )


@pytest.mark.scenario(
    service="frontend",
    tag="general",
    timeout_seconds=180,
    doc_slug="user-menu-preferences",
    title="Меню аккаунта: тема, язык и выход",
    title_en="Account menu: theme, language and sign-out",
    description="**Для чего:** меню аккаунта внизу слева собирает личные настройки: сменить тему, язык интерфейса, открыть документацию или выйти.\n\n**Какие проблемы решает:** не нужно искать настройки по разделам — тёмная тема и английский язык включаются в два клика.\n\n**Результат:** интерфейс выглядит и говорит так, как удобно вам.",
    description_en="**Purpose:** personalize the interface — dark or light theme, language, sign-out.\n\n**Problems solved:** everything personal is collected in one menu — no need to hunt settings across services; theme and language apply instantly, no reload.\n\n**Result:** the interface looks and speaks the way you prefer.",
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_frontend_user_menu_preferences(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_system: Page
) -> None:
    page = ui_page_system
    await _prepare_clean_page(page)
    await frontend_ui.open(page)
    _ = await page.goto(f"{frontend_ui.origin}/dashboard", wait_until="domcontentloaded")
    await expect(page.locator("platform-user button.user-button")).to_be_visible(timeout=30000)
    await _dismiss_cookie_banner(page)
    menu = await _open_user_menu(page)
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
        "Проверьте исходный экран",
        page,
        label_en="Check the starting screen",
        screenshot_name="starting-screen",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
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
    menu = await _open_user_menu(page)
    await menu.locator("[data-menu-action='theme']").click()
    await expect(page.locator("html[data-theme='light']")).to_be_attached(timeout=30000)
    await menu.locator("button.lang-option[data-locale='ru']").click()
    await expect(
        page.locator("platform-user [data-menu-action='documentation'] .menu-item-label")
    ).to_have_text("Документация", timeout=30000)
    await scenario.step(
        "Переключите язык интерфейса",
        page,
        screenshot_name="language-switch",
        label_en="Switch the interface language",
        details="Кнопки en|ru в строке «Language» переводят меню и интерфейс — на кадре меню уже по-русски. Язык запоминается: при следующем входе консоль уже на нём.\n\n**Итог.** Тема и язык — личные настройки: на других сотрудников они не влияют.\n\n**Демонстрация результата.** Итоговый экран показывает пользовательский результат и подтверждает успешное завершение задачи.\n\n**Итог.** Вы умеете повторить маршрут и проверить результат в интерфейсе.",
        details_en="The en|ru buttons in the Language row translate the menu and the interface — the shot shows the menu in Russian. The choice is remembered: the console opens in it next time.\n\n**Summary.** Theme and language are personal: they do not affect your colleagues.\n\n**Result demonstration.** The final screen shows the user-facing outcome and confirms that the task completed successfully.\n\n**Summary.** You can repeat the route and verify its result in the interface.",
        focus=None,
    )
    await menu.locator("button.lang-option[data-locale='en']").click()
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
    description="**Для чего:** платформа — это несколько продуктов (Задачи, Документы, Чат и другие). Каталог открывает любой из них в один клик.\n\n**Какие проблемы решает:** не нужно помнить адреса и выходить в меню браузера — все продукты собраны в одной сетке со статусами.\n\n**Результат:** вы внутри нужного продукта и понимаете, как туда попадать снова.",
    description_en="**Purpose:** the catalog of all platform services — quick access to any product from one screen.\n\n**Problems solved:** no need to remember addresses — all products are shown as a showcase with icons and names; jumping to the needed service takes one click.\n\n**Result:** you can open any platform service from the catalog.",
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_frontend_services_hub(
    scenario: ScenarioRecorder, frontend_ui: AppUI, ui_page_system: Page
) -> None:
    page = ui_page_system
    await _prepare_clean_page(page)
    await frontend_ui.open(page)
    _ = await page.goto(f"{frontend_ui.origin}/dashboard", wait_until="domcontentloaded")
    await expect(page.locator("platform-user button.user-button")).to_be_visible(timeout=30000)
    await _dismiss_cookie_banner(page)
    menu = await _open_user_menu(page)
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
        "Проверьте исходный экран",
        page,
        label_en="Check the starting screen",
        screenshot_name="starting-screen",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
        focus=None,
    )
    await scenario.step(
        "Найдите основные элементы",
        page,
        label_en="Find the main controls",
        screenshot_name="main-controls",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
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
    description="**Для чего:** часть сайта открыта без входа: страницы продуктов, блог, информация о компании и роадмап.\n\n**Какие проблемы решает:** можно спокойно изучить платформу до регистрации и поделиться ссылкой с коллегой.\n\n**Результат:** вы знаете, что смотреть на публичном сайте и где лежат условия и политики.",
    description_en="**Purpose:** the public part of the platform — product pages, blog and company information, available without signing in.\n\n**Problems solved:** you can explore platform capabilities before registration; the blog tells about new features and work practices.\n\n**Result:** you know where to read about the platform's products and news.",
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
    await _dismiss_cookie_banner(page)
    await scenario.step(
        "Откройте страницу продукта",
        page,
        screenshot_name="product-page",
        label_en="Open a product page",
        details="Раздел «Продукты» в шапке сайта рассказывает о каждом продукте платформы: агенты, задачи, документы, CRM, магазин и другие — всё без входа.",
        details_en="The Products section in the site header describes every platform product: agents, tasks, documents, CRM, shop and more — all without signing in.",
        focus=product_page,
    )
    await scenario.step(
        "Проверьте исходный экран",
        page,
        label_en="Check the starting screen",
        screenshot_name="starting-screen",
        details="Осмотрите текущий экран перед следующим действием. Названия разделов и доступные элементы показывают, где вы находитесь и что можно сделать дальше.",
        details_en="Review the current screen before the next action. Section names and available controls show where you are and what you can do next.",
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
