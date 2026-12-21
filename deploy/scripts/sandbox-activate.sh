#!/usr/bin/env bash
# Activate a rehearsed controller and SDK on the single KVM node.
set -euo pipefail
umask 077
bin=$(realpath "${1:?directory containing sandbox-controller and probe}")
sdk=$(realpath "${2:?verified SDK directory}")
image=${3:?expected running Sandbox image}
[[ $# == 3 || ( $# == 4 && $4 == --check ) ]]
ns=${K8S_NAMESPACE:-platform}
exec 8>/var/lib/linnex/.activation.lock
flock -n 8
k() { microk8s kubectl -n "$ns" "$@"; }
current_image() { k get deployment sandbox -o 'jsonpath={.spec.template.spec.containers[0].image}'; }
controller="$bin/sandbox-controller"
[[ -x $controller && -x $bin/probe && $(current_image) == "$image" ]]
bash deploy/scripts/sandbox-runtime.sh "$controller" --check
"$controller" check
(cd "$sdk"; sha256sum --check --quiet -) < deploy/sandbox/environments-amd64.sha256
test "$(df -Pk /var/lib/linnex | awk 'NR==2 {print $4}')" -gt 10485760
root=/var/lib/linnex
units=/etc/systemd/system
active=/opt/linnex/bin/sandbox-controller
ready() {
    local pid
    pid=$(systemctl show --value -p MainPID linnex-worker.service) || return 1
    [[ $pid -gt 0 && $(systemctl show -p Accept --value linnex-worker.socket) == no ]] &&
        cmp -s deploy/sandbox/linnex-worker.service "$units/linnex-worker.service" &&
        cmp -s deploy/sandbox/linnex-worker.socket "$units/linnex-worker.socket" &&
        grep -q '/linnex-worker\.service/supervisor$' "/proc/$pid/cgroup" &&
        cmp -s "$controller" "/proc/$pid/exe" &&
        (cd "$root/environments" && sha256sum --quiet --check -) <deploy/sandbox/environments-amd64.sha256
}
if ready; then exit 0; fi
idle() {
    local spaces scope
    spaces=$(/opt/linnex/bin/ctr --address /run/linnex/containerd.sock namespaces list -q) || return 1
    for scope in $spaces; do
        [[ $scope == linnex-* ]] || return 1
        "$controller" idle "${scope#linnex-}" || return 1
    done
}
resume() {
    [[ $(current_image) == "$image" ]]
    k scale deployment sandbox --current-replicas=0 --replicas=1
    k rollout status deployment/sandbox --timeout=240s
    k exec deployment/sandbox -c sandbox -- curl -fsS --max-time 12 http://127.0.0.1:8029/health
}
idle
k rollout status deployment/sandbox --timeout=15s
if [[ ${4:-} == --check ]]; then exit 0; fi
backup=$(mktemp -d "$root/.activation.XXXXXXXX")
echo "Retaining previous node configuration in $backup"
cp -a "$units"/linnex-worker* "$backup/"
if [[ -e $active ]]; then cp -p "$active" "$backup/"; fi
[[ $(current_image) == "$image" ]]
switching=0
restore() {
    trap - EXIT
    if (( switching )); then
        systemctl stop linnex-worker.socket
        if systemctl is-active --quiet linnex-worker.service; then systemctl stop linnex-worker.service; fi
        if [[ -s $backup/previous ]]; then
            local previous
            read -r previous <"$backup/previous"
            [[ $previous == "$root"/.environments.* && -d $previous ]]
            mv -T "$root/environments" "$backup/rejected"
            mv -T "$previous" "$root/environments"
        fi
        if [[ -e $active ]]; then mv "$active" "$backup/rejected-controller"; fi
        if [[ -e $backup/sandbox-controller ]]; then cp -p "$backup/sandbox-controller" "$active"; fi
        if [[ -f $units/linnex-worker.service ]]; then mv "$units/linnex-worker.service" "$backup/rejected.service"; fi
        cp -a "$backup"/linnex-worker* "$units/"
        systemctl daemon-reload
        systemctl start linnex-containerd.service linnex-worker.socket
        if [[ -f $units/linnex-worker.service ]]; then systemctl start linnex-worker.service; fi
    fi
    resume
    exit 1
}
k scale deployment sandbox --current-replicas=1 --replicas=0
trap restore EXIT
pods=$(k get pods -l app=sandbox -o name)
if [[ -n $pods ]]; then k wait --for=delete pod -l app=sandbox --timeout=680s; fi
python3 -c 'import json,sys
if any(v.get("persistentVolumeClaim",{}).get("claimName")=="sandbox-environments"
       for p in json.load(sys.stdin)["items"] for v in p["spec"].get("volumes",[])):
    sys.exit("Sandbox SDK is still mounted")' < <(k get pods -o json)
idle
switching=1
systemctl stop linnex-worker.socket
if systemctl is-active --quiet linnex-worker.service; then systemctl stop linnex-worker.service; fi
bash deploy/scripts/sandbox-environments.sh "$sdk" > "$backup/previous"
bash deploy/scripts/sandbox-runtime.sh "$controller"
ready
TESTING=true SANDBOX_EXEC__SOCKET=/run/linnex/operator/worker.sock \
    SANDBOX_EXEC__ENVIRONMENTS_DIR="$root/environments" \
    SANDBOX_EXEC__PROGRAMS_DIR="$backup/probe" \
    DATABASE__TRACING_URL=postgresql:///probe DATABASE__SHARED_URL=postgresql:///probe \
    BILLING__BALANCE_ENFORCEMENT_EXEMPT_COMPANY_IDS='[]' \
    SANDBOX_EXEC__EXECUTION_TOKEN_PUBLIC_KEY="$(openssl genpkey -algorithm ED25519 | openssl pkey -pubout -outform DER | tail -c32 | openssl base64 -A | tr '+/' '-_' | tr -d '=')" \
    timeout 90 "$bin/probe" <<<'{"mode":"load","count":1,"clients":[1],"hold":0}'
for _ in {1..45}; do if (idle) 2>/dev/null; then break; fi; sleep 1; done
idle
trap - EXIT
resume
