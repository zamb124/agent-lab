"""Реальный путь от выбора заказчика до сверки скачанного договора на тестовом стенде."""

import re
from collections.abc import Awaitable, Callable
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

import pymupdf
import pytest
from httpx2 import AsyncClient
from playwright.async_api import Locator, Page, expect

from apps.frontend.di import FrontendDi
from apps.idle.tasks.payment_sync_tasks import check_receipts, recover_notification
from core.identity.agreements import Offer, document_copy
from core.identity.authority import set_workspace_hold
from core.models.balance_entry import BalanceEntry
from core.models.i18n_models import Language
from core.models.identity_models import Company, LegalRecord
from core.models.payment_models import CreatePaymentResponse, ReceiptCopies
from core.models.payment_notification import PaymentNotification
from core.models.payment_transaction import PaymentTransaction
from core.platform_brand.resolver import resolve_brand
from core.types import parse_json_array, parse_json_object, require_json_object
from core.utils.time import format_instant, utcnow
from core.worktracker.models import UserActor, WorkQueue
from scripts.tools.legal_evidence import verify_export
from tests.fixtures.agreements import business_workspace, checkout_request
from tests.fixtures.auth import Principal, principal_without_email
from tests.fixtures.payments import pending_card, signed_event
from tests.ui.e2e.platform_menu import (
    open_mobile_user_menu,
    open_profile,
    open_received_agreement,
    open_user_menu,
)
from tests.ui.e2e.sync_e2e_helpers import sync_e2e_dismiss_pwa_install_banner
from tests.ui.e2e.ui_gallery import OUT, SYSTEM_FRONTEND, capture_screen
from tests.ui.e2e.worktracker_e2e_helpers import worktracker_claim_task
from tests.ui.harness import AppUI, dismiss_cookie_banner, ui_form_submit

pytestmark = [pytest.mark.asyncio, pytest.mark.e2e, pytest.mark.timeout(120)]

_COMPANIES = "/frontend/api/companies"
_LEGAL_NAME = "ООО «Мастерская Маяк»"


async def _view(page: Page, width: int) -> None:
    await page.set_viewport_size({"width": width, "height": 900 if width > 480 else 736})
    await page.emulate_media(reduced_motion="reduce")


async def _screen(page: Page, name: str, root: Locator) -> None:
    await expect(root).to_be_visible()
    assert page.viewport_size
    width = page.viewport_size["width"]
    await capture_screen(page, OUT / "contracts" / f"{name}-{width}.png")
    assert await page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
    measurement = await root.evaluate_handle("""root => {
        const issues = [];
        function visit(node) {
            if (node.shadowRoot) visit(node.shadowRoot);
            for (const el of node.children) {
                if (el.clientWidth && el.scrollWidth > el.clientWidth + 2 &&
                    el.matches('.modal-content, .agreement, .choices, .archive, .bool-row, button, .save, summary, code, .agreement-text')) {
                    issues.push([el.localName, el.className, el.scrollWidth, el.clientWidth]);
                }
                visit(el);
            }
        }
        visit(root);
        return issues;
    }""")
    try:
        assert await measurement.evaluate("issues => issues.length === 0"), await measurement.json_value()
    finally:
        await measurement.dispose()


async def _open_draft(page: Page, app: AppUI, width: int) -> Locator:
    await _view(page, width)
    _ = await page.add_init_script("localStorage.setItem('platform:core:pwa_banner_dismissed', 'true')")
    _ = await page.goto(f"{app.origin}/dashboard", wait_until="domcontentloaded")
    if width <= 480:
        menu = await open_mobile_user_menu(page)
        await menu.locator(".company-picker-toggle").click()
        await expect(menu.locator(".company-picker-item--create")).to_contain_text("Создать компанию")
        await menu.locator(".company-picker-item--create").click()
    else:
        menu = await open_user_menu(page)
        await menu.locator("[data-menu-action='company-selector']").click()
        await expect(menu.locator(".company-create-item")).to_contain_text("Создать компанию")
        await menu.locator(".company-create-item").click()
    modal = page.locator("company-modal")
    await expect(modal).to_be_visible()
    return modal


async def _download_receipt(page: Page, entry: Locator, case: str, digest: str) -> str:
    link = entry.locator("a.print")
    await link.scroll_into_view_if_needed()
    await expect(link).to_be_in_viewport(ratio=1)
    await link.focus()
    async with page.expect_download() as downloading:
        await link.press("Enter")
    saved = await downloading.value
    assert saved.suggested_filename.endswith(".pdf")
    path = OUT / "receipts" / f"{case}.pdf"
    path.parent.mkdir(parents=True, exist_ok=True)
    await saved.save_as(path)
    with pymupdf.open(path) as document:
        assert all(any(marker in str(sheet.get_text()) for marker in ("ТЕСТОВЫЙ ЭКЗЕМПЛЯР", "TEST COPY"))
                   for sheet in document)
        printed = "".join(str(sheet.get_text(clip=pymupdf.Rect(0, 80, 595, 782))) for sheet in document)
        assert all(sheet.rect.contains(pymupdf.Rect(block[:4])) for sheet in document for block in sheet.get_text("blocks"))
    assert digest in printed and "UTC" in printed
    await link.press("Tab")
    proof = entry.locator(".proof > summary")
    await expect(proof).to_be_focused()
    await proof.press("Enter")
    await expect(entry.locator(".save")).to_be_visible()
    return printed


async def _check_archive(
    page: Page, kind: str, role: str, name: str, text: str, digest: str, destination: Path,
) -> None:
    modal = await open_profile(page)
    entry = await open_received_agreement(modal, name)
    await expect(entry.locator(".agreement-text")).to_have_text(text)
    await expect(entry.locator("time")).to_have_attribute("datetime", re.compile(r"\d{4}-"))
    for width in (1440, 320):
        await _view(page, width)
        await entry.scroll_into_view_if_needed()
        await _screen(page, f"{'proxy' if role == 'proxy' else kind}-archive", modal.locator("platform-agreement-archive"))
    printed = await _download_receipt(page, entry, role if kind == "company" else kind, digest)
    assert name in printed
    assert "".join(text.split()) in "".join(printed.split())
    if role == "director":
        await entry.locator("button.save").scroll_into_view_if_needed()
        await _screen(page, "company-proof", entry)
    async with page.expect_download() as downloading:
        await entry.locator("button.save").click()
    download = await downloading.value
    # Chromium runs in a separate container on the shared test stack.
    await download.save_as(destination)
    copy = parse_json_object(destination.read_bytes())
    assert isinstance(copy["original"], str) and isinstance(copy["record"], str)
    assert verify_export(copy) == (copy["sha256"],)
    assert copy["original_sha256"] == digest and str(copy["sha256"]) in printed
    original = require_json_object(parse_json_object(copy["original"])["data"])
    assert require_json_object(original["presentation"])["text"] == text
    assert require_json_object(original["party"])["kind"] == kind
    assert require_json_object(original["party"])["authority"] == role
    if kind in ("company", "entrepreneur"):
        assert require_json_object(original["party"])["registered_name"] == (
            _LEGAL_NAME if kind == "company" else "ИП Маяк М. М."
        )
    assert "review_id" not in original
    assert require_json_object(parse_json_object(copy["record"])["data"])["received_at"]


@pytest.mark.parametrize(("kind", "role", "width"), [
    ("personal", "self", 1440), ("company", "director", 390), ("company", "proxy", 320),
    ("entrepreneur", "self", 320), ("self_employed", "self", 390),
])
async def test_workspace_customer_to_receipt(
    frontend_ui: AppUI, ui_page_system: Page, unique_id: str,
    kind: str, role: str, width: int, tmp_path: Path,
) -> None:
    page = ui_page_system
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    modal = await _open_draft(page, frontend_ui, width)
    variant = "proxy" if role == "proxy" else kind
    name = f"Мастерская Маяк {unique_id[:6]}"
    fields = modal.locator("platform-field input")
    submit = ui_form_submit(modal)
    await fields.first.fill(name)
    await expect(fields.nth(1)).to_have_value(re.compile("masterskaya-mayak-.+"))
    await expect(submit).to_be_disabled()
    company = modal.locator('[data-option="company"]')
    personal = modal.locator('[data-option="personal"]')
    await expect(personal).to_have_accessible_name("Физическое лицо")
    await expect(company).to_have_accessible_name("Юридическое лицо")
    await expect(modal.locator('[data-option][aria-pressed="true"]')).to_have_count(0)
    if kind == "company":
        await company.click()
        await modal.locator('[data-option="proxy"]').click()
        await fields.nth(2).fill("12345")
        await expect(submit).to_be_disabled()
    await personal.click()
    await expect(fields).to_have_count(2)
    await expect(modal.locator(".choices")).to_have_count(1)
    await expect(submit).to_be_enabled()
    party = {"kind": kind, "authority": "self", "inn": "", "registered_name": ""}
    if kind == "company":
        await company.click()
        await expect(fields.nth(2)).to_have_value("")
        await expect(modal.locator('[data-option="proxy"]')).to_have_attribute("aria-pressed", "false")
        party = {"kind": kind, "authority": role, "inn": str(int(unique_id[:8], 16)).zfill(10)}
        await expect(fields.nth(2)).to_have_attribute("inputmode", "numeric")
        await fields.nth(2).fill(party["inn"])
        party["registered_name"] = _LEGAL_NAME
        await fields.nth(3).fill(_LEGAL_NAME)
        await expect(submit).to_be_disabled()
        await modal.locator(f'[data-option="{role}"]').click()
    elif kind != "personal":
        await modal.locator(f'[data-option="{kind}"]').click()
        await expect(modal.locator('[data-option="director"]')).to_have_count(0)
        if kind == "entrepreneur":
            party["inn"] = "123456789012"
            party["registered_name"] = "ИП Маяк М. М."
            await fields.nth(2).fill(party["inn"][:10])
            await fields.nth(3).fill(party["registered_name"])
            await expect(submit).to_be_disabled()
            await fields.nth(2).fill(party["inn"])
        else:
            await expect(fields).to_have_count(2)
    await expect(submit).to_be_enabled()
    slug = await fields.nth(1).input_value()
    for size in (1440, 390, 320):
        await _view(page, size)
        await _screen(page, f"{variant}-draft", modal)
    await _view(page, width)
    await submit.click()
    agreement = modal.locator(".agreement")
    await expect(agreement).to_be_visible()
    checks = agreement.locator(".bool-row")
    await expect(checks).to_have_count(2 if kind == "company" else 1)
    if kind == "company":
        await expect(modal.locator(".agreement-header")).to_contain_text(_LEGAL_NAME)
        await expect(modal.get_by_text("Проверить статус")).to_have_count(0)
    await expect(submit).to_be_disabled()
    await checks.first.click()
    await modal.locator(".agreement-header button").click()
    await expect(fields.first).to_have_value(name)
    await expect(fields.nth(1)).to_have_value(slug)
    if kind == "company":
        await expect(fields.nth(2)).to_have_value(party["inn"])
        await expect(modal.locator(f'[data-option="{role}"]')).to_have_attribute("aria-pressed", "true")
    async with page.expect_response(f"**{_COMPANIES}/offer") as offered:
        await submit.click()
    response = await offered.value
    assert require_json_object(response.request.post_data_json)["party"] == party
    offer = Offer.model_validate_json(await response.body())
    await expect(submit).to_be_disabled()
    await expect(agreement.get_by_role("switch", checked=False)).to_have_count(2 if kind == "company" else 1)
    age = agreement.get_by_role("switch", name=offer.adult_label, exact=True)
    await age.press("Space")
    await expect(age).to_be_checked()
    if kind == "company":
        await expect(submit).to_be_disabled()
        await agreement.get_by_role("switch", name=offer.authority_label, exact=True).click()
    await expect(submit).to_be_enabled()
    await expect(submit).to_have_accessible_name(offer.action)
    await expect(agreement.locator("time")).to_have_attribute("datetime", format_instant(offer.expires_at))
    for size in (1440, 390, 320):
        await _view(page, size)
        await _screen(page, f"{variant}-terms", modal)
        await expect(submit).to_be_in_viewport(ratio=1)
    summary = agreement.locator("summary")
    await summary.press("Enter")
    text_area = agreement.locator(".agreement-text")
    await expect(text_area).to_have_text(offer.text)
    await _screen(page, f"{variant}-full", modal)
    if kind == "personal" or role == "proxy":
        await summary.press("Tab")
        await expect(text_area).to_be_focused()
        await text_area.press("End")
        await text_area.evaluate("""async el => {
            for (let i=0; i<120 && el.scrollTop + el.clientHeight < el.scrollHeight - 2; i++)
                await new Promise(resolve => requestAnimationFrame(resolve));
        }""")
        assert await text_area.evaluate("el => el.scrollTop + el.clientHeight >= el.scrollHeight - 2")
        await text_area.press("Tab")
        policy = agreement.get_by_role("link")
        await expect(policy).to_be_focused()
        async with page.context.expect_page() as opened:
            await policy.press("Enter")
        privacy = await opened.value
        try:
            await expect(privacy.locator("legal-page h1")).to_be_visible(timeout=20000)
            assert await privacy.evaluate("window.opener === null")
        finally:
            await privacy.close()
        await expect(age).to_be_checked()
        await expect(submit).to_be_enabled()
        await expect(text_area).to_have_text(offer.text)
        if role == "proxy":
            await expect(agreement.get_by_role("switch", name=offer.authority_label, exact=True)).to_be_checked()
        await _screen(page, variant + "-policy-return", modal)
    await _view(page, 1440)
    async with page.expect_response(f"**{_COMPANIES}") as creation:
        await submit.click()
    result = await creation.value
    assert result.ok
    assert require_json_object(result.request.post_data_json)["confirmation"] == {
        "offer_id": offer.offer_id, "digest": offer.digest, "adult": True,
        "accepted": True, "authorized": kind == "company",
    }
    await page.wait_for_url(f"**://{slug}.*/**", timeout=30000)
    copy_path = tmp_path / "agreement.json"
    await _check_archive(page, kind, role, name, offer.text, offer.digest, copy_path)
    if role == "director":
        company_record = await Company.by_subdomain(slug)
        assert company_record
        receipt = await LegalRecord.get(str(company_record.metadata["agreement_id"]))
        assert receipt
        await set_workspace_hold(receipt, actor_id="test-incident", held=True)
        workspace_url = frontend_ui.company_origin(slug)
        await page.context.add_cookies([{"name": "language", "value": "ru", "url": workspace_url + "/"}])
        # The shared page fixture sets light on every navigation. Apply the test preference at startup.
        _ = await page.add_init_script("""
            localStorage.setItem('platform:core:theme', sessionStorage.getItem('notice-theme') || 'dark')
        """)
        blocked = await page.goto(f"{workspace_url}/dashboard", wait_until="domcontentloaded")
        assert blocked and blocked.status == 403 and "no-store" in blocked.headers["cache-control"]
        await expect(page.get_by_role("heading", level=1)).to_have_text("Доступ к компании приостановлен")
        download = page.get_by_role("link", name="Скачать документы")
        support = page.get_by_role("link", name="Написать в поддержку")
        for size, theme in ((1440, "dark"), (320, "light")):
            await _view(page, size)
            if theme == "light":
                await page.evaluate("sessionStorage.setItem('notice-theme', 'light')")
                _ = await page.reload(wait_until="domcontentloaded")
            await expect(page.locator("html")).to_have_attribute("data-theme", theme)
            await expect(download).to_be_in_viewport(ratio=1)
            await expect(support).to_be_in_viewport(ratio=1)
            await _screen(page, "workspace-paused", page.get_by_role("main"))
        async with page.expect_download() as downloading:
            await download.click()
        archive = tmp_path / "paused.json"
        await (await downloading.value).save_as(archive)
        downloaded = parse_json_array(archive.read_bytes())
        personal_copy = parse_json_object(copy_path.read_bytes())
        assert personal_copy in downloaded
        reference, = verify_export(personal_copy)
        assert reference in verify_export(downloaded, reference)
        await support.click()
        await page.wait_for_url("**/support")
    assert not errors, errors


@pytest.mark.parametrize("route", ["terms", "policy", "cookies", "consent/cookies"])
async def test_public_documents(frontend_ui: AppUI, ui_page_anonymous: Page, route: str) -> None:
    page = ui_page_anonymous
    await _view(page, 1440)
    _ = await page.goto(f"{frontend_ui.apex_origin}/{route}", wait_until="domcontentloaded")
    doc = page.locator("legal-page")
    await expect(doc.locator("h1")).to_be_visible(timeout=20000)
    await expect(doc.locator(".marketing-prose p").first).to_be_visible()
    await dismiss_cookie_banner(page)
    for width in (1440, 320):
        await _view(page, width)
        await _screen(page, route.replace("/", "-"), doc.locator(".marketing-content"))
        assert await doc.locator(".marketing-prose").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
        if route == "policy":
            host = doc.locator(".marketing-prose li").filter(has_text="HOSTKEY")
            await expect(host).to_have_count(1)
            await expect(host).to_contain_text("Резервные копии")
            await expect(doc).not_to_contain_text("Yandex Cloud")
            await host.evaluate("el => el.scrollIntoView({block: 'center', behavior: 'instant'})")
            await _screen(page, "policy-hosting", doc.locator(".marketing-content"))
            await page.evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
    namespace = {"policy": "privacy", "consent/cookies": "cookie_consent"}.get(route, route)
    canonical = document_copy(resolve_brand(frontend_ui.domain), Language.RU, namespace)
    visible = await doc.locator(".marketing-content").evaluate("""root =>
        Array.from(root.querySelectorAll('h1,h2,p,li'), el =>
            (el.matches('li') ? '• ' : '') + el.innerText).join(' ')
    """)
    assert " ".join(visible.split()) == " ".join(canonical.split())
    await page.evaluate("document.documentElement.style.fontSize = '200%'")
    for selector in (".logo", ".theme-toggle", ".lang-option:not(.active)", ".header-actions .login-btn", ".burger"):
        await expect(doc.locator("landing-header").locator(selector)).to_be_in_viewport(ratio=1)
    await _screen(page, route.replace("/", "-") + "-large", doc.locator(".marketing-content"))
    assert await doc.locator(".marketing-prose").evaluate("el => el.scrollWidth <= el.clientWidth + 1")


async def test_request_deletion(frontend_ui: AppUI, ui_page_system: Page, unique_id: str) -> None:
    page = ui_page_system
    await _view(page, 1440)
    _ = await page.goto(f"{frontend_ui.origin}/dashboard", wait_until="domcontentloaded")
    modal = await open_profile(page)
    deletion = modal.locator("platform-account-deletion")
    await deletion.locator("summary").click()
    await _view(page, 320)
    submit = deletion.locator("platform-button button")
    await expect(submit).to_be_disabled()
    email = deletion.locator("input").first
    await email.fill("invalid")
    await deletion.locator(".bool-row").click()
    await submit.click()
    await expect(deletion.locator("form")).to_be_visible()
    await email.fill(f"delete-{unique_id}@example.test")
    await expect(submit).to_be_disabled()
    await deletion.locator(".bool-row").click()
    await expect(submit).to_be_enabled()
    await submit.scroll_into_view_if_needed()
    await _screen(page, "deletion-form", deletion)
    async with page.expect_response("**/frontend/api/public/account-deletion") as submitted:
        await submit.click()
    response = await submitted.value
    assert response.status == 202
    assert parse_json_object(await response.text())["accepted"] is True
    await expect(deletion.get_by_role("status")).to_be_visible()
    await expect(deletion.locator("form")).to_have_count(0)
    await _screen(page, "deletion-confirmation", deletion)


async def test_system_ledger_invoice_lookup(
    ui_page_system_admin: Page, frontend_client: AsyncClient, auth_headers: dict[str, str],
    unique_id: str, tmp_path: Path,
) -> None:
    domain = "linnex.io"
    workspace = await business_workspace(frontend_client, auth_headers, unique_id)
    owner = {"Authorization": f"Bearer {workspace.token}", "Host": f"{workspace.company.subdomain}.{domain}"}
    body = await checkout_request(frontend_client, owner, 10900, "invoice")
    result = await frontend_client.post("/frontend/api/billing/topup", headers=owner, json=body)
    assert result.status_code == 200, result.text
    invoice = CreatePaymentResponse.model_validate_json(result.text)
    original = await frontend_client.get(invoice.payment_url, headers=owner)
    assert original.status_code == 200
    await _settle_in_system(ui_page_system_admin, workspace.company, invoice, original.content, tmp_path)


async def _settle_in_system(
    page: Page, company: Company, invoice: CreatePaymentResponse,
    pdf: bytes, tmp_path: Path,
) -> None:
    assert invoice.payment_purpose is not None
    await _view(page, 1440)
    _ = await page.goto(SYSTEM_FRONTEND + "/platform-billing", wait_until="domcontentloaded")
    picker = page.get_by_role("combobox", name="Компания", exact=True)
    await picker.click()
    await picker.fill(company.company_id)
    await page.get_by_role("option").filter(has_text=company.company_id).click()
    await expect(page.locator(".scope-note")).to_contain_text(company.company_id)
    await page.get_by_role("tab", name="Пополнения").click()
    ledger = page.locator("frontend-payment-ledger")
    await expect(ledger).to_be_visible()
    search = ledger.locator(".filters platform-field").first.locator("input")
    await expect(search).to_be_enabled()
    await search.fill(invoice.payment_purpose)
    async with page.expect_response("**/frontend/api/platform-billing/transactions") as response:
        await ledger.get_by_role("button", name="Найти").click()
    found = await response.value
    assert found.status == 200
    payload = require_json_object(found.request.post_data_json)
    assert payload["reference"] == invoice.payment_purpose
    assert payload["company_id"] == company.company_id
    row = ledger.locator("article")
    await expect(row).to_have_count(1)
    await expect(row).to_contain_text(invoice.transaction_id)
    await expect(row).to_contain_text(company.name)
    await expect(row).to_contain_text("Ожидает оплаты")
    confirmation = row.get_by_role("link", name="Зачисление · JSON")
    await expect(confirmation).to_have_count(0)
    initial_balance = company.balance
    async with page.expect_download() as downloaded:
        await row.locator("a[download]").click()
    destination = tmp_path / "invoice.pdf"
    await (await downloaded.value).save_as(destination)
    assert destination.read_bytes() == pdf
    assert destination.read_bytes().startswith(b"%PDF")
    await row.get_by_role("button", name="Сверить перевод").click()
    await page.get_by_role("button", name="Все компании", exact=True).click()
    discard = page.locator("platform-confirm-modal")
    await expect(discard).to_be_visible()
    await discard.get_by_role("button", name="Продолжить сверку", exact=True).click()
    await expect(discard).not_to_be_visible()
    await expect(page.locator(".scope-note")).to_contain_text(company.company_id)
    await expect(row.locator(".match")).to_be_visible()
    await expect(row.get_by_role("button", name=re.compile("Зачислить"))).to_be_disabled()
    for width in (1440, 390, 320):
        await _view(page, width)
        if width == 1440:
            assert await page.locator(".scope-note code").evaluate("el => el.getClientRects().length === 1")
            for identifier in (company.company_id, invoice.transaction_id):
                code = row.locator("code").filter(has_text=identifier)
                await expect(code).to_be_visible()
                assert await code.evaluate("el => el.clientHeight < 2 * parseFloat(getComputedStyle(el).fontSize)")
        else:
            await row.locator(".match").evaluate("el => el.scrollIntoView({block:'center'})")
            await expect(row.get_by_role("button", name=re.compile("Зачислить"))).to_be_in_viewport()
        await _screen(page, "ledger-invoice", ledger)
    form = row.locator(".match")
    inputs = form.locator("platform-field input:visible")
    await expect(inputs.first).to_have_value(invoice.payment_purpose)
    operation = f"op-{invoice.transaction_id[3:16].lower()}"
    await inputs.nth(1).fill(operation)
    await inputs.nth(2).fill("9999999999")
    await inputs.nth(3).fill("10901")
    credit = form.get_by_role("button", name=re.compile("Зачислить"))
    check = form.get_by_role("switch")
    await check.click()
    await expect(credit).to_be_disabled()
    await expect(form.get_by_role("alert")).to_contain_text("Сумма перевода")
    await inputs.nth(3).fill("10900")
    await expect(check).not_to_be_checked()
    await check.click()
    await expect(credit).to_be_enabled()
    endpoint = "/frontend/api/platform-billing/transactions/reconcile"
    async with page.expect_response("**" + endpoint) as mismatch:
        await credit.click()
    assert (await mismatch.value).status == 409
    await expect(form.get_by_role("alert")).to_contain_text("ИНН")
    await expect(check).not_to_be_checked()
    actions = form.locator(".actions")
    await expect(actions).to_be_in_viewport(ratio=1)
    assert await actions.evaluate("""el => Array.from(el.querySelectorAll('button')).every(button => {
        const box = button.getBoundingClientRect();
        let top = document.elementFromPoint(box.x + box.width/2, box.bottom - 3);
        while (top?.shadowRoot) {
            const child = top.shadowRoot.elementFromPoint(box.x + box.width/2, box.bottom - 3);
            if (!child || top === child) break;
            top = child;
        }
        return button.contains(top);
    })""")
    await _screen(page, "ledger-mismatch", ledger)
    await inputs.nth(2).fill("1234567890")
    await check.click()
    unchanged = await Company.get(company.company_id)
    assert unchanged and unchanged.balance == initial_balance
    assert not await LegalRecord.get("settled:" + invoice.transaction_id)

    async with page.expect_response("**" + endpoint) as accepted:
        await credit.click()
    applied = await accepted.value
    assert applied.status == 200, await applied.text()
    assert parse_json_object(await applied.text())["applied"] is True
    await expect(ledger.locator(".feedback")).to_have_text("Пополнение учтено")
    await expect(row).to_contain_text("Зачислено")
    await expect(row).to_contain_text(operation.upper())
    await expect(form).to_have_count(0)
    await expect(row.get_by_role("button", name="Сверить перевод")).to_have_count(0)
    for width in (320, 390, 1440):
        await _view(page, width)
        await row.scroll_into_view_if_needed()
        await _screen(page, "ledger-settled", ledger)
    await expect(confirmation).to_be_visible()
    async with page.expect_download() as downloaded_confirmation:
        await confirmation.click()
    proof = tmp_path / "confirmation.json"
    await (await downloaded_confirmation.value).save_as(proof)
    package = parse_json_object(proof.read_bytes())
    transfer = await LegalRecord.get("settled:" + invoice.transaction_id)
    assert transfer and package["settlement"] == transfer.body
    assert verify_export(package, transfer.digest, invoice=pdf) == (transfer.digest,)
    await search.fill(operation.lower())
    async with page.expect_response("**/frontend/api/platform-billing/transactions") as searched:
        await ledger.get_by_role("button", name="Найти").click()
    assert (await searched.value).status == 200
    await expect(row).to_have_count(1)
    await expect(row).to_contain_text(invoice.transaction_id)
    posted = await Company.get(company.company_id)
    assert invoice.amount == 10900
    assert posted and posted.balance == initial_balance + 10900
    entries = await BalanceEntry.for_company_by_position_asc(company.company_id, after=company.balance_version)
    assert len(entries) == 1
    entry = entries[0]
    assert entry.kind == "invoice" and entry.reference == invoice.transaction_id
    assert entry.actor_id == transfer.actor_id and entry.delta == 10900
    assert entry.balance_after == posted.balance
    assert not await BalanceEntry.discrepancies_by_company_id_asc(company.company_id)


async def _verify_printable_link(page: Page, link: Locator, url: str, receipt_number: str) -> None:
    await expect(link).to_have_count(1, timeout=20000)
    await expect(link).to_have_attribute("href", url)
    await expect(link).to_have_attribute("target", "_blank")
    await expect(link).to_have_attribute("rel", "noopener noreferrer")
    # Only the external register is simulated. Never send test identifiers outside this browser.
    await page.context.route(url, lambda route: route.fulfill(
        status=200, content_type="text/html; charset=utf-8",
        body=f"<html><body><h1>{receipt_number}</h1><p>100.00 RUB</p></body></html>",
    ))
    await link.focus()
    async with page.expect_popup() as popup:
        await link.press("Enter")
    copy = await popup.value
    try:
        await expect(copy).to_have_url(url)
        await expect(copy.locator("body")).to_contain_text(receipt_number)
        assert await copy.evaluate("window.opener === null && document.referrer === ''")
        with pymupdf.open(stream=await copy.pdf(), filetype="pdf") as printed:
            assert len(printed) == 1
            text = printed[0].get_text()
            assert receipt_number in text and "100.00 RUB" in text
    finally:
        await copy.close()


@pytest.mark.parametrize(("personal", "language", "theme"), [(True, "ru", "light"), (False, "en", "dark")])
async def test_card_receipt_in_history(
    frontend_ui: AppUI, frontend_client: AsyncClient, auth_headers: dict[str, str],
    ui_authenticated_page_factory: Callable[[str], Awaitable[Page]], unique_id: str,
    personal: bool, language: str, theme: str,
) -> None:
    workspace = await business_workspace(
        frontend_client, auth_headers, unique_id, domain=frontend_ui.domain, personal=personal,
    )
    slug = workspace.company.subdomain
    assert slug
    card = await pending_card(workspace.company)
    assert (await signed_event(frontend_client, card, "CONFIRMED")).text == "OK"
    page = await ui_authenticated_page_factory(workspace.token)
    await page.add_init_script(f"""
        localStorage.setItem('platform:core:pwa_banner_dismissed', 'true');
        localStorage.setItem('platform:core:locale', '{language}');
        localStorage.setItem('platform:core:theme', '{theme}');
    """)
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    await _view(page, 390)
    await page.goto(frontend_ui.company_origin(slug) + "/billing", wait_until="domcontentloaded")
    billing = page.locator("frontend-billing-page")
    ru = language == "ru"
    row = billing.locator(".history tbody tr").filter(has_text="Т-Банк" if ru else "T-Bank")
    refresh = billing.get_by_role("button", name="Обновить" if ru else "Refresh", exact=True)
    await expect(row).to_contain_text("Чек готовится" if ru else "Receipt pending", timeout=20000)
    await expect(page.locator("html")).to_have_attribute("data-theme", theme)
    await expect(row).to_contain_text("Зачислено" if ru else "Credited")
    displayed_balance = billing.locator(".grid > platform-metric-card").nth(1)
    await expect(displayed_balance).to_contain_text(re.compile(r"150[,.]00"))
    await expect(row.get_by_role("link")).to_have_count(0)
    await row.scroll_into_view_if_needed()
    await _screen(page, f"card-receipt-pending-{language}", row)
    if not ru:
        failed = await signed_event(frontend_client, card, "RECEIPT", extra={
            "Success": False, "ErrorCode": "72", "Url": "https://receipts.example.test/broken",
        })
        assert failed.text == "OK"
        await refresh.click()
        await expect(row).to_contain_text("Receipt unavailable")
        await expect(row.get_by_role("link")).to_have_count(1)
        await expect(row.get_by_role("link", name="Contact support")).to_have_attribute(
            "href", re.compile(r"/sync/support\?from=frontend&topic=topup&private=1$"),
        )
        await _screen(page, "card-receipt-failed-en", row)
        mismatch = await signed_event(frontend_client, card, "RECEIPT", amount=9999, extra={
            "Type": "Income", "Url": "https://receipts.example.test/wrong", "FnNumber": "060123",
            "FiscalDocumentNumber": 1,
        })
        assert mismatch.text == "OK"
        await refresh.click()
        await expect(refresh).to_be_enabled()
        await expect(row.get_by_role("link", name="Open receipt")).to_have_count(0)
        await expect(row.get_by_role("link", name="Contact support")).to_be_visible()
        await expect(displayed_balance).to_contain_text(re.compile(r"150[,.]00"))
    await expect(billing.locator("#receipt-hint")).to_have_count(0)
    target = "https://receipts.example.test/copy/01"
    for _ in range(2):
        result = await signed_event(frontend_client, card, "RECEIPT", extra={
            "Type": "Income", "Url": target, "FnNumber": "060123", "FiscalDocumentNumber": 1,
        })
        assert result.status_code == 200 and result.text == "OK"
    if not ru:
        await refresh.click()
    link = row.get_by_role("link", name="Открыть чек" if ru else "Open receipt")
    await expect(link).to_have_count(1, timeout=20000)
    await expect(link).to_have_accessible_description(re.compile("Печать" if ru else "Print"))
    receipt_help = billing.locator(".receipt-hint").get_by_role("link")
    await expect(receipt_help).to_have_attribute("href", re.compile(r"/sync/support\?from=frontend&topic=topup&private=1$"))
    for width in (320, 360, 390, 768, 1440):
        await _view(page, width)
        await expect(billing.locator("#receipt-hint")).to_be_visible()
        help_box = await receipt_help.bounding_box()
        assert help_box and help_box["height"] >= 44 and help_box["x"] + help_box["width"] <= width + 1
        await link.evaluate("el => el.scrollIntoView({block:'center', behavior:'instant'})")
        await expect(link).to_be_in_viewport(ratio=1)
        box = await link.bounding_box()
        assert box and box["height"] >= 44 and box["width"] >= 44
        await _screen(page, f"card-receipt-ready-{language}", row)
    await _verify_printable_link(page, link, target, "INCOME-01")
    returned = "https://receipts.example.test/copy/02"
    assert (await signed_event(frontend_client, card, "REFUNDED")).text == "OK"
    await refresh.click()
    await expect(row).to_contain_text("Чек возврата готовится" if ru else "Refund receipt pending")
    await expect(displayed_balance).to_contain_text(re.compile(r"(?<![0-9])50[,.]00"))
    await expect(link).to_have_attribute("href", target)
    await expect(row.get_by_role("link")).to_have_count(1)
    await _screen(page, f"card-refund-waiting-{language}", row)
    assert (await signed_event(frontend_client, card, "RECEIPT", extra={
        "Type": "IncomeReturn", "Success": False, "ErrorCode": "72",
    })).text == "OK"
    await refresh.click()
    await expect(row.get_by_role("link", name="Написать в поддержку" if ru else "Contact support")).to_be_visible()
    await expect(row).to_contain_text("Не удалось получить чек возврата" if ru else "Refund receipt unavailable")
    await expect(link).to_have_attribute("href", target)
    await _view(page, 320)
    await row.scroll_into_view_if_needed()
    await _assert_receipt_alignment(row)
    await _screen(page, f"card-refund-error-{language}", row)
    assert (await signed_event(frontend_client, card, "RECEIPT", extra={
        "Type": "IncomeReturn", "Url": returned, "FnNumber": "060123", "FiscalDocumentNumber": 2,
    })).text == "OK"
    await refresh.click()
    await expect(row).to_contain_text("Возврат" if ru else "Refunded")
    await expect(displayed_balance).to_contain_text(re.compile(r"(?<![0-9])50[,.]00"))
    await expect(row.get_by_role("link")).to_have_count(2)
    await expect(link).to_have_attribute("href", target)
    refund = row.get_by_role("link", name="Чек возврата" if ru else "Refund receipt")
    await expect(billing.locator("#receipt-hint")).to_have_count(1)
    await _verify_printable_link(page, refund, returned, "RETURN-02")
    for width in (1440, 320):
        await _view(page, width)
        await refund.evaluate("el => el.scrollIntoView({block:'center', behavior:'instant'})")
        await expect(refund).to_be_in_viewport(ratio=1)
        await _screen(page, f"card-receipt-refund-{language}", row)
    if ru:
        for _ in range(50):
            await pending_card(workspace.company)
        await page.reload(wait_until="domcontentloaded")
        await expect(row).to_have_count(50)
        await expect(link).to_have_count(0)
        older = billing.get_by_role("button", name="Более ранние")
        await older.click()
        await expect(row).to_have_count(1)
        await expect(link).to_have_attribute("href", target)
        await expect(refund).to_have_attribute("href", returned)
        await expect(older).to_be_disabled()
        await billing.locator(".history").evaluate("el => el.scrollIntoView({block:'center', behavior:'instant'})")
        await expect(older).to_be_in_viewport(ratio=1)
        await expect(refund).to_be_in_viewport(ratio=1)
        await _screen(page, "card-receipt-archive", billing.locator(".history"))
        await billing.get_by_role("button", name="Более новые").click()
        await expect(row).to_have_count(50)
        await expect(refund).to_have_count(0)
    current = await Company.get(workspace.company.company_id)
    assert current and current.balance == workspace.company.balance
    assert not errors


@pytest.mark.parametrize("language", ["ru", "en"])
async def test_invoice_history_and_profile_copy(
    frontend_ui: AppUI, frontend_client: AsyncClient, auth_headers: dict[str, str],
    ui_authenticated_page_factory: Callable[[str], Awaitable[Page]], unique_id: str,
    tmp_path: Path, language: str,
) -> None:
    domain = frontend_ui.domain
    workspace = await business_workspace(frontend_client, auth_headers, unique_id, domain=domain)
    slug = workspace.company.subdomain
    assert slug
    owner = {"Authorization": f"Bearer {workspace.token}", "Host": f"{slug}.{domain}"}
    owner["Accept-Language"] = language
    body = await checkout_request(frontend_client, owner, 2499.99, "invoice")
    switched = await frontend_client.post("/frontend/api/billing/topup", json=body,
                                          headers={**owner, "Accept-Language": "ru" if language == "en" else "en"})
    assert switched.status_code == 403
    assert not await LegalRecord.get("order:" + str(body["quote_id"]))
    result = await frontend_client.post("/frontend/api/billing/topup", headers=owner, json=body)
    assert result.status_code == 200, result.text
    invoice = CreatePaymentResponse.model_validate_json(result.text)
    page = await ui_authenticated_page_factory(workspace.token)
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    await _view(page, 1440)
    _ = await page.add_init_script("localStorage.setItem('platform:core:pwa_banner_dismissed', 'true')")
    # A hand-written return URL must never turn a pending invoice into a success.
    url = frontend_ui.company_origin(slug) + "/billing"
    _ = await page.goto(f"{url}?payment=success&transaction_id={invoice.transaction_id}", wait_until="domcontentloaded")
    billing = page.locator("frontend-billing-page")
    row = billing.locator("tbody tr").filter(has_text=invoice.transaction_id)
    await expect(row).to_be_visible(timeout=20000)
    await page.wait_for_url(url)
    await expect(row).to_contain_text("Ожидает оплаты")
    await expect(row).not_to_contain_text("Зачислено")
    await expect(billing.locator('platform-button[slot="actions"]')).to_have_count(1)
    await expect(page.get_by_text("Оплата прошла", exact=False)).to_have_count(0)
    await expect(page.get_by_text("Статус платежа — в истории пополнений.", exact=False)).to_be_hidden(timeout=12000)
    link = row.locator("a[download]")
    for width in (1440, 390, 320):
        await _view(page, width)
        await link.scroll_into_view_if_needed()
        await link.evaluate("el => el.scrollIntoView({block:'center', behavior:'instant'})")
        await expect(link).to_be_in_viewport(ratio=1)
        if language == "ru":
            await _screen(page, "invoice-history", row)
    async with page.expect_download() as downloaded:
        await row.locator("a[download]").click()
    destination = tmp_path / "issued.pdf"
    await (await downloaded.value).save_as(destination)
    pdf = destination.read_bytes()
    assert pdf.startswith(b"%PDF")
    await _view(page, 1440)
    modal = await open_profile(page)
    entry = await open_received_agreement(modal, invoice.transaction_id)
    await expect(entry.locator(".agreement-text")).to_contain_text("ООО «Маяк»")
    await expect(entry.locator(".agreement-text")).to_contain_text("Плательщик" if language == "ru" else "Payer")
    for width in (1440, 320):
        await _view(page, width)
        await entry.scroll_into_view_if_needed()
        await _screen(page, f"invoice-order-{language}", entry)
    printed = await _download_receipt(page, entry, "order-" + language, str(body["digest"]))
    assert invoice.transaction_id in printed and "ООО «Маяк»" in printed
    assert ("Подтверждение заказа" if language == "ru" else "Order confirmation") in printed
    async with page.expect_download() as archived:
        await entry.locator("button.save").click()
    receipt = tmp_path / "invoice.json"
    await (await archived.value).save_as(receipt)
    copy = parse_json_object(receipt.read_bytes())
    assert verify_export(copy, invoice=pdf) == (copy["sha256"],)
    assert copy["original_sha256"] == body["digest"]
    assert not errors, errors
    assert not await LegalRecord.get("settled:" + invoice.transaction_id)
    current = await Company.get(workspace.company.company_id)
    assert current and current.balance == workspace.company.balance


async def _assert_receipt_alignment(row: Locator) -> None:
    notice = await row.locator(".receipt-message").bounding_box()
    action = await row.locator('a[href*="/sync/support"]').bounding_box()
    assert notice and action
    assert abs(notice["x"] - action["x"]) <= 1
    assert action["y"] >= notice["y"] + notice["height"] - 1
    assert action["height"] >= 44


async def _check_private_support(sync_ui: AppUI, page: Page) -> None:
    await _view(page, 390)
    await sync_ui.expect_shell(page)
    await sync_e2e_dismiss_pwa_install_banner(page)
    await expect(page.locator("sync-message-composer")).to_be_visible(timeout=30000)
    await expect(page.locator("sync-support-page")).to_have_count(0)
    audience = page.locator(".support-audience")
    await expect(audience).to_contain_text("только автор")
    assert "topic=topup" in page.url and "from=frontend" in page.url
    for width in (390, 1440):
        await _view(page, width)
        await expect(audience).to_be_in_viewport()
        await _screen(page, "invoice-support", audience)


async def test_issue_from_billing_dialog(
    ui_page_system_admin: Page, frontend_ui: AppUI, frontend_client: AsyncClient, frontend_di: FrontendDi,
    ui_authenticated_page_factory: Callable[[str], Awaitable[Page]], unique_id: str,
    tmp_path: Path,
) -> None:
    domain = frontend_ui.domain
    account = await principal_without_email(frontend_di, unique_id)
    workspace = await business_workspace(frontend_client, account.headers, unique_id, domain=domain)
    slug = workspace.company.subdomain
    assert slug
    page = await ui_authenticated_page_factory(workspace.token)
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    await _view(page, 320)
    _ = await page.add_init_script("localStorage.setItem('platform:core:pwa_banner_dismissed', 'true')")
    _ = await page.goto(frontend_ui.company_origin(slug) + "/billing", wait_until="domcontentloaded")
    billing = page.locator("frontend-billing-page")
    await expect(billing).to_be_visible(timeout=20000)
    endpoint = "/frontend/api/billing/topup"
    topup = billing.get_by_role("button", name="Пополнить баланс")
    action = billing.locator('page-header button[slot]')
    await expect(action).to_have_count(1, timeout=20000)
    await page.evaluate("document.fonts.ready")
    await page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    if await action.get_attribute("slot") == "overflow":
        await billing.locator("page-header .more").click()
    await expect(topup).to_be_in_viewport()
    await _screen(page, "invoice-entry", billing)
    await topup.click()
    dialog = page.locator("frontend-topup-modal")
    field = dialog.get_by_role("spinbutton", name="Сумма")
    submit = ui_form_submit(dialog)
    await expect(field).to_be_visible()
    channels = dialog.get_by_role("group", name="Способ оплаты")
    invoice_method = channels.get_by_role("button", name="По счёту")
    card_method = channels.get_by_role("button", name="Картой")
    await expect(invoice_method).to_have_attribute("aria-pressed", "true")
    await card_method.click()
    await expect(card_method).to_have_attribute("aria-pressed", "true")
    email = dialog.locator('input[type="email"]')
    await expect(email).to_be_visible()
    await email.fill("not-an-address")
    await email.blur()
    await expect(submit).to_be_disabled()
    await email.fill("receipt@example.org")
    await email.blur()
    await expect(submit).to_be_enabled()
    await _screen(page, "card-email", dialog)
    await field.fill("500")
    await field.blur()
    async with page.expect_response("**" + endpoint + "/quote") as card_preview:
        await submit.click()
    card = await card_preview.value
    assert card.status == 200 and card.request.post_data_json == {
        "amount": 500, "method": "card", "receipt_email": "receipt@example.org",
    }
    await expect(dialog.locator(".review")).to_contain_text("receipt@example.org")
    await expect(dialog.locator(".review")).to_contain_text(str(parse_json_object(await card.text())["text"]))
    await _screen(page, "card-preview", dialog)
    await dialog.get_by_role("button", name="Изменить сумму").click()
    await invoice_method.click()
    await expect(email).to_have_count(0)
    await expect(invoice_method).to_have_attribute("aria-pressed", "true")
    await _screen(page, "invoice-amount", dialog)
    await field.fill("99")
    await field.blur()
    await expect(submit).to_be_disabled()
    for amount in (500, 10900):
        await field.fill(str(amount))
        await field.blur()
        await expect(submit).to_be_enabled()
        async with page.expect_response("**" + endpoint + "/quote") as proposal:
            await submit.click()
        quote = await proposal.value
        assert quote.status == 200, await quote.text()
        assert quote.request.post_data_json == {"amount": amount, "method": "invoice"}
        preview = parse_json_object(await quote.text())
        await expect(dialog.locator(".review")).to_contain_text(str(preview["text"]))
        await expect(submit).to_have_accessible_name(str(preview["action"]))
        assert not await LegalRecord.get("order:" + str(preview["quote_id"]))
        if amount == 500:
            await dialog.get_by_role("button", name="Изменить сумму").click()
            await expect(field).to_have_value("500")
    for width in (1440, 320):
        await _view(page, width)
        await expect(submit).to_be_in_viewport(ratio=1)
        await _screen(page, "invoice-preview", dialog)
    async with page.expect_response("**" + endpoint) as confirmed:
        await submit.click()
    response = await confirmed.value
    assert response.status == 200, await response.text()
    assert response.request.post_data_json == {
        "amount": 10900, "method": "invoice", "confirmed": True,
        "quote_id": preview["quote_id"], "digest": preview["digest"],
    }
    invoice = CreatePaymentResponse.model_validate_json(await response.text())
    assert invoice.transaction_id == "LX-" + str(preview["quote_id"]).upper()
    assert invoice.payment_purpose and invoice.transaction_id in invoice.payment_purpose
    await expect(dialog.locator(".issued code")).to_have_text(invoice.transaction_id)
    download = dialog.locator(".issued a[download]")
    await expect(download).to_have_attribute("href", invoice.payment_url)
    for width in (1440, 320):
        await _view(page, width)
        await _screen(page, "invoice-issued", dialog)
        await expect(download).to_be_in_viewport(ratio=1)
        await expect(dialog.get_by_role("button", name="Скопировать назначение платежа")).to_be_in_viewport(ratio=1)
    async with page.expect_download() as downloaded:
        await download.click()
    first = tmp_path / "issued.pdf"
    await (await downloaded.value).save_as(first)
    assert first.read_bytes().startswith(b"%PDF")
    await dialog.get_by_role("button", name="Готово").click()
    await expect(dialog).to_be_hidden()
    row = billing.locator("tbody tr").filter(has_text=invoice.transaction_id)
    await expect(row).to_have_count(1)
    await expect(row).to_contain_text("Ожидает оплаты")
    history_link = row.locator("a[download]")
    await history_link.evaluate("el => el.scrollIntoView({block:'center', behavior:'instant'})")
    await expect(history_link).to_be_in_viewport(ratio=1)
    async with page.expect_download() as duplicate:
        await history_link.click()
    second = tmp_path / "history.pdf"
    await (await duplicate.value).save_as(second)
    assert first.read_bytes() == second.read_bytes()
    current = await Company.get(workspace.company.company_id)
    assert current and current.balance == workspace.company.balance
    await _settle_in_system(ui_page_system_admin, workspace.company, invoice, first.read_bytes(), tmp_path)
    _ = await page.reload(wait_until="domcontentloaded")
    await expect(row).to_have_count(1, timeout=20000)
    await expect(row).to_contain_text("Зачислено")
    await expect(row).not_to_contain_text("Ожидает оплаты")
    await expect(row.get_by_text("Зачисление · JSON")).to_have_count(0)
    await expect(row.locator("a[download]")).to_have_count(1)
    for width in (320, 390, 1440):
        await _view(page, width)
        await row.evaluate("el => el.scrollIntoView({block:'center', behavior:'instant'})")
        await _screen(page, "invoice-credited", row)
    async with page.expect_download() as paid:
        await history_link.click()
    after = tmp_path / "paid.pdf"
    await (await paid.value).save_as(after)
    assert first.read_bytes() == after.read_bytes()
    assert not errors, errors


async def test_payment_review_in_system(
    frontend_client: AsyncClient, auth_headers: dict[str, str], frontend_di: FrontendDi, unique_id: str,
    ui_page_system_admin: Page, system_admin_page_token: str, worktracker_ui: AppUI,
) -> None:
    workspace = await business_workspace(frontend_client, auth_headers, unique_id, personal=True)
    order = await pending_card(workspace.company)
    assert order.external_payment_id
    response = await signed_event(frontend_client, order, "CONFIRMED", amount=14900)
    assert response.text == "OK"
    event = await PaymentNotification.objects.filter(transaction_id=order.transaction_id).get()
    assert event.issue == "amount_mismatch"
    event.created_at = utcnow() - timedelta(minutes=6)
    _ = await event.save(update_fields=["created_at"])
    work = frontend_di.work_items
    assert await recover_notification(event, frontend_di.payment_service, work)
    filed = await PaymentNotification.get(event.notification_id)
    assert filed and filed.work_item_id
    operator = Principal(system_admin_page_token)
    if WorkQueue.PAYMENTS_ID not in await work.operator_queue_ids(operator.user_id):
        _ = await work.add_queue_member(
            company_id="system", work_queue_id=WorkQueue.PAYMENTS_ID, member=UserActor(user_id=operator.user_id),
        )
    page = ui_page_system_admin
    await _view(page, 1440)
    _ = await page.add_init_script("localStorage.setItem('platform:core:pwa_banner_dismissed', 'true')")
    _ = await page.goto(
        worktracker_ui.company_origin("system") + f"/worktracker/tasks/{filed.work_item_id}",
        wait_until="domcontentloaded",
    )
    editor = page.locator(f"work-item-detail-editor[work-item-id='{filed.work_item_id}']")
    await expect(editor).to_be_visible(timeout=20000)
    await dismiss_cookie_banner(page, optional=True)
    await expect(editor).to_contain_text("В заказе 100,00 ₽")
    await expect(editor).to_contain_text("В уведомлении 149,00 ₽")
    await expect(editor).to_contain_text("Сверка платежей")
    await expect(editor).not_to_contain_text(event.notification_id)
    await expect(editor).to_contain_text(order.transaction_id)
    await expect(editor).to_contain_text(order.external_payment_id)
    await expect(editor).to_contain_text("Не проводите платёж грантом")
    await expect(page.locator("worktracker-work-item-detail-page")).to_contain_text("149,00")
    for width in (1440, 390):
        await _view(page, width)
        await _screen(page, "payment-review", editor)
    await _view(page, 1440)
    await worktracker_claim_task(page, editor)
    current = await Company.get(workspace.company.company_id)
    assert current and current.balance == workspace.company.balance


async def test_missing_receipt_after_review(
    frontend_ui: AppUI, frontend_client: AsyncClient, auth_headers: dict[str, str], frontend_di: FrontendDi,
    ui_authenticated_page_factory: Callable[[str], Awaitable[Page]], unique_id: str, sync_ui: AppUI,
) -> None:
    workspace = await business_workspace(
        frontend_client, auth_headers, unique_id, domain=frontend_ui.domain, personal=True,
    )
    slug = workspace.company.subdomain
    assert slug
    card = await pending_card(workspace.company, receipt_terms=True)
    assert (await signed_event(frontend_client, card, "CONFIRMED")).text == "OK"
    stored = await PaymentTransaction.by_transaction_id(card.transaction_id)
    assert stored and stored.receipt_check_at
    stored.receipt_check_at = utcnow() - timedelta(seconds=1)
    _ = await stored.save(update_fields=["receipt_check_at"])
    assert await check_receipts(stored, ReceiptCopies(), frontend_di.work_items) == 1
    page = await ui_authenticated_page_factory(workspace.token)
    await _view(page, 390)
    _ = await page.add_init_script("localStorage.setItem('platform:core:pwa_banner_dismissed', 'true')")
    _ = await page.goto(frontend_ui.company_origin(slug) + "/billing", wait_until="domcontentloaded")
    billing = page.locator("frontend-billing-page")
    row = billing.locator(".history tbody tr").filter(has_text="Т-Банк")
    await expect(row).to_contain_text("Уточняем статус чека.", timeout=20000)
    await expect(row).to_contain_text("Зачислено")
    await expect(row.get_by_role("link")).to_have_count(1)
    help_link = row.get_by_role("link", name="Написать в поддержку")
    path = "/sync/support?from=frontend&topic=topup&private=1"
    tenant = urlsplit(page.url)
    assert tenant.hostname == f"{slug}.{frontend_ui.domain}"
    origin = f"{tenant.scheme}://{tenant.hostname}"
    dev_link = f"{origin}:8005{path}"
    await expect(help_link).to_have_attribute("href", dev_link)
    await row.scroll_into_view_if_needed()
    await _assert_receipt_alignment(row)
    await _screen(page, "card-no-receipt", row)
    # The local service catalog uses the dev port. Only redirect the initial navigation
    # to the isolated Sync server. The real tenant, path, session and query stay intact.
    await page.context.route(dev_link, lambda route: route.fulfill(
        status=307, headers={"Location": f"{origin}:{sync_ui.spec.port}{path}"},
    ), times=1)
    async with page.expect_popup() as popup:
        await help_link.click()
    support = await popup.value
    try:
        await support.wait_for_load_state("domcontentloaded")
        assert urlsplit(support.url).hostname == tenant.hostname
        await _check_private_support(sync_ui, support)
    finally:
        await support.close()
    url = "https://receipts.example.test/copy/late"
    assert (await signed_event(frontend_client, card, "RECEIPT", extra={"Url": url, "Type": "Income"})).text == "OK"
    await billing.get_by_role("button", name="Обновить", exact=True).click()
    await expect(row.get_by_role("link", name="Открыть чек")).to_have_attribute("href", url)
    await expect(help_link).to_have_count(0)
    await expect(row).to_contain_text("Зачислено")
    current = await Company.get(workspace.company.company_id)
    assert current and current.balance == workspace.company.balance + 100
