"""Wire-модели client-tools dispatch: pending-задачи устройств и claim-семантика."""

from __future__ import annotations

from pydantic import Field

from core.a2a.client_tools import ClientToolCallSpec
from core.models import StrictBaseModel


class ClientToolPendingRecord(StrictBaseModel):
    """Parked client-tools волна, доступная для подхвата устройством владельца."""

    task_id: str = Field(..., min_length=1)
    context_id: str = Field(..., min_length=1)
    session_id: str = Field(..., min_length=1)
    flow_id: str = Field(..., min_length=1)
    user_id: str = Field(..., min_length=1)
    company_id: str = Field(..., min_length=1)
    question: str = ""
    calls: list[ClientToolCallSpec] = Field(..., min_length=1)
    device_name: str | None = Field(
        default=None,
        min_length=1,
        description="Клиент сессии, который сам исполняет волну; None — волну подхватывает любое устройство владельца",
    )
    created_at: str = Field(..., min_length=1)


class ClientToolPendingItem(StrictBaseModel):
    """Pending-запись + статус claim для UI устройства."""

    record: ClientToolPendingRecord
    claimed_by: str | None = None


class ClientToolLeasePayload(StrictBaseModel):
    """Каждый захват создаёт новый ID. Продление и освобождение используют тот же ID."""

    lease_id: str = Field(min_length=1, max_length=64, pattern=r"\S")
    task_id: str = Field(..., min_length=1)
    device_name: str = Field(..., min_length=1)


class ClientToolClaimResponse(StrictBaseModel):
    granted: bool
    project_id: str | None = None
    claimed_by: str | None = None


class ClientToolReleaseResponse(StrictBaseModel):
    released: bool


class ClientToolRefreshResponse(StrictBaseModel):
    refreshed: bool


class ClientToolPendingPayload(StrictBaseModel):
    """Чтение очереди. Только именованное устройство подтверждает готовность к исполнению."""

    device_name: str | None = Field(default=None, min_length=1)


class ClientToolHeartbeatPayload(StrictBaseModel):
    """Presence-сигнал устройства: Desktop шлёт вместе с poll pending."""

    device_name: str = Field(..., min_length=1)


class ClientToolHeartbeatResponse(StrictBaseModel):
    ok: bool
