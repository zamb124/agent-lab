"""Фикстуры offline-тестов почты."""


from __future__ import annotations

import pytest

from apps.flows.di import FlowsDi
from apps.frontend.di import FrontendDi
from core.config import get_settings
from core.config.models import MailConfig
from core.context import clear_context
from core.di import require_di
from core.mail.attachment_index import MailAttachmentFileIndex
from core.mail.service import MailService
from core.models.identity_models import Company, User
from tests.core.mail.accounts import seed_mail_company_member
from tests.core.mail.fakes import RecordingMailServerPort


@pytest.fixture()
def recording_mail_port() -> RecordingMailServerPort:
    return RecordingMailServerPort(supports_provision=True)


@pytest.fixture()
def mail_service(
    recording_mail_port: RecordingMailServerPort,
    di: FlowsDi,
) -> MailService:
    return MailService(
        authz=di.authz_service,
        namespace_service=di.namespace_service,
        mail_config=MailConfig(),
        port_override=recording_mail_port,
        files_service=di.files_service,
        attachment_file_index=MailAttachmentFileIndex(),
        calendar_sync=get_settings().calendar_sync,
    )


@pytest.fixture()
def mail_member_context(di: FlowsDi, unique_id: str):
    """Function-scoped helper: seed + context; clears context on teardown."""

    async def _seed(
        *,
        company_id: str,
        user_id: str,
        display_name: str | None = None,
    ) -> tuple[Company, User]:
        return await seed_mail_company_member(
            di,
            company_id=company_id,
            user_id=user_id,
            unique_id=unique_id,
            display_name=display_name,
        )

    yield _seed
    clear_context()


@pytest.fixture()
def inject_mail_service(frontend_app, mail_service: MailService):
    di = require_di(frontend_app, FrontendDi)
    previous = di.mail_service
    object.__setattr__(di, "mail_service", mail_service)
    try:
        yield mail_service
    finally:
        object.__setattr__(di, "mail_service", previous)
