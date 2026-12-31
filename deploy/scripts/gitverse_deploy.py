"""Dispatch the Helm phase once, pinned to main, the caller's cluster and GitVerse's secret inventory."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from typing import cast

from deploy.scripts.platform_secrets import ALIASES, INPUTS

API = "https://api.gitverse.ru/repos/zambas/agent-lab"
WORKFLOW = "/actions/workflows/deploy.yml"
RUNNER = "linnex-mac"


def request(token: str, path: str, inputs: dict[str, str] | None = None) -> dict[str, object]:
    command = [
        "curl", "-q", "--http1.1", "--silent", "--show-error", "--fail", "--max-time", "30",
        "-H", "@-", "-H", "Accept: application/vnd.gitverse.object+json;version=1",
    ]
    if inputs is not None:
        command.extend(["-H", "Content-Type: application/json", "--data", json.dumps(inputs)])
    result = subprocess.run(
        [*command, API + path], text=True, input=f"Authorization: Bearer {token}\n", stdout=subprocess.PIPE,
    )
    if result.returncode:
        sys.exit(f"GitVerse {path} недоступен. Проверьте Actions перед повторным запуском.")
    return cast(dict[str, object], json.loads(result.stdout)) if result.stdout else {}


def rows(data: dict[str, object], key: str) -> list[dict[str, str]]:
    return cast(list[dict[str, str]], data[key])


def inventory(token: str) -> set[str]:
    names: set[str] = set()
    for page in range(1, 101):
        response = request(token, f"/actions/secrets?per_page=100&page={page}")
        batch = {item["name"] for item in rows(response, "secrets")}
        if not batch or names & batch:
            break
        names.update(batch)
        if len(names) == response["total_count"]:
            unknown = {n for n in names if n.startswith(("LLM_", "STT__", "TTS__", "SEARCH__", "PUSH__", "PROXY__"))}
            if extra := unknown - INPUTS.keys() - ALIASES.keys():
                sys.exit(f"Нет привязки Helm для секретов {sorted(extra)}")
            if missing := {"KUBECONFIG_B64", "CLOUD_RU_KEY_ID", "CLOUD_RU_KEY_SECRET"} - names:
                sys.exit(f"Нет обязательных секретов GitVerse {sorted(missing)}")
            return names & (INPUTS.keys() | ALIASES.keys())
    sys.exit("Не удалось получить полный список имён секретов GitVerse")


def preflight(token: str, sha: str) -> set[str]:
    branch = cast(dict[str, str], request(token, "/branches/main")["commit"])
    if branch["sha"] != sha:
        sys.exit("Для prod нужен текущий коммит main в GitVerse")
    runners = rows(request(token, "/actions/runners"), "runners")
    if not any(r["name"] == RUNNER and r["status"] == "online" for r in runners):
        sys.exit(f"GitVerse runner {RUNNER} недоступен. Проверьте deploy/scripts/gitverse_mac_runner.sh")
    return inventory(token)


def runs(token: str) -> list[dict[str, str]]:
    return rows(request(token, WORKFLOW + "/runs?per_page=30"), "workflow_runs")


def deploy(token: str, sha: str, expected: set[str]) -> None:
    previous = runs(token)
    if any(run["status"] not in ("success", "failure", "cancelled", "skipped") for run in previous):
        sys.exit("В GitVerse уже есть незавершённый deploy.yml")
    after = max((int(run["id"]) for run in previous), default=0)
    cluster = subprocess.check_output(
        ["kubectl", "get", "namespace", "platform", "-o", "jsonpath={.metadata.uid}"], text=True,
    ).strip()
    if not cluster:
        sys.exit("Не удалось проверить namespace platform")
    _ = request(token, WORKFLOW + "/dispatches?branch=main", {
        "commit": sha, "namespace_uid": cluster, "expires": str(int(time.time()) + 900),
        "expected": ",".join(sorted(expected)), "writers": os.getenv("ROLLOUT_DRAIN_WRITERS", ""),
    })
    print("Ожидание Helm в GitVerse Actions · deploy.yml", flush=True)
    deadline = time.monotonic() + 3 * 3600
    run_id = 0
    while time.monotonic() < deadline:
        time.sleep(8)
        matching = [run for run in runs(token) if int(run["id"]) > after and run["commit_sha"] == sha
                    and run["ref"] == "refs/heads/main" and run["event"] == "workflow_dispatch"]
        if not matching:
            continue
        if len(matching) != 1:
            sys.exit("Несколько запусков одного коммита. Проверьте GitVerse Actions.")
        run = matching[0]
        if not run_id:
            run_id = int(run["id"])
            print(f"GitVerse deploy.yml · {run_id}", flush=True)
        status = run["status"]
        if status == "success":
            return
        if status in ("failure", "cancelled", "skipped", "failed", "error", "blocked"):
            sys.exit(f"GitVerse deploy.yml · {run_id} · {status}")
    sys.exit("Истекло время ожидания. Проверьте статус deploy.yml в GitVerse перед повторным запуском.")


def main() -> None:
    if sys.argv[1:] != ["check"] and not (len(sys.argv) == 3 and sys.argv[1] == "deploy"):
        sys.exit("Укажите check или deploy <sha>")
    token = os.getenv("GITVERSE_API_TOKEN") or subprocess.check_output(
        ["security", "find-generic-password", "-s", "gitverse-api", "-a", "zambas", "-w"], text=True,
    ).strip()
    if not token or not token.isprintable() or not token.isascii():
        sys.exit("Проверьте GITVERSE_API_TOKEN")
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if sys.argv[1] == "deploy" and sys.argv[2] != sha:
        sys.exit("Коммит изменился во время сборки. Запуск отменён.")
    expected = preflight(token, sha)
    if sys.argv[1] == "deploy":
        deploy(token, sha, expected)


if __name__ == "__main__":
    main()
