"""Reimbursement bodies are independent evidence. No customer data belongs in reports."""

from datetime import date, timedelta

import pytest

from core.models.balance_entry import AcquiringMovement
from core.payments.reimbursement import RegisterControl, compare_movements, read_register

_DAY = date(2026, 12, 31)
_CONTROL = RegisterControl(
    provider="test", terminal="T1", first=_DAY, last=_DAY, rows=1, gross=10001, net=9850,
)
_LINE = (
    "1;card;Mir;order:1;31.12.2026;12:00:00;MSK;123;T1;31.12.2026;31.12.2026;"
    + '100.01;1.50;0.01;98.50;Debit;123;42;Shop;Dom;"Email:buyer@invalid;Phone:111";Покупка\r\n'
).encode("cp1251")
_LOCAL = AcquiringMovement(order="order:1", payment="42", kopecks=10001)


def test_fee_is_separate_and_reordering_has_no_effect() -> None:
    credit = _LINE.replace(b"100.01;1.50;0.01;98.50;Debit", b"-100.01;0.00;0.00;-100.01;Credit")
    refund = _LOCAL.model_copy(update={"kopecks": -10001})
    control = _CONTROL.model_copy(update={"rows": 2, "gross": 0, "net": -151})
    for first, last in ((_LINE, credit), (credit, _LINE)):
        body = first + b"2" + last[1:]
        rows = read_register(body, control)
        report = compare_movements(control, rows, [refund, _LOCAL], {"sha"})
        assert not report.control_errors and not report.differences
        assert report.matched == 2 and report.bank_fee == 150 and report.fiscal_fee == 1
        assert "buyer" not in report.model_dump_json()


@pytest.mark.parametrize(("original", "replacement"), [
    (b"\r\n", b""), (b"100.01", b"100.011"), (b"1;card", b"2;card"),
    (b"1;card", b"1;card;extra;column"), (b"MSK", b"UTC"), (b"T1", b"T2"),
    (b"31.12.2026", b"01.12.2026"), (b"42;", b"42.5;"), (b"100.01", b"NaN"),
    (b"order:1", b"=command"), (b"42;", b"\x00;"),
])
def test_corrupt_file_never_produces_a_partial_result(original: bytes, replacement: bytes) -> None:
    with pytest.raises(ValueError) as error:
        _ = read_register(_LINE.replace(original, replacement), _CONTROL)
    assert "buyer" not in str(error.value)


@pytest.mark.parametrize(("original", "replacement", "reason"), [
    (b"Debit", b"Chargeback", "dispute_or_adjustment"),
    (b"Debit", b"Chargeback_Reversal", "dispute_or_adjustment"),
    (b"Debit", b"Credit", "unexpected_sign"),
    (b"98.50", b"98.51", "fee_mismatch"),
    (b"100.01;1.50;0.01;98.50", b"100.02;1.50;0.01;98.51", "amount_mismatch"),
    (b"100.01;1.50;0.01;98.50;Debit", b"-25.00;0.00;0.00;-25.00;Credit", "refund_mismatch"),
])
def test_ambiguous_evidence_is_never_an_instruction_to_settle(original: bytes, replacement: bytes, reason: str) -> None:
    rows = read_register(_LINE.replace(original, replacement), _CONTROL)
    report = compare_movements(_CONTROL, rows, [_LOCAL], {"sha"})
    assert [issue.reason for issue in report.differences] == [reason]
    assert report.matched == 0


def test_repeated_row_is_visible_even_when_a_file_was_renamed() -> None:
    rows = read_register(_LINE + b"2" + _LINE[1:], _CONTROL)
    report = compare_movements(_CONTROL, rows, [_LOCAL], {"sha"})
    assert report.control_errors == ["row_count", "gross", "net"]
    assert report.differences[0].reason == "ambiguous_duplicate"
    assert report.matched == 0


def test_calendar_requires_explicit_empty_days_and_statement_matches_transfer_day() -> None:
    earlier = _DAY - timedelta(days=1)
    later = _DAY + timedelta(days=1)
    body = _LINE.replace(b"31.12.2026;100.01", b"01.01.2027;100.01")
    control = _CONTROL.model_copy(update={"first": earlier, "statement": {_DAY: 9850}})
    rows = read_register(body, control)
    report = compare_movements(control, rows, [_LOCAL], {"sha"})
    assert report.matched == 1 and report.transfer_totals == {later: 9850}
    assert report.control_errors == ["missing_days", "statement_mismatch"] and report.missing_days == [earlier]
    valid = control.model_copy(update={"zero_days": frozenset({earlier}), "statement": {later: 9850}})
    assert not compare_movements(valid, rows, [_LOCAL], {"sha"}).control_errors
    conflict = valid.model_copy(update={"zero_days": frozenset({earlier, _DAY})})
    assert compare_movements(conflict, rows, [_LOCAL], {"sha"}).control_errors == ["unexpected_activity"]


def test_equal_total_cannot_hide_missing_movement_or_extra_order() -> None:
    report = compare_movements(_CONTROL, read_register(_LINE, _CONTROL), [
        _LOCAL.model_copy(update={"order": "extra"}),
    ], {"sha"})
    assert not report.control_errors and report.matched == 0
    assert {row.reason for row in report.differences} == {"missing_in_register", "missing_in_ledger"}


def test_overlapping_registers_cannot_erase_an_unknown_bank_operation() -> None:
    rows = read_register(_LINE, _CONTROL)
    movements = [_LOCAL.model_copy(update={"historical": True, "issue": "missing_bank_claim"})]
    report = compare_movements(_CONTROL, rows, movements, {"sha"})
    assert report.historical_rows == 1 and report.matched == 0
    assert report.differences[0].reason == "missing_bank_claim"
