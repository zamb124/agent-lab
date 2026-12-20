import json

import pytest

from core.clients.sandbox_client import reraise_project_error
from core.clients.service_client import ServiceClientError
from core.errors.boundary import PlatformConflictError
from core.sandbox.guest.models import SandboxGuestUnavailableError


def test_connect_error_is_unavailable() -> None:
    exc = ServiceClientError("Ошибка запроса к sandbox: All connection attempts failed")
    assert exc.status_code is None
    with pytest.raises(SandboxGuestUnavailableError, match="unreachable"):
        reraise_project_error(exc)


@pytest.mark.parametrize("message", ["capacity exceeded", "busy", "another capability is active"])
def test_conflict_does_not_classify_the_message(message: str) -> None:
    response = json.dumps({"error_code": "conflict", "detail": message})
    exc = ServiceClientError("guest", status_code=409, response_text=response)
    with pytest.raises(PlatformConflictError) as error:
        reraise_project_error(exc)
    assert str(error.value) == message
    assert error.value.error_code == "conflict"


def test_quota_uses_machine_code() -> None:
    response = json.dumps({"error_code": "program_capacity_exceeded", "detail": "Заняты все места"})
    exc = ServiceClientError("guest", status_code=409, response_text=response)
    with pytest.raises(PlatformConflictError, match="Заняты все места") as error:
        reraise_project_error(exc)
    assert error.value.error_code == "program_capacity_exceeded"


def test_manifest_error_shows_only_the_diagnostic() -> None:
    detail = "missing Cargo.lock in project root"
    exc = ServiceClientError("guest", status_code=400, response_text=json.dumps({"detail": detail}))
    with pytest.raises(ValueError) as error:
        reraise_project_error(exc)
    assert str(error.value) == detail


def test_non_json_server_error_retains_service_status() -> None:
    exc = ServiceClientError("guest", status_code=504, response_text="gateway timeout")
    with pytest.raises(ServiceClientError) as error:
        reraise_project_error(exc)
    assert error.value is exc


@pytest.mark.parametrize("status", [503, 504])
def test_build_failure_preserves_service_detail(status: int) -> None:
    detail = "Публикация программы не завершилась за 240 с."
    exc = ServiceClientError("guest", status_code=status, response_text=json.dumps({"detail": detail}))
    with pytest.raises(SandboxGuestUnavailableError) as error:
        reraise_project_error(exc)
    assert str(error.value) == detail
