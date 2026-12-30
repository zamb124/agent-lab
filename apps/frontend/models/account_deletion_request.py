"""Очередь обращений. Адрес со слов заявителя не подтверждает владение аккаунтом."""

from datetime import datetime
from typing import ClassVar, Literal, Self
from uuid import uuid4

from oxyde import Field as DbField
from oxyde.exceptions import UniqueViolationError
from pydantic import Field, field_validator

from core.models import StrictBaseModel
from core.models.platform_model import PlatformModel, instant_field
from core.utils.time import utcnow


class AccountDeletionBody(StrictBaseModel):
    email: str = Field(
        max_length=320, pattern=r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$"
    )
    confirm: Literal[True]

    @field_validator("confirm", mode="before")
    @classmethod
    def confirm_intent(cls, value: object) -> Literal[True]:
        if value is not True:
            raise ValueError("Explicit confirmation is required")
        return True


class AccountDeletionReceipt(StrictBaseModel):
    accepted: bool


class AccountDeletionRequest(PlatformModel):
    """Одна открытая заявка на адрес. Закрытие обращения не меняет аккаунт."""

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "account_deletion_requests"

    request_id: str = DbField(db_pk=True, max_length=36)
    email: str = DbField(db_unique=True, max_length=320)
    created_at: datetime = instant_field(db_index=True)

    @classmethod
    async def submit(cls, email: str) -> None:
        try:
            _ = await cls.objects.create(
                request_id=str(uuid4()), email=email.lower(), created_at=utcnow()
            )
        except UniqueViolationError:
            if await cls.objects.filter(email=email.lower()).get_or_none() is None:
                raise

    @classmethod
    async def lock(cls, request_id: str) -> Self | None:
        return await cls.objects.filter(request_id=request_id).for_update().get_or_none()

    @classmethod
    async def pending_by_created_at_and_request_id_asc(cls, *, limit: int, offset: int) -> list[Self]:
        return (
            await cls.objects.order_by("created_at", "request_id").offset(offset).limit(limit).all()
        )
