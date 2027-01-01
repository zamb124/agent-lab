"""Live-фикстуры: реальный ISPmanager + IMAP/SMTP из conf.local + quota sweeper."""

from __future__ import annotations

import secrets
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from datetime import datetime, timezone

import pytest

from apps.flows.di import FlowsDi
from apps.frontend.di import FrontendDi
from core.config import get_settings
from core.config.models import MailConfig
from core.mail.factory import build_mail_server_port
from core.mail.models import (
    CompanyMailConnection,
    IspmanagerProvisionConfig,
    MailboxBinding,
    MailboxEnsureSpec,
    MailboxSecret,
    MailConnectionScope,
    MailConnectionStatus,
    MailProvider,
)
from core.mail.ports import MailServerPort
from core.mail.service import MailService
from core.secrets.credentials import encrypt_secret
from tests.core.mail.accounts import live_mail_service
from tests.core.mail.live import LiveMailbox
from tests.core.mail.live.company import live_company_binding

_LIVE_PLACEHOLDERS = frozenset({"", "null", "changeme", "YOUR_PASSWORD", "placeholder"})


def _is_placeholder(value: str | None) -> bool:
    if value is None:
        return True
    stripped = value.strip()
    if not stripped:
        return True
    if stripped in _LIVE_PLACEHOLDERS:
        return True
    return stripped.startswith("YOUR_")


@pytest.fixture()
def mail_live_settings() -> MailConfig:
    settings = get_settings()
    mail = settings.mail
    if not mail.live_test.enabled:
        pytest.skip("mail.live_test.enabled=false")
    system = mail.system
    if _is_placeholder(system.imap_host) or _is_placeholder(system.smtp_host):
        pytest.skip("mail.system imap/smtp host not configured")
    if system.provider != "ispmanager":
        pytest.skip("live suite requires mail.system.provider=ispmanager")
    isp = system.ispmanager
    if _is_placeholder(isp.base_url) or _is_placeholder(isp.authinfo_user):
        pytest.skip("mail.system.ispmanager credentials missing")
    if _is_placeholder(isp.authinfo_password):
        pytest.skip("mail.system.ispmanager.authinfo_password missing in conf.local")
    return mail


@pytest.fixture()
def mail_live_port(mail_live_settings: MailConfig) -> MailServerPort:
    system = mail_live_settings.system
    isp = system.ispmanager
    if system.imap_host is None or system.smtp_host is None:
        raise RuntimeError("mail.system imap/smtp host required")
    if isp.base_url is None or isp.authinfo_user is None or isp.authinfo_password is None:
        raise RuntimeError("mail.system.ispmanager incomplete")
    now = datetime.now(timezone.utc)
    connection = CompanyMailConnection(
        company_mail_connection_id="live-test-connection",
        company_id="system",
        scope=MailConnectionScope.COMPANY,
        owner_user_id=None,
        mail_domain=system.mail_domain,
        provider=MailProvider.ISPMANAGER,
        imap_host=system.imap_host,
        imap_port=system.imap_port,
        smtp_host=system.smtp_host,
        smtp_port=system.smtp_port,
        use_ssl=system.use_ssl,
        supports_provision=True,
        status=MailConnectionStatus.ACTIVE,
        ispmanager=IspmanagerProvisionConfig(
            base_url=isp.base_url,
            authinfo_user=isp.authinfo_user,
            authinfo_password_encrypted=encrypt_secret(isp.authinfo_password),
        ),
        created_at=now,
        updated_at=now,
    )
    return build_mail_server_port(
        connection,
        protected_local_parts=frozenset(
            part.strip().lower() for part in system.protected_local_parts if part.strip()
        ),
        delete_prefix_required=mail_live_settings.live_test.mailbox_prefix,
        allow_delete=mail_live_settings.live_test.allow_delete,
    )


@pytest.fixture()
def mail_live_service(
    mail_live_settings: MailConfig,
    di: FlowsDi,
) -> MailService:
    return live_mail_service(di, mail_live_settings)


@pytest.fixture
async def mail_quota_sweeper(mail_live_port: MailServerPort) -> AsyncIterator[list[str]]:
    """Try every registered deletion, even when a later setup or another deletion fails."""
    addresses: list[str] = []
    try:
        yield addresses
    finally:
        async with AsyncExitStack() as cleanup:
            for address in dict.fromkeys(addresses):
                _ = cleanup.push_async_callback(mail_live_port.delete_mailbox, address)


async def _create_mailbox(port: MailServerPort, settings: MailConfig, addresses: list[str], name: str) -> LiveMailbox:
    local = f"{settings.live_test.mailbox_prefix}{name}".lower().replace("_", "-")
    password = secrets.token_urlsafe(20)
    info = await port.ensure_mailbox(
        MailboxEnsureSpec(mail_domain=settings.system.mail_domain, local_part=local, password=password)
    )
    addresses.append(info.email_address)
    return info, MailboxSecret(email_address=info.email_address, password=password)


@pytest.fixture
async def mail_live_mailbox(
    mail_live_port: MailServerPort, mail_live_settings: MailConfig, mail_quota_sweeper: list[str], unique_id: str,
) -> LiveMailbox:
    return await _create_mailbox(mail_live_port, mail_live_settings, mail_quota_sweeper, unique_id)


@pytest.fixture
async def mail_live_pair(
    mail_live_mailbox: LiveMailbox, mail_live_port: MailServerPort, mail_live_settings: MailConfig,
    mail_quota_sweeper: list[str], unique_id: str,
) -> tuple[LiveMailbox, LiveMailbox]:
    other = await _create_mailbox(mail_live_port, mail_live_settings, mail_quota_sweeper, f"{unique_id}-b")
    assert mail_live_mailbox[0].email_address != other[0].email_address
    return mail_live_mailbox, other


@pytest.fixture
async def mail_live_recipient(
    frontend_di: FrontendDi, mail_live_service: MailService, mail_live_settings: MailConfig,
    mail_quota_sweeper: list[str], unique_id: str,
) -> AsyncIterator[MailboxBinding]:
    async with live_company_binding(
        frontend_di, mail_live_service, mail_live_settings, mail_quota_sweeper, unique_id=unique_id, suffix="b",
    ) as binding:
        yield binding
