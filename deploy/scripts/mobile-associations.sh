#!/usr/bin/env bash
# Roll out only the two mobile data files on top of the running server image.
set -euo pipefail
source "$(dirname "$0")/_common.sh"
cd "$(git rev-parse --show-toplevel)"
: "${BASE_TAG:?running git revision required}"
[[ $BASE_TAG =~ ^[a-f0-9]{7,40}$ ]] || exit 2
repo=linnex.cr.cloud.ru/agent-lab
base="$repo:$BASE_TAG"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
k() { $KUBECTL -n "$PLATFORM_NS" "$@"; }
git show "$BASE_TAG:mobile/config/products.json" > "$work/base.json"
cp mobile/config/products.json "$work/products.json"
node --input-type=module -e 'import { associations } from "./scripts/build/mobile-links.ts"; process.stdout.write(JSON.stringify(associations()["apple-app-site-association"]))' > "$work/apple-app-site-association"
python3 - "$work" <<'PY'
import json, sys
from pathlib import Path
folder = Path(sys.argv[1])
old, new, links = [json.loads((folder / name).read_text()) for name in ("base.json", "products.json", "apple-app-site-association")]
profile = new["agents"]
assert profile["ios"] == profile["android"]
old["agents"].update(ios=profile["ios"], appStoreId=profile["appStoreId"])
assert old == new, "Unexpected changes outside Agents iOS"
assert profile["appleTeam"] + "." + profile["ios"] in [key for d in links["applinks"]["details"] for key in d["appIDs"]]
PY
tag="$base-mobile-$(cat "$work/products.json" "$work/apple-app-site-association" | shasum -a256 | cut -c1-12)"
echo "$tag"
if [[ ${BUILD_LAYER:-0} == 1 ]]; then
  digest=$(docker buildx imagetools inspect "$base" | awk '/^Digest:/ {print $2}')
  [[ $digest == sha256:* && $(k get pods -l app=frontend -o jsonpath='{.items[0].status.containerStatuses[0].imageID}') == "$repo@$digest" ]] || exit 1
  docker buildx build --platform linux/amd64 --provenance=false --push -t "$tag" -f - "$work" <<DOCKER
FROM $repo@$digest
COPY --link products.json /app/mobile/config/products.json
COPY --link apple-app-site-association /app/core/frontend/embed-dist/pwa/apple-app-site-association
DOCKER
fi
[[ ${APPLY_LAYER:-0} == 1 ]] || exit 0
from=$base
to=$tag
if [[ ${ROLLBACK:-0} == 1 ]]; then from=$tag; to=$base; fi
docker buildx imagetools inspect "$to" >/dev/null
for service in frontend realtime flows mobile-stores; do
  resource="deployment/$service"
  path=/spec/template/spec/containers/0
  if [[ $service == mobile-stores ]]; then
    resource=cronjob/mobile-stores
    path=/spec/jobTemplate/spec/template/spec/containers/0
  fi
  patch=$(printf '[{"op":"test","path":"%s/name","value":"%s"},{"op":"test","path":"%s/image","value":"%s"},{"op":"replace","path":"%s/image","value":"%s"}]' "$path" "$service" "$path" "$from" "$path" "$to")
  current=$(k get "$resource" -o json | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["spec"].get("jobTemplate",d)["spec"]["template"]["spec"]["containers"][0]["image"])')
  if [[ $current == "$to" ]]; then log_skip "$service"; continue; fi
  if [[ $service == mobile-stores ]]; then
    k patch "$resource" --type=json -p "$patch"
    continue
  fi
  # Keep the existing replica until readiness passes, then restore the Helm strategy.
  strategy=/spec/strategy/rollingUpdate
  extra='{"op":"test","path":"/spec/strategy/rollingUpdate","value":{"maxSurge":0,"maxUnavailable":1}},{"op":"replace","path":"/spec/strategy/rollingUpdate","value":{"maxSurge":1,"maxUnavailable":0}}'
  k patch "$resource" --type=json -p "${patch%]},$extra]"
  if ! k rollout status "$resource" --timeout=240s; then
    k patch "$resource" --type=json -p "[{\"op\":\"test\",\"path\":\"$path/image\",\"value\":\"$to\"},{\"op\":\"replace\",\"path\":\"$path/image\",\"value\":\"$from\"}]"
    k rollout status "$resource" --timeout=240s
    to=$from
  fi
  k patch "$resource" --type=json -p "[{\"op\":\"test\",\"path\":\"$path/image\",\"value\":\"$to\"},{\"op\":\"replace\",\"path\":\"$strategy\",\"value\":{\"maxSurge\":0,\"maxUnavailable\":1}}]"
  [[ $to != "$from" ]] || exit 1
done
