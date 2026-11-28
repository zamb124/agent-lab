"""company_id почты приходит аргументом, а не подставляется из контекста."""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from apps.flows.di import FlowsDi
from apps.flows.src.channels.email import EmailChannelHandler
from core.api.mail import get_mail_connection
from core.context import clear_context, set_context
from core.mail.exceptions import MailConfigError
from core.mail.models import (
    CompanyMailConnectionUpsertPayload,
    MailProvider,
    PersonalMailboxHealthcheckPayload,
)
from core.mail.service import MailService
from core.models.context_models import Context
from tests.core.mail.conftest import seed_mail_company_member


def _connection_payload(unique_id: str) -> CompanyMailConnectionUpsertPayload:
    return CompanyMailConnectionUpsertPayload(
        mail_domain=f"{unique_id}.example.com",
        provider=MailProvider.GENERIC_IMAP_SMTP,
        imap_host="imap.example.com",
        imap_port=993,
        smtp_host="smtp.example.com",
        smtp_port=465,
        use_ssl=True,
    )


@pytest.mark.asyncio
async def test_get_connection_uses_argument_not_active_company(
    mail_service: MailService,
    di: FlowsDi,
    unique_id: str,
) -> None:
    company_a = f"mailco_a_{unique_id}"
    company_b = f"mailco_b_{unique_id}"
    _ = await seed_mail_company_member(
        di,
        company_id=company_a,
        user_id=f"user_a_{unique_id}",
        unique_id=f"a{unique_id}",
    )
    stored = await mail_service.upsert_connection(
        _connection_payload(unique_id),
        company_id=company_a,
    )
    _ = await seed_mail_company_member(
        di,
        company_id=company_b,
        user_id=f"user_b_{unique_id}",
        unique_id=f"b{unique_id}",
    )
    found = await mail_service.get_connection(company_id=company_a)
    assert found is not None
    assert found.company_mail_connection_id == stored.company_mail_connection_id
    assert found.company_id == company_a
    assert await mail_service.get_connection(company_id=company_b) is None
    assert await mail_service.get_connection(company_id=" ") is None
    with pytest.raises(ValueError, match=r"company_id cannot be empty\."):
        _ = await mail_service.get_connection(company_id="")


@pytest.mark.asyncio
async def test_mail_http_and_personal_healthcheck_require_active_company(
    mail_service: MailService,
    di: FlowsDi,
    unique_id: str,
) -> None:
    company, user = await seed_mail_company_member(
        di,
        company_id=f"mailco_ctx_{unique_id}",
        user_id=f"user_ctx_{unique_id}",
        unique_id=unique_id,
    )
    clear_context()
    with pytest.raises(HTTPException) as missing_context:
        _ = await get_mail_connection(di)
    assert missing_context.value.status_code == 400
    assert missing_context.value.detail == "active_company is required for mail operations"
    with pytest.raises(
        MailConfigError,
        match="active_company is required for mail operations",
    ):
        _ = await mail_service.healthcheck_personal_credentials(
            PersonalMailboxHealthcheckPayload(
                email_address=f"me.{unique_id}@gmail.com",
                password="app-password",
                imap_host="imap.gmail.com",
                smtp_host="smtp.gmail.com",
            )
        )
    _ = set_context(
        Context(
            user=user,
            active_company=None,
            user_companies=[company],
            channel="test",
        )
    )
    with pytest.raises(HTTPException) as missing_company:
        _ = await get_mail_connection(di)
    assert missing_company.value.status_code == 400
    assert missing_company.value.detail == "active_company is required for mail operations"
    clear_context()


@pytest.mark.asyncio
async def test_email_channel_mailbox_requires_active_company(
    mail_service: MailService,
) -> None:
    channel = EmailChannelHandler(mail_service)
    clear_context()
    with pytest.raises(RuntimeError, match="Context is required but is not set"):
        _ = await channel.send_message(
            recipient="person@example.com",
            text="hello",
            config={"delivery": "mailbox", "mailbox_binding_id": "mbx_missing"},
            variables={},
            subject="subject",
        )
