"""Фабрики пользователей и реальных почтовых ящиков для Core и Flows."""

from dataclasses import dataclass, field
from uuid import uuid4

from apps.flows.di import FlowsDi
from core.authz.models import AuthzObject, AuthzSubject
from core.authz.types import AuthzConsistency, AuthzRelation
from core.clients.mail_client import MailClient
from core.config import get_settings
from core.config.models import MailConfig, MailLivePersonalConfig, MailTlsConfig
from core.context import set_context
from core.mail.models import (
    CompanyMailConnectionUpsertPayload,
    MailboxBinding,
    MailboxBindingCreatePayload,
    MailboxBindingKind,
    MailboxSecret,
    MailProvider,
    PersonalMailboxConnectPayload,
    PersonalMailboxHealthcheckPayload,
)
from core.mail.service import MailService
from core.models.context_models import Context
from core.models.identity_models import Company, User, UserStatus
from tests.core.mail.greenmail import (
    GREENMAIL_CA_FILE,
    GREENMAIL_IMAP_HOST,
    GREENMAIL_IMAP_PORT,
    GREENMAIL_MAIL_DOMAIN,
    GREENMAIL_SMTP_HOST,
    GREENMAIL_SMTP_PORT,
    greenmail_create_user,
)
from tests.fixtures.auth import set_test_company_member_roles


def personal_payload[P: (PersonalMailboxConnectPayload, PersonalMailboxHealthcheckPayload)](
    payload: type[P], config: MailLivePersonalConfig, secret: MailboxSecret,
) -> P:
    return payload(
        email_address=secret.email_address,
        password=secret.password,
        imap_host=config.imap_host,
        imap_port=config.imap_port,
        smtp_host=config.smtp_host,
        smtp_port=config.smtp_port,
        use_ssl=config.use_ssl,
    )


async def seed_mail_company_member(
    di: FlowsDi,
    *,
    company_id: str,
    user_id: str,
    unique_id: str,
    display_name: str | None = None,
) -> tuple[Company, User]:
    """Создаёт company+user в shared DB и Context для mail sync / personal ns."""
    name = display_name if display_name is not None else f"Mail User {unique_id}"
    user = User(
        user_id=user_id,
        name=name,
        status=UserStatus.ACTIVE,
        emails=[f"{user_id}@mail.test"],
        companies={company_id: ["owner", "admin"]},
        active_company_id=company_id,
    )
    company = Company(
        company_id=company_id,
        name=f"Mail Co {unique_id}",
        subdomain=f"m{unique_id}"[:32],
        owner_user_id=user_id,
        members={user_id: ["owner", "admin"]},
    )
    _ = await User.set(user)
    _ = await Company.set(company)
    await set_test_company_member_roles(
        di.authz_service,
        company_id=company_id,
        user_id=user_id,
        roles=["owner", "admin"],
    )
    _ = set_context(
        Context(
            user=user,
            active_company=company,
            user_companies=[company],
            channel="test",
        )
    )
    return company, user


@dataclass(frozen=True, slots=True)
class GreenMailbox:
    company: Company
    user: User
    service: MailService
    binding: MailboxBinding
    password: str = field(repr=False)

    @property
    def client(self) -> MailClient:
        return MailClient(self.service)


async def bind_greenmail_user(
    di: FlowsDi, service: MailService, company: Company, user: User, *, local_part: str,
) -> GreenMailbox:
    """Ящик участника на готовом подключении. Общий MTA требует уникального адреса."""
    assert await di.authz_service.check(
        AuthzSubject.user(user.user_id), AuthzRelation.CAN_VIEW,
        AuthzObject.company(company.company_id), consistency=AuthzConsistency.HIGHER_CONSISTENCY,
    ), "Выданное членство не видно в OpenFGA"
    password = uuid4().hex
    binding = await service.bind_mailbox(
        MailboxBindingCreatePayload(
            kind=MailboxBindingKind.USER,
            user_id=user.user_id,
            local_part=local_part,
            password=password,
            provision=False,
            sync_enabled=True,
        ),
        company_id=company.company_id,
    )
    await greenmail_create_user(binding.email_address, password)
    return GreenMailbox(company, user, service, binding, password)


def live_mail_service(di: FlowsDi, mail: MailConfig) -> MailService:
    """Use the app's authorization and namespace without indexing personal mail."""
    settings = get_settings()
    if settings.database.shared_url is None:
        raise RuntimeError("DATABASE__SHARED_URL обязателен для mail live tests")
    return MailService(
        authz=di.authz_service, namespace_service=di.namespace_service,
        mail_config=mail, calendar_sync=settings.calendar_sync,
    )


async def greenmail_owner(di: FlowsDi, unique_id: str, *, prefix: str) -> GreenMailbox:
    """Создаёт компанию, активирует её контекст и подключает владельца через IMAPS."""
    company, user = await seed_mail_company_member(
        di, company_id=f"{prefix}_{unique_id}", user_id=f"{prefix}_user_{unique_id}",
        unique_id=unique_id,
    )
    return await connect_greenmail(di, company, user, local_part=f"{prefix}{unique_id}")


async def connect_greenmail(di: FlowsDi, company: Company, user: User, *, local_part: str) -> GreenMailbox:
    """Bind the test MTA to an existing actor, including the browser company owner."""
    service = MailService(
        authz=di.authz_service,
        namespace_service=di.namespace_service,
        mail_config=MailConfig(
            tls=MailTlsConfig(extra_ca_file=str(GREENMAIL_CA_FILE), check_hostname=False)
        ),
        files_service=di.files_service,
        calendar_sync=get_settings().calendar_sync,
    )
    _ = await service.upsert_connection(
        CompanyMailConnectionUpsertPayload(
            mail_domain=GREENMAIL_MAIL_DOMAIN,
            provider=MailProvider.GENERIC_IMAP_SMTP,
            imap_host=GREENMAIL_IMAP_HOST,
            imap_port=GREENMAIL_IMAP_PORT,
            smtp_host=GREENMAIL_SMTP_HOST,
            smtp_port=GREENMAIL_SMTP_PORT,
            use_ssl=False,
        ),
        company_id=company.company_id,
    )
    return await bind_greenmail_user(di, service, company, user, local_part=local_part)
