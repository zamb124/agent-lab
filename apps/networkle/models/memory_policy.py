"""Политика банка. Сериализуется в той же БД, что изменения графа."""

from typing import ClassVar

from oxyde import Field as DbField
from oxyde import atomic, execute_raw

from core.models.platform_model import PlatformModel


class MemoryPolicy(PlatformModel):
    """Блокировка защищает все операции над графом, включая фоновые записи."""

    __database_alias__: ClassVar[str | None] = "networkle"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "memory_policies"
        unique_together: list[tuple[str, str]] = [("company_id", "namespace")]

    namespace_id: str = DbField(db_pk=True, max_length=210)
    company_id: str = DbField(max_length=100)
    namespace: str = DbField(max_length=100)
    read_only: bool = DbField(default=False)

    @classmethod
    async def set_read_only(cls, company_id: str, namespace: str, read_only: bool) -> None:
        key = f"{company_id}:{namespace}"
        async with atomic(using="networkle"):
            _ = await execute_raw(
                "SELECT pg_advisory_xact_lock(hashtextextended($1, 0)) IS NULL AS locked",
                [key],
                using="networkle",
            )
            _ = await cls.set(
                cls(
                    namespace_id=key,
                    company_id=company_id,
                    namespace=namespace,
                    read_only=read_only,
                )
            )

    @classmethod
    async def is_read_only(cls, company_id: str, namespace: str) -> bool:
        return (
            await cls.objects.filter(
                company_id=company_id, namespace=namespace, read_only=True
            ).first()
            is not None
        )

    @classmethod
    async def list_read_only_by_namespace_asc(cls, company_id: str) -> list[str]:
        rows = (
            await cls.objects.filter(company_id=company_id, read_only=True)
            .order_by("namespace")
            .all()
        )
        return [row.namespace for row in rows]
