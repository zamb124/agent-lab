"""Observe real GreenMail connections at the TCP boundary."""

import asyncio
from collections.abc import AsyncIterator

import pytest

from core.mail.exceptions import MailTransportError
from core.mail.models import MailboxSecret, MailProvider
from core.mail.providers.generic_imap_smtp import GenericImapSmtpMailServerPort
from core.mail.providers.health import mail_health
from core.mail.transport.imap_connection import imap_exchange
from core.mail.transport.imap_smtp import ImapSmtpTransport
from tests.core.mail.greenmail import (
    GREENMAIL_IMAP_HOST,
    GREENMAIL_IMAP_PORT,
    GREENMAIL_MAIL_DOMAIN,
    GREENMAIL_SMTP_HOST,
    GREENMAIL_SMTP_PORT,
    greenmail_create_user,
    greenmail_ssl_context,
)
from tests.fixtures.tcp_proxy import TcpProxy

type Connections = tuple[ImapSmtpTransport, TcpProxy, TcpProxy, asyncio.Event]


@pytest.fixture
async def connections() -> AsyncIterator[Connections]:
    release = asyncio.Event()
    smtp = TcpProxy(release=release)
    imap = TcpProxy(release=smtp.connected)
    try:
        _ = await imap.start(GREENMAIL_IMAP_HOST, GREENMAIL_IMAP_PORT)
        _ = await smtp.start(GREENMAIL_SMTP_HOST, GREENMAIL_SMTP_PORT)
        transport = ImapSmtpTransport(
            imap_host="127.0.0.1", imap_port=imap.port, imap_ssl_context=greenmail_ssl_context(),
            smtp_host="127.0.0.1", smtp_port=smtp.port, use_ssl=False,
        )
        yield transport, imap, smtp, release
    finally:
        _ = await asyncio.gather(imap.close(), smtp.close())


async def test_login_probes_overlap_without_extra_handshakes(connections: Connections, unique_id: str) -> None:
    transport, imap, smtp, release = connections
    secret = MailboxSecret(email_address=f"probe{unique_id}@{GREENMAIL_MAIL_DOMAIN}", password=unique_id)
    await greenmail_create_user(secret.email_address, secret.password)
    async with asyncio.TaskGroup() as group:
        probe = group.create_task(GenericImapSmtpMailServerPort(transport).healthcheck_with_credentials(secret))
        async with asyncio.timeout(5):
            _ = await asyncio.gather(imap.connected.wait(), smtp.connected.wait())
        release.set()
    result = probe.result()
    assert imap.connections == smtp.connections == 1
    assert result.imap_ok and result.smtp_ok and not result.provision_ok
    assert result.provider == MailProvider.GENERIC_IMAP_SMTP


async def test_stalled_smtp_is_cancelled_without_losing_other_results(connections: Connections) -> None:
    transport, imap, smtp, _ = connections
    result = await mail_health(transport, timeout=3)
    assert imap.connections == smtp.connections == 1
    assert result.imap_ok and not result.smtp_ok
    assert result.detail == "provision unsupported; smtp: timeout"


async def test_stalled_smtp_cannot_restart_the_connection_budget(connections: Connections) -> None:
    transport, _, smtp, _ = connections
    async with asyncio.timeout(2):
        with pytest.raises(MailTransportError, match="SMTP connect failed: timeout") as error:
            _ = await transport._connect_smtp(timeout=0.25)
    assert isinstance(error.value.__cause__, TimeoutError)
    assert smtp.connections == 1


async def test_imap_disconnect_wakes_pending_command(connections: Connections) -> None:
    transport, imap, smtp, _ = connections
    smtp.connected.set()
    client = await transport._connect_imap()
    async with asyncio.timeout(2):
        with pytest.raises(ConnectionError, match="IMAP connection closed"):
            async with imap_exchange(client):
                imap.break_network()
                _ = await client.login("probe", "unused")
    assert imap.connections == 1
