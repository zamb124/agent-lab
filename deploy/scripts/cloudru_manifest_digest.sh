#!/usr/bin/env bash
# Печатает Docker-Content-Digest тега latest в linnex.cr.cloud.ru.
# Аргумент — имя репозитория, например agent-lab-base.
# Реестр не принимает Basic на манифест: сначала bearer по www-authenticate.

set -euo pipefail

repo="${1:-}"
if [ -z "${repo}" ]; then
  echo "нужно имя репозитория, например agent-lab-base" >&2
  exit 1
fi
if [ -z "${CLOUD_RU_KEY_ID:-}" ] || [ -z "${CLOUD_RU_KEY_SECRET:-}" ]; then
  echo "пустой CLOUD_RU_KEY_ID или CLOUD_RU_KEY_SECRET" >&2
  exit 1
fi

export CLOUD_RU_REPO="${repo}"
python3 - <<'PY'
import json
import os
import subprocess
import urllib.parse

repo = os.environ["CLOUD_RU_REPO"]
user = os.environ["CLOUD_RU_KEY_ID"]
secret = os.environ["CLOUD_RU_KEY_SECRET"]
manifest_url = f"https://linnex.cr.cloud.ru/v2/{repo}/manifests/latest"
accept = (
    "application/vnd.oci.image.index.v1+json, "
    "application/vnd.docker.distribution.manifest.list.v2+json, "
    "application/vnd.oci.image.manifest.v1+json, "
    "application/vnd.docker.distribution.manifest.v2+json"
)

challenge = subprocess.run(
    ["curl", "-sS", "-D", "-", "-o", "/dev/null", manifest_url],
    check=True,
    capture_output=True,
    text=True,
).stdout
www = ""
for line in challenge.splitlines():
    if line.lower().startswith("www-authenticate:"):
        www = line.split(":", 1)[1].strip()
        break
if not www.startswith("Bearer "):
    raise SystemExit(f"нет Bearer challenge у {repo}")
realm = www.split('realm="', 1)[1].split('"', 1)[0]
scopes = []
rest = www
while 'scope="' in rest:
    rest = rest.split('scope="', 1)[1]
    scope, rest = rest.split('"', 1)
    scopes.append(scope)
query = [("service", "")]
query.extend(("scope", scope) for scope in scopes)
token_url = realm + "?" + urllib.parse.urlencode(query)
token_body = subprocess.run(
    ["curl", "-fsS", "-u", f"{user}:{secret}", token_url],
    check=True,
    capture_output=True,
    text=True,
).stdout
token = json.loads(token_body).get("token")
if not token:
    raise SystemExit(f"нет token для {repo}")
manifest = subprocess.run(
    [
        "curl",
        "-fsSI",
        "-H",
        f"Authorization: Bearer {token}",
        "-H",
        f"Accept: {accept}",
        manifest_url,
    ],
    check=True,
    capture_output=True,
    text=True,
).stdout
digest = ""
for line in manifest.splitlines():
    if line.lower().startswith("docker-content-digest:"):
        digest = line.split(":", 1)[1].strip()
        break
if not digest.startswith("sha256:"):
    raise SystemExit(f"нет docker-content-digest у {repo}:latest")
print(digest)
PY
