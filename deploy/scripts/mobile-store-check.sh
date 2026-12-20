#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "$0")/_common.sh"
k() { $KUBECTL -n "$PLATFORM_NS" "$@"; }
proxy='[{"name":"HTTPS_PROXY","valueFrom":{"secretKeyRef":{"name":"platform-secrets","key":"proxy-url","optional":true}}},{"name":"NO_PROXY","value":"localhost,127.0.0.1,.svc,.cluster.local,linnex.io,.linnex.io,itunes.apple.com,www.rustore.ru"}]'
job=mobile-stores-check-$(date +%s)
k create job "$job" --from=cronjob/mobile-stores --dry-run=client -o json | python3 -c '
import json,sys
j=json.load(sys.stdin)
s=j["spec"]
s.update(backoffLimit=0,ttlSecondsAfterFinished=300,activeDeadlineSeconds=100)
c=s["template"]["spec"]["containers"][0]
c["command"].remove("--publish")
c["env"]=[e for e in c["env"] if e["name"] not in ("NO_PROXY","HTTPS_PROXY")]+json.loads(sys.argv[1])
json.dump(j,sys.stdout)
' "$proxy" | k create -f -
log=$(k logs "job/$job" --pod-running-timeout=90s -f)
echo "$log" |grep -E 'verified|status|landing|mobile.stores'
grep -q 'mobile.stores_ok' <<< "$log"
[[ ${APPLY_PROXY:-0} == 1 ]] || exit 0
k patch cronjob mobile-stores --type=strategic -p "{\"spec\":{\"jobTemplate\":{\"spec\":{\"template\":{\"spec\":{\"containers\":[{\"name\":\"mobile-stores\",\"env\":$proxy}]}}}}}}"
