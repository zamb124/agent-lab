"""ContextVar активной компании — leaf без импортов моделей.

``core.models.platform_model`` читает company scope только отсюда:
импорт ``core.context.context`` из базы моделей дал бы цикл
``platform_model → context → context_models → … → platform_model``.
Значение поддерживает ``context.set_context`` / ``reset_context``.
"""

import contextvars
from collections.abc import Generator
from contextlib import contextmanager

_active_company_id: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "active_company_id", default=None
)


def current_active_company_id() -> str | None:
    """``company_id`` активной компании текущего контекста или ``None``."""
    return _active_company_id.get()


def set_active_company_id(company_id: str | None) -> None:
    """Вызывается только ``core.context.context`` при смене контекста."""
    _ = _active_company_id.set(company_id)

def require_active_company_id() -> str:
    company_id = current_active_company_id()
    if not company_id:
        raise RuntimeError("active company required")
    return company_id


@contextmanager
def company_scope(company_id: str) -> Generator[None, None, None]:
    """Предел доступа к CompanyScopedModel для подписанной операции без HTTP-сессии."""
    if not company_id or current_active_company_id() not in {None, company_id}:
        raise ValueError("invalid company scope")
    token = _active_company_id.set(company_id)
    try:
        yield
    finally:
        _active_company_id.reset(token)
