"""Check successful UI invocations against the current built-in tool catalog.

Run with JUnit files in chronological order, optionally pointing --screenshots at
the directory containing the corresponding Playwright captures. A rerun
supersedes only that exact test and parameter set. This checks invocation
coverage. With --decisions, also require acceptance and rejection evidence
from passing scenarios for server prompts, editor proposals and Desktop.
This does not prove a post-commit undo or a service readback.
"""

import argparse
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

from PIL import Image

from apps.flows.src.services.tool_preview import requires_review
from apps.flows.tools.builtin_catalog import builtin_tools

CHANNELS = ("browser", "configured", "companion")


class Options(argparse.Namespace):
    def __init__(self) -> None:
        super().__init__()
        self.decisions: bool = False
        self.reports: list[Path] = []
        self.screenshots: Path | None = None


def valid_capture(path: Path) -> bool:
    try:
        with Image.open(path, formats=("PNG",)) as image:
            if min(image.size) < 32:
                return False
            image.load()
            return image.convert("RGB").getcolors(maxcolors=1) is None
    except (OSError, ValueError, Image.DecompressionBombError):
        return False


def reviewed_together(tool: str, scenario: str, frames: set[str]) -> bool:
    """The reject, rejection receipt and accept must refer to the same action and turn."""
    prefix = f"decision-reject-{tool}-{scenario}-"
    for frame in frames:
        turn = frame.removeprefix(prefix)
        if frame.startswith(prefix) and turn.isdecimal() and int(turn) > 0 and {
            f"decision-declined-{scenario}-{int(turn) - 1}",
            f"decision-accept-{tool}-{scenario}-{turn}",
        } <= frames:
            return True
    return False


def check(reports: list[Path], screenshots: Path | None, *, decisions: bool = False) -> int:
    latest: dict[tuple[str, str], ET.Element] = {}
    for path in reports:
        for case in ET.parse(path).iter("testcase"):
            latest[case.attrib["classname"], case.attrib["name"]] = case

    covered: dict[str, set[str]] = defaultdict(set)
    missing: set[str] = set()
    verified: dict[Path, bool] = {}
    server: set[str] = set()
    devices: set[str] = set()
    proposals: dict[str, set[str]] = defaultdict(set)
    scopes: set[str] = set(CHANNELS)
    if decisions:
        scopes.update(("decision", "accepted", "declined"))
    for case in latest.values():
        if any(case.find(reason) is not None for reason in ("failure", "error", "skipped")):
            continue
        invoked: set[str] = set()
        events: dict[str, set[str]] = defaultdict(set)
        local: dict[str, set[str]] = defaultdict(set)
        for item in case.findall("properties/property"):
            name = item.attrib["name"].split(".", 2)
            if len(name) != 3 or name[0] != "sandbox" or name[1] not in scopes:
                continue
            _, channel, stem = name
            tool = item.attrib["value"]
            if not stem or Path(stem).name != stem:
                raise ValueError(f"{tool}: invalid screenshot name")
            if screenshots is not None:
                shot = screenshots / f"{stem}.png"
                if shot not in verified:
                    verified[shot] = valid_capture(shot)
                if not verified[shot]:
                    missing.add(shot.name)
                    continue
            if channel == "decision":
                events[tool].add(stem)
                continue
            if channel in {"accepted", "declined"}:
                proposals[channel].add(tool)
                continue
            if channel == "companion":
                if stem == f"device-chat-{tool}-denied":
                    local[tool].add("denied")
                    continue
                local[tool].add("invoked")
            covered[tool].add(channel)
            if channel in ("browser", "configured"):
                invoked.add(tool)
        for tool in invoked:
            if reviewed_together(tool, case.attrib["name"], events[tool]):
                server.add(tool)
        devices.update(tool for tool, actions in local.items() if actions == {"invoked", "denied"})

    catalog = set(builtin_tools())
    actual = set(covered)
    print(f"UI journeys: {len(actual & catalog)}/{len(catalog)} builtins")
    for channel in CHANNELS:
        print(f"  {channel}: {sum(channel in channels for channels in covered.values())}")
    for label, gaps in (("No passing journey", catalog - actual), ("Unknown tool", actual - catalog),
                        ("Missing or invalid screenshot", missing)):
        if gaps:
            print(f"{label}: {', '.join(sorted(gaps))}", file=sys.stderr)
    if decisions:
        tools = builtin_tools()
        prompted = {name for name, tool in tools.items() if requires_review(tool)}
        desktop = {name for name in prompted if name.startswith("local_")}
        changes = {name for name, tool in tools.items() if set(tool.effects) - {"read"}}
        proposed = changes - prompted - {"agent_plan_write", "state_set"}
        failed = False
        for label, expected, observed in (
            ("Server", prompted - desktop, server),
            ("Desktop", desktop, devices),
            ("Proposal", proposed, proposals["accepted"] & proposals["declined"]),
        ):
            gaps = expected - observed
            print(f"{label} decisions: {len(expected) - len(gaps)}/{len(expected)}")
            if gaps:
                print(f"{label} missing accept or decline: {', '.join(sorted(gaps))}", file=sys.stderr)
                failed = True
        if failed:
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
