#!/usr/bin/env bash
# Пишет docker config для linnex.cr.cloud.ru в ~/.docker и в workspace CI.
# docker login читает эти файлы. Пустые ключи — ошибка.

set -euo pipefail

if [ -z "${CLOUD_RU_KEY_ID:-}" ] || [ -z "${CLOUD_RU_KEY_SECRET:-}" ]; then
  echo "пустой CLOUD_RU_KEY_ID или CLOUD_RU_KEY_SECRET" >&2
  exit 1
fi

umask 077
python3 - <<'PY'
import base64
import json
import os
from pathlib import Path

user = os.environ["CLOUD_RU_KEY_ID"]
secret = os.environ["CLOUD_RU_KEY_SECRET"]
auth = base64.b64encode(f"{user}:{secret}".encode()).decode()
payload = json.dumps({"auths": {"linnex.cr.cloud.ru": {"auth": auth}}})
config = os.environ.get("DOCKER_CONFIG")
targets = [Path(config) if config else Path.home() / ".docker"]
workspace = os.environ.get("GITHUB_WORKSPACE", "")
if workspace and not config:
    targets.append(Path(workspace) / ".docker")
for directory in targets:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "config.json"
    path.write_text(payload)
    path.chmod(0o600)
PY
