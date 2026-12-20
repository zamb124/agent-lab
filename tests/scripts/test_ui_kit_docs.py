"""Контракт UIKDS может импортировать реальные проверки из frontend_core."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from scripts.gates.frontend.ui_kit_docs import contract_issue


class TestKitContracts(TestCase):
    def test_imported_contract(self) -> None:
        with TemporaryDirectory() as directory:
            entry = Path(directory) / "contract.spec.ts"
            _ = entry.write_text("import './button.spec.js';")
            self.assertIn("missing", contract_issue(entry) or "")
            imported = entry.with_name("button.spec.ts")
            _ = imported.write_text("it('activates', () => expect(count).to.equal(1));")
            self.assertIsNone(contract_issue(entry))
            _ = imported.write_text("it.skip('activates', () => expect(count).to.equal(1));")
            self.assertIn("skipped", contract_issue(entry) or "")

    def test_registration_is_not_behavior(self) -> None:
        with TemporaryDirectory() as directory:
            entry = Path(directory) / "contract.spec.ts"
            _ = entry.write_text("""
                // expect(count).to.equal(1);
                it('registers', () => expect(customElements.get('example-tag')).to.exist);
            """)
            self.assertIn("registration", contract_issue(entry) or "")
