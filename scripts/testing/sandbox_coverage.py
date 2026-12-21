"""Verify both guest and graph tool calls in one pytest run against the live catalog."""

import sys
from collections import Counter, defaultdict
from pathlib import Path
from xml.etree import ElementTree

from apps.flows.tools.builtin_specs import builtin_tool_ids
from core.capabilities import CAPABILITY_LANGUAGES
from tests.sandbox.tool_cases import CLIENT_CALLS, GOOGLE_CALLS, GRAPH_ONLY, MAIL_CALLS


def audit(report: Path) -> int:
    catalog = builtin_tool_ids()
    expected = {
        **dict.fromkeys(CLIENT_CALLS, "client_tools"),
        **dict.fromkeys(GOOGLE_CALLS, "oauth_required"),
        **dict.fromkeys(MAIL_CALLS, "missing_binding"),
        "ask_user": "user_message",
        "handoff_to_flow": "handoff",
        "hitl_operator_task": "operator_task",
        "mail_create_mailbox": "missing_connection",
        "mail_connect_personal": "missing_credentials",
    }
    outcomes: dict[tuple[str, str], set[str]] = defaultdict(set)
    rejected = 0
    for case in ElementTree.parse(report).iter("testcase"):
        if any(case.find(tag) is not None for tag in ("error", "failure", "skipped")):
            rejected += 1
            continue
        for prop in case.findall("properties/property"):
            key = prop.get("name", "")
            if not key.startswith("sandbox."):
                continue
            _, language, status = key.split(".")
            tool = prop.attrib["value"]
            if tool not in catalog or language not in (*CAPABILITY_LANGUAGES, "graph"):
                raise ValueError(f"Observation outside the current matrix: {language}/{tool}")
            outcomes[language, tool].add(status)

    missing = Counter[str]()
    for tool in GRAPH_ONLY - {"sandbox_codegen"}:
        if "completed" not in outcomes["graph", tool]:
            missing[f"{tool} graph"] += 1
    for language in CAPABILITY_LANGUAGES:
        counts = Counter[str]()
        for tool in sorted(catalog):
            seen = outcomes[language, tool]
            counts.update(seen)
            if "boundary" not in seen:
                missing[f"{tool} boundary"] += 1
            if tool == "sandbox_codegen":
                for mode in ("ready", "generate"):
                    if mode not in seen:
                        missing[f"{tool} {mode}"] += 1
            elif tool not in GRAPH_ONLY and expected.get(tool, "completed") not in seen:
                missing[f"{tool} scenario"] += 1
        print(language, dict(sorted(counts.items())))
    for label, count in sorted(missing.items()):
        print(f"missing {label}: {count}")
    print(f"{len(catalog)} tools, {sum(missing.values())} missing checks, {rejected} unsuccessful tests")
    return int(bool(missing or rejected))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python -m scripts.testing.sandbox_coverage REPORT.xml")
    raise SystemExit(audit(Path(sys.argv[1])))
