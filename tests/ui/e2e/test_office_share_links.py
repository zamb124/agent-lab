"""E2E: публичные ссылки на каталог и документ Office."""

from __future__ import annotations

import re

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.office_e2e_helpers import (
    office_api_create_catalog,
    office_api_upload_txt,
    office_e2e_catalog_context_action,
    office_e2e_open_with_namespace,
    office_e2e_select_catalog,
)
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder


@pytest.mark.scenario(
    service="office",
    tag="access",
    doc_slug="share-catalog-and-document",
    title="Office: доступ и публичная ссылка",
    title_en="Office: access and public link",
    description=(
        "**Для чего:** Настройте доступ к каталогу или поделитесь отдельным документом.\n\n"
        "**Какие проблемы решает:** публичная ссылка открывает документ даже без аккаунта — удобно "
        "для клиентов и партнёров; перевыпуск ссылки мгновенно отзывает доступ, если она попала не "
        "туда.\n\n"
        "**Результат:** доступ выдан точечно, ссылка скопирована и готова к отправке."
    ),
    description_en=(
        "**Purpose:** Share a folder or grant access to one document.\n\n"
        "**Problems solved:** the public link opens the document even without an account — convenient "
        "for clients and partners; reissuing the link instantly revokes access if it leaked.\n\n"
        "**Result:** access granted pointwise, link copied and ready to send."
    ),
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(300)
async def test_office_share_catalog_and_document(
    scenario: ScenarioRecorder,
    office_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
    office_client_http,
    auth_headers_system,
    auth_token_system: str,
    frontend_di,
) -> None:
    catalog_title = f"share-{unique_id}"
    doc_title = f"PublicDoc {unique_id}"
    namespace = await office_e2e_open_with_namespace(
        office_ui, ui_page_system, unique_id, suffix="share", di=frontend_di
    )
    catalog_id = await office_api_create_catalog(
        office_ui.origin, auth_token_system, unique_id, namespace=namespace, title_prefix="share"
    )
    file_id = await office_api_upload_txt(
        office_client_http,
        auth_headers_system,
        namespace=namespace,
        catalog_id=catalog_id,
        title=doc_title,
    )
    await ui_page_system.reload(wait_until="domcontentloaded")
    await office_e2e_select_catalog(ui_page_system, catalog_title)
    await scenario.step(
        "Каталог с документом готов",
        ui_page_system,
        label_en="Catalog with document ready",
        screenshot_name="catalog-with-document-ready",
        details="Каталог с документом внутри готов к работе: структура создана, файл на месте. Теперь с ним можно работать — открывать, делиться, индексировать.",
        details_en="The catalog with a document inside is ready: structure created, file in place. Now you can work with it — open, share, index.",
        focus=None,
    )
    await office_e2e_catalog_context_action(ui_page_system, catalog_title, "Доступ", "Access")
    access_modal = ui_page_system.locator("office-access-modal")
    await expect(access_modal).to_be_visible(timeout=30000)
    await scenario.step(
        "Окно доступа к каталогу",
        ui_page_system,
        label_en="Catalog access modal",
        screenshot_name="catalog-access-modal",
        details="Окно доступа показывает, кто видит этот каталог. Добавьте коллегу из списка — и он сразу получит доступ ко всем документам внутри, без отдельных приглашений на каждый файл.",
        details_en="The access window shows who can see this catalog. Add a colleague from the list — and they instantly get access to all documents inside, without separate invitations for each file.",
        focus=access_modal,
    )
    link_switch = (
        access_modal.locator(".switch-row")
        .filter(has_text=re.compile("Любой по ссылке|Anyone with the link"))
        .locator("platform-switch")
        .first
    )
    await expect(link_switch).to_be_visible(timeout=15000)
    switch_control = link_switch.get_by_role("switch")
    if await switch_control.get_attribute("aria-checked") != "true":
        await link_switch.click()
    rotate_btn = access_modal.get_by_role(
        "button", name=re.compile("Обновить ссылку|Rotate link")
    ).first
    await expect(rotate_btn).to_be_visible(timeout=15000)
    await scenario.step(
        "Публичная ссылка включена",
        ui_page_system,
        label_en="Public link enabled",
        screenshot_name="public-link-enabled",
        details="Публичная ссылка активна — документ теперь доступен любому, у кого есть ссылка, даже без аккаунта. Удобно отправить файл клиенту или партнёру.",
        details_en="The public link is active — the document is now available to anyone with the link, even without an account. Convenient for sending a file to a client or partner.",
        focus=link_switch,
    )
    await access_modal.get_by_role("button", name=re.compile("Сохранить|Save")).click()
    await expect(access_modal).to_be_hidden(timeout=45000)
    await office_e2e_catalog_context_action(ui_page_system, catalog_title, "Доступ", "Access")
    access_modal = ui_page_system.locator("office-access-modal")
    await expect(access_modal).to_be_visible(timeout=30000)
    rotate_btn = access_modal.get_by_role(
        "button", name=re.compile("Обновить ссылку|Rotate link")
    ).first
    await expect(rotate_btn).to_be_visible(timeout=30000)
    link_url = access_modal.locator(".link-url")
    for _attempt in range(3):
        await rotate_btn.click()
        try:
            await expect(link_url).to_be_visible(timeout=20000)
            break
        except AssertionError:
            if _attempt == 2:
                raise
            await ui_page_system.wait_for_timeout(500)
    await access_modal.get_by_role(
        "button", name=re.compile("Скопировать ссылку|Copy link|Copy share link")
    ).click()
    await scenario.step(
        "Ссылка скопирована",
        ui_page_system,
        label_en="Link copied",
        screenshot_name="link-copied",
        wait_for_toasts=True,
        details="Ссылка в буфере обмена — вставляйте в мессенджер или письмо. Получатель откроет документ в браузере, ничего устанавливать не нужно.",
        details_en="The link is in the clipboard — paste it into a messenger or email. The recipient opens the document in a browser, nothing to install.",
        focus=access_modal.get_by_role(
            "button", name=re.compile("Скопировать ссылку|Copy link|Copy share link")
        ),
    )
    await rotate_btn.click()
    await expect(access_modal.locator(".link-url")).to_be_visible(timeout=30000)
    await scenario.step(
        "Ссылка обновлена",
        ui_page_system,
        label_en="Link rotated",
        screenshot_name="link-rotated",
        details="Ссылка перевыпущена: старая перестала работать, действует только новая. Так отзывают доступ, если ссылка попала не туда.",
        details_en="The link is reissued: the old one stopped working, only the new one is valid. This is how access is revoked if a link leaked.",
        focus=access_modal.locator(".link-url"),
    )
    link_switch = (
        access_modal.locator(".switch-row")
        .filter(has_text=re.compile("Любой по ссылке|Anyone with the link|ссылке", re.I))
        .locator("platform-switch")
        .first
    )
    await link_switch.get_by_role("switch").click()
    await scenario.step(
        "Публичная ссылка отключена",
        ui_page_system,
        label_en="Public link disabled",
        screenshot_name="public-link-disabled",
        details="Публичная ссылка отключена — внешний доступ закрыт, документ снова виден только участникам. Старые ссылки перестают работать мгновенно.",
        details_en="The public link is off — external access closed, the document is again visible only to members. Old links stop working instantly.",
        focus=link_switch,
    )
    await access_modal.get_by_role("button", name=re.compile("Сохранить|Save")).click()
    await expect(access_modal).to_be_hidden(timeout=45000)
    row = ui_page_system.locator("platform-file-row").filter(has_text=doc_title).first
    await row.locator("office-entry-actions-menu button.trigger").click()
    await ui_page_system.locator("office-entry-actions-menu .item").filter(has_text="Доступ").click()
    doc_access = ui_page_system.locator("office-access-modal")
    await expect(doc_access).to_be_visible(timeout=30000)
    await scenario.step(
        "Доступ к отдельному документу",
        ui_page_system,
        label_en="Document-level access",
        screenshot_name="document-level-access",
        details=(
            "**Демонстрация результата.** Доступ можно выдать точечно — на один документ, не открывая весь "
            "каталог. Остальные файлы каталога останутся закрытыми для этого участника.\n\n"
            "**Итог.** При выдаче прав проверяйте, что выбрано в окне доступа — папка или конкретный файл."
        ),
        details_en=(
            "**Result demonstration.** Access can be granted pointwise — to a single document without opening "
            "the whole catalog. The catalog's other files stay closed for this member.\n\n"
            "**Summary.** Before granting access, check whether the sharing dialog names a folder or a single "
            "file."
        ),
        focus=None,
    )
    _ = file_id
