"""Live-фикстуры: fixed personal IMAP/SMTP (Mail.ru) без provision/delete ящиков."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from contextlib import AsyncExitStack, suppress
from datetime import datetime, timezone

import pytest
from pydantic import TypeAdapter

from apps.flows.di import FlowsDi
from core.config import get_settings
from core.config.models import MailConfig, MailLivePersonalConfig
from core.context import clear_context, set_context
from core.mail.exceptions import MailError, MailTransportError
from core.mail.factory import build_mail_server_port
from core.mail.models import (
    CompanyMailConnection,
    MailboxBinding,
    MailboxSecret,
    MailboxSyncCursor,
    MailConnectionScope,
    MailConnectionStatus,
    MailFetchQuery,
    MailProvider,
    MailServerHealth,
    PersonalMailboxConnectPayload,
    PersonalMailboxHealthcheckPayload,
    StoredMailboxFolder,
    StoredMailMessage,
)
from core.mail.ports import MailServerPort
from core.mail.service import MailService
from core.models.context_models import Context
from core.models.identity_models import Company, User
from tests.core.mail.accounts import live_mail_service, personal_payload, seed_mail_company_member
from tests.fixtures.shared_setup import SharedFixture, SharedSetup

_HEALTH_PAIR = TypeAdapter(tuple[MailServerHealth, MailServerHealth])
_SWEEP_FOLDERS = ("INBOX", "Sent", "Drafts", "Trash", "Spam", "Junk", "Archive")


def _require_password(mail: MailConfig, email_address: str) -> str:
    key = email_address.strip().lower()
    password = mail.local_dev.mailbox_passwords.get(key)
    if password is None or not password.strip():
        pytest.skip(f"mail.local_dev.mailbox_passwords[{key!r}] missing")
    return password


@pytest.fixture(scope="session")
def mail_personal_live_settings() -> MailConfig:
    settings = get_settings()
    mail = settings.mail
    personal = mail.live_test.personal
    if not personal.enabled:
        pytest.skip("mail.live_test.personal.enabled=false")
    if not personal.account_a.strip() or not personal.account_b.strip():
        pytest.skip("mail.live_test.personal.account_a/account_b required")
    if not personal.imap_host.strip() or not personal.smtp_host.strip():
        pytest.skip("mail.live_test.personal imap/smtp host required")
    _ = _require_password(mail, personal.account_a)
    _ = _require_password(mail, personal.account_b)
    return mail


@pytest.fixture(scope="session")
def mail_personal_cfg(
    mail_personal_live_settings: MailConfig,
) -> MailLivePersonalConfig:
    return mail_personal_live_settings.live_test.personal


@pytest.fixture(scope="session")
def mail_personal_pair(
    mail_personal_live_settings: MailConfig,
    mail_personal_cfg: MailLivePersonalConfig,
) -> tuple[MailboxSecret, MailboxSecret]:
    def account(address: str) -> MailboxSecret:
        return MailboxSecret(
            email_address=address.strip().lower(),
            password=_require_password(mail_personal_live_settings, address),
        )

    return account(mail_personal_cfg.account_a), account(mail_personal_cfg.account_b)


@pytest.fixture(scope="session")
def mail_personal_port(mail_personal_cfg: MailLivePersonalConfig) -> MailServerPort:
    now = datetime.now(timezone.utc)
    connection = CompanyMailConnection(
        company_mail_connection_id="live-personal-port",
        company_id="system",
        scope=MailConnectionScope.PERSONAL,
        owner_user_id="live-personal",
        mail_domain=mail_personal_cfg.account_a.split("@", 1)[1],
        provider=MailProvider.GENERIC_IMAP_SMTP,
        imap_host=mail_personal_cfg.imap_host,
        imap_port=mail_personal_cfg.imap_port,
        smtp_host=mail_personal_cfg.smtp_host,
        smtp_port=mail_personal_cfg.smtp_port,
        use_ssl=mail_personal_cfg.use_ssl,
        supports_provision=False,
        status=MailConnectionStatus.ACTIVE,
        ispmanager=None,
        created_at=now,
        updated_at=now,
    )
    return build_mail_server_port(
        connection,
        protected_local_parts=frozenset(),
        delete_prefix_required=None,
        allow_delete=False,
    )


@pytest.fixture()
def mail_personal_service(
    mail_personal_live_settings: MailConfig,
    di: FlowsDi,
) -> MailService:
    return live_mail_service(di, mail_personal_live_settings)


@pytest.fixture()
async def mail_personal_company_ctx(
    di: FlowsDi,
    unique_id: str,
) -> AsyncGenerator[tuple[str, str, Company, User]]:
    company_id = f"mailpers_live_{unique_id}"[:64]
    user_id = f"upers_{unique_id}"[:64]
    company, user = await seed_mail_company_member(
        di,
        company_id=company_id,
        user_id=user_id,
        unique_id=unique_id,
    )
    try:
        yield company_id, user_id, company, user
    finally:
        clear_context()


async def _wipe_local_binding_state(
    *,
    mailbox_binding_id: str,
) -> None:
    folders = await StoredMailboxFolder.list_for_binding_by_sort_index_and_folder_name_asc(mailbox_binding_id)
    folder_names = {item.folder_name for item in folders} | set(_SWEEP_FOLDERS)
    for folder_name in folder_names:
        _ = await StoredMailMessage.delete_by_binding_and_folder(
            mailbox_binding_id, folder=folder_name
        )
        _ = await MailboxSyncCursor.delete_by_mailbox_binding_and_folder(
            mailbox_binding_id, folder=folder_name
        )
    _ = await StoredMailboxFolder.replace_for_binding(
        mailbox_binding_id,
        company_id="wipe",
        folders=[],
    )


async def _sweep_marker_messages(
    port: MailServerPort,
    secret: MailboxSecret,
    *,
    marker: str,
) -> None:
    folders_result = await port.list_imap_folders(secret)
    folder_names = {folder.name for folder in folders_result.folders if folder.selectable}
    for folder_name in folder_names:
        with suppress(MailError, MailTransportError, ValueError, OSError):
            messages = await port.fetch_messages(
                secret,
                MailFetchQuery(
                    mailbox=folder_name,
                    subject_contains=marker,
                    limit=50,
                    include_bodies=False,
                ),
            )
            for item in messages:
                if item.subject is None or marker not in item.subject:
                    continue
                with suppress(MailError, MailTransportError, ValueError, OSError):
                    await port.uid_expunge(
                        secret,
                        mailbox=folder_name,
                        uid=item.uid,
                    )


@pytest.fixture()
async def mail_subject_marker(
    mail_personal_port: MailServerPort,
    mail_personal_pair: tuple[MailboxSecret, MailboxSecret],
    unique_id: str,
) -> AsyncGenerator[str]:
    """Only message-producing tests own remote cleanup, including failed sends."""
    marker = f"plt-pers-{unique_id}"
    try:
        yield marker
    finally:
        async with asyncio.TaskGroup() as cleanup:
            for secret in mail_personal_pair:
                _ = cleanup.create_task(_sweep_marker_messages(mail_personal_port, secret, marker=marker))


@pytest.fixture()
async def mail_personal_health(
    shared_setup: SharedSetup,
    mail_personal_service: MailService,
    mail_personal_cfg: MailLivePersonalConfig,
    mail_personal_pair: tuple[MailboxSecret, MailboxSecret],
    mail_personal_company_ctx: tuple[str, str, Company, User],
) -> tuple[MailServerHealth, MailServerHealth]:
    """Probe the fixed pair once. Keep credentials and server messages out of the receipt."""
    async def probe(secret: MailboxSecret) -> MailServerHealth:
        return await mail_personal_service.healthcheck_personal_credentials(
            personal_payload(PersonalMailboxHealthcheckPayload, mail_personal_cfg, secret)
        )

    async def check_pair() -> str:
        _, _, company, user = mail_personal_company_ctx
        _ = set_context(Context(user=user, active_company=company, user_companies=[company], channel="test"))
        a, b = mail_personal_pair
        async with asyncio.TaskGroup() as checks:
            first = checks.create_task(probe(a))
            second = checks.create_task(probe(b))
        return _HEALTH_PAIR.dump_json(
            (first.result(), second.result()), exclude={"__all__": {"detail"}},
        ).decode()

    result = await shared_setup.catalog(SharedFixture.mail_personal_health, check_pair)
    return _HEALTH_PAIR.validate_json(result, strict=True)


@pytest.fixture()
async def mail_personal_bindings(
    mail_personal_health: tuple[MailServerHealth, MailServerHealth],
    mail_personal_service: MailService,
    mail_personal_cfg: MailLivePersonalConfig,
    mail_personal_pair: tuple[MailboxSecret, MailboxSecret],
    mail_personal_company_ctx: tuple[str, str, Company, User],
) -> AsyncGenerator[tuple[str, MailboxBinding, MailboxBinding]]:
    for account, health in zip("AB", mail_personal_health, strict=True):
        if not (health.imap_ok and health.smtp_ok):
            raise RuntimeError(f"Personal mail {account} unavailable: IMAP={health.imap_ok}, SMTP={health.smtp_ok}")
    company_id, _, company, user = mail_personal_company_ctx
    context = Context(user=user, active_company=company, user_companies=[company], channel="test")

    async def release(binding: MailboxBinding) -> None:
        _ = set_context(context)
        try:
            await _wipe_local_binding_state(mailbox_binding_id=binding.mailbox_binding_id)
        finally:
            await mail_personal_service.unbind_mailbox(binding.mailbox_binding_id, company_id=company_id)

    async with AsyncExitStack() as cleanup:
        _ = set_context(context)
        bindings: list[MailboxBinding] = []
        # Order determines the default mailbox. Register cleanup before connecting the next account.
        for secret in mail_personal_pair:
            binding = await mail_personal_service.connect_personal_mailbox(
                personal_payload(PersonalMailboxConnectPayload, mail_personal_cfg, secret), company_id=company_id,
            )
            _ = cleanup.push_async_callback(release, binding)
            bindings.append(binding)
        yield company_id, bindings[0], bindings[1]
