"""Тела команд переменных и маскирование значения."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from core.models import StrictBaseModel
from core.secrets.crypto import encrypt_secret
from core.types import JsonObject, require_json_object
from core.variables.models import PlatformVariable, ResolvedVariable, VariableValuePayload


def executor_can_resolve(variable: PlatformVariable, executor_user_id: str | None) -> bool:
    """Единая scope-семантика резолва (scopes.mdc): agent — любой исполнитель компании,
    user — только владелец created_by. Правило одно для секретов и несекретных —
    миграция 0002 отображает pre-scope поведение shared_for_execution/company-visible
    в scope без потери семантики.
    """
    if variable.scope == "agent":
        return True
    return executor_user_id is not None and executor_user_id == variable.created_by

def encode_variable_value(variable: PlatformVariable) -> tuple[JsonObject | None, str | None]:
    if variable.secret:
        return None, encrypt_secret(variable.payload.model_dump_json())
    return require_json_object(variable.payload.model_dump(mode="json"), "payload"), None


def mask_platform_variable(variable: PlatformVariable) -> PlatformVariable:
    if not variable.secret:
        return variable
    return variable.model_copy(update={"payload": VariableValuePayload()})

class VariableWriteRequest(StrictBaseModel):
    """Создание/обновление переменной. `company_id`/`created_by` берутся из контекста."""

    variable_key: str
    payload: VariableValuePayload = Field(default_factory=VariableValuePayload)
    secret: bool = False
    scope: Literal["user", "agent"] | None = Field(
        default=None,
        description=(
            "Скоуп резолва (scopes.mdc); None — канонический дефолт записи: "
            "user для секретов (приватность по умолчанию), agent для несекретных "
            "(company-visible конфигурация, как прежде)"
        ),
    )
    public: bool = False
    title: str | None = None
    description: str = ""
    order: int | None = None
    groups: list[str] = Field(default_factory=list)


class VariableResolveRequest(StrictBaseModel):
    """Фильтры контекста резолва (scoped overrides).

    Executor-идентичность в wire НЕ выражается: executor — всегда effective user
    запроса (session JWT или platform-vouched internal context для service-to-service).
    Клиентская подмена user_id — privilege escalation на user-scope секреты,
    поэтому поле отсутствует по построению (scopes.mdc, zero-trust boundary).
    """

    namespace: str | None = None
    channel: str | None = None


class VariableResolveResponse(StrictBaseModel):
    """Набор переменных компании для движка резолвинга на стороне потребителя."""

    items: list[ResolvedVariable] = Field(default_factory=list)
