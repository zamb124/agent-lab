"""Stable account IDs and routing per UI worker."""

from tests.fixtures.auth import AccountCompany, Accounts, CompanyAccounts
from tests.ui.e2e_worker import (
    ui_e2e_company2_id,
    ui_e2e_company_id,
    ui_e2e_owner_user_id,
    ui_e2e_subdomain,
    ui_e2e_subdomain_company2,
    ui_e2e_worker_id,
)


def _company(company_id: str, subdomain: str) -> AccountCompany:
    return AccountCompany(
        company_id=company_id, name=f"UI E2E {company_id}", email_domain=f"{company_id}.test", subdomain=subdomain,
    )


def worker_accounts() -> Accounts:
    worker = ui_e2e_worker_id()
    return Accounts(
        CompanyAccounts(
            company=_company(ui_e2e_company_id(), ui_e2e_subdomain()), label="System",
            owner_id=ui_e2e_owner_user_id(), member_id=f"ui_member_{worker}",
        ),
        CompanyAccounts(
            company=_company(ui_e2e_company2_id(), ui_e2e_subdomain_company2()), label="Company2",
            owner_id=f"ui_c2_owner_{worker}", member_id=f"ui_c2_member_{worker}",
        ),
    )
