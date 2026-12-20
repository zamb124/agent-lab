"""Карта кандидатов для ручной проверки. Запуск из корня проекта, результат в stdout."""

import ast
import csv
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOTS = ("core", "apps", "sdk", "desktop", "mobile", "scripts")
SQL = {
    "sql-naive-cast": r"::\s*timestamp\b(?!\s+with\s+time\s+zone)|\bas\s+timestamp\b(?!\s+with\s+time\s+zone)",
    "sql-at-zone": r"\bat\s+time\s+zone\b",
}
WEB = {
    "local-input": r"datetime-local",
    "js-date": r"\b(?:new Date|Date\.parse)\s*\(",
    "js-cut-iso": r"toISOString\(\)\.(?:slice|split|substring)",
    "js-intl": r"Intl\.DateTimeFormat|toLocale(?:Date|Time)?String\(",
}
NATIVE = {
    "native-local": r"\b(?:LocalDateTime|NaiveDateTime|DateTime\.Now|Local::now|Unspecified)\b",
    "native-protocol": r"ISO8601|timeIntervalSince1970|currentTimeMillis|ofEpoch|timestamp_millis|from_timestamp|UnixTime",
}
LANGUAGES = {
    ".py": SQL,
    ".sql": SQL,
    **dict.fromkeys((".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs", ".html"), WEB),
    **dict.fromkeys((".swift", ".rs", ".java", ".kt", ".cs"), NATIVE),
}


def python_candidates(code: str, name: str):
    tree = ast.parse(code, name)
    for node in ast.walk(tree):
        if isinstance(node, ast.AnnAssign) and re.search(
            r"\bdatetime\b", ast.unparse(node.annotation)
        ):
            yield node.lineno, "datetime-annotation"
        if not isinstance(node, ast.Call):
            continue
        call = ast.unparse(node.func)
        keywords = {k.arg: k.value for k in node.keywords}
        if call.endswith(".replace") and "tzinfo" in keywords:
            yield (
                node.lineno,
                "strip-tz" if ast.unparse(keywords["tzinfo"]) == "None" else "attach-tz",
            )
        if call.endswith((".now", ".astimezone")) and not node.args and "tz" not in keywords:
            yield node.lineno, "implicit-local"
        if call.endswith((".utcnow", ".utcfromtimestamp", ".today")):
            yield node.lineno, "legacy-clock"
        if call.endswith(".fromtimestamp") and len(node.args) < 2 and "tz" not in keywords:
            yield node.lineno, "implicit-epoch-zone"
        if call.endswith(".fromisoformat"):
            yield node.lineno, "parse-iso"
        if (
            call in ("datetime", "datetime.datetime", "datetime.combine")
            and "tzinfo" not in keywords
        ):
            yield node.lineno, "constructor-review"
        if call == "ensure_utc":
            yield node.lineno, "ensure-utc"


def main() -> None:
    files = subprocess.check_output(["rg", "--files", "-0", *ROOTS]).decode().split("\0")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("file", "line", "candidate"))
    counts: Counter[str] = Counter()
    for name in sorted(files):
        ext = Path(name).suffix
        if ext not in LANGUAGES:
            continue
        counts[ext] += 1
        code = Path(name).read_text(encoding="utf-8")
        hits: set[tuple[int, str]] = set(python_candidates(code, name)) if ext == ".py" else set()
        for rule, pattern in LANGUAGES[ext].items():
            for match in re.finditer(pattern, code, re.IGNORECASE if ext in (".py", ".sql") else 0):
                hits.add((code.count("\n", 0, match.start()) + 1, rule))
        writer.writerows((name, line, rule) for line, rule in sorted(hits))
    print(dict(counts), file=sys.stderr)


if __name__ == "__main__":
    main()
