"""Upgrade one Helm release in bounded groups. Only the final revision has no held workloads."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import batched
from typing import TypedDict, cast

import yaml

# A single node can accommodate 1 GiB of extra requests. Keep the 512 MiB
# Sync and frontend rollouts separate from each other and the two 256 MiB UIs.
GROUP_SIZE = 5


class Options(argparse.Namespace):
    release: str = ""
    chart: str = ""
    namespace: str = ""
    timeout: str = ""
    plan: bool = False


class Metadata(TypedDict, total=False):
    name: str
    labels: dict[str, str]


class Deployment(TypedDict):
    kind: str
    metadata: Metadata
    spec: dict[str, object]


@dataclass(frozen=True)
class Workload:
    manifest: str
    template: object
    component: str


def workloads(manifest: str) -> dict[str, Workload]:
    result: dict[str, Workload] = {}
    for document in re.split(r"^---[ \t]*$", manifest, flags=re.MULTILINE):
        if "kind: Deployment" not in document:
            continue
        obj = cast(Deployment, yaml.safe_load(document))
        if not obj or obj["kind"] != "Deployment":
            continue
        name = obj["metadata"].get("name")
        if not name:
            raise ValueError("Unnamed deployment")
        component = obj["metadata"].get("labels", {}).get("app.kubernetes.io/component")
        if component not in ("application", "worker", "gpu-inference") and name != "router":
            continue
        if name in result:
            raise ValueError(f"Duplicate deployment: {name}")
        # Helm prepends a Source comment on every render. Never accumulate it on resume.
        body = document[document.index("apiVersion:"):].strip()
        result[name] = Workload(body, obj["spec"]["template"], component or name)
    return result


def groups(current: dict[str, Workload], target: dict[str, Workload]) -> Iterator[tuple[str, ...]]:
    pending = {name for name, item in target.items() if name not in current or current[name].template != item.template}
    if not pending or not current:
        yield tuple(sorted(pending))
        return
    workers = {name for name in pending if target[name].component == "worker"}
    gpu = {name for name in pending if target[name].component == "gpu-inference"}
    # Router must be ready before GPU warm-up. Publish the new SPA after its APIs.
    for group in (
        {"router", "realtime", "secrets", "browser", "voice"},
        gpu | {"sync", "geo", "office"},
        {"wiki", "worktracker", "search", "flows", "rag"},
        pending - workers - {"frontend"},
        workers - {"scheduler"},
        {"frontend", "scheduler"},
    ):
        for batch in batched(sorted(group & pending), GROUP_SIZE):
            pending.difference_update(batch)
            yield batch
    if pending:
        raise RuntimeError(f"Unscheduled deployments: {sorted(pending)}")


def phases(current: dict[str, Workload], target: dict[str, Workload]) -> Iterator[tuple[tuple[str, ...], dict[str, str]]]:
    batches = list(groups(current, target))
    pending = {name for batch in batches for name in batch}
    for batch in batches:
        pending.difference_update(batch)
        yield batch, {name: current[name].manifest if name in current else "" for name in sorted(pending)}


def revision(namespace: str, release: str) -> int:
    entries = cast(list[dict[str, str]], json.loads(subprocess.check_output([
        "helm", "list", "-n", namespace, "--filter", f"^{re.escape(release)}$", "-o", "json",
    ])))
    if not entries:
        return 0
    if len(entries) != 1 or entries[0]["status"] != "deployed":
        raise RuntimeError("Inspect the existing Helm release before upgrading")
    return int(entries[0]["revision"])


def check_ready(namespace: str, batch: tuple[str, ...], timeout: str) -> None:
    if batch:
        _ = subprocess.run(["kubectl", "-n", namespace, "rollout", "status", "--timeout", timeout,
                        *(f"deployment/{name}" for name in batch)], check=True)
    if os.environ.get("CHECK_PUBLIC", "1") != "0":
        for host in (os.getenv("PLATFORM_APEX_HOSTS") or os.getenv("APEX_HOST", "linnex.io")).split():
            for service in ("frontend", "realtime"):
                code = subprocess.check_output([
                    "curl", "--max-time", "10", "--silent", "--show-error", "--output", os.devnull,
                    "--write-out", "%{http_code}", f"https://{host}/{service}/health",
                ], text=True)
                if code != "200":
                    raise RuntimeError(f"{host}/{service}/health returned {code}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    _ = parser.add_argument("release")
    _ = parser.add_argument("chart")
    _ = parser.add_argument("--namespace", required=True)
    _ = parser.add_argument("--timeout", required=True)
    _ = parser.add_argument("--plan", action="store_true")
    args, values = parser.parse_known_args(namespace=Options())
    secret_values = cast(dict[str, object], json.load(sys.stdin))
    common = [args.release, args.chart, "--namespace", args.namespace, *values, "--values", "-"]
    expected = revision(args.namespace, args.release)
    current = workloads(subprocess.check_output(
        ["helm", "get", "manifest", args.release, "-n", args.namespace, "--revision", str(expected)], text=True,
    )) if expected else {}
    render = ["helm", "template", *common]
    if expected:
        render.append("--is-upgrade")
    target = workloads(subprocess.check_output(render, input=json.dumps(secret_values), text=True))
    if not target or (expected and not current):
        raise RuntimeError("Missing application deployment inventory")
    for number, (batch, held) in enumerate(phases(current, target), start=1):
        print(f"Helm phase {number}: {', '.join(batch) or 'configuration'} (held: {len(held)})", flush=True)
        payload = json.dumps({**secret_values, **({"rolloutHold": held} if held else {})})
        if held:
            staged = workloads(subprocess.check_output(render, input=payload, text=True))
            for name in target:
                wanted = current.get(name) if name in held else target[name]
                if staged.get(name) != wanted:
                    raise RuntimeError(f"Unexpected staged manifest for {name}")
        if args.plan:
            continue
        if revision(args.namespace, args.release) != expected:
            raise RuntimeError("Helm revision changed during rollout")
        _ = subprocess.run(["helm", "upgrade", "--install", *common, "--reset-values", "--history-max", "30",
                        "--wait", "--timeout", args.timeout], input=payload, text=True, check=True)
        expected += 1
        check_ready(args.namespace, batch, args.timeout)


if __name__ == "__main__":
    main()
