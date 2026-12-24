#!/usr/bin/env bash
# Run only the platform Chromium template and disposable fixtures, without application secrets.
set -euo pipefail
source "$(dirname "$0")/_common.sh"
root=$(cd "$(dirname "$0")/../.." && pwd)
chart="$root/deploy/helm/agent-lab"
context=$(kubectl config current-context)
ns="browser-check-$(uuidgen | cut -c1-12 | tr '[:upper:]' '[:lower:]')"
work=$(mktemp -d)
uid=
k() { kubectl --context "$context" --namespace "$ns" --request-timeout=20s "$@"; }
# shellcheck disable=SC2329 # EXIT trap
cleanup() {
  rm -rf "$work"
  if [[ -n "$uid" ]]; then
    if [[ "$(k get namespace "$ns" -o jsonpath='{.metadata.uid}')" != "$uid" ]]; then
      log_error "Cannot confirm ownership of $ns"
      return 1
    fi
    kubectl --context "$context" delete namespace "$ns" --wait --timeout=90s
  fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM
mkdir "$work/templates" "$work/files"
cp "$chart/Chart.yaml" "$work/"
cp "$chart/templates/_helpers.tpl" "$chart/templates/30-apps/chromium.yaml" "$chart/acceptance/browser.yaml" "$work/templates/"
# yaml.safe_load only selects scheduling and image settings, with no production overlay.
uv run --project "$root" python - "$chart/values.yaml" "$ns" >"$work/values.yaml" <<'PY'
import sys
import yaml

with open(sys.argv[1]) as source:
    defaults = yaml.safe_load(source)
browser = defaults["applications"]["browser"]
# Test network policy with one idle tab, without reserving a second production-sized browser.
browser["chromium"]["resources"] = {
    "requests": {"cpu": "50m", "memory": "128Mi"},
    "limits": {"cpu": "300m", "memory": "512Mi"},
}
print(yaml.safe_dump({
    "applications": {"browser": {key: browser[key] for key in ("serviceName", "nodeName", "chromium")}},
    "gpuNodeNames": defaults["gpuNodeNames"],
    "image": {"pullSecrets": []},
    "namespace": sys.argv[2],
}))
PY
uid=$(k create namespace "$ns" -o jsonpath='{.metadata.uid}')
log_info "Acceptance in $context / $ns"
web=
failed=0
check() {
  local from=$1 host=$2 port=$3 expected=$4 actual
  # shellcheck disable=SC2016 # positional arguments belong to the container
  actual=$(k exec "$from" -- /bin/bash -ec '
    command -v socat >/dev/null
    if socat -T2 STDIO TCP4:"$1":"$2",connect-timeout=2 </dev/null 2>/dev/null; then
      echo open
    else
      echo closed
    fi' -- "$host" "$port")
  log_info "$mode $from -> $host:$port $actual (expected $expected)"
  if [[ "$actual" != "$expected" ]]; then failed=1; fi
}
for mode in blocked proxy direct; do
  printf '{"proxy":{"browser":"%s"}}' "$mode" >"$work/files/app-conf.json"
  printf "platformSecrets:\n  proxyEnabled: 'true'\n  proxyProxies: '[\"https://%s:8443\"]'\n" "$web" |
    helm upgrade --install check "$work" --kube-context "$context" --namespace "$ns" \
      --set applications.browser.enabled=true -f - --wait --timeout 100s
  chromium=$(k get pod -l app=chromium-cdp -o jsonpath='{.items[0].metadata.name}')
  [[ "$(k get pod "$chromium" -o go-template='{{index .metadata.annotations "linnex.io/egress"}}')" == "$mode" ]]
  if [[ "$mode" == blocked ]]; then
    web=$(k get pod web-check -o jsonpath='{.status.podIP}')
    browser=$(k get pod browser-check -o jsonpath='{.status.podIP}')
    cdp=$(k get service chromium-cdp -o jsonpath='{.spec.clusterIP}')
    node=$(k get pod "$chromium" -o jsonpath='{.status.hostIP}')
    check browser-check "$web" 8443 open
    check browser-check "$web" 8444 open
    check web-check "$browser" 8443 open
    check browser-check "$node" 443 open
  fi
  # Prove the browser can actually read the CDP endpoint. Never log the debugger URL.
  # shellcheck disable=SC2016 # positional arguments belong to the container
  k exec browser-check -- /bin/bash -ec '
    reply=$({ printf "GET /json/version HTTP/1.1\r\nHost: %s:9222\r\n\r\n" "$1"; sleep 1; } |
      socat -t3 -T4 STDIO TCP4:"$1":9222,connect-timeout=2)
    [[ "$reply" == "HTTP/1.1 200"* && "$reply" == *"ws://$1:9222/"* ]]' -- "$cdp"
  check web-check "$cdp" 9222 closed
  check "$chromium" "$browser" 8443 closed
  check "$chromium" "$web" 8444 closed
  allowed=closed
  if [[ "$mode" == proxy ]]; then allowed=open; fi
  check "$chromium" "$web" 8443 "$allowed"
  check "$chromium" "$node" 443 closed
  # Only the public documentation host. No API, model calls, credentials or application payloads.
  if [[ "$mode" == direct ]]; then
    check "$chromium" docs.requesty.ai 443 open
  fi
done
exit "$failed"
