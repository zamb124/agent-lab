"""Запрет обходов единого времени в коде платформы."""

import ast
from pathlib import Path

from scripts.gates.kit import REPO_ROOT

_CLOCK = Path("core/utils/time.py")
_FORBIDDEN = {"utcnow", "utcfromtimestamp", "today", "now"}
_DATETIME = {"datetime", "datetime.datetime", "date", "datetime.date"}


def violations(path: Path, text: str) -> list[tuple[int, str]]:
    if path == _CLOCK or not any(
        k in text for k in ("datetime", "Datetime", "Instant", "tzinfo", ".today", "astimezone", ".fromisoformat")
    ):
        return []
    tree = ast.parse(text, str(path))
    symbols = {"datetime": "datetime.datetime", "date": "datetime.date"}
    for item in ast.walk(tree):
        if isinstance(item, ast.Import):
            for alias in item.names:
                if alias.name == "datetime":
                    symbols[alias.asname or alias.name] = alias.name
        if isinstance(item, ast.ImportFrom) and item.module == "datetime":
            for alias in item.names:
                symbols[alias.asname or alias.name] = "datetime." + alias.name

        if isinstance(item, ast.ImportFrom) and item.module == "core.utils.time":
            for alias in item.names:
                symbols[alias.asname or alias.name] = alias.name

    def resolve(expr: ast.expr) -> str:
        name, dot, suffix = ast.unparse(expr).partition(".")
        return symbols.get(name, name) + dot + suffix

    def explicit_zone(call: ast.Call, index: int, name: str) -> bool:
        zone = call.args[index] if index < len(call.args) else next(
            (kw.value for kw in call.keywords if kw.arg == name), None
        )
        return zone is not None and not (isinstance(zone, ast.Constant) and zone.value is None)

    def broad_input(annotation: ast.expr) -> bool:
        return any(
            isinstance(node, ast.Name | ast.Attribute)
            and resolve(node).split(".")[-1] in {"Instant", "InstantText"}
            for node in ast.walk(annotation)
        )

    errors: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "pydantic":
            if any(a.name in {"AwareDatetime", "NaiveDatetime"} for a in node.names):
                errors.append((node.lineno, "Use Instant to reject numeric epochs"))
        if isinstance(node, ast.ClassDef):
            if any(ast.unparse(base) == "Protocol" for base in node.bases):
                continue
            for field in node.body:
                if not isinstance(field, ast.AnnAssign):
                    continue
                if (node.name.endswith("Request") or (
                    "realtime" in path.parts and node.name.endswith("Payload")
                )) and broad_input(field.annotation):
                    errors.append((field.lineno, "Use UTCInput for UI timestamps"))
                if not any(
                    isinstance(t, ast.Name | ast.Attribute) and resolve(t) == "datetime.datetime"
                    for t in ast.walk(field.annotation)
                ):
                    continue
                if (
                    not isinstance(field.value, ast.Call)
                    or ast.unparse(field.value.func) != "instant_field"
                ):
                    errors.append(
                        (field.lineno, "Use Instant for DTOs or instant_field() for columns")
                    )
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and "api" in path.parts:
            for arg in [*node.args.args, *node.args.kwonlyargs]:
                if arg.annotation is not None and broad_input(arg.annotation):
                    errors.append((arg.lineno, "Use UTCInput for HTTP parameters"))
                if arg.annotation is not None and any(
                    isinstance(t, ast.Name | ast.Attribute) and resolve(t) == "datetime.datetime"
                    for t in ast.walk(arg.annotation)
                ):
                    errors.append((arg.lineno, "Use UTCInput for HTTP parameters"))
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name | ast.Attribute) and resolve(node.func) == "datetime.datetime":
            if not explicit_zone(node, 7, "tzinfo"):
                errors.append((node.lineno, "Datetime constructor requires a timezone"))
        if not isinstance(node.func, ast.Attribute):
            continue
        method = node.func.attr
        if method not in _FORBIDDEN | {"replace", "astimezone", "fromtimestamp", "fromisoformat", "combine"}:
            continue
        receiver = resolve(node.func.value)
        args = {kw.arg for kw in node.keywords}
        if method == "replace" and "tzinfo" in args:
            errors.append((node.lineno, "Changing tzinfo loses source semantics"))
        if method == "astimezone" and not explicit_zone(node, 0, "tz"):
            errors.append((node.lineno, "Implicit host timezone"))
        if receiver in _DATETIME:
            if method == "fromisoformat" and receiver == "datetime.date":
                errors.append((node.lineno, "Use parse_calendar_day"))
            if method == "fromisoformat" and receiver == "datetime.datetime":
                errors.append((node.lineno, "Use parse_instant or parse_calendar_instant"))
            if method in _FORBIDDEN:
                errors.append((node.lineno, "Use core.utils.time.utcnow"))
            if method == "combine" and not explicit_zone(node, 2, "tzinfo"):
                errors.append((node.lineno, "Datetime combination requires an explicit timezone"))
            if method == "fromtimestamp" and not explicit_zone(node, 1, "tz"):
                errors.append((node.lineno, "Epoch requires an explicit timezone"))
    return errors


def main() -> int:
    failures = 0
    for root in ("apps", "core", "sdk", "desktop", "mobile", "scripts"):
        for path in sorted((REPO_ROOT / root).rglob("*.py")):
            relative = path.relative_to(REPO_ROOT)
            for line, message in violations(relative, path.read_text(encoding="utf-8")):
                print(f"{relative}:{line}: {message}")
                failures += 1
    print(f"backend.instants: {failures} violations")
    return int(failures > 0)


if __name__ == "__main__":
    raise SystemExit(main())
