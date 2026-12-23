"""Provision an isolated company and its real ISPmanager binding for live tests."""

import secrets
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from apps.frontend.di import FrontendDi
from core.config.models import MailConfig
from core.mail.models import (
    CompanyMailConnectionUpsertPayload,
    MailboxBinding,
    MailboxBindingCreatePayload,
    MailboxBindingKind,
    MailProvider,
)
from core.mail.service import MailService
from tests.fixtures.auth import seed_principal


async def connect_company(mail_live_service: MailService, mail_live_settings: MailConfig, company_id: str) -> None:
    system = mail_live_settings.system
    isp = system.ispmanager
    if (
        system.imap_host is None
        or system.smtp_host is None
        or isp.base_url is None
        or isp.authinfo_user is None
        or isp.authinfo_password is None
    ):
        raise RuntimeError("mail.system incomplete")
    _ = await mail_live_service.upsert_connection(
        CompanyMailConnectionUpsertPayload(
            mail_domain=system.mail_domain,
            provider=MailProvider.ISPMANAGER,
            imap_host=system.imap_host,
            imap_port=system.imap_port,
            smtp_host=system.smtp_host,
            smtp_port=system.smtp_port,
            use_ssl=system.use_ssl,
            ispmanager_base_url=isp.base_url,
            ispmanager_authinfo_user=isp.authinfo_user,
            ispmanager_authinfo_password=isp.authinfo_password,
        ),
        company_id=company_id,
    )


@asynccontextmanager
async def live_company_binding(
    frontend_di: FrontendDi,
    mail_live_service: MailService,
    mail_live_settings: MailConfig,
    mail_quota_sweeper: list[str],
    *,
    unique_id: str,
    suffix: str,
) -> AsyncGenerator[MailboxBinding]:
    actor = await seed_principal(frontend_di, unique_id=f"{unique_id}-{suffix}")
    async with actor.context():
        await connect_company(mail_live_service, mail_live_settings, actor.company_id)
        prefix = mail_live_settings.live_test.mailbox_prefix
        local_part = f"{prefix}{unique_id}-{suffix}".lower().replace("_", "-")[:64]
        password = secrets.token_urlsafe(20)
        binding = await mail_live_service.bind_mailbox(
            MailboxBindingCreatePayload(
                kind=MailboxBindingKind.USER,
                user_id=actor.user_id,
                local_part=local_part,
                password=password,
                provision=True,
                sync_enabled=True,
            ),
            company_id=actor.company_id,
        )
        mail_quota_sweeper.append(binding.email_address)
        try:
            yield binding
        finally:
            await mail_live_service.unbind_mailbox(binding.mailbox_binding_id, company_id=actor.company_id)
