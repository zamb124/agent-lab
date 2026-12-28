"""Report five-minute MCP checks by vantage point, including missing intervals and unsuccessful runs."""

from __future__ import annotations

import argparse
import calendar
import hashlib
import json
import re
import time
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from deploy.scripts.agent_stores import (
    AUDIT_SECONDS,
    RESOURCE,
    RESOURCE_PATH,
    SERVER_CARD_PATH,
    STATELESS,
    audit_hosts,
    field,
    json_object,
    section,
)

if TYPE_CHECKING:
    from deploy.scripts.agent_stores import JsonValue

_INTERVAL = 300


class Options(argparse.Namespace):
    start: str = ""
    end: str = ""
    catalog: Path = Path()
    company: str = ""
    source: list[str] | None = None


class Baseline(NamedTuple):
    digest: str
    tools: int
    prompts: int

    @classmethod
    def load(cls, path: Path) -> Baseline:
        content = path.read_bytes()
        catalog = json_object(content)
        reads, kits = catalog.get("reads"), catalog.get("kits")
        if (
            catalog.get("endpoint") != RESOURCE or catalog.get("authRequiredForCalls") is not True
            or not isinstance(reads, list) or not reads or not isinstance(kits, list) or not kits
        ):
            raise ValueError("Expected the release mcp-tools.json")
        # tools/list also includes linnex_help.
        return cls(hashlib.sha256(content).hexdigest(), len(reads) + 1, len(kits))


class Sample(NamedTuple):
    timestamp: int
    failure: str
    list_ms: int | None
    stateless_list_ms: int | None = None


def _utc(text: str) -> int:
    return calendar.timegm(time.strptime(text, "%Y-%m-%dT%H:%M:%SZ"))


def _positive(value: JsonValue) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError("Expected a positive integer")
    return value


def _sample(row: dict[str, JsonValue], timestamp: int, baseline: Baseline) -> Sample:
    status = field(row.get("result"))
    if row.get("catalogSha256") != baseline.digest:
        return Sample(timestamp, "wrong_baseline", None)
    if status != "ok":
        if "timeout" in status.lower() or "exceeded" in status:
            return Sample(timestamp, "timeout", None)
        if status in {"SSLError", "SSLCertVerificationError"}:
            return Sample(timestamp, "tls", None)
        if status in {"ConnectionError", "ConnectionRefusedError", "ConnectionResetError", "gaierror", "OSError"}:
            return Sample(timestamp, "network", None)
        return Sample(timestamp, "contract", None)
    if _positive(row.get("tools")) != baseline.tools or _positive(row.get("prompts")) != baseline.prompts:
        return Sample(timestamp, "contract", None)
    latency: dict[str, int] = {}
    # Presence and status are part of the evidence even for a line labelled ok.
    observations = section(row.get("requests"))
    for name, code in (
        ("/.well-known/oauth-protected-resource" + RESOURCE_PATH, 200),
        ("/.well-known/oauth-protected-resource", 200), ("/.well-known/oauth-authorization-server", 200),
        ("/.well-known/ai-catalog.json", 200), (SERVER_CARD_PATH, 200),
        ("initialize", 200), ("OPTIONS", 204), ("tools/list", 200),
        ("prompts/list", 200), ("tools/call", 401), ("prompts/get", 401),
        (f"{STATELESS} server/discover", 200), (f"{STATELESS} tools/list", 200), (f"{STATELESS} prompts/list", 200),
        (f"{STATELESS} tools/call", 401), (f"{STATELESS} prompts/get", 401),
    ):
        result = section(observations.get(name))
        elapsed = result.get("ms")
        if result.get("status") != code or isinstance(elapsed, bool) or not isinstance(elapsed, int) or elapsed < 0:
            raise ValueError("Invalid MCP response evidence")
        if elapsed > AUDIT_SECONDS * 1000:
            return Sample(timestamp, "timeout", None)
        latency[name] = elapsed
    return Sample(timestamp, "", latency["tools/list"], latency[f"{STATELESS} tools/list"])


def _percentile(samples: list[int], percentile: int) -> int | None:
    return samples[(len(samples) * percentile - 1) // 100] if samples else None


def report(
    path: Path, *, hosts: list[str], start: str, end: str, baseline: Baseline,
) -> dict[str, dict[str, object]]:
    """First attempt per host and UTC interval wins even for unsorted, concatenated logs."""
    first, stop = _utc(start), _utc(end)
    if stop <= first or first % _INTERVAL or stop % _INTERVAL:
        raise ValueError("Use a nonempty window aligned to five-minute UTC boundaries")
    total = (stop - first) // _INTERVAL
    slots: dict[str, dict[int, Sample]] = {host: {} for host in hosts}
    retries: Counter[str] = Counter()
    with path.open(encoding="utf-8") as readings:
        for index, line in enumerate(readings, 1):
            try:
                row = json_object(line)
                host = field(row.get("host"))
                timestamp = _utc(field(row.get("utc")))
                if not first <= timestamp < stop:
                    continue
                if host not in slots:
                    raise ValueError("Host outside the measurement plan")
                sample = _sample(row, timestamp, baseline)
            except (SystemExit, ValueError, TypeError, KeyError) as exc:
                raise ValueError(f"Invalid audit entry on line {index} of {path.name}") from exc
            slot = timestamp // _INTERVAL
            prior = slots[host].get(slot)
            if prior is not None:
                retries[host] += 1
                if prior.timestamp < timestamp or (prior.timestamp == timestamp and (prior.failure or not sample.failure)):
                    continue
            slots[host][slot] = sample

    summary: dict[str, dict[str, object]] = {}
    for host, rows in slots.items():
        durations = sorted(s.list_ms for s in rows.values() if s.list_ms is not None)
        modern = sorted(s.stateless_list_ms for s in rows.values() if s.stateless_list_ms is not None)
        summary[host] = {
            "planned": total, "observed": len(rows), "successful": len(durations),
            "missing": total - len(rows), "retries": retries[host],
            "failureCounts": dict(Counter(s.failure for s in rows.values() if s.failure)),
            "coveragePct": round(100 * len(rows) / total, 4),
            "availabilityPct": round(100 * len(durations) / total, 4),
            "toolsListMs": {"p95": _percentile(durations, 95), "p99": _percentile(durations, 99)},
            "statelessToolsListMs": {"p95": _percentile(modern, 95), "p99": _percentile(modern, 99)},
        }
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--source", action="append", required=True, metavar="LABEL=FILE")
    _ = parser.add_argument("--start", required=True, help="First interval, UTC YYYY-MM-DDTHH:MM:SSZ")
    _ = parser.add_argument("--end", required=True, help="Exclusive end of the last interval, UTC")
    _ = parser.add_argument("--catalog", type=Path, required=True, help="Release mcp-tools.json")
    _ = parser.add_argument("--company", help="Same authorized company label as audit")
    args = parser.parse_args(namespace=Options())
    hosts = audit_hosts(args.company)
    sources: dict[str, dict[str, dict[str, object]]] = {}
    seen: set[Path] = set()
    try:
        baseline = Baseline.load(args.catalog)
        for value in args.source or []:
            label, _, filename = value.partition("=")
            path = Path(filename).resolve()
            if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", label) or not filename or label in sources or path in seen:
                parser.error("Use a distinct label and audit file for each source")
            seen.add(path)
            sources[label] = report(path, hosts=hosts, start=args.start, end=args.end, baseline=baseline)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps({
        "start": args.start, "end": args.end, "intervalSeconds": _INTERVAL,
        "catalogSha256": baseline.digest, "sources": sources,
    }, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
