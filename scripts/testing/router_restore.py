"""Exercise the published Router ledger in the disposable payment recovery cluster."""

from decimal import Decimal
from hashlib import sha256
from uuid import UUID

from oxyde import atomic, execute_raw

from core.billing.model_pricing import TokenTariff
from core.billing.router import RouterDelivery, RouterReceipt, RouterUsage, snapshot
from core.models.balance_entry import BalanceEntry
from core.models.billing_models import TariffPlan, UsageRecord
from core.models.identity_models import Company, User
from core.models.router_operation import RouterOperation
from core.types import require_json_object

_COMPANY = "probe:router"
_USER = "probe:router-user"
_SETTLED, _LATE, _UNKNOWN = (UUID(int=n) for n in (1, 2, 3))
_CHARGE = Decimal("0.105")


def _digest(text: str) -> str:
    return sha256(text.encode()).hexdigest()


def _proof(op: UUID) -> str:
    # Synthetic fixture for the database boundary. The Router tests exercise the signer.
    return _digest(f"restore-probe:{op}")


async def _finish(op: UUID, *, conflict: bool = False) -> None:
    row = await RouterOperation.get(str(op))
    assert row and row.tariff
    receipt = RouterReceipt(
        operation_id=op, outcome="completed", usage=RouterUsage(prompt_tokens=100, completion_tokens=5),
    )
    wire = receipt.model_dump_json(exclude_none=True)
    # Different bytes for the same operation must not acknowledge the original delivery.
    if conflict:
        wire += " "
    delivery = RouterDelivery.from_wire(wire.encode())
    action, amount = delivery.receipt.settlement(row.cost_origin, row.endpoint, Decimal(1), row.tariff)
    assert action == "charge" and amount == _CHARGE
    async with atomic(using="shared"):
        _ = await execute_raw("SET LOCAL ROLE router_restore_receipts", [], using="shared")
        rows = await execute_raw(
            "SELECT public.router_finish_published($1, $2, 'settled', $3) AS accepted",
            [wire, _proof(op), str(amount)], using="shared",
        )
        assert rows and require_json_object(rows[0])["accepted"] is (not conflict)


async def seed() -> None:
    """These committed rows exist only in WAL, after the base backup was taken."""
    _ = await Company.objects.create(instance=Company(company_id=_COMPANY, name="Synthetic Router", balance=Decimal(10)))
    _ = await User.objects.create(instance=User(user_id=_USER, name="Synthetic"))
    tariff = snapshot(TokenTariff.from_catalog(TariffPlan.BASIC, {"*": 0.001}, {}))
    async with atomic(using="shared"):
        for op in (_SETTLED, _LATE, _UNKNOWN):
            await RouterOperation(
                operation_id=str(op), reservation_id=str(op), user_id=_USER, company_id=_COMPANY,
                project_id="restore", principal_id="app", connection_revision="v1", endpoint="chat/completions",
                model_id="test/chat", scope_digest=_digest(f"scope:{op}"), request_digest=_digest(f"request:{op}"),
                cost_origin="platform", held_rub=Decimal(1), tariff=tariff,
                network_path={"settlement_digest": _digest(_proof(op))},
            ).insert_admission()
    await _finish(_SETTLED)
    await _check({_SETTLED})


async def _check(settled: set[UUID]) -> None:
    held = Decimal(3 - len(settled))
    assert await RouterOperation.held_for_company(_COMPANY) == held
    rows = await RouterOperation.objects.filter(company_id=_COMPANY).all()
    assert {UUID(row.operation_id) for row in rows} == {_SETTLED, _LATE, _UNKNOWN}
    entries = await BalanceEntry.for_company_by_position_asc(_COMPANY)
    assert [entry.delta for entry in entries] == [Decimal(10), *([-_CHARGE] * len(settled))]
    for row in rows:
        usage = await UsageRecord.by_span_and_rule(row.operation_id, "router:inference")
        if UUID(row.operation_id) in settled:
            assert row.state == "settled" and row.held_rub == 0 and row.charged_rub == _CHARGE
            assert row.receipt and row.receipt_wire_digest and usage and usage.usage_id == row.usage_id
            assert sum(item.kind == "usage" and item.reference == row.usage_id for item in entries) == 1
        else:
            assert row.state == "admitted" and row.held_rub == 1 and row.charged_rub is None
            assert not row.receipt and not row.usage_id and not usage
    account = await Company.get(_COMPANY)
    assert account and account.balance_version == len(settled)
    assert account.balance == Decimal(10) - len(settled) * _CHARGE
    assert not await BalanceEntry.discrepancies_by_company_id_asc()


async def verify() -> None:
    await _check({_SETTLED})
    await _finish(_SETTLED)
    await _finish(_SETTLED, conflict=True)
    await _finish(_LATE)
    await _finish(_LATE)
    await _finish(_LATE, conflict=True)
    await _check({_SETTLED, _LATE})
