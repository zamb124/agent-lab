"""Invoice, statement and cash receipt invariants using synthetic details."""

from datetime import UTC, datetime

import pymupdf
import pytest

from core.clients.payment.base_provider import PaymentRequest
from core.clients.payment.tinkoff_provider import TinkoffConfig, TinkoffProvider
from core.config.models import LegalConfig
from core.models.payment_models import InvoiceVAT, ReceiptTerms, invoice_reference
from core.payments.invoice_pdf import Invoice, Issuer, render_invoice
from core.types import JsonObject


@pytest.mark.parametrize(("vat", "amount", "tax"), [
    ("exempt", 100000000, "Без НДС"),
    ("0", 100000000, "В том числе НДС 0% — 0,00 руб."),
    ("5", 10500, "В том числе НДС 5% — 5,00 руб."),
    ("7", 10700, "В том числе НДС 7% — 7,00 руб."),
    ("10", 11000, "В том числе НДС 10% — 10,00 руб."),
    ("22", 12201, "В том числе НДС 22% — 22,00 руб."),
])
def test_invoice_reference_layout_and_tax(vat: InvoiceVAT, amount: int, tax: str) -> None:
    data = LegalConfig().model_dump(include=set(Issuer.model_fields))
    data.update(bank_account="0" * 20, bank_correspondent_account="0" * 20, bank_bik="0" * 9)
    invoice = Invoice(
        number="LX-" + "ABCD1234" * 4, buyer="Ш" * 180, inn="0" * 10, brand="Тест",
        issued=datetime(2026, 12, 31, 22, 30, tzinfo=UTC), issuer=Issuer.model_validate(data),
        vat=vat, amount_kopecks=amount, agreement_sha256="0" * 64,
    )
    assert invoice.tax == tax
    assert invoice_reference(invoice.purpose) == invoice.number
    pdf = render_invoice(invoice, specimen=True)
    assert pdf == render_invoice(invoice, specimen=True)
    with pymupdf.open(stream=pdf, filetype="pdf") as document:
        assert len(document) == 1
        text = str(document[0].get_text())
        assert text.count(invoice.number) == 2 and text.count("Ш") == 180
        assert "01.01.2027" in text and tax in text
        for word in document[0].get_text("words"):
            assert 30 <= float(word[0]) and float(word[2]) <= 556 and float(word[3]) < 820


@pytest.mark.asyncio
async def test_card_cancellation_reuses_original_fiscal_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = TinkoffProvider(TinkoffConfig(
        provider_type="tinkoff", terminal_key="DEMO", password="test", api_url="https://bank.invalid",
    ))
    calls: dict[str, JsonObject] = {}

    async def capture(method: str, fields: JsonObject) -> JsonObject:
        calls[method] = fields
        return {"Success": True, "PaymentId": "123", "PaymentURL": "https://bank.invalid", "Status": "REFUNDED"}

    monkeypatch.setattr(provider, "_post_json", capture)
    request = PaymentRequest(
        amount=122.0, transaction_id="test:receipt", company_id="test", user_id="test",
        success_url="https://test.invalid/success", fail_url="https://test.invalid/failed",
        notification_url="https://test.invalid/bank", customer_email="test@example.invalid",
        customer_inn="0" * 10, customer_name="ООО «Тест»",
    )
    with pytest.raises(ValueError, match="approved receipt"):
        _ = await provider.create_payment(request)
    assert calls == {}
    request.receipt = ReceiptTerms(name="Аванс", tax="vat122", method="advance", subject="payment")
    created = await provider.create_payment(request)
    assert created.external_payment_id == "123"
    status = await provider.cancel_payment(
        created.external_payment_id, amount=request.amount, customer_email=request.customer_email,
        receipt=request.receipt, customer_inn=request.customer_inn, customer_name=request.customer_name,
    )
    assert status == "REFUNDED"
    assert calls["Init"]["Receipt"] == calls["Cancel"]["Receipt"] == {
        "Email": request.customer_email, "Taxation": provider.config.taxation,
        "Customer": request.customer_name, "CustomerInn": request.customer_inn,
        "Items": [{"Name": "Аванс", "Amount": 12200, "Quantity": 1, "Price": 12200,
                   "Tax": "vat122", "PaymentMethod": "advance", "PaymentObject": "payment"}],
    }
