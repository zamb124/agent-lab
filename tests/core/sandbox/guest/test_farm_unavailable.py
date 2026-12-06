import pytest

from core.clients.sandbox_client import reraise_farm_error
from core.clients.service_client import ServiceClientError
from core.sandbox.guest.models import SandboxGuestUnavailableError


def test_connect_error_is_unavailable() -> None:
    exc = ServiceClientError("Ошибка запроса к sandbox: All connection attempts failed")
    assert exc.status_code is None
    with pytest.raises(SandboxGuestUnavailableError, match="unreachable"):
        reraise_farm_error(exc)
