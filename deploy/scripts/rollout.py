"""Upgrade one Helm release in bounded groups. Only the final revision has no held workloads."""

from __future__ import annotations

import argparse
import hmac
import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass, replace
from typing import TypedDict, cast

import yaml

from deploy.scripts.platform_secrets import BINDINGS, PROTECTED, live_secret, merge, operator_inputs

# Bound the total requests of temporary replicas on the production node.
GROUP_SIZE = 5
SURGE_MEMORY_MI = 1024
SURGE_CPU_M = 500
ROUTER_READERS = {"router-applications", "router-turns", "router-local"}


class Options(argparse.Namespace):
    release: str = ""
    chart: str = ""
    namespace: str = ""
    timeout: str = ""
    plan: bool = False
    secrets_only: bool = False
    from_gitverse: bool = False


class Metadata(TypedDict, total=False):
    name: str
    labels: dict[str, str]


class Container(TypedDict):
    resources: dict[str, dict[str, str]]


class PodTemplate(TypedDict):
    spec: dict[str, list[Container]]


class Deployment(TypedDict):
    kind: str
    metadata: Metadata
    spec: dict[str, object]


@dataclass(frozen=True)
class Workload:
    manifest: str
    template: object
    component: str
    memory_mi: int = 0
    cpu_m: int = 0


def surge_requests(spec: dict[str, object]) -> tuple[int, int]:
    """The application chart deploys one container and one temporary replica."""
    strategy = cast(dict[str, dict[str, int]], spec["strategy"])
    surge = strategy["rollingUpdate"]["maxSurge"]
    if surge not in (0, 1):
        raise ValueError(f"Expected 0 or 1 temporary replica, got {surge}")
    if not surge:
        return 0, 0
    template = cast(PodTemplate, spec["template"])
    container, = template["spec"]["containers"]
    requests = container["resources"]["requests"]
    memory = requests["memory"]
    cpu = requests["cpu"]
    if not re.fullmatch(r"[1-9]\d*(Mi|Gi)", memory) or not re.fullmatch(r"[1-9]\d*m", cpu):
        raise ValueError(f"Expected whole Mi/Gi and millicores in application requests: {requests}")
    return int(memory[:-2]) * (1024 if memory.endswith("Gi") else 1), int(cpu[:-1])


def batches(names: set[str], target: dict[str, Workload]) -> Iterator[tuple[str, ...]]:
    batch: list[str] = []
    memory = cpu = 0
    for name in sorted(names):
        item = target[name]
        if item.memory_mi > SURGE_MEMORY_MI or item.cpu_m > SURGE_CPU_M:
            raise ValueError(f"Rollout budget exceeded by {name}")
        if (len(batch) == GROUP_SIZE or memory + item.memory_mi > SURGE_MEMORY_MI
                or cpu + item.cpu_m > SURGE_CPU_M):
            yield tuple(batch)
            batch = []
            memory = cpu = 0
        batch.append(name)
        memory += item.memory_mi
        cpu += item.cpu_m
    if batch:
        yield tuple(batch)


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
        if component not in ("application", "worker", "gpu-inference") and name not in {"router", *ROUTER_READERS}:
            continue
        if name in result:
            raise ValueError(f"Duplicate deployment: {name}")
        # Helm prepends a Source comment on every render. Never accumulate it on resume.
        body = document[document.index("apiVersion:"):].strip()
        memory, cpu = surge_requests(obj["spec"]) if component == "application" else (0, 0)
        result[name] = Workload(body, obj["spec"]["template"], component or name, memory, cpu)
    return result


def groups(
    current: dict[str, Workload], target: dict[str, Workload], paused: set[str] | None = None,
) -> Iterator[tuple[str, ...]]:
    pending = {name for name, item in target.items() if name not in current or current[name].template != item.template}
    if current and "router" in current and "router" not in target:
        # Services are switched in the first Helm phase. Do not remove the last
        # shared reader while the dedicated workloads are still being created.
        required = ROUTER_READERS & target.keys()
        if missing := required - current.keys():
            raise ValueError(f"Deploy dedicated Router readers before retirement: {sorted(missing)}")
        for name in current.keys() & target.keys():
            for pool in ("LOCAL", "TURNS"):
                field = f"SERVER__ROUTER_{pool}_URL"
                if field in target[name].manifest and field not in current[name].manifest:
                    raise ValueError(f"Switch {name} to the dedicated Router before retirement")
    if not pending or not current:
        yield tuple(sorted(pending))
        return
    if "router" in pending and "router" not in current and "router-applications" in current:
        # During rollback /ready on the shared Router needs the restored control API.
        if (ROUTER_READERS & current.keys()) - target.keys():
            raise ValueError("Restore the shared Router before retiring dedicated readers")
        if "frontend" in pending:
            pending.remove("frontend")
            yield ("frontend",)
    workers = {name for name in pending if target[name].component == "worker"}
    gpu = {name for name in pending if target[name].component == "gpu-inference"}
    # Router must be ready before GPU warm-up. Publish the new SPA after its APIs.
    # Restore paused writers early. Bring up their APIs and search tools before consuming queued work.
    priority = (
        paused & {"frontend", "realtime"}, {"router", "search"}, gpu | (paused - workers), paused & workers,
    ) if paused else ()
    for group in (
        *priority,
        {"router", "realtime", "secrets", "browser", "voice"},
        gpu | {"sync", "geo", "office"},
        {"wiki", "worktracker", "search", "flows", "rag"},
        pending - workers - {"frontend"} - ROUTER_READERS,
        workers - {"scheduler"},
        {"frontend", "scheduler"},
        # A new reader revision is ready only after the publisher has produced a live snapshot.
        ROUTER_READERS,
    ):
        for batch in batches(group & pending, target):
            pending.difference_update(batch)
            yield batch
    if pending:
        raise RuntimeError(f"Unscheduled deployments: {sorted(pending)}")


def drain_writers(
    current: dict[str, Workload], target: dict[str, Workload], writers: set[str],
) -> dict[str, Workload]:
    """Hold outgoing writers and dependants whose readiness requires them."""
    if unknown := writers - (current.keys() & target.keys()):
        raise ValueError(f"Unknown migration writers: {sorted(unknown)}")
    for name in writers:
        if current[name].component not in ("application", "worker"):
            raise ValueError(f"Invalid migration writer: {name}")
    paused = {name for name in writers if current[name].template != target[name].template}
    # Router /ready calls frontend. Helm --wait cannot finish the drain if Router
    # still requires a ready replica while its control API is deliberately down.
    if "frontend" in paused and "router" in current and "router" in target:
        paused.add("router")
    held = current.copy()
    for name in sorted(paused):
        old = current[name]
        manifest, count = re.subn(r"^  replicas: [0-9]+$", "  replicas: 0", old.manifest, flags=re.MULTILINE)
        spec = cast(Deployment, yaml.safe_load(manifest))["spec"]
        selector = cast(dict[str, dict[str, str]], spec["selector"])
        if count != 1 or spec["replicas"] != 0 or selector["matchLabels"].get("app") != name:
            raise ValueError(f"Missing replica count or app selector for {name}")
        held[name] = replace(old, manifest=manifest)
    return held


def phases(
    current: dict[str, Workload], target: dict[str, Workload], paused: set[str] | None = None,
) -> Iterator[tuple[tuple[str, ...], dict[str, str]]]:
    batches = list(groups(current, target, paused))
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


def public_checks(writers: set[str], held: dict[str, str]) -> tuple[str, ...]:
    """Only a writer explicitly held at zero has no endpoint in this phase."""
    return tuple(name for name in ("frontend", "realtime") if name not in writers or name not in held)


def check_ready(namespace: str, batch: tuple[str, ...], timeout: str, services: tuple[str, ...]) -> None:
    if batch:
        _ = subprocess.run(["kubectl", "-n", namespace, "rollout", "status", "--timeout", timeout,
                        *(f"deployment/{name}" for name in batch)], check=True)
    if os.environ.get("CHECK_PUBLIC", "1") != "0":
        for host in (os.getenv("PLATFORM_APEX_HOSTS") or os.getenv("APEX_HOST", "linnex.io")).split():
            for service in services:
                code = subprocess.check_output([
                    "curl", "--max-time", "10", "--silent", "--show-error", "--output", os.devnull,
                    "--write-out", "%{http_code}", f"https://{host}/{service}/health",
                ], text=True)
                if code != "200":
                    raise RuntimeError(f"{host}/{service}/health returned {code}")


def secret_revisions(manifest: str, values: dict[str, str]) -> dict[str, str]:
    """Bind each runtime container to the keys it actually reads, including same-tag upgrades."""
    # Do not publish a guessable fingerprint of an individual password.
    key = hmac.digest(values["authJwtSecret"].encode(), b"linnex.rollout.platform-secrets.v1", "sha256")
    mutable = {item["key"]: values[field] for field, item in BINDINGS.items() if field not in PROTECTED}
    revisions: dict[str, str] = {}
    consumed: set[str] = set()
    for document in re.split(r"^---[ \t]*$", manifest, flags=re.MULTILINE):
        if "secretKeyRef:" not in document:
            continue
        obj = cast(Deployment, yaml.safe_load(document))
        if obj["kind"] not in ("Deployment", "DaemonSet"):
            continue
        name = obj["metadata"].get("name")
        if not name:
            raise ValueError("Unnamed secret consumer")
        pod = cast(PodTemplate, obj["spec"]["template"])
        selected: dict[str, str] = {}
        for container in pod["spec"]["containers"]:
            for variable in cast(list[dict[str, dict[str, dict[str, str]]]], container.get("env", [])):
                ref = variable.get("valueFrom", {}).get("secretKeyRef", {})
                if ref.get("name") == "platform-secrets" and ref["key"] in mutable:
                    selected[ref["key"]] = mutable[ref["key"]]
        if selected:
            consumed.update(selected)
            message = json.dumps([name, selected], sort_keys=True).encode()
            revisions[name] = hmac.digest(key, message, "sha256").hex()
    missing = {name for name, value in mutable.items() if value and name.startswith("llm-")} - consumed
    if missing:
        sys.exit(f"Нет потребителей в Helm для {sorted(missing)}")
    return revisions


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    _ = parser.add_argument("release")
    _ = parser.add_argument("chart")
    _ = parser.add_argument("--namespace", required=True)
    _ = parser.add_argument("--timeout", required=True)
    _ = parser.add_argument("--from-gitverse", action="store_true")
    _ = parser.add_argument("--secrets-only", action="store_true")
    _ = parser.add_argument("--plan", action="store_true")
    args, values = parser.parse_known_args(namespace=Options())
    provided = cast(dict[str, str], json.load(sys.stdin)) if args.from_gitverse else operator_inputs()
    common = [args.release, args.chart, "--namespace", args.namespace, *values, "--values", "-"]
    expected = revision(args.namespace, args.release)
    existing = live_secret(args.namespace)
    if (args.from_gitverse or args.secrets_only) and (not existing or not expected):
        sys.exit("Для этой операции нужен установленный релиз и его platform-secrets")
    credentials = merge(existing, provided)
    secret_values: dict[str, object] = {"platformSecrets": {"create": True, **credentials}}
    if args.secrets_only:
        installed = cast(dict[str, object], json.loads(subprocess.check_output([
            "helm", "get", "values", args.release, "-n", args.namespace, "--revision", str(expected), "-o", "json",
        ])))
        if installed.get("rolloutHold"):
            sys.exit("Сначала завершите поэтапный релиз")
        secret_values = {**installed, **secret_values}
    current = workloads(subprocess.check_output(
        ["helm", "get", "manifest", args.release, "-n", args.namespace, "--revision", str(expected)], text=True,
    )) if expected else {}
    render = ["helm", "template", *common]
    if expected:
        render.append("--is-upgrade")
    preview = subprocess.check_output(render, input=json.dumps(secret_values), text=True)
    secret_values["platformSecretRevisions"] = secret_revisions(preview, credentials)
    target = workloads(subprocess.check_output(render, input=json.dumps(secret_values), text=True))
    if not target or (expected and not current):
        raise RuntimeError("Missing application deployment inventory")
    requested = set(os.environ.get("ROLLOUT_DRAIN_WRITERS", "").split())
    current = drain_writers(current, target, requested)
    writers = sorted(name for name in requested if current[name].template != target[name].template)
    schedule = list(phases(current, target, set(writers)))
    if writers:
        # Keep every old pod template, even for apps that would normally start migrations in phase one.
        schedule.insert(0, ((), {name: current[name].manifest if name in current else "" for name in target}))
    for number, (batch, held) in enumerate(schedule, start=1):
        draining = number == 1 and bool(writers)
        if draining:
            print(f"Draining before database migration: {', '.join(writers)}", flush=True)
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
        if number == 1 and live_secret(args.namespace) != existing:
            sys.exit("Содержимое platform-secrets изменилось во время подготовки релиза")
        if revision(args.namespace, args.release) != expected:
            raise RuntimeError("Helm revision changed during rollout")
        _ = subprocess.run(["helm", "upgrade", "--install", *common, "--reset-values", "--history-max", "30",
                        "--wait", "--timeout", args.timeout], input=payload, text=True, check=True)
        expected += 1
        if draining:
            selector = f"app in ({','.join(writers)})"
            pods = subprocess.check_output(
                ["kubectl", "-n", args.namespace, "get", "pods", "-l", selector, "-o", "name"], text=True,
            ).split()
            if pods:
                _ = subprocess.run(["kubectl", "-n", args.namespace, "wait", "--for=delete",
                                    "--timeout", args.timeout, *pods], check=True)
        check_ready(args.namespace, batch, args.timeout, public_checks(set(writers), held))
    if not args.plan:
        actual = live_secret(args.namespace) or {}
        mismatch = [item["key"] for field, item in BINDINGS.items()
                    if credentials[field] and actual.get(item["key"]) != credentials[field]]
        if mismatch:
            sys.exit(f"После Helm значения platform-secrets расходятся для {mismatch}")


if __name__ == "__main__":
    main()
