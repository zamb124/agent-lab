"""
Модели для системы платежей и пополнения баланса.
"""

import re
from decimal import Decimal
from enum import Enum
from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator

from core.models.base import StrictBaseModel
from core.types import JsonObject, JsonValue
from core.utils.time import Instant

INVOICE_NUMBER = r"LX-[A-F0-9]{32}"
BANK_OPERATION = r"^[A-Za-z0-9][A-Za-z0-9._:/-]{2,99}$"
_INVOICE_REFERENCE = re.compile(r"(?<![A-Z0-9])(" + INVOICE_NUMBER + r")(?![A-Z0-9])", re.ASCII | re.IGNORECASE)


def invoice_reference(purpose: str) -> str | None:
    """Return one unambiguous Linnex invoice number from a statement line."""
    numbers = {match.group(1).upper() for match in _INVOICE_REFERENCE.finditer(purpose)}
    return numbers.pop() if len(numbers) == 1 else None


type InvoiceVAT = Literal["exempt", "0", "5", "7", "10", "22"]


class ReceiptTerms(StrictBaseModel):
    """Cash register fields for balance top-ups. A zero rate is distinct from exemption."""

    name: str = Field(min_length=1, max_length=128)
    method: Literal["advance", "full_prepayment"]
    subject: Literal["payment", "service"]
    tax: Literal["none", "vat0", "vat5", "vat7", "vat10", "vat22", "vat105", "vat107", "vat110", "vat122"]

    @property
    def vat(self) -> InvoiceVAT:
        rates: dict[str, InvoiceVAT] = {
            "none": "exempt", "vat0": "0", "vat5": "5", "vat7": "7", "vat10": "10", "vat22": "22",
            "vat105": "5", "vat107": "7", "vat110": "10", "vat122": "22",
        }
        return rates[self.tax]


class PaymentStatus(str, Enum):
    """Статус транзакции пополнения"""

    PENDING = "pending"
    SUCCESS = "success"
    FAILED = "failed"
    CANCELLED = "cancelled"
    REFUNDED = "refunded"
    REVIEW = "review"


class PaymentProviderType(str, Enum):
    """Источник пополнения. Для перевода по реквизитам используем invoice."""

    TINKOFF = "tinkoff"
    GRANT = "grant"
    INVOICE = "invoice"
    YOOMONEY = "yoomoney"


class TinkoffNotificationPayload(BaseModel):
    """HTTP-уведомление Т-Банка NotificationPayment (внешняя спека, PascalCase)."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="ignore")

    TerminalKey: str
    OrderId: str
    Success: bool
    Status: str
    PaymentId: str
    ErrorCode: str
    Amount: int
    Token: str
    # Signed top-level fields of NotificationFiscalization. Never persist the nested buyer data.
    Url: str | None = None
    Type: str | StrictInt | None = None
    FiscalDocumentNumber: str | int | None = None
    FiscalDocumentAttribute: str | int | None = None
    FnNumber: str | int | None = None
    ReceiptDatetime: str | None = None

    @field_validator("PaymentId", "ErrorCode", mode="before")
    @classmethod
    def _coerce_str(cls, value: JsonValue) -> str:
        if isinstance(value, bool):
            raise ValueError("boolean is not a valid Tinkoff id/code")
        if isinstance(value, int):
            return str(value)
        if isinstance(value, str):
            return value
        raise ValueError("Tinkoff id/code must be string or int")

    @field_validator("Amount", mode="before")
    @classmethod
    def _coerce_amount(cls, value: JsonValue) -> int:
        if isinstance(value, bool):
            raise ValueError("boolean is not a valid Amount")
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.strip() != "":
            return int(value)
        raise ValueError("Tinkoff Amount must be integer kopecks")


class PaymentSyncCandidate(BaseModel):
    """Pending-транзакция, которую можно сверить с платёжным провайдером."""

    transaction_id: str
    external_payment_id: str | None = None


class PaymentSyncOperation(BaseModel):
    """Результат сверки заказа с банком."""

    transaction_id: str
    status: PaymentStatus
    operation_id: str | None = None
    amount: Decimal | None = None


class PaymentProviderSyncStats(BaseModel):
    """Статистика сверки по одному платёжному провайдеру."""

    checked: int = 0
    found: int = 0


class PaymentSyncStats(BaseModel):
    """Статистика сверки пополнений и возвратов одной компании."""

    total_pending: int = 0
    checked: int = 0
    found: int = 0
    updated: int = 0
    by_provider: dict[PaymentProviderType, PaymentProviderSyncStats] = Field(default_factory=dict)


class PaymentSyncAllCompaniesStats(BaseModel):
    """Статистика сверки пополнений и возвратов всех компаний."""

    companies_checked: int = 0
    total_pending: int = 0
    total_found: int = 0
    total_updated: int = 0


class CreatePaymentRequest(StrictBaseModel):
    """Amount entered for a preview. This alone never authorises Init."""

    method: Literal["card", "invoice"] = "card"
    amount: float = Field(ge=100.0, le=1000000.0, strict=True, allow_inf_nan=False)

    receipt_email: str | None = Field(
        default=None, repr=False, max_length=254,
        pattern=r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$",
    )

    @field_validator("amount")
    @classmethod
    def exact_amount(cls, amount: float) -> float:
        if round(amount, 2) != amount:
            raise ValueError("Amount must be an exact number of kopecks")
        return amount


class PaymentQuote(StrictBaseModel):
    quote_id: str
    digest: str
    expires_at: Instant
    text: str
    action: str


class PaymentConfirmation(CreatePaymentRequest):
    quote_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirmed: StrictBool


class CreatePaymentResponse(BaseModel):
    """Ответ при создании платежа"""

    payment_purpose: str | None = None

    transaction_id: str = Field(description="ID транзакции")
    payment_url: str = Field(description="URL для оплаты")
    provider: str = Field(description="Использованный провайдер")
    status: str = Field(description="Статус транзакции")
    amount: float = Field(description="Сумма пополнения")


class BalanceGrantResult(BaseModel):
    """Результат начисления баланса без внешнего платёжного провайдера."""

    transaction_id: str
    company_id: str
    amount: float
    balance: float


class FiscalReceiptLink(StrictBaseModel):
    url: str
    refund: bool


class ReceiptCopies(StrictBaseModel):
    """Keep delivery failures by receipt kind, independent of the order's payment status."""

    links: list[FiscalReceiptLink] = Field(default_factory=list)
    failed: set[bool] = Field(default_factory=set)


class TransactionResponse(BaseModel):
    """Информация о транзакции"""

    transaction_id: str
    company_id: str
    amount: float
    status: PaymentStatus
    payment_provider: PaymentProviderType
    external_payment_id: str | None
    created_at: Instant
    completed_at: Instant | None
    receipts: list[FiscalReceiptLink] = Field(default_factory=list)
    receipt_status: Literal["waiting", "error", "ready"] | None = None
    metadata: JsonObject = Field(
        default_factory=dict,
        description="Аудит и комментарии (для гранта: granted_by_user_id, note)",
    )
