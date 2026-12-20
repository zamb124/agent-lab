"""Проверки диагностики frontend-engineer на настоящем стеке и минимальных TS-примерах."""

from pathlib import Path
from unittest import TestCase

from scripts.tools.ui_audit import reducer_findings, section_pipeline, stack_builds_ui

REPO = Path(__file__).resolve().parents[2]


class TestUiAudit(TestCase):
    def test_stack_builds_ui(self) -> None:
        checks = section_pipeline()
        self.assertTrue(checks["make test-up собирает UI (mk/test.mk)"])

    def test_missing_build_and_unwired_command(self) -> None:
        target = "test-up:\n\tuv run python -m scripts.testing.stack up --infra"
        stack = (REPO / "scripts/testing/stack.py").read_text()
        self.assertFalse(stack_builds_ui(target.replace("--infra", ""), stack))
        self.assertFalse(stack_builds_ui(target, stack.replace('"ui-build"', '"unrelated"')))
        self.assertFalse(stack_builds_ui(target, stack.replace("cmd_up(infra=args.infra)", "cmd_up(infra=False)")))

    def test_request_follows_own_factory_method(self) -> None:
        source = """
const read = createAsyncOp({
    name: 'service/code',
    restMirror: { method: 'GET', path: '/code' },
    extraReducer: (state, event, events) => {
        if (event.type === events.REQUESTED) return { ...state, cache: {} };
    }
});
const write = createAsyncOp({
    name: 'service/code',
    restMirror: { method: 'POST', path: '/code' },
    extraReducer: (state, event, events) => {
        if (event.type === events.REQUESTED) return { ...state, result: true };
    }
});
"""
        findings = reducer_findings(source, "example.ts")
        self.assertEqual(len(findings), 1, findings)
        self.assertIn("result", findings[0])
