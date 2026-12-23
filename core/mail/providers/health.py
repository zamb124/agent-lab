"""Independent mail probes. A successful login already includes a successful handshake."""

import asyncio
from collections.abc import Awaitable

from core.mail.models import MailboxSecret, MailProvider, MailServerHealth
from core.mail.transport.imap_smtp import ImapSmtpTransport


async def _probe[T](name: str, operation: Awaitable[T], timeout: float) -> str | None:
    try:
        async with asyncio.timeout(timeout):
            _ = await operation
    except TimeoutError:
        return f"{name}: timeout"
    except Exception as exc:
        # An exception can include the provider URL with credentials.
        return f"{name}: {type(exc).__name__}"
    return None


async def mail_health[T](
    transport: ImapSmtpTransport,
    secret: MailboxSecret | None = None,
    *,
    provision: Awaitable[T] | None = None,
    timeout: float = 30.0,
) -> MailServerHealth:
    async with asyncio.TaskGroup() as group:
        api = group.create_task(_probe("provision", provision, timeout)) if provision is not None else None
        imap = group.create_task(_probe(
            "imap", transport.check_imap_hello() if secret is None else transport.check_imap_login(secret), timeout,
        ))
        smtp = group.create_task(_probe(
            "smtp", transport.check_smtp_connect() if secret is None else transport.check_smtp(secret), timeout,
        ))

    failures = (api.result() if api else "provision unsupported", imap.result(), smtp.result())
    return MailServerHealth(
        provider=MailProvider.ISPMANAGER if api else MailProvider.GENERIC_IMAP_SMTP,
        provision_ok=api is not None and api.result() is None,
        imap_ok=imap.result() is None,
        smtp_ok=smtp.result() is None,
        detail="; ".join(error for error in failures if error) or None,
    )
