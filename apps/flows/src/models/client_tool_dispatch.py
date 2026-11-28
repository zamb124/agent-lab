"""Wire-модели client-tools dispatch: pending-задачи устройств и claim-семантика."""

from __future__ import annotations

from pydantic import Field

from apps.flows.src.services.client_tool_dispatch import ClientToolPendingRecord
from core.models import StrictBaseModel


class ClientToolPendingItem(StrictBaseModel):
    """Pending-запись + статус claim для UI устройства."""

    record: ClientToolPendingRecord
    claimed_by: str | None = None


class ClientToolPendingResponse(StrictBaseModel):
    items: list[ClientToolPendingItem] = Field(default_factory=list)


class ClientToolClaimPayload(StrictBaseModel):
    task_id: str = Field(..., min_length=1)
    device_name: str = Field(..., min_length=1)


class ClientToolClaimResponse(StrictBaseModel):
    granted: bool
    claimed_by: str | None = None


class ClientToolReleasePayload(StrictBaseModel):
    task_id: str = Field(..., min_length=1)
    device_name: str = Field(..., min_length=1)


class ClientToolReleaseResponse(StrictBaseModel):
    released: bool
