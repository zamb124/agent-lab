"""Compare complete reimbursement bodies to the ledger. Only the result goes to stdout."""

import argparse
import asyncio
from pathlib import Path

from oxyde import db

from core.config import get_settings
from core.payments.reimbursement import RegisterControl, reconcile_registers


async def check(control_file: Path, registers: list[Path], incoming: Path | None = None) -> int:
    try:
        control = RegisterControl.model_validate_json(control_file.read_bytes())
    except ValueError:
        raise ValueError("Invalid register control file") from None
    settings = get_settings()
    if control.provider not in settings.payment_providers.providers:
        raise ValueError("Unknown provider")
    url = settings.database.shared_url
    if not url:
        raise ValueError("Missing shared database URL")
    await db.init(shared=url)
    try:
        report = await reconcile_registers(control, registers, incoming=incoming)
    finally:
        await db.close()
    print(report.model_dump_json(indent=2))
    return 1 if not report.statement_checked or report.control_errors or report.differences else 0


class Arguments(argparse.Namespace):
    def __init__(self) -> None:
        super().__init__()
        self.control: Path = Path()
        self.registers: list[Path] = []
        self.incoming: Path | None = None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("control", type=Path)
    _ = parser.add_argument("registers", nargs="*", type=Path)
    _ = parser.add_argument("--incoming", type=Path, help="Normalized incoming invoice transfers")
    args = parser.parse_args(namespace=Arguments())
    raise SystemExit(asyncio.run(check(args.control, args.registers, args.incoming)))
