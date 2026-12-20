"""
Модели для системы платежей и пополнения баланса.
"""

from enum import Enum
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

from core.types import JsonObject, JsonValue
from core.utils.time import Instant


class PaymentStatus(str, Enum):
    """Статус транзакции пополнения"""

    PENDING = "pending"
    SUCCESS = "success"
    FAILED = "failed"
    CANCELLED = "cancelled"
    REFUNDED = "refunded"


class PaymentProviderType(str, Enum):
    """Источник пополнения. Новые Init — только tinkoff/grant."""

    TINKOFF = "tinkoff"
    GRANT = "grant"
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
    amount: float
    created_at: Instant


class PaymentSyncOperation(BaseModel):
    """Найденная у провайдера операция по pending-транзакции."""

    transaction_id: str
    status: PaymentStatus
    operation_id: str | None = None
    amount: float | None = None


class PaymentProviderSyncStats(BaseModel):
    """Статистика сверки по одному платёжному провайдеру."""

    checked: int = 0
    found: int = 0


class PaymentSyncStats(BaseModel):
    """Статистика сверки pending-транзакций одной компании."""

    total_pending: int = 0
    checked: int = 0
    found: int = 0
    updated: int = 0
    by_provider: dict[PaymentProviderType, PaymentProviderSyncStats] = Field(default_factory=dict)


class PaymentSyncAllCompaniesStats(BaseModel):
    """Статистика сверки pending-платежей всех компаний."""

    companies_checked: int = 0
    total_pending: int = 0
    total_found: int = 0
    total_updated: int = 0


class CreatePaymentRequest(BaseModel):
    """Запрос на создание платежа"""

    amount: float = Field(
        ge=100.0, le=1000000.0, description="Сумма пополнения (мин. 100₽, макс. 1,000,000₽)"
    )
    provider: str | None = Field(
        default=None, description="Платежный провайдер (если None - используется дефолтный)"
    )


class CreatePaymentResponse(BaseModel):
    """Ответ при создании платежа"""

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
    metadata: JsonObject = Field(
        default_factory=dict,
        description="Аудит и комментарии (для гранта: granted_by_user_id, note)",
    )
