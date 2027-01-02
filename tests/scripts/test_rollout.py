import json
import subprocess
from pathlib import Path
from typing import cast

import pytest
import yaml

from core.types import require_json_object
from deploy.scripts.rollout import (
    GROUP_SIZE,
    SURGE_CPU_M,
    SURGE_MEMORY_MI,
    Workload,
    drain_writers,
    phases,
    public_checks,
    workloads,
)
from scripts.gates.repo.router_chart import entries, identifier, section

CHART = Path("deploy/helm/agent-lab")


def render(tag: str, held: dict[str, str], *, dedicated: bool = False) -> dict[str, Workload]:
    manifest = subprocess.check_output([
        "helm", "template", "agent-lab", str(CHART), "--is-upgrade",
        "-f", str(CHART / "values-prod.yaml"),
        *(["--set", "router.dedicatedApplications=true,router.turns=standby,router.local=standby,inference.enabled=true",
           "--set", "router.publicationSecretName=p,router.identitySecretName=i,router.receiptSecretName=r",
           "--set", "openfga.storeId=s,openfga.authorizationModelId=m"] if dedicated else []),
        "--set-string", f"image.tag={tag}", "-f", "-",
    ], input=json.dumps({"rolloutHold": held}), text=True)
    items = workloads(manifest)
    frontend, = entries(section(require_json_object(items["frontend"].template), "spec"), "containers")
    jobs: set[str] = set()
    for doc in manifest.split("\n---"):
        if "# Source: agent-lab/templates/70-observability/seo-synth.yaml" not in doc or "kind: CronJob" not in doc:
            continue
        job = require_json_object(cast(object, yaml.safe_load(doc)))
        jobs.add(identifier(section(job, "metadata")))
        container, = entries(section(job, "spec", "jobTemplate", "spec", "template", "spec"), "containers")
        assert container["image"] == frontend["image"]
    assert jobs == {"seo-synth", "seo-indexnow", "seo-report", "mobile-stores"}
    return items


def test_rollout_real_chart_restarts_each_changed_workload_once() -> None:
    previous = render("abc0123", {})
    target = render("0000002", {})
    remaining = set(target)
    assert remaining.issuperset({"sync", "wiki", "worktracker", "frontend", "realtime", "rag-worker"})
    assert 'name: RAG__TTL__REEMBED_BATCH_SIZE' in target["rag-worker"].manifest
    assert 'value: "1000"' in target["rag-worker"].manifest
    scheduler = target["scheduler"]
    assert "type: Recreate" in scheduler.manifest
    worker, = entries(section(require_json_object(scheduler.template), "spec"), "containers")
    assert section(worker, "readinessProbe", "exec")["command"] == ["test", "-f", "/tmp/linnex-scheduler-1.ready"]
    assert section(worker, "resources", "limits")["cpu"] == "2"
    for name, item in target.items():
        if item.component == "application":
            if name == "sandbox":
                assert "maxSurge: 0" in item.manifest
                continue
            assert "maxUnavailable: 0" in item.manifest
            assert "minReadySeconds: 10" in item.manifest
            assert "preStop:" in item.manifest
            assert item.memory_mi and item.cpu_m
    current = previous
    for batch, held in phases(previous, target):
        assert 1 <= len(batch) <= GROUP_SIZE
        assert set(batch) <= remaining
        if "inference" in batch:
            assert "router" not in remaining
        if "frontend" in batch:
            assert remaining <= {"frontend", "scheduler"}
        assert sum(target[name].memory_mi for name in batch) <= SURGE_MEMORY_MI
        assert sum(target[name].cpu_m for name in batch) <= SURGE_CPU_M
        remaining.difference_update(batch)
        assert remaining == set(held)
        staged = render("0000002", held)
        assert set(staged) == set(target)
        assert {k for k in staged if current[k] != staged[k]} == set(batch)
        assert all(staged[k] == previous[k] for k in remaining)
        assert {k for wave, _ in phases(staged, target) for k in wave} == remaining
        current = staged
    assert current == target
    assert list(phases(target, target)) == [((), {})]
    assert list(phases({}, target)) == [(tuple(sorted(target)), {})]


def test_rollout_new_apis_and_workers_join_their_own_batches() -> None:
    previous = {"realtime": Workload("old", "old", "application")}
    target = {"realtime": Workload("new", "new", "application")}
    target.update({f"api-{i}": Workload("api", "new", "application") for i in range(GROUP_SIZE + 1)})
    target["worker"] = Workload("worker", "new", "worker")
    schedule = list(phases(previous, target))
    assert schedule[0][0] == ("realtime",)
    assert schedule[0][1]["api-0"] == ""
    assert schedule[-1] == (("worker",), {})
    assert all(len(batch) <= GROUP_SIZE for batch, _ in schedule)


@pytest.mark.parametrize(("memory", "cpu"), [(SURGE_MEMORY_MI, 1), (1, SURGE_CPU_M)])
def test_each_resource_bounds_surge_and_oversize_stops_before_upgrade(memory: int, cpu: int) -> None:
    previous = {"realtime": Workload("old", "old", "application")}
    item = Workload("new", "new", "application", memory, cpu)
    target = {"realtime": item, "voice": item}
    assert [group for group, _ in phases(previous, target)] == [("realtime",), ("voice",)]
    target["frontend"] = Workload("large", "new", "application", memory + 1, cpu + 1)
    with pytest.raises(ValueError, match="frontend"):
        _ = next(phases(previous, target))


def test_database_migration_holds_old_writers_until_replaced() -> None:
    previous = render("abc0123", {})
    target = render("0000002", {})
    writers = {"flows", "flows-worker", "a2a-push-worker", "sync", "sync-worker"}
    paused = drain_writers(previous, target, writers)
    assert {name for name in previous if paused[name] != previous[name]} == writers
    assert render("0000002", {name: item.manifest for name, item in paused.items()}) == paused
    assert drain_writers(paused, target, writers) == paused
    assert drain_writers(target, target, writers) == target
    assert drain_writers(previous, target, set()) == previous
    for name in writers:
        assert "  replicas: 0\n" in paused[name].manifest and previous[name].template == paused[name].template
    schedule = list(phases(paused, target, writers))
    steps = {name: i for i, (batch, _) in enumerate(schedule) for name in batch}
    assert steps["router"] < steps["inference"] < steps["flows-worker"]
    assert steps["search"] < steps["flows"] < steps["flows-worker"] < steps["frontend"]
    assert steps["sync"] < steps["sync-worker"] < steps["frontend"]
    for batch, held in schedule:
        for name in writers.intersection(held):
            assert held[name] == paused[name].manifest
        for name in writers.intersection(batch):
            assert name not in held
    with pytest.raises(ValueError, match="Unknown migration writers"):
        _ = drain_writers(previous, target, {"typo"})
    with pytest.raises(ValueError, match="Invalid migration writer"):
        _ = drain_writers(previous, target, {"router"})


def test_payment_migration_resumes_public_checks_on_first_live_phase() -> None:
    previous = render("abc0123", {})
    target = render("0000002", {})
    writers = {"frontend", "idle-worker"}
    paused = drain_writers(previous, target, writers)
    assert {name for name in previous if paused[name] != previous[name]} == writers | {"router"}
    assert "  replicas: 0\n" in paused["router"].manifest
    assert drain_writers(paused, target, writers) == paused
    schedule = list(phases(paused, target, writers))
    assert schedule[0][0] == ("frontend",)
    assert schedule[0][1]["router"] == paused["router"].manifest
    assert "router" in schedule[1][0] and "router" not in schedule[1][1]
    assert "idle-worker" in schedule[0][1]
    assert "frontend" not in schedule[0][1]
    drain = {name: item.manifest for name, item in paused.items()}
    assert render("0000002", drain) == paused
    assert render("0000002", schedule[1][1])["router"] == target["router"]
    assert public_checks(writers, drain) == ("realtime",)
    assert public_checks(set(), drain) == ("frontend", "realtime")
    for _, held in schedule:
        assert public_checks(writers, held) == ("frontend", "realtime")


def test_router_readers_stay_live_until_the_new_publisher_is_ready() -> None:
    previous = render("0000001", {}, dedicated=True)
    target = render("0000002", {}, dedicated=True)
    paused = drain_writers(previous, target, {"frontend"})
    readers = {"router-applications", "router-turns", "router-local"}
    assert all(paused[reader] == previous[reader] for reader in readers)
    for writers in (set[str](), {"frontend", "router"}):
        steps = list(phases(paused if writers else previous, target, writers))
        assert set(steps[-1][0]) == readers
        before = render("0000002", steps[-2][1], dedicated=True)
        after = render("0000002", steps[-1][1], dedicated=True)
        for reader in readers:
            assert all(held[reader] == previous[reader].manifest for _, held in steps[:-1])
            assert before[reader] == previous[reader]
            assert after[reader] == target[reader]
