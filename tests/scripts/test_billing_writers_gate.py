"""Financial writes belong to the existing settlement functions."""

from pathlib import Path

import pytest

from scripts.gates.backend import billing_span


@pytest.mark.parametrize(("path", "caller", "operation", "allowed"), [
    ("apps/frontend/api/settings.py", "update_profile", "Company.add_balance(cid, 100)", False),
    ("core/models/payment_transaction.py", "bind_checkout", "Company.add_balance(cid, 100)", False),
    ("core/models/payment_transaction.py", "finalize_credit", "Company.add_balance(cid, 100)", True),
    ("core/billing/service.py", "quote", "company.post_locked_balance_delta(-1, usage=True)", False),
    ("core/billing/service.py", "_record_locked_usage", "company.post_locked_balance_delta(-1, usage=True)", True),
    ("apps/idle/tasks/test.py", "tick", "Company.start_billing_period(cid)", False),
    ("core/models/identity_models/company.py", "edit", "cls.objects.filter(company_id=cid).update(balance=10)", False),
    ("apps/frontend/api/settings.py", "edit", "Company.objects.filter(company_id=cid).update(current_month_spent=0)", False),
    ("apps/frontend/api/settings.py", "edit", "Company.objects.filter(company_id=cid).update(name=name)", True),
])
def test_money_writer_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str, caller: str, operation: str, allowed: bool,
) -> None:
    target = tmp_path / path
    target.parent.mkdir(parents=True)
    _ = target.write_text(f"async def {caller}():\n    await {operation}\n", encoding="utf-8")
    monkeypatch.setattr(billing_span, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(billing_span, "SCAN_ROOTS", (tmp_path,))
    assert billing_span.main() == (0 if allowed else 1)
