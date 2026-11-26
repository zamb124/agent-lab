from pathlib import Path

from scripts.gates.backend.strict_agent_architecture import (
    collect_violations,
    in_process_exec_violations,
)


def test_strict_agent_architecture_gates_are_clean() -> None:
    violations = collect_violations()
    assert violations == [], "\n".join(violation.format() for violation in violations)


def test_in_process_exec_detects_builtin_calls_only() -> None:
    """Встроенные eval/exec — нарушение, одноимённый метод клиента (Redis EVAL) — нет."""
    source = "eval('1 + 1')\nexec(code, namespace)\nredis.eval(script, 1, key)\n"
    violations = in_process_exec_violations(Path("apps/flows/src/sample.py"), source)
    assert sorted((violation.lineno, violation.message.split("(")[0]) for violation in violations) == [
        (1, "in-process eval"),
        (2, "in-process exec"),
    ]
