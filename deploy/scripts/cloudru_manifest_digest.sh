#!/usr/bin/env bash
# Печатает Docker-Content-Digest тега в linnex.cr.cloud.ru.
# Аргументы: имя репозитория и тег (по умолчанию latest).
# Нет манифеста — exit 44.
# Реестр не принимает Basic на манифест: сначала bearer по www-authenticate.

set -euo pipefail

repo="${1:-}"
tag="${2:-latest}"
if [ -z "${repo}" ]; then
  echo "нужно имя репозитория, например agent-lab-base" >&2
  exit 1
fi
if [ -z "${tag}" ]; then
  echo "пустой тег ${repo}" >&2
  exit 1
fi
if [ -z "${CLOUD_RU_KEY_ID:-}" ] || [ -z "${CLOUD_RU_KEY_SECRET:-}" ]; then
  echo "пустой CLOUD_RU_KEY_ID или CLOUD_RU_KEY_SECRET" >&2
  exit 1
fi

export CLOUD_RU_REPO="${repo}"
export CLOUD_RU_TAG="${tag}"
python3 - <<'PY'
import json
import os
import subprocess
import urllib.parse

repo = os.environ["CLOUD_RU_REPO"]
tag = os.environ["CLOUD_RU_TAG"]
user = os.environ["CLOUD_RU_KEY_ID"]
secret = os.environ["CLOUD_RU_KEY_SECRET"]
manifest_url = f"https://linnex.cr.cloud.ru/v2/{repo}/manifests/{tag}"
accept = (
    "application/vnd.oci.image.index.v1+json, "
    "application/vnd.docker.distribution.manifest.list.v2+json, "
    "application/vnd.oci.image.manifest.v1+json, "
    "application/vnd.docker.distribution.manifest.v2+json"
)

interface = os.environ.get("CLOUD_RU_CURL_INTERFACE")


def request(*arguments):
    result = subprocess.run(
        ["curl", "-sS", *(["--interface", interface] if interface else []),
         "--connect-timeout", "15", "--max-time", "45",
         "--retry", "3", "--retry-delay", "2", "--retry-connrefused", *arguments],
        capture_output=True,
        text=True,
    )
    if result.returncode:
        raise SystemExit(f"реестр {repo}:{tag} недоступен (curl {result.returncode})")
    return result.stdout


challenge = request("-D", "-", "-o", "/dev/null", manifest_url)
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
token_body = request("-f", "-u", f"{user}:{secret}", token_url)
token = json.loads(token_body).get("token")
if not token:
    raise SystemExit(f"нет token для {repo}")
manifest = request(
    "-D", "-", "-o", "/dev/null",
    "-H", f"Authorization: Bearer {token}",
    "-H", f"Accept: {accept}", manifest_url,
)
status = ""
digest = ""
for line in manifest.splitlines():
    if line.startswith("HTTP/"):
        parts = line.split()
        if len(parts) < 2:
            raise SystemExit(f"пустой статус манифеста {repo}:{tag}")
        status = parts[1]
    elif line.lower().startswith("docker-content-digest:"):
        digest = line.split(":", 1)[1].strip()
if status == "404":
    raise SystemExit(44)
if status != "200":
    raise SystemExit(f"манифест {repo}:{tag} ответил {status}")
if not digest.startswith("sha256:"):
    raise SystemExit(f"нет docker-content-digest у {repo}:{tag}")
print(digest)
PY
