"""Разрыв во время LOGIN не означает отказ сервера в доступе."""

import pytest

from apps.idle.tasks.sync_failures import classify_sync_failure
from core.calendar.service import CalendarReauthRequiredError
from core.mail.exceptions import MailAuthenticationError, MailTransportError


@pytest.mark.parametrize("cause", [ConnectionError("IMAP connection closed"), TimeoutError()])
def test_mail_login_transport_failure_avoids_auth_cooldown(cause: OSError) -> None:
    try:
        raise MailTransportError("IMAP login failed") from cause
    except MailTransportError as exc:
        assert classify_sync_failure(exc) == "network"


@pytest.mark.parametrize("error", [MailAuthenticationError("rejected"), CalendarReauthRequiredError("expired")])
def test_sync_rejection_keeps_auth_cooldown(error: Exception) -> None:
    assert classify_sync_failure(error) == "auth"


def test_protocol_failure_does_not_suspend_credentials() -> None:
    assert classify_sync_failure(MailTransportError("IMAP login failed: BAD")) == "unknown"
