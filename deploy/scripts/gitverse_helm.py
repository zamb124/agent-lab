"""Run only on the trusted GitVerse runner. Keep runtime values out of make's environment and argv."""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from deploy.scripts.platform_secrets import ALIASES, INPUTS, ROOT

NAMES = INPUTS.keys() | ALIASES.keys()
PREFIX = "DEPLOY_VALUE_"


def workflow_env() -> str:
    return "\n".join(f"          {PREFIX}{name}: $" + "{{ secrets." + name + " }}" for name in sorted(NAMES))


def check_bindings(update: bool = False) -> None:
    path = ROOT / ".github/workflows/deploy.yml"
    text = path.read_text()
    before, marker, tail = text.partition("          # BEGIN platform-secrets\n")
    _, end, after = tail.partition("          # END platform-secrets\n")
    if not marker or not end:
        sys.exit("Нет секции platform-secrets в deploy.yml")
    rendered = before + marker + workflow_env() + "\n" + end + after
    if update:
        _ = path.write_text(rendered)
    elif rendered != text:
        sys.exit("Обновите привязки через python3 -m deploy.scripts.gitverse_helm --generate")


def collect(env: dict[str, str]) -> dict[str, str]:
    expected = set(env["DEPLOY_EXPECTED"].split(","))
    actual = {name: env[PREFIX + name] for name in NAMES if env.get(PREFIX + name)}
    if not expected <= NAMES:
        sys.exit("Неизвестные имена секретов в запуске")
    if missing := expected - actual.keys():
        sys.exit(f"GitVerse не передал значения {sorted(missing)}")
    if actual.keys() - expected:
        sys.exit("Список секретов изменился с момента запуска. Повторите проверку.")
    return actual


def run() -> None:
    env = dict(os.environ)
    if (env["GITHUB_SERVER_URL"] != "https://gitverse.ru" or env["GITHUB_REPOSITORY"] != "zambas/agent-lab"
            or env["GITHUB_REF"] != "refs/heads/main" or env["GITHUB_EVENT_NAME"] != "workflow_dispatch"):
        sys.exit("Допустим только ручной запуск из main в GitVerse")
    sha = env["DEPLOY_COMMIT"]
    if not re.fullmatch("[0-9a-f]{40}", sha) or sha != env["GITHUB_SHA"]:
        sys.exit("Коммит не совпадает с заданием GitVerse")
    if not env["DEPLOY_EXPIRES"].isdecimal() or not 0 < int(env["DEPLOY_EXPIRES"]) - time.time() <= 900:
        sys.exit("Время начала релиза истекло")
    provided = collect(env)
    config = base64.b64decode("".join(env["KUBECONFIG_B64"].split()), validate=True)
    for name in [var for var in env if var.startswith(PREFIX) or var == "KUBECONFIG_B64"]:
        _ = os.environ.pop(name, None)
    if subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip() != sha:
        sys.exit("Код на раннере не совпадает с запрошенной ревизией")
    if not re.fullmatch(r"[a-z0-9 -]*", env["ROLLOUT_DRAIN_WRITERS"]):
        sys.exit("Неверный список сервисов для миграции")
    with tempfile.TemporaryDirectory(dir="/dev/shm") as temp:
        path = Path(temp) / "config"
        _ = path.write_bytes(config)
        path.chmod(0o600)
        os.environ["KUBECONFIG"] = str(path)
        uid = subprocess.check_output(
            ["kubectl", "get", "namespace", "platform", "-o", "jsonpath={.metadata.uid}"], text=True,
        ).strip()
        if not uid or uid != env["DEPLOY_NAMESPACE_UID"]:
            sys.exit("KUBECONFIG_B64 указывает на другой кластер")
        print(f"GitVerse передал {len(provided)} секретов платформы", flush=True)
        _ = subprocess.run(
            ["make", "k8s-deploy", f"IMAGE_TAG={sha[:7]}", "K8S_FROM_CI=1"],
            input=json.dumps(provided), text=True, check=True,
        )


if __name__ == "__main__":
    check_bindings(sys.argv[1:] == ["--generate"])
    if sys.argv[1:] == ["--apply"]:
        run()
    elif sys.argv[1:] not in (["--generate"], ["--check"]):
        sys.exit("Укажите --generate, --check или --apply")
