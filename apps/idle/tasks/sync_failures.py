"""Failure categories shared by mailbox and calendar synchronization."""

from typing import Literal

import httpx2

from core.calendar.service import CalendarReauthRequiredError
from core.mail.exceptions import MailAuthenticationError, MailTransportError


def classify_sync_failure(error: BaseException) -> Literal["auth", "network", "validation", "unknown"]:
    if isinstance(error, (CalendarReauthRequiredError, MailAuthenticationError)):
        return "auth"
    if isinstance(error, httpx2.HTTPStatusError):
        return "auth" if error.response.status_code in {401, 403} else "network"
    # EOF and timeout during LOGIN do not justify a credential cooldown.
    if isinstance(error, MailTransportError) and isinstance(error.__cause__, OSError):
        return "network"
    if isinstance(error, (OSError, httpx2.TimeoutException, httpx2.NetworkError)):
        return "network"
    if isinstance(error, ValueError):
        return "validation"
    return "unknown"
