#!/usr/bin/env bash
# Exercise the candidate on a KVM node without sharing its operator socket or OCI store.
set -euo pipefail
umask 077
bin=$(realpath "${1:?directory containing probe and sandbox-controller}")
kit=$(realpath "${2:?verified SDK directory}")
plan=${3:-}
company=${4:-}
[[ $# -le 4 ]]
if [[ -n $plan ]]; then
    plan=$(realpath "$plan")
    test -f "$plan/plan.json"
    if [[ -n $company ]]; then
        test -f "$plan/registry.jsonl"
        test -d "$plan/programs"
    else
        test -f "$plan/public.key"
        test -S "$plan/pg/.s.PGSQL.55993"
    fi
else
    test -z "$company"
fi
test -c /dev/kvm
test -c /dev/vhost-vsock
for name in sandbox-controller probe; do test -x "$bin/$name"; done
test "$(awk '/MemAvailable:/ {print $2}' /proc/meminfo)" -gt 6291456
test "$(df -Pk /var/tmp | awk 'NR==2 {print $4}')" -gt 10485760
work=$(mktemp -d /var/tmp/linnex-load.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
mkdir -p "$work"/{run/operator,run/fifo,store/containerd,store/programs,kata,shared}
unit="$(dirname "$0")/../sandbox/linnex-worker.service"
limits=()
for key in Delegate DelegateSubgroup CPUQuota MemoryMax MemorySwapMax TasksMax; do
    setting=$(grep "^$key=" "$unit")
    limits+=(-p "$setting")
done
if [[ -n $company ]]; then
    cp --reflink=auto "$plan/registry.jsonl" "$work/store/"
    cp -a --reflink=auto "$plan/programs/." "$work/store/programs/"
fi
systemd-run --quiet --wait --pipe --collect \
    -p "BindPaths=$work/run:/run/linnex $work/store:/var/lib/linnex $work/kata:/run/kata $work/shared:/run/kata-containers" \
    -p "BindReadOnlyPaths=$kit:/var/lib/linnex/environments" \
    -p PrivateNetwork=yes "${limits[@]}" -p Nice=10 -p RuntimeMaxSec=600 -p KillMode=control-group \
    /bin/bash -se -- "$bin" "$work" "$plan" "$company" <<'NODE'
set -euo pipefail
umask 077
bin=$1
work=$2
plan=$3
company=$4
[[ /run/linnex -ef "$work/run" && /var/lib/linnex -ef "$work/store" ]]
[[ ! -e /run/linnex/containerd.sock && ! -e /run/linnex/operator/worker.sock ]]
# VirtioFS needs propagation between the shim and its private daemon.
# Establish independent peer groups within the rehearsal mount namespace.
[[ /run/kata-containers -ef "$work/shared" && /run/kata -ef "$work/kata" ]]
for dir in /run/kata-containers /run/kata /run/linnex; do
    mount --make-rprivate "$dir"
    mount --make-rshared "$dir"
done
export PATH="/opt/linnex/bin:$PATH"
export TESTING=true
export SANDBOX_EXEC__SOCKET=/run/linnex/operator/worker.sock
export SANDBOX_EXEC__ENVIRONMENTS_DIR=/var/lib/linnex/environments
export SANDBOX_EXEC__PROGRAMS_DIR=/var/lib/linnex/programs
export BILLING__BALANCE_ENFORCEMENT_EXEMPT_COMPANY_IDS='[]'
if [[ -n $plan && -z $company ]]; then
    company=system
    input="$plan/plan.json"
    database="host=$plan/pg port=55993 user=postgres dbname=postgres"
    SANDBOX_EXEC__EXECUTION_TOKEN_PUBLIC_KEY=$(cat "$plan/public.key")
else
    if [[ -n $company ]]; then
        export REPLAY_COMPANY="$company"
        input="$plan/plan.json"
    else
        company=local
        input=$work/load.json
        printf '%s\n' '{"mode":"load","count":16,"clients":[1,2,4,8],"hold":0}' >"$input"
    fi
    database=postgresql:///probe
    SANDBOX_EXEC__EXECUTION_TOKEN_PUBLIC_KEY=$(openssl genpkey -algorithm ED25519 | openssl pkey -pubout -outform DER | tail -c32 | openssl base64 -A | tr '+/' '-_' | tr -d '=')
fi
export DATABASE__SHARED_URL="$database" DATABASE__TRACING_URL="$database"
export SANDBOX_EXEC__EXECUTION_TOKEN_PUBLIC_KEY
(umask 022; exec containerd --config /etc/linnex/containerd.toml) >"$work/containerd.log" 2>&1 &
daemon=$!
for _ in {1..100}; do
    if "$bin/sandbox-controller" check >/dev/null 2>&1; then break; fi
    kill -0 "$daemon"
    sleep .1
done
"$bin/sandbox-controller" check >&2
systemd-socket-activate -l "$SANDBOX_EXEC__SOCKET" "$bin/sandbox-controller" serve >&2 &
worker=$!
for _ in {1..100}; do
    [[ -S $SANDBOX_EXEC__SOCKET ]] && break
    kill -0 "$worker"
    sleep .1
done
"$bin/probe" <"$input" || {
    find /var/lib/linnex/containerd -name .linnex-shim -exec namei -l {} \;
    tail -8 "$work/containerd.log" >&2
    exit 1
}
scope=$(printf '%s' "$company" | sha256sum | cut -d' ' -f1)
for _ in {1..45}; do
    if "$bin/sandbox-controller" idle "$scope" 2>/dev/null; then break; fi
    sleep 1
done
"$bin/sandbox-controller" idle "$scope"
kill -TERM "$worker" "$daemon"
NODE
