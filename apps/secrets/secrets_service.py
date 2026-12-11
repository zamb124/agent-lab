"""
Переменные компании: версия и шифрование.

Скоуп резолва (scopes.mdc): agent — любой исполнитель компании, user — только
владелец (`created_by`); без доступа `resolvable=False` и payload пуст.
Дефолт записи при scope=None: user для секретов (приватность по умолчанию),
agent для несекретных (company-visible конфигурация).
"""

from __future__ import annotations

from core.logging import get_logger
from core.secrets.models import (
    SecretVariable,
    VariableWriteRequest,
    mask_platform_variable,
)
from core.variables.models import PlatformVariable

logger = get_logger(__name__)


class SecretsService:
    """Версионируемые переменные компании и набор для резолва."""

    async def upsert(
        self,
        company_id: str,
        request: VariableWriteRequest,
        created_by: str | None,
    ) -> PlatformVariable:
        # Канонический дефолт записи (scopes.mdc): приватность секретов по умолчанию,
        # company-visible для конфигурации — поведение pre-scope эпохи для несекретных
        scope = request.scope if request.scope is not None else ("user" if request.secret else "agent")
        variable = PlatformVariable(
            variable_key=request.variable_key,
            company_id=company_id,
            payload=request.payload,
            secret=request.secret,
            scope=scope,
            public=request.public,
            created_by=created_by,
            title=request.title,
            description=request.description,
            order=request.order,
            groups=request.groups,
        )
        existing = await SecretVariable.current_for_variable_key(
            company_id,
            request.variable_key,
            include_secret_values=False,
        )
        if existing is not None and existing.created_by is not None:
            variable = variable.model_copy(update={"created_by": existing.created_by})
        # Zero-Guess: user-scope переменная без владельца — зомби, нерезолвимая никем
        # (executor_can_resolve требует executor == created_by). Невалидное состояние
        # отвергается при записи, а не молча материализуется (scopes.mdc A2).
        if scope == "user" and (variable.created_by is None or not variable.created_by.strip()):
            raise ValueError("user-scope variable requires non-empty created_by owner")
        stored = await SecretVariable.append_version(variable)
        logger.info(
            "secrets.variable_upserted",
            variable_key=stored.variable_key,
            version=stored.version,
            secret=stored.secret,
        )
        return mask_platform_variable(stored)

    async def get(self, company_id: str, variable_key: str) -> PlatformVariable | None:
        variable = await SecretVariable.current_for_variable_key(
            company_id,
            variable_key,
            include_secret_values=False,
        )
        return mask_platform_variable(variable) if variable is not None else None


__all__ = ["SecretsService"]
