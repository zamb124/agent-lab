"""One-page service invoice rendered exclusively from its archived order."""

from decimal import ROUND_HALF_UP, Decimal
from typing import Self
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from core.files.writer.business_pdf import BLUE, INK, MUTED, BusinessPDF
from core.models import StrictBaseModel
from core.models.payment_models import INVOICE_NUMBER, InvoiceVAT
from core.payments.orders import rubles
from core.platform_brand.resolver import resolve_brand
from core.utils.time import Instant


class Issuer(StrictBaseModel):
    company_name_ru: str
    inn: str = Field(pattern=r"^[0-9]{10}$")
    kpp: str = Field(pattern=r"^[0-9]{9}$")
    legal_address_ru: str
    bank_name_ru: str
    bank_bik: str = Field(pattern=r"^[0-9]{9}$")
    bank_account: str = Field(pattern=r"^[0-9]{20}$")
    bank_correspondent_account: str = Field(pattern=r"^[0-9]{20}$")
    contact_email: str

    @classmethod
    def from_host(cls, host: str) -> Self:
        return cls.model_validate(resolve_brand(host).legal, from_attributes=True)


class Invoice(BaseModel):
    number: str = Field(pattern="^" + INVOICE_NUMBER + "$")
    brand: str
    issued: Instant
    issuer: Issuer
    buyer: str
    inn: str = Field(pattern=r"^[0-9]{10}([0-9]{2})?$")
    vat: InvoiceVAT
    amount_kopecks: int
    agreement_sha256: str

    @property
    def tax(self) -> str:
        if self.vat == "exempt":
            return "Без НДС"
        rate = int(self.vat)
        cents = (Decimal(self.amount_kopecks) * rate / (100 + rate)).quantize(Decimal(1), rounding=ROUND_HALF_UP)
        return f"В том числе НДС {rate}% — {rubles(int(cents))} руб."

    @property
    def purpose(self) -> str:
        return f"Оплата по счету {self.number} за услуги платформы. {self.tax}"


def render_invoice(invoice: Invoice, *, specimen: bool = False) -> bytes:
    issuer = invoice.issuer
    pdf = BusinessPDF("Счёт " + invoice.number, issuer.company_name_ru)
    page, rule, label = pdf.page, pdf.rule, pdf.label

    def lines(x: float, top: float, value: str, width: int, size: float, bottom: int) -> None:
        while True:
            rows = pdf.rows(value, width, size)
            if top + (len(rows) - 1) * (size + 2) <= bottom:
                break
            if size <= 7:
                raise ValueError("Invoice paragraph exceeds available space")
            size -= .5
        for row in rows:
            label(x, top, row, size)
            top += size + 2

    date = invoice.issued.astimezone(ZoneInfo("Europe/Moscow")).strftime("%d.%m.%Y")
    total = rubles(invoice.amount_kopecks)
    pdf.header(invoice.brand, "ОБРАЗЕЦ   /   НЕ ОПЛАЧИВАТЬ" if specimen else "БИЛЛИНГ     /     01")
    label(40, 122, "Счёт на оплату", 28)
    label(555, 119, date, 13, MUTED, right=True)
    label(41, 148, "№ " + invoice.number, 12, BLUE)
    page.setFillColor("#F0EFFF")
    page.roundRect(40, 842 - 244, 515, 73, 12, fill=1, stroke=0)
    label(56, 198, "К ОПЛАТЕ", 9, BLUE)
    label(56, 224, invoice.tax, 10, MUTED)
    label(538, 219, total + " ₽", 25, INK, right=True)
    label(40, 275, "ПОЛУЧАТЕЛЬ", 9, BLUE)
    label(305, 275, "ПЛАТЕЛЬЩИК", 9, BLUE)
    label(40, 296, issuer.company_name_ru, 12, width=239)
    label(40, 315, "ИНН " + issuer.inn + "   /   КПП " + issuer.kpp, 9.5)
    lines(40, 333, issuer.legal_address_ru, 237, 8.5, 372)
    label(305, 296, "ИНН " + invoice.inn, 10)
    lines(305, 315, invoice.buyer, 250, 9, 372)
    rule(382)
    label(40, 410, "Банковские реквизиты", 15)
    for i, (key, value) in enumerate((
        ("Банк получателя", issuer.bank_name_ru), ("БИК", issuer.bank_bik),
        ("Расчётный счёт", issuer.bank_account), ("Корреспондентский счёт", issuer.bank_correspondent_account),
    )):
        label(40, 435 + i * 19, key, 10, MUTED)
        label(220, 435 + i * 19, value, 11, width=328)
    rule(514)
    label(40, 540, "УСЛУГА", 9, BLUE)
    label(398, 540, "КОЛ-ВО", 9, BLUE, right=True)
    label(555, 540, "СУММА, ₽", 9, BLUE, right=True)
    label(40, 565, "Аванс за услуги платформы " + invoice.brand, 11, width=300)
    label(398, 565, "1", 11, right=True)
    label(555, 565, total, 11, right=True)
    label(40, 585, "Основание — договор с платформой · " + invoice.agreement_sha256[:16], 9, MUTED)
    rule(605)
    label(40, 634, "Назначение платежа", 15)
    lines(40, 658, invoice.purpose, 508, 11, 684)
    label(40, 702, "Скопируйте назначение целиком. По номеру счёта мы найдём ваш перевод.", 10, MUTED)
    label(40, 721, "Оплатите со счёта указанного плательщика. Баланс обновится после сверки с выпиской.", 10, MUTED)
    rule(765)
    label(40, 791, "Счёт не подтверждает поступление денег.", 9, MUTED)
    label(555, 791, issuer.contact_email, 10, BLUE, right=True)
    return pdf.finish()
