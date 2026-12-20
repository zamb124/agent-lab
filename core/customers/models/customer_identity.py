"""CustomerIdentity — привязка внешнего аккаунта к покупателю.

`(provider, provider_user_id)` уникален: один TG/VK-аккаунт — один customer.
`provider_user_id="phone:<e164>"` — каноничная identity от code-каналов.
"""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index
from pydantic import ConfigDict

from core.customers.enums import CustomerIdentityProvider, PhoneVerificationMethod
from core.models.platform_model import PlatformModel, instant_field
from core.utils.ids import generate_id
from core.utils.time import utcnow


class CustomerIdentity(PlatformModel):
    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True
    model_config: ClassVar[ConfigDict] = ConfigDict(
        json_schema_extra={"storage_prefix": "custid"}
    )

    identity_id: str = DbField(db_pk=True, max_length=64)
    customer_id: str = DbField(max_length=64, db_index=True)
    provider: CustomerIdentityProvider = DbField()
    provider_user_id: str = DbField(max_length=128)
    verified_phone_e164: str = DbField(max_length=32, db_index=True)
    verification_method: PhoneVerificationMethod = DbField()
    scope_company_id: str = DbField(max_length=64)  # витрина первого подтверждения
    last_used_at: datetime | None = instant_field(default=None)
    created_at: datetime = instant_field(default_factory=utcnow)
    updated_at: datetime = instant_field(default_factory=utcnow)

    class Meta:
        is_table: bool = True
        table_name: str = "customer_identities"
        indexes: list[Index] = [
            Index(["provider", "provider_user_id"], unique=True),
        ]

    @classmethod
    async def create(
        cls,
        *,
        customer_id: str,
        provider: CustomerIdentityProvider,
        provider_user_id: str,
        verified_phone_e164: str,
        verification_method: PhoneVerificationMethod,
        scope_company_id: str,
    ) -> Self:
        row = cls(
            identity_id=generate_id("custid"),
            customer_id=customer_id,
            provider=provider,
            provider_user_id=provider_user_id,
            verified_phone_e164=verified_phone_e164,
            verification_method=verification_method,
            scope_company_id=scope_company_id,
        )
        return await cls.objects.create(instance=row)

    @classmethod
    async def get_by_provider_user(
        cls, provider: CustomerIdentityProvider, provider_user_id: str
    ) -> Self | None:
        return await cls.objects.filter(
            provider=provider, provider_user_id=provider_user_id
        ).get_or_none()

    @classmethod
    async def list_for_customer(cls, customer_id: str) -> list[Self]:
        return await cls.objects.filter(customer_id=customer_id).all()

    @classmethod
    async def mark_used(cls, identity_id: str) -> None:
        _ = await cls.objects.filter(identity_id=identity_id).update(
            last_used_at=utcnow(), updated_at=utcnow()
        )
