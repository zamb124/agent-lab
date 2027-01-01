"""Check successful UI invocations against the current built-in tool catalog.

Run with JUnit files in chronological order, optionally pointing --screenshots at
the directory containing the corresponding Playwright captures. A rerun
supersedes only that exact test and parameter set. This checks invocation
coverage. With --decisions, also require acceptance and rejection evidence
from passing chat scenarios for all reviewable server tools. Neither check
proves an undo or a service readback.
"""

import argparse
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

from apps.flows.src.services.tool_preview import requires_review
from apps.flows.tools.builtin_catalog import builtin_tools

CHANNELS = ("browser", "configured", "companion")


class Options(argparse.Namespace):
    def __init__(self) -> None:
        super().__init__()
        self.decisions: bool = False
        self.reports: list[Path] = []
        self.screenshots: Path | None = None


def check(reports: list[Path], screenshots: Path | None, *, decisions: bool = False) -> int:
    latest: dict[tuple[str, str], ET.Element] = {}
    for path in reports:
        for case in ET.parse(path).iter("testcase"):
            latest[case.attrib["classname"], case.attrib["name"]] = case

    covered: dict[str, set[str]] = defaultdict(set)
    missing: set[str] = set()
    accepted: set[str] = set()
    declined: set[str] = set()
    for case in latest.values():
        if any(case.find(reason) is not None for reason in ("failure", "error", "skipped")):
            continue
        invoked: set[str] = set()
        events: dict[str, set[str]] = defaultdict(set)
        for item in case.findall("properties/property"):
            name = item.attrib["name"].split(".", 2)
            if len(name) != 3 or name[0] != "sandbox" or (name[1] not in CHANNELS and not (decisions and name[1] == "decision")):
                continue
            _, channel, stem = name
            tool = item.attrib["value"]
            if not stem or Path(stem).name != stem:
                raise ValueError(f"{tool}: invalid screenshot name")
            if screenshots is not None:
                shot = screenshots / f"{stem}.png"
                if not shot.is_file() or shot.stat().st_size == 0:
                    missing.add(shot.name)
                    continue
            if channel == "decision":
                for stage in ("accept", "reject", "declined"):
                    if stem.startswith(f"decision-{stage}-"):
                        events[tool].add(stage)
                continue
            covered[tool].add(channel)
            if channel in ("browser", "configured"):
                invoked.add(tool)
        for tool in invoked:
            if "accept" in events[tool]:
                accepted.add(tool)
            if {"reject", "declined"} <= events[tool]:
                declined.add(tool)

    catalog = set(builtin_tools())
    actual = set(covered)
    print(f"UI journeys: {len(actual & catalog)}/{len(catalog)} builtins")
    for channel in CHANNELS:
        print(f"  {channel}: {sum(channel in channels for channels in covered.values())}")
    for label, gaps in (("No passing journey", catalog - actual), ("Unknown tool", actual - catalog),
                        ("Missing screenshot", missing)):
        if gaps:
            print(f"{label}: {', '.join(sorted(gaps))}", file=sys.stderr)
    if decisions:
        expected = {name for name, tool in builtin_tools().items()
                    if requires_review(tool) and not name.startswith("local_")}
        gaps = expected - (accepted & declined)
        print(f"Server decisions: {len(expected) - len(gaps)}/{len(expected)}")
        if gaps:
            print(f"Missing accept or decline: {', '.join(sorted(gaps))}", file=sys.stderr)
            return 1
    return int(bool(missing) or actual != catalog)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("reports", type=Path, nargs="+")
    _ = parser.add_argument("--screenshots", type=Path)
    _ = parser.add_argument("--decisions", action="store_true")
    args = parser.parse_args(namespace=Options())
    return check(args.reports, args.screenshots, decisions=args.decisions)


if __name__ == "__main__":
    raise SystemExit(main())
