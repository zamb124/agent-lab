"""Страница «Адреса» — админ-правки справочника в реальном браузере.

Продовый путь: Chromium + auth-cookie владельца компании, SPA geo на
:9028, поиск/правки идут боевым контрактом (WS→op→PostGIS/оверлеи).
Данные — поколение из micro.osm (geo_worker стека) + ручной адрес,
созданный и скрытый самим тестом.

Покрытие: загрузка страницы и поиска, таблица результатов, модалка
редактора (platform-field + platform-map с draggable-маркером), патч
housenumber с записью в аудит, вкладка «Аудит правок», откат правки,
создание и скрытие ручного адреса.
"""

from __future__ import annotations

import pytest
from playwright.async_api import Page, expect

from tests.ui.apps import SERVICE_UI_REGISTRY
from tests.ui.harness import AppUI, ui_form_submit, ui_set_platform_field, ui_wait_ws_open
from tests.ui.scenario_doc import ScenarioRecorder

pytestmark = pytest.mark.usefixtures("geo_directory_ready")

_GEO_UI = AppUI(SERVICE_UI_REGISTRY["geo"])


async def _open_addresses(page: Page) -> None:
    _ = await page.goto(f"{_GEO_UI.spa_url()}addresses", wait_until="load")
    await expect(page.locator("geo-app")).to_be_visible(timeout=30_000)
    await expect(page.locator("geo-addresses-page")).to_be_visible(timeout=30_000)
    await ui_wait_ws_open(page)


async def _search(page: Page, q: str) -> None:
    field = page.locator("geo-addresses-page .search-box platform-field")
    await ui_set_platform_field(field, q)


@pytest.mark.scenario(
    service="geo",
    tag="addresses",
    doc_slug="admin-edit-address",
    timeout_seconds=90,
    title="Geo: правка адреса администратором",
    description=(
        "**Для чего:** Исправьте адрес в справочнике и проверьте сохранённую запись.\n\n"
        "**Какие проблемы решает:** администратор может найти запись, внести обоснованную правку, "
        "проверить аудит и безопасно отменить изменение.\n\n"
        "**Результат:** адрес исправлен, изменение видно в аудите, затем исходное значение "
        "восстановлено."
    ),
    title_en="Geo: admin edits an address",
    description_en=(
        "**Purpose:** Correct a directory address and verify the saved entry.\n\n"
        "**Problems solved:** an administrator can find a record, make a reasoned edit, inspect the "
        "audit trail, and safely undo the change.\n\n"
        "**Result:** the address is corrected, the change appears in the audit trail, and the "
        "original value is restored."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_admin_edit_audit_and_revert_address(
    scenario: ScenarioRecorder,
    ui_page_system: Page,
) -> None:
    page = ui_page_system
    _ = await page.add_init_script(
        "localStorage.setItem('platform:core:pwa_banner_dismissed', 'true');"
    )
    await _open_addresses(page)
    await scenario.step(
        "Откройте справочник адресов",
        page,
        screenshot_name="addresses-directory",
        label_en="Open the address directory",
        details=(
            "Откройте раздел «Адреса». Вверху находятся строка поиска и вкладки "
            "справочника и аудита; таблица заполнится после поискового запроса."
        ),
        details_en=(
            "Open the «Addresses» section. The search field and directory and "
            "audit tabs are at the top; the table fills after a search."
        ),
        focus=None,
    )

    await _search(page, "Тверская")
    rows = page.locator("geo-addresses-page tbody tr")
    await expect(rows.first).to_contain_text("Тверская", timeout=10_000)
    await scenario.step(
        "Найдите адрес на Тверской улице",
        page,
        screenshot_name="address-search-results",
        label_en="Find an address on Tverskaya Street",
        details=(
            "Введите «Тверская» в строку поиска. В таблице появятся подходящие "
            "адреса; выберите первую строку для исправления."
        ),
        details_en=(
            "Enter «Tverskaya» in the search field. Matching addresses appear "
            "in the table; choose the first row to correct."
        ),
        focus=page.locator("geo-addresses-page .search-box platform-field"),
    )

    await rows.first.locator(".actions platform-button").first.click()
    modal = page.locator("geo-address-editor-modal")
    await expect(modal).to_be_visible(timeout=10_000)
    await expect(modal.locator("platform-map")).to_be_visible(timeout=15_000)
    await scenario.step(
        "Откройте редактор адреса",
        page,
        screenshot_name="address-editor",
        label_en="Open the address editor",
        details=(
            "Нажмите кнопку редактирования в строке адреса. В окне показаны поля "
            "адреса и мини-карта с маркером, чтобы сверить выбранную точку."
        ),
        details_en=(
            "Click the edit button in the address row. The dialog shows address "
            "fields and a mini-map marker so you can verify the selected point."
        ),
        focus=modal,
    )

    await ui_set_platform_field(modal.locator("platform-field").nth(3), "1Е2А")
    await ui_set_platform_field(modal.locator("platform-field").nth(5), "e2e уточнение")
    await ui_form_submit(modal).click()
    await expect(modal).to_be_hidden(timeout=15_000)
    await expect(
        page.locator("geo-addresses-page tbody tr").first
    ).to_contain_text("1Е2А", timeout=10_000)

    await page.locator("geo-addresses-page .tab").nth(1).click()
    audit_rows = page.locator("geo-addresses-page tbody tr")
    await expect(audit_rows.first).to_contain_text("e2e уточнение", timeout=10_000)
    await scenario.step(
        "Проверьте запись в аудите",
        page,
        screenshot_name="address-audit-entry",
        label_en="Check the audit entry",
        details=(
            "После сохранения откройте вкладку «Аудит правок». Новая строка "
            "показывает исправление, указанную причину и автора изменения."
        ),
        details_en=(
            "After saving, open the «Edit audit» tab. The new row shows the "
            "correction, the supplied reason, and the change author."
        ),
        focus=audit_rows.first,
    )

    await audit_rows.first.locator(".actions platform-button").first.click()
    await page.locator("geo-addresses-page .tab").nth(0).click()
    await _search(page, "Тверская")
    await expect(
        page.locator("geo-addresses-page tbody tr").first
    ).to_contain_text("Тверская улица, 1", timeout=10_000)
    await scenario.step(
        "Отмените правку и проверьте адрес",
        page,
        screenshot_name="address-restored",
        label_en="Revert the edit and verify the address",
        details=(
            "**Демонстрация результата.** Нажмите отмену у записи аудита, "
            "вернитесь в справочник и повторите поиск. В строке снова показан "
            "исходный номер дома «1».\n\n"
            "**Итог.** Теперь вы умеете исправлять адреса, проверять историю "
            "изменений и восстанавливать исходные данные."
        ),
        details_en=(
            "**Result demonstration.** Click revert on the audit entry, return "
            "to the directory, and repeat the search. The row shows the original "
            "house number «1» again.\n\n"
            "**Summary.** You can now correct addresses, inspect their change "
            "history, and restore source data."
        ),
        focus=page.locator("geo-addresses-page tbody tr").first,
    )


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_admin_creates_and_hides_manual_address(ui_page_system: Page) -> None:
    """Ручной адрес: create → виден в поиске → hide → пропал из выдачи."""
    page = ui_page_system
    _ = await page.add_init_script(
        "localStorage.setItem('platform:core:pwa_banner_dismissed', 'true');"
    )
    await _open_addresses(page)

    await page.locator("geo-addresses-page page-header platform-button").click()
    modal = page.locator("geo-address-editor-modal")
    await expect(modal).to_be_visible(timeout=10_000)

    fields = modal.locator("platform-field")
    await ui_set_platform_field(fields.nth(0), "Тестовая улица, 7")
    await ui_set_platform_field(fields.nth(1), "Москва")
    await ui_set_platform_field(fields.nth(2), "Тестовая улица")
    await ui_set_platform_field(fields.nth(3), "7")
    await ui_set_platform_field(fields.nth(4), "")
    await ui_set_platform_field(fields.nth(5), "moscow")
    await ui_set_platform_field(fields.nth(6), "e2e create")

    await expect(modal.locator("platform-map")).to_be_visible(timeout=15_000)
    # Холст появляется до загрузки стиля и подключения обработчика выбора точки.
    canvas = modal.locator("platform-map .pm-wrap.ready canvas").first
    await canvas.click(timeout=20_000)
    await expect(ui_form_submit(modal)).to_be_enabled()
    await ui_form_submit(modal).click()
    await expect(modal).to_be_hidden(timeout=15_000)

    await _search(page, "Тестовая")
    row = page.locator("geo-addresses-page tbody tr", has_text="Тестовая")
    await expect(row.first).to_contain_text("manual", timeout=10_000)

    await row.first.locator(".actions platform-button").nth(1).click()
    await expect(
        page.locator("geo-addresses-page tbody tr", has_text="Тестовая")
    ).to_have_count(0, timeout=10_000)
