"""Ошибки authorization слоя."""

from core.errors.boundary import PlatformAccessDeniedError, PlatformUnavailableError


class AuthzError(Exception):
    """Базовая ошибка AuthzService."""


class AuthzDenied(AuthzError, PlatformAccessDeniedError):
    """Subject не имеет требуемой relation к object.

    Подкласс PlatformAccessDeniedError: dispatch_ws_command и REST-граница мапят
    отказ в каноничный forbidden без точечных переводов в каждом call-site.
    """


class AuthzUnavailable(AuthzError, PlatformUnavailableError):
    """OpenFGA недоступен или не сконфигурирован."""


class AuthzConfigError(AuthzError):
    """Некорректная конфигурация OpenFGA / object id."""
