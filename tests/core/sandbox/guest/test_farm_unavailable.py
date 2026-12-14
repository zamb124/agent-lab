import json

import pytest

from core.clients.sandbox_client import reraise_farm_error
from core.clients.service_client import ServiceClientError
from core.errors.boundary import PlatformConflictError
from core.sandbox.guest.models import GuestLeaseCapError, SandboxGuestUnavailableError


def test_connect_error_is_unavailable() -> None:
    exc = ServiceClientError("Ошибка запроса к sandbox: All connection attempts failed")
    assert exc.status_code is None
    with pytest.raises(SandboxGuestUnavailableError, match="unreachable"):
        reraise_farm_error(exc)


@pytest.mark.parametrize("message", ["capacity exceeded", "busy", "another capability is active"])
def test_conflict_does_not_classify_the_message(message: str) -> None:
    response = json.dumps({"error_code": "conflict", "detail": message})
    exc = ServiceClientError("guest", status_code=409, response_text=response)
    with pytest.raises(PlatformConflictError) as error:
        reraise_farm_error(exc)
    assert str(error.value) == message
    assert error.value.error_code == "conflict"


def test_lease_quota_uses_machine_code() -> None:
    response = json.dumps({"error_code": "guest_lease_cap_exceeded", "detail": "Заняты все места"})
    exc = ServiceClientError("guest", status_code=409, response_text=response)
    with pytest.raises(GuestLeaseCapError, match="Заняты все места"):
        reraise_farm_error(exc)
