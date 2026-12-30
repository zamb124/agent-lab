"""Print a verified receipt using only the archived presentation and confirmation."""

from __future__ import annotations

import re
from zoneinfo import ZoneInfo

from core.files.writer.business_pdf import BLUE, INK, MUTED, BusinessPDF
from core.models.identity_models.legal_record import LegalRecord
from core.types import require_json_object
from core.utils.time import format_instant, parse_instant


def render_confirmation(receipt: LegalRecord, original: LegalRecord) -> bytes:
    source = receipt.verify_original(original)
    data = receipt.verified_data()
    order = receipt.purpose == "order"
    presentation = source if order else require_json_object(source["presentation"])
    english = presentation["locale"] == "en"
    received = parse_instant(data["received_at"])
    moscow = received.astimezone(ZoneInfo("Europe/Moscow"))
    title = {
        "accepted": "Agreement" if english else "Договор",
        "joined": "Workspace access rules" if english else "Правила доступа",
        "order": "Order confirmation" if english else "Подтверждение заказа",
    }[receipt.purpose]
    brand = str(source.get("brand", receipt.host))
    pdf = BusinessPDF(title, brand)
    label = pdf.label
    section = "PERSONAL COPY" if english else "ЛИЧНАЯ КОПИЯ"

    if source.get("environment") in ("development", "test"):
        section = "TEST COPY" if english else "ТЕСТОВЫЙ ЭКЗЕМПЛЯР"

    def header() -> None:
        pdf.header(brand, section)
        pdf.rule(783)
        label(40, 805, title + "   /   " + original.record_id, 8, MUTED)
        label(519, 805, receipt.host, 8, MUTED, width=180, right=True)
        label(555, 805, str(pdf.page.getPageNumber()), 10, BLUE, right=True)

    header()
    label(40, 119, title, 24)
    pdf.page.setFillColor("#F0EFFF")
    pdf.page.roundRect(40, 636, 515, 65, 10, fill=1, stroke=0)
    label(56, 164, "CONFIRMED IN MOSCOW TIME" if english else "ПОДТВЕРЖДЕНО ПО МОСКОВСКОМУ ВРЕМЕНИ", 9, BLUE)
    label(56, 189, moscow.strftime("%d.%m.%Y   %H:%M:%S"), 16)
    label(539, 188, format_instant(received) + "   UTC", 9, MUTED, right=True)
    y = 233

    def detail(key: str, value: str) -> None:
        nonlocal y
        label(40, y, key, 9.5, MUTED)
        for line in pdf.rows(value, 361, 10):
            label(194, y, line, 10)
            y += 14
        y += 6

    if order:
        detail("Order" if english else "Заказ", str(data["transaction_id"]))
    else:
        scope = require_json_object(source["scope"])
        detail("Workspace" if english else "Пространство", str(scope["name" if receipt.purpose == "joined" else "workspace"]))
    detail("Account ID" if english else "ID аккаунта", receipt.actor_id)
    detail("Confirmed action" if english else "Действие", str(presentation["action"]))
    if not order:
        detail("Age declaration" if english else "Возраст", str(presentation["adult_label"]))
        if presentation["authority_label"]:
            detail("Declaration" if english else "Полномочия", str(presentation["authority_label"]))
    for key, digest in (
        ("Original" if english else "Предложение", original.digest),
        ("Receipt" if english else "Подтверждение", receipt.digest),
    ):
        label(40, y, key + " · SHA-256", 9, MUTED)
        label(194, y, digest, 8.6, width=361)
        y += 17
    pdf.rule(y + 3)
    y += 30
    label(40, y, "TERMS AS PRESENTED" if english else "УСЛОВИЯ НА МОМЕНТ ПОДТВЕРЖДЕНИЯ", 9, BLUE)
    y += 24
    for paragraph in str(presentation["text"]).splitlines():
        if not paragraph:
            y += 5
            continue
        heading = bool(re.match(r"^\d+\.\s", paragraph))
        size = 12 if heading else 10
        rows = pdf.rows(paragraph, 515, size)
        for index, row in enumerate(rows):
            reserve = 36 if heading else 15 if index == 0 and len(rows) > 1 else 0
            if y + reserve > 760:
                pdf.page.showPage()
                header()
                y = 107
            label(40, y, row, size, BLUE if heading else INK)
            y += 15
        y += 5
    return pdf.finish()
