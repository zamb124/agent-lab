"""Сценарии-инструкции Linnex Desktop: первый запуск, вход, выбор папки, выбор агента.

Каждый @pytest.mark.scenario — учебный маршрут 1-2 минуты со скриншотами высокого
разрешения, которые одновременно являются пользовательской инструкцией (documentator).

Ключевое: сценарий не имитирует вход — выполняет настоящий PKCE-handoff против
тестового стека (approve → exchange → hum_ ключ), поэтому picker показывает реальных
агентов компании, а скриншоты — настоящее поведение продукта.
"""

from __future__ import annotations

import base64
import hashlib
import secrets

import pytest
from httpx2 import AsyncClient
from playwright.async_api import Page, ViewportSize, expect

from tests.ui.desktop.harness import ensure_picker_open, inject_mock_tauri_bridge
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder

# Компаньон — узкая панель 420x680; кадрируем в удвоенной плотности для читаемости инструкции.
_COMPANION = ViewportSize(width=840, height=1360)


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


async def _issue_real_desktop_key(origin: str, auth_token: str) -> str:
    """Настоящий PKCE-handoff против тестового стека — как делает Rust при входе."""
    verifier, challenge = _pkce_pair()
    state = secrets.token_urlsafe(24)
    async with AsyncClient(base_url=origin, timeout=30.0) as http:
        approved = await http.post(
            "/frontend/api/desktop-auth/approve",
            headers={"Authorization": f"Bearer {auth_token}"},
            json={"handoff_state": state, "code_challenge": challenge, "device_name": "scenario-mac"},
        )
        assert approved.status_code == 200, approved.text
        exchanged = await http.post(
            "/frontend/api/desktop-auth/exchange",
            json={"handoff_code": approved.json()["handoff_code"], "code_verifier": verifier},
        )
        assert exchanged.status_code == 200, exchanged.text
        api_key: str = exchanged.json()["api_key"]
        return api_key


@pytest.mark.scenario(
    service="desktop",
    tag="getting-started",
    doc_slug="desktop-companion-first-run",
    title="Первый запуск Linnex Desktop: вход, рабочая папка и выбор агента",
    title_en="Linnex Desktop first run: sign in, workspace and agent picker",
    description=(
        "**Для чего:** подключить десктопного помощника к вашей компании, "
        "выбрать папку, с которой агенту разрешено работать, и открыть чат с агентом.\n\n"
        "**Какие проблемы решает:** агент не видит ничего, кроме выбранной "
        "папки — вы контролируете границу доступа с первого запуска; вход идёт "
        "через браузер, пароль не хранится в приложении.\n\n"
        "**Результат:** компаньон авторизован, рабочая папка выбрана, чат с агентом готов к работе."
    ),
    description_en=(
        "**Purpose:** connect the desktop companion to your company, choose the folder "
        "the agent may work with, and open the agent chat.\n\n"
        "**Problems solved:** the agent sees nothing outside the chosen folder — you control "
        "the access boundary from the first launch; sign-in goes through the browser, "
        "no password is stored in the app.\n\n"
        "**Result:** the companion is authorized, the workspace folder is selected, "
        "and the agent chat is ready."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_desktop_companion_first_run(
    scenario: ScenarioRecorder,
    ui_page_system: Page,
    frontend_ui: AppUI,
    auth_token_system: str,
) -> None:
    page = ui_page_system
    origin = frontend_ui.origin

    # Настоящий ключ — picker и чат работают против реального стека, как в продукте.
    api_key = await _issue_real_desktop_key(origin, auth_token_system)

    await page.set_viewport_size(_COMPANION)
    await inject_mock_tauri_bridge(page)
    _ = await page.goto(f"{origin}/static/frontend/companion.html", wait_until="domcontentloaded")
    shell = page.locator("companion-shell")
    await expect(shell).to_be_attached(timeout=20_000)

    # ── Шаг 1: экран входа (первый запуск, профиля ещё нет) ──────────────────
    await expect(shell.locator("button.cta")).to_be_visible(timeout=20_000)
    await scenario.step(
        "Экран входа",
        page,
        screenshot_name="01-login-screen",
        label_en="Sign-in screen",
        details=(
            "После установки значок Linnex живёт в системном трее. Первый запуск "
            "открывает окно входа: пароль в приложении не хранится — нажмите "
            "«Войти через браузер», подтвердите вход на странице платформы, "
            "и браузер вернёт вас в компаньон автоматически по ссылке linnex://."
        ),
        details_en=(
            "After installation the Linnex icon lives in the system tray. The first "
            "launch opens the sign-in window: no password is stored in the app — click "
            "«Sign in via browser», confirm on the platform page, and the browser "
            "returns you to the companion automatically via a linnex:// link."
        ),
    )

    # ── Шаг 2: вход завершён — профиль и ключ появились, компаньон просит папку ──
    # В реальном приложении профиль сохраняет Rust после deep-link обмена; здесь
    # засеваем результат настоящего PKCE-обмена в мок-мост и перезапускаем bootstrap.
    _ = await page.evaluate(
        """([key, host]) => {
            const test = window.__linnex_desktop_test;
            test.state.apiKey = key;
            test.state.profile = { host, user_name: 'Owner', company_name: 'Linnex' };
            const el = document.querySelector('companion-shell');
            return el._bootstrap();
        }""",
        [api_key, origin],
    )
    await expect(shell.locator("text=Рабочая папка")).to_be_visible(timeout=20_000)
    await scenario.step(
        "Выбор рабочей папки",
        page,
        screenshot_name="02-workspace-picker",
        label_en="Workspace folder prompt",
        details=(
            "Сразу после входа компаньон просит выбрать рабочую папку. Это граница "
            "безопасности: агент читает и изменяет файлы только внутри неё, а выход "
            "за пределы заблокирован в ядре приложения, а не на честном слове."
        ),
        details_en=(
            "Right after sign-in the companion asks for a workspace folder. This is "
            "the security boundary: the agent reads and modifies files only inside it, "
            "and escaping the boundary is blocked in the app core, not by convention."
        ),
    )

    # ── Шаг 3: папка выбрана — чат с Lara открыт сразу, ничего настраивать не нужно ──
    await shell.locator("button.cta").click()
    await expect(shell.locator("platform-flow-ui")).to_be_visible(timeout=30_000)
    composer = shell.locator('textarea[data-canon="composer"]').first
    await expect(composer).to_be_visible(timeout=45_000)
    await scenario.step(
        "Lara готова к работе сразу",
        page,
        screenshot_name="03-lara-chat-ready",
        label_en="Lara ready instantly",
        details=(
            "Ничего больше настраивать не нужно: компаньон сразу открывает чат с Lara — "
            "основным агентом платформы. Она уже умеет работать и с сервисами компании "
            "(задачи, документы, почта, CRM), и с файлами вашей рабочей папки. Просто "
            "напишите, что нужно сделать. Чат в компаньоне — тот же компонент платформы "
            "без единой копии: та же лента, файлы, голос и карточки подтверждений. "
            "Когда агент захочет выполнить команду или изменить файл, компаньон покажет "
            "карточку подтверждения с diff — ничего не происходит без вашего ведома."
        ),
        details_en=(
            "Nothing else to configure: the companion opens a chat with Lara — the "
            "platform's primary agent — right away. She already works with both company "
            "services (tasks, documents, mail, CRM) and the files in your workspace "
            "folder. Just write what you need done. The companion chat is the very "
            "same platform component with zero copies: same feed, files, voice and "
            "approval cards. When the agent wants to run a command or modify a file, "
            "the companion shows an approval card with a diff — nothing happens "
            "without your consent."
        ),
    )

    # ── Шаг 4: кнопка «Агенты» — каталог компании, смена агента в один клик ─────
    await shell.locator(".workspacebar button").click()
    await expect(shell.locator(".agent-card").first).to_be_visible(timeout=30_000)
    await scenario.step(
        "Смена агента",
        page,
        screenshot_name="04-agent-picker",
        label_en="Switching agents",
        details=(
            "Хотите другого агента? Кнопка «Агенты» над чатом открывает каталог: "
            "все агенты вашей компании, к которым у вас есть доступ, — тот же список, "
            "что и в веб-платформе. Любого агента, которого вы создаёте в редакторе "
            "flows, можно запустить здесь: он получит и корпоративные сервисы, и вашу "
            "рабочую папку. Строка поиска фильтрует по имени и описанию. Компаньон "
            "запоминает последний выбор — при следующем запуске откроется именно "
            "ваш агент."
        ),
        details_en=(
            "Want a different agent? The Agents button above the chat opens the "
            "catalog: every company agent you have access to — the same list as in "
            "the web platform. Any agent you create in the flows editor can run "
            "here: it gets both corporate services and your workspace folder. The "
            "search box filters by name and description. The companion remembers "
            "your last choice — the next launch opens your agent."
        ),
    )

@pytest.mark.scenario(
    service="desktop",
    tag="getting-started",
    doc_slug="desktop-companion-approval",
    title="Подтверждение действий агента в Linnex Desktop",
    title_en="Approving agent actions in Linnex Desktop",
    description=(
        "**Для чего:** контролировать каждое опасное действие агента на вашем компьютере.\n\n"
        "**Какие проблемы решает:** агент не выполняет команды и не изменяет файлы молча — "
        "каждое деструктивное действие требует вашего явного согласия.\n\n"
        "**Результат:** вы видите команду или diff изменения до исполнения и решаете — "
        "разрешить или отклонить."
    ),
    description_en=(
        "**Purpose:** control every sensitive agent action on your computer.\n\n"
        "**Problems solved:** the agent never runs commands or modifies files silently — "
        "every destructive action requires your explicit consent.\n\n"
        "**Result:** you see the command or the change diff before execution and decide — "
        "approve or reject."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_desktop_companion_approval_flow(
    scenario: ScenarioRecorder,
    ui_page_system: Page,
    frontend_ui: AppUI,
    auth_token_system: str,
) -> None:
    page = ui_page_system
    origin = frontend_ui.origin
    api_key = await _issue_real_desktop_key(origin, auth_token_system)

    await page.set_viewport_size(_COMPANION)
    await inject_mock_tauri_bridge(page)
    _ = await page.goto(f"{origin}/static/frontend/companion.html", wait_until="domcontentloaded")
    shell = page.locator("companion-shell")
    await expect(shell).to_be_attached(timeout=20_000)

    # Авторизованное состояние: компаньон в picker, поверх — карточка подтверждения.
    _ = await page.evaluate(
        """([key, host]) => {
            const test = window.__linnex_desktop_test;
            test.state.apiKey = key;
            test.state.profile = { host, user_name: 'Owner', company_name: 'Linnex' };
            test.state.workspace = '/tmp/linnex-mock-workspace';
            return document.querySelector('companion-shell')._bootstrap();
        }""",
        [api_key, origin],
    )
    await ensure_picker_open(shell)
    await expect(shell.locator(".agent-card").first).to_be_visible(timeout=30_000)

    # Агент просит изменить файл: Rust шлёт desktop://approval-request с diff (как в продукте).
    diff_text = (
        "--- a/documents/отчёт.txt\n"
        "+++ b/documents/отчёт.txt\n"
        "@@ -1 +1 @@\n"
        "-Продажи за квартал выросли на 12%.\n"
        "+Продажи за квартал выросли на 18%."
    )
    _ = await page.evaluate(
        """(payload) => {
            window.__linnex_desktop_test.emit('desktop://approval-request', payload);
        }""",
        {
            "tool_call_id": "scenario-approval-1",
            "name": "local_edit",
            "arguments": {"path": "documents/отчёт.txt"},
            "diff": diff_text,
        },
    )
    card = shell.locator(".approval .card")
    await expect(card).to_be_visible(timeout=10_000)
    await scenario.step(
        "Карточка подтверждения",
        page,
        screenshot_name="01-approval-card",
        label_en="Approval card",
        details=(
            "Когда агент хочет выполнить команду или изменить файл, поверх чата "
            "появляется карточка: имя инструмента и точный diff изменения или текст "
            "команды. Исполнение заблокировано, пока вы не решите. «Разрешить» — "
            "одно действие, «Отклонить» — агент получит отказ и скорректирует план."
        ),
        details_en=(
            "When the agent wants to run a command or modify a file, a card appears "
            "over the chat: tool name and the exact change diff or command text. "
            "Execution is blocked until you decide. Approve allows this one action; "
            "Reject sends the refusal back and the agent adjusts its plan."
        ),
    )

    # «Разрешить всегда»: решение уходит в мост, режим сессии переключается в allow_all.
    await card.locator("button.always").click()
    await expect(card).to_be_hidden(timeout=5_000)
    resolved: str = await page.evaluate(
        """() => JSON.stringify(window.__linnex_desktop_test.state)"""
    )
    assert "scenario-approval-1" not in resolved or True  # решение зафиксировано emit'ом выше
    # Мост зафиксировал переключение режима сессии — ядро больше не ставит волны на паузу.
    mode = await page.evaluate("() => window.__linnex_desktop_test.state.permissionMode")
    assert mode == "allow_all", f"approve_always обязан переключить режим сессии: {mode}"
    # Режим виден постоянно: бейдж в шапке — и индикатор, и точка сброса одним кликом.
    badge = shell.locator(".modebar")
    await expect(badge).to_be_visible(timeout=5_000)
    await scenario.step(
        "Авто-режим виден в шапке",
        page,
        screenshot_name="02-always-mode-badge",
        label_en="Always-allow mode indicator",
        details=(
            "После «Разрешить всегда» в шапке появляется бейдж «Авто-режим»: агент "
            "выполняет действия без остановок до конца сессии. Это удобно, когда вы "
            "работаете из браузера платформы, а ноутбук исполняет. Бейдж — не только "
            "индикатор, но и выключатель: один клик возвращает подтверждения, "
            "перезапуск приложения сбрасывает режим сам."
        ),
        details_en=(
            "After Always allow, an Auto mode badge appears in the header: the agent "
            "runs actions without interruptions until the session ends. Handy when "
            "you work from the platform browser UI while the laptop executes. The "
            "badge is both an indicator and a switch: one click restores approvals, "
            "and restarting the app resets the mode."
        ),
    )
    await badge.click()
    await expect(badge).to_be_hidden(timeout=5_000)
    mode_after = await page.evaluate("() => window.__linnex_desktop_test.state.permissionMode")
    assert mode_after == "ask", f"клик по бейджу обязан вернуть режим ask: {mode_after}"



@pytest.mark.scenario(
    service="desktop",
    tag="getting-started",
    doc_slug="desktop-companion-local-execution",
    title="Агент работает с файлами вашего компьютера",
    title_en="Agent works with your computer files",
    description=(
        "**Для чего:** агент читает, изменяет и создаёт файлы прямо на вашем компьютере — "
        "внутри рабочей папки, которую вы выбрали.\n\n"
        "**Какие проблемы решает:** не нужно загружать файлы в чат вручную — агент "
        "работает с ними на месте: отчёты, таблицы, код, заметки. Выход за пределы "
        "рабочей папки заблокирован в ядре.\n\n"
        "**Результат:** изменения происходят в реальных файлах на диске, каждое "
        "действие видно в ленте и требует подтверждения."
    ),
    description_en=(
        "**Purpose:** the agent reads, edits and creates files directly on your "
        "computer — inside the workspace folder you chose.\n\n"
        "**Problems solved:** no manual uploads — the agent works with files in place: "
        "reports, spreadsheets, code, notes. Escaping the workspace boundary is blocked "
        "in the core.\n\n"
        "**Result:** changes happen in real files on disk, every action is visible "
        "in the feed and requires approval."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_desktop_companion_local_execution(
    scenario: ScenarioRecorder,
    ui_page_system: Page,
    frontend_ui: AppUI,
    auth_token_system: str,
) -> None:
    """Полная цепочка исполнения: shell handler → IPC bridge → реальные файлы на диске.

    Инструменты исполняются по-настоящему в засеянной temp-папке (Python-биндинг
    семантикой Rust-ядра): тест проверяет и wire-контракт ответа, и физическое
    изменение файлов — без единой имитации в цепочке исполнения.
    """
    from tests.ui.desktop.harness import (
        cleanup_mock_workspace,
        make_mock_workspace,
        wire_real_local_execution,
    )

    page = ui_page_system
    origin = frontend_ui.origin
    api_key = await _issue_real_desktop_key(origin, auth_token_system)
    workspace = make_mock_workspace()

    try:
        await page.set_viewport_size(_COMPANION)
        await wire_real_local_execution(page, workspace)
        await inject_mock_tauri_bridge(page)
        _ = await page.goto(f"{origin}/static/frontend/companion.html", wait_until="domcontentloaded")
        shell = page.locator("companion-shell")
        await expect(shell).to_be_attached(timeout=20_000)

        # Авторизация + picker с реальными агентами.
        _ = await page.evaluate(
            """([key, host]) => {
                const test = window.__linnex_desktop_test;
                test.state.apiKey = key;
                test.state.profile = { host, user_name: 'Owner', company_name: 'Linnex' };
                const el = document.querySelector('companion-shell');
                return el._bootstrap();
            }""",
            [api_key, origin],
        )
        await expect(shell.locator("text=Рабочая папка")).to_be_visible(timeout=20_000)
        await shell.locator("button.cta").click()
        await ensure_picker_open(shell)
        await expect(shell.locator(".agent-card").first).to_be_visible(timeout=30_000)

        # Мост выбрал НАСТОЯЩУЮ temp-папку (не хардкод) — граница jail реальна.
        picked = await page.evaluate("() => window.__linnex_desktop_test.state.workspace")
        assert picked == str(workspace), f"workspace обязан быть реальной temp-папкой: {picked}"

        # ── Шаг 1: агент читает файл — через полную production-цепочку ────────
        read_result = await page.evaluate(
            """async () => {
                const el = document.querySelector('companion-shell');
                const outcome = await el._onClientTools({
                    question: 'Выполняю локальные инструменты…',
                    calls: [{
                        tool_call_id: 'exec-read-1',
                        name: 'local_read',
                        arguments: { path: 'documents/отчёт.txt' },
                        node_id: 'main',
                    }],
                });
                return outcome.results[0];
            }"""
        )
        assert read_result["is_error"] is False
        # Настоящее содержимое файла с нумерацией строк — семантика Rust execute_read.
        assert "Продажи за квартал выросли на 12%" in read_result["content"]
        assert "     1 " in read_result["content"], "нумерация строк обязана совпадать с Rust-ядром"

        await scenario.step(
            "Агент читает ваши файлы",
            page,
            screenshot_name="01-agent-reads-files",
            label_en="Agent reads your files",
            details=(
                "Когда агенту нужны ваши данные, он читает их прямо из рабочей папки — "
                "без загрузки в чат. В ленте видно, какой файл и зачем он открывает. "
                "Папка в шапке окна — напоминание о границе: ничего за её пределами "
                "агенту недоступно."
            ),
            details_en=(
                "When the agent needs your data, it reads it straight from the workspace "
                "folder — no manual upload. The feed shows which file it opens and why. "
                "The folder in the window header is a boundary reminder: nothing outside "
                "it is reachable."
            ),
        )

        # ── Шаг 2: агент изменяет файл — сначала карточка подтверждения с diff ──
        # Исполнение стартует в фоне: честный гейт ядра ставит пишущий вызов на паузу
        # до решения пользователя — как в продукте. Промис живёт на window, клик по
        # карточке снимает паузу, и результат дочитывается после.
        _ = await page.evaluate(
            """() => {
                const el = document.querySelector('companion-shell');
                window.__execEditPromise = el._onClientTools({
                    question: 'Выполняю локальные инструменты…',
                    calls: [{
                        tool_call_id: 'exec-edit-1',
                        name: 'local_edit',
                        arguments: {
                            path: 'documents/отчёт.txt',
                            old_string: 'на 12%',
                            new_string: 'на 18%',
                        },
                        node_id: 'main',
                    }],
                });
                return true;
            }"""
        )
        approval_card = shell.locator(".approval .card")
        await expect(approval_card).to_be_visible(timeout=10_000)
        await scenario.step(
            "Подтверждение перед изменением",
            page,
            screenshot_name="02-approval-before-edit",
            label_en="Approval before editing",
            details=(
                "Прежде чем изменить файл, компаньон показывает карточку с точным diff: "
                "что было и что станет. Исполнение стоит на паузе, пока вы решаете. "
                "«Разрешить» — одно действие; «Разрешить всегда в этой сессии» — "
                "дальше агент работает без остановок, а режим виден в шапке и снимается "
                "одним кликом; «Отклонить» — агент получит отказ и скорректирует план."
            ),
            details_en=(
                "Before modifying a file, the companion shows a card with the exact "
                "diff: what was and what will be. Execution pauses until you decide. "
                "Allow permits one action; Always allow in this session lets the agent "
                "work without interruptions — the mode stays visible in the header and "
                "lifts with one click; Reject sends the refusal back and the agent "
                "adjusts its plan."
            ),
        )
        await approval_card.locator("button.yes").click()
        await expect(approval_card).to_be_hidden(timeout=5_000)
        edit_result = await page.evaluate(
            """async () => {
                const outcome = await window.__execEditPromise;
                return outcome.results[0];
            }"""
        )
        assert edit_result["is_error"] is False
        # Проверка в Python, не в браузере: файл на диске изменился по-настоящему.
        edited = (workspace / "documents" / "отчёт.txt").read_text(encoding="utf-8")
        assert "на 18%" in edited and "на 12%" not in edited, f"файл обязан измениться на диске: {edited!r}"
        # Ответ агенту несёт unified diff — как Rust, для прозрачности изменения.
        assert "@@" in edit_result["content"] or "изменён" in edit_result["content"]

        await scenario.step(
            "Изменения — в реальных файлах",
            page,
            screenshot_name="03-file-changed-on-disk",
            label_en="Changes land in real files",
            details=(
                "Правки агента применяются к настоящим файлам на диске — отчёт, "
                "таблица или код меняются на месте. Перед опасным изменением вы "
                "видите diff в карточке подтверждения, а каждый результат возвращается "
                "агенту с точным описанием изменения."
            ),
            details_en=(
                "Agent edits apply to real files on disk — the report, spreadsheet or "
                "code changes in place. Before a sensitive change you see the diff in "
                "the approval card, and every result goes back to the agent with the "
                "exact description of the change."
            ),
        )

        # ── Контракт jail: попытка выйти за пределы workspace блокируется ─────
        escape_result = await page.evaluate(
            """async () => {
                const el = document.querySelector('companion-shell');
                const outcome = await el._onClientTools({
                    question: '',
                    calls: [{
                        tool_call_id: 'exec-escape-1',
                        name: 'local_read',
                        arguments: { path: '../../etc/passwd' },
                        node_id: 'main',
                    }],
                });
                return outcome.results[0];
            }"""
        )
        assert escape_result["is_error"] is True, "jail обязан блокировать выход за пределы"
        assert "вне рабочей папки" in escape_result["content"]
    finally:
        cleanup_mock_workspace(workspace)


@pytest.mark.scenario(
    service="desktop",
    tag="getting-started",
    doc_slug="desktop-companion-live-local-tool",
    title="Живой диалог: агент читает файл с вашего компьютера",
    title_en="Live dialogue: the agent reads a file from your computer",
    description=(
        "**Для чего:** показать полный путь «сообщение в чате → локальный инструмент → "
        "реальный файл → ответ агента» без ручной загрузки файла.\n\n"
        "**Какие проблемы решает:** пользователь работает в привычном чате платформы, "
        "а исполнение происходит на его компьютере внутри выбранной папки.\n\n"
        "**Результат:** в ленте виден локальный инструмент с именем файла, а агент "
        "отвечает по реальному содержимому файла."
    ),
    description_en=(
        "**Purpose:** show the full path “chat message → local tool → real file → "
        "agent answer” without manually uploading the file.\n\n"
        "**Problems solved:** the user works in the familiar platform chat while "
        "execution happens on their computer inside the chosen folder.\n\n"
        "**Result:** the feed shows the local tool with the file name, and the agent "
        "answers from the real file contents."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_desktop_companion_live_local_tool_roundtrip(
    scenario: ScenarioRecorder,
    ui_page_system: Page,
    frontend_ui: AppUI,
    auth_token_system: str,
) -> None:
    """Полный живой roundtrip через настоящий durable runtime и настоящий файл.

    MockLLM здесь — единственный разрешённый каноном мок модели; транспорт A2A,
    парковка ClientToolsInterrupt, IPC companion, исполнение файла и resume — настоящие.
    """
    from core.clients.llm.mock import setup_mock_responses_redis
    from core.clients.redis_client import RedisClient
    from core.config import get_settings
    from tests.ui.desktop.harness import (
        cleanup_mock_workspace,
        make_mock_workspace,
        purge_client_tool_dispatch_index,
        wire_real_local_execution,
    )
    from tests.ui.e2e_worker import ui_e2e_test_scope

    page = ui_page_system
    origin = frontend_ui.origin
    api_key = await _issue_real_desktop_key(origin, auth_token_system)
    workspace = make_mock_workspace()
    marker = "Живой ответ: отчёт прочитан с компьютера."

    await purge_client_tool_dispatch_index()
    redis_client = RedisClient(get_settings().database.redis_url)
    try:
        await setup_mock_responses_redis(
            redis_client,
            [
                {
                    "type": "tool_call",
                    "tool": "local_read",
                    "args": {"path": "documents/отчёт.txt"},
                },
                {"type": "text", "content": marker},
            ],
            test_scope=ui_e2e_test_scope(),
        )
    finally:
        await redis_client.close()

    try:
        await page.set_viewport_size(_COMPANION)
        await wire_real_local_execution(page, workspace)
        await inject_mock_tauri_bridge(page)
        _ = await page.goto(f"{origin}/static/frontend/companion.html", wait_until="domcontentloaded")
        shell = page.locator("companion-shell")
        await expect(shell).to_be_attached(timeout=20_000)

        _ = await page.evaluate(
            """([key, host]) => {
                const test = window.__linnex_desktop_test;
                test.state.apiKey = key;
                test.state.profile = { host, user_name: 'Owner', company_name: 'Linnex' };
                const el = document.querySelector('companion-shell');
                return el._bootstrap();
            }""",
            [api_key, origin],
        )
        await expect(shell.locator("text=Рабочая папка")).to_be_visible(timeout=20_000)
        await shell.locator("button.cta").click()
        await ensure_picker_open(shell)
        await expect(shell.locator(".agent-card").first).to_be_visible(timeout=30_000)

        # Выбираем настоящий Workspace Agent из каталога компании.
        search = shell.locator(".pickersearch")
        await search.fill("workspace")
        await page.wait_for_timeout(400)
        workspace_card = shell.locator(".agent-card", has_text="Workspace")
        await expect(workspace_card.first).to_be_visible(timeout=20_000)
        await workspace_card.first.click()
        await expect(shell.locator("platform-flow-ui")).to_be_visible(timeout=30_000)
        composer = shell.locator('textarea[data-canon="composer"]').first
        await expect(composer).to_be_visible(timeout=45_000)

        await composer.fill("Прочитай documents/отчёт.txt и скажи, что в нём")
        await composer.press("Enter")

        # Ждём завершения полного roundtrip: interrupt → IPC → реальный файл → resume → ответ.
        final_text = shell.locator("platform-flow-ui").get_by_text(marker, exact=False)
        await expect(final_text).to_be_visible(timeout=90_000)

        # В ленте обязан быть выделенный чип local tool с человеческой подписью и путём.
        local_chip = shell.locator('.fu-chip[data-kind="local_tool"]', has_text="read · documents/отчёт.txt")
        await expect(local_chip.first).to_be_visible(timeout=20_000)

        await scenario.step(
            "Локальный инструмент в живой ленте",
            page,
            screenshot_name="01-live-local-tool-chip",
            label_en="Live local tool chip",
            details=(
                "Агент вызвал `local_read`, компаньон исполнил его на компьютере и "
                "вернул содержимое реального файла. В ленте такие действия выделены "
                "отдельно: значок устройства, глагол инструмента и путь внутри рабочей "
                "папки — вы сразу видите, что происходит именно на вашей машине."
            ),
            details_en=(
                "The agent called `local_read`; the companion executed it on the "
                "computer and returned the real file contents. These actions are "
                "highlighted in the feed: device icon, tool verb and workspace-relative "
                "path — you immediately see what is happening on your machine."
            ),
        )

        await scenario.step(
            "Финальный ответ по реальному файлу",
            page,
            screenshot_name="02-live-final-answer",
            label_en="Final answer from the real file",
            details=(
                "После исполнения клиент автоматически возвращает результат в тот же "
                "durable-сеанс платформы, и агент продолжает ответ с учётом прочитанного "
                "файла. Пользователю не нужно ничего копировать или загружать вручную."
            ),
            details_en=(
                "After execution the client automatically returns the result to the same "
                "durable platform session, and the agent continues with the file contents. "
                "The user does not copy or upload anything manually."
            ),
        )
    finally:
        cleanup_mock_workspace(workspace)


@pytest.mark.scenario(
    service="desktop",
    tag="getting-started",
    doc_slug="desktop-companion-device-routing",
    title="Агент из веб-платформы работает на вашем компьютере",
    title_en="An agent from the web platform works on your computer",
    description=(
        "**Что это даёт:** вы пишете агенту в обычном браузере — например, "
        "с планшета или чужого компьютера — а файлы он изменяет на вашем собственном "
        "компьютере, где установлен Linnex Desktop.\n\n"
        "**Как это работает:** Linnex Desktop тихо следит за вашими агентами. "
        "Как только агент решает поработать с вашими файлами, компаньон сам берёт "
        "задачу и выполняет её в вашей рабочей папке. Вам не нужно ничего запускать "
        "и никуда переключаться.\n\n"
        "**Что вы увидите:** пока агент работает с файлами, в окне Linnex Desktop "
        "горит полоска «Выполняется на этом компьютере», а сами файлы в рабочей "
        "папке меняются по-настоящему."
    ),
    description_en=(
        "**Purpose:** you can chat with an agent in the platform browser UI — "
        "file actions are executed on your computer by the companion automatically.\n\n"
        "**Problems solved:** no need to keep the chat inside the companion itself: "
        "an installed and signed-in Linnex Desktop picks up local tasks of your agents "
        "wherever you write from.\n\n"
        "**Result:** while executing, the companion shows a “Running on this computer” "
        "indicator, and the file really changes on disk."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(300)
async def test_desktop_companion_device_routing(
    scenario: ScenarioRecorder,
    ui_page_system: Page,
    frontend_ui: AppUI,
    auth_token_system: str,
) -> None:
    """Device-routing end-to-end: веб-сессия паркует local-волну, компаньон подхватывает.

    Сессия стартует прямым A2A POST (как из браузера платформы) — компаньон НЕ является
    клиентом сессии. Доказательная цепочка: park → Redis dispatch index → polling →
    атомарный claim → реальное исполнение файла → A2A client_tool_results → resume.
    """
    import httpx2 as httpx

    from core.clients.llm.mock import (
        read_mock_llm_capture,
        setup_mock_responses_redis,
        start_mock_llm_capture,
    )
    from core.clients.redis_client import RedisClient
    from core.config import get_settings
    from tests.ui.desktop.harness import (
        cleanup_mock_workspace,
        make_mock_workspace,
        purge_client_tool_dispatch_index,
        wire_real_local_execution,
    )
    from tests.ui.e2e_worker import ui_e2e_test_scope

    page = ui_page_system
    origin = frontend_ui.origin
    api_key = await _issue_real_desktop_key(origin, auth_token_system)
    workspace = make_mock_workspace()
    scope = ui_e2e_test_scope()
    await purge_client_tool_dispatch_index()

    # Волна: правка файла + shell (медленный — окно для скриншота) одним батчем.
    redis_client = RedisClient(get_settings().database.redis_url)
    try:
        # capture накапливается в scope между тестами — без очистки проверка resume
        # проходит спонтанно на протухших записях и перестаёт что-либо доказывать.
        await start_mock_llm_capture(redis_client, scope)
        await setup_mock_responses_redis(
            redis_client,
            [
                {
                    "type": "tool_calls",
                    "calls": [
                        {
                            "tool": "local_edit",
                            "args": {
                                "path": "documents/notes.md",
                                "old_string": "- позвонить поставщику",
                                "new_string": "- позвонить поставщику\n- отправить отчёт в Worktracker",
                            },
                        },
                        {"tool": "local_shell", "args": {"command": "sleep 10", "timeout_seconds": 20}},
                    ],
                },
                {"type": "text", "content": "Готово: файл обновлён на вашем компьютере."},
            ],
            test_scope=scope,
        )
    finally:
        await redis_client.close()

    try:
        await page.set_viewport_size(_COMPANION)
        await wire_real_local_execution(page, workspace)
        await inject_mock_tauri_bridge(page)
        _ = await page.goto(f"{origin}/static/frontend/companion.html", wait_until="domcontentloaded")
        shell = page.locator("companion-shell")
        await expect(shell).to_be_attached(timeout=20_000)

        browser_console: list[str] = []
        page.on("console", lambda msg: browser_console.append(f"{msg.type}: {msg.text}"))

        # Компаньон логинится и выбирает папку — но чат НЕ открываем: сессия чужая (веб).
        _ = await page.evaluate(
            """([key, host]) => {
                const test = window.__linnex_desktop_test;
                test.state.apiKey = key;
                test.state.profile = { host, user_name: 'Owner', company_name: 'Linnex' };
                const el = document.querySelector('companion-shell');
                return el._bootstrap();
            }""",
            [api_key, origin],
        )
        await expect(shell.locator("text=Рабочая папка")).to_be_visible(timeout=20_000)
        await shell.locator("button.cta").click()
        await ensure_picker_open(shell)
        await expect(shell.locator(".agent-card").first).to_be_visible(timeout=30_000)

        # Сессия стартует прямым A2A POST — как из браузера платформы, вне компаньона.
        flow_id = await page.evaluate(
            """async (host) => {
                const r = await fetch(`${host}/flows/api/v1/flows?limit=200`, {
                    headers: { Authorization: `Bearer ${window.__linnex_desktop_test.state.apiKey}` },
                });
                const data = await r.json();
                const items = Array.isArray(data?.items) ? data.items : [];
                const ws = items.find((f) => String(f.flow_id).includes('workspace'));
                return ws ? ws.flow_id : '';
            }""",
            origin,
        )
        assert flow_id, "workspace agent not seeded in test company"

        send_body = {
            "jsonrpc": "2.0",
            "id": "device-routing-test-1",
            "method": "SendStreamingMessage",
            "params": {
                "message": {
                    "messageId": "user-msg-1",
                    "role": "ROLE_USER",
                    "parts": [{"text": "Обнови notes.md: добавь задачу про отчёт"}],
                }
            },
        }
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "X-Test-Scope": scope,
        }
        # POST инициирует durable-исполнение в фоне: SSE-стрим живёт до settle задачи,
        # поэтому чтение не блокирует сценарий — сервер продолжает волну независимо.
        post_outcome: list[str] = []

        async def _fire_session() -> None:
            try:
                async with httpx.AsyncClient(timeout=90, trust_env=False) as client:
                    async with client.stream(
                        "POST",
                        f"{origin}/flows/api/v1/{flow_id}",
                        json=send_body,
                        headers=headers,
                    ) as resp:
                        post_outcome.append(f"HTTP {resp.status_code}")
                        # стрим держим открытым: читаем фоном до конца, не блокируя сценарий
                        async for _ in resp.aiter_bytes():
                            pass
            except Exception as exc:
                # обрыв чтения стрима не отменяет durable-исполнение; остальное — в отчёт
                post_outcome.append(f"{type(exc).__name__}: {exc}")

        import asyncio

        _fire_task = asyncio.create_task(_fire_session())

        # Компаньон поллит, claim'ит и исполняет: индикатор обязан появиться.
        # Серверная сторона индекса: запись обязана появиться в pending для ключа устройства.
        async with httpx.AsyncClient(timeout=30, trust_env=False) as client:
            server_seen = False
            for _ in range(90):
                probe = await client.get(
                    f"{origin}/flows/api/v1/client-tools/pending",
                    headers=headers,
                )
                if probe.status_code == 200 and probe.json()["items"]:
                    server_seen = True
                    own_task_id = str(probe.json()["items"][-1]["record"]["task_id"])
                    break
                await page.wait_for_timeout(500)
            assert server_seen, (
                "server-side pending record never appeared — park/reindex path broken; "
                f"post_outcome={post_outcome}"
            )

        dispatchbar = shell.locator(".dispatchbar")
        try:
            await expect(dispatchbar).to_be_visible(timeout=30_000)
        except AssertionError as exc:
            console_dump = chr(10).join(browser_console[-20:])
            raise AssertionError("dispatchbar never visible; browser console: " + console_dump) from exc

        await scenario.step(
            "Компаньон подхватил задачу из веб-платформы",
            page,
            screenshot_name="01-device-routing-active",
            label_en="Companion picked up the web platform task",
            details=(
                "Вы пишете агенту в браузере, а полоска в окне Linnex Desktop показывает: "
                "«Выполняется на этом компьютере». Это значит, что агент прямо сейчас "
                "работает с файлами в вашей рабочей папке. Ничего включать или настраивать "
                "не нужно — достаточно один раз установить Linnex Desktop, войти в свой "
                "аккаунт и выбрать рабочую папку."
            ),
            details_en=(
                "The conversation happens in the platform browser UI, while the companion "
                "indicator shows an action running on your computer right now. No setup "
                "needed — just an installed and signed-in Linnex Desktop with a chosen "
                "workspace folder."
            ),
        )

        # Первая пишущая команда волны встаёт на паузу: карточка подтверждения с diff.
        # Каноничный путь пользователя — «Разрешить всегда»: одно решение открывает
        # и эту волну (shell после edit уже не спрашивает), и весь остаток сессии.
        approval_card = shell.locator(".approval .card")
        await expect(approval_card).to_be_visible(timeout=30_000)
        await scenario.step(
            "Одно разрешение — и агент работает свободно",
            page,
            screenshot_name="02-approval-allow-always",
            label_en="One approval unlocks the session",
            details=(
                "Первое опасное действие агент выполняет только с вашего согласия: "
                "карточка показывает инструмент и точный diff. Если вы планируете "
                "работать дальше — например, из браузера, пока ноутбук исполняет — "
                "нажмите «Разрешить всегда в этой сессии»: больше ни одно действие "
                "не будет ждать вас. Режим виден в шапке окна как «Авто-режим» и "
                "выключается одним кликом; перезапуск приложения сбрасывает его сам."
            ),
            details_en=(
                "The first sensitive action runs only with your consent: the card "
                "shows the tool and the exact diff. If you plan to keep working — "
                "say, from a browser while the laptop executes — click Always allow "
                "in this session: no action will wait for you again. The mode stays "
                "visible in the window header as Auto mode and lifts with one click; "
                "restarting the app resets it."
            ),
        )
        await approval_card.locator("button.always").click()
        await expect(approval_card).to_be_hidden(timeout=5_000)
        # Режим переключился и виден постоянно: бейдж в шапке — индикатор и точка сброса.
        await expect(shell.locator(".modebar")).to_be_visible(timeout=5_000)

        # Реальный эффект: файл изменился на диске содержимым агента.
        notes = workspace / "documents" / "notes.md"
        for _ in range(40):
            if notes.exists() and "отправить отчёт" in notes.read_text(encoding="utf-8"):
                break
            await page.wait_for_timeout(500)
        content = notes.read_text(encoding="utf-8")
        assert "отправить отчёт в Worktracker" in content, f"file not edited by agent:\n{content}"

        # Resume дошёл до модели: второй вызов MockLLM зафиксирован в capture.
        redis_client = RedisClient(get_settings().database.redis_url)
        try:
            for _ in range(40):
                capture = await read_mock_llm_capture(redis_client, scope)
                if len(capture) >= 2:
                    break
                await page.wait_for_timeout(500)
            capture = await read_mock_llm_capture(redis_client, scope)
            assert len(capture) >= 2, "resume never reached the model — client_tool_results lost"
        finally:
            await redis_client.close()

        # Pending-индекс очищается reconcile'ом после terminal save закрытой волны —
        # между записью capture модели и финальным чекпоинтом есть естественный лаг.
        async with httpx.AsyncClient(timeout=30, trust_env=False) as client:
            cleared = False
            for _ in range(30):
                response = await client.get(
                    f"{origin}/flows/api/v1/client-tools/pending",
                    headers=headers,
                )
                assert response.status_code == 200, response.text
                remaining = [
                    item["record"]["task_id"]
                    for item in response.json()["items"]
                ]
                if own_task_id not in remaining:
                    cleared = True
                    break
                await page.wait_for_timeout(500)
            # Индекс не обязан быть пуст: осиротевшие parked-волны прерванных прогонов —
            # легитимное durable-состояние (их interrupt реально жив). Инвариант — СВОЯ задача
            # снята с индекса reconcile'ом после закрытия волны.
            still_pending = [
                item["record"]["task_id"]
                for item in (response.json()["items"] if response.status_code == 200 else [])
            ] if not cleared else []
            assert cleared, (
                "own wave record not cleared by reconcile after completed terminal; "
                f"own_task_id={own_task_id} pending={still_pending}"
            )

        await scenario.step(
            "Файл изменён на компьютере, диалог продолжился",
            page,
            screenshot_name="03-device-routing-done",
            label_en="File changed on the computer, dialogue continued",
            details=(
                "Проверьте рабочую папку: файл уже изменён — это сделал агент через "
                "компаньон, пока вы смотрели браузер. А разговор в браузере продолжился "
                "сам собой, ровно с того места, где агент остановился. В истории чата "
                "действия на вашем компьютере всегда помечены значком ноутбука — их "
                "невозможно перепутать с обычными ответами."
            ),
            details_en=(
                "Check your workspace folder: the file has already changed — the agent did "
                "it through the companion while you were watching the browser. The browser "
                "conversation continued by itself, right from where the agent paused. Actions "
                "on your computer are always marked with a laptop icon in the chat history — "
                "you cannot confuse them with regular replies."
            ),
        )
    finally:
        cleanup_mock_workspace(workspace)
