#!/usr/bin/env bash
# Linux master only. Installed via node-disk.sh.
set -euo pipefail
umask 077
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/snap/bin
cd "$(dirname "$0")"
# shellcheck source=deploy/scripts/_common.sh
source ./_common.sh
# shellcheck source=deploy/scripts/_node-dumps.sh
source ./_node-dumps.sh
# shellcheck source=deploy/scripts/_node-sandbox.sh
source ./_node-sandbox.sh

require_root
[[ $(hostname -s) == master ]]
case ${1:-preview} in
  install)
    dest=/usr/local/lib/linnex-node-disk
    install -d -m 0700 "$dest"
    for script in _common.sh _node-dumps.sh _node-sandbox.sh _node-maintenance.sh; do
      bash -n "$script"
      install -m 0600 "$script" "$dest/$script.new"
      mv -fT "$dest/$script.new" "$dest/$script"
    done
    install -m 0600 release_cache.py "$dest/release_cache.py.new"
    mv -fT "$dest/release_cache.py.new" "$dest/release_cache.py"
    cat >linnex-node-disk.service <<'SERVICE'
[Unit]
Description=Linnex node disk maintenance
After=snap.microk8s.daemon-kubelite.service

[Service]
Type=oneshot
Nice=19
IOSchedulingClass=idle
TimeoutStartSec=10min
ExecStart=/bin/bash /usr/local/lib/linnex-node-disk/_node-maintenance.sh apply
SERVICE
    cat >linnex-node-disk.timer <<'TIMER'
[Unit]
Description=Hourly Linnex node disk maintenance

[Timer]
OnCalendar=hourly
RandomizedDelaySec=5min
Persistent=true

[Install]
WantedBy=timers.target
TIMER
    systemd-analyze verify ./linnex-node-disk.service ./linnex-node-disk.timer
    install -m 0644 linnex-node-disk.{service,timer} /etc/systemd/system/
    systemctl daemon-reload
    systemctl enable --now linnex-node-disk.timer
    check_step "Hourly timer active" "systemctl is-active --quiet linnex-node-disk.timer"
    exit 0
    ;;
  preview|apply) mode=${1:-preview} ;;
  *) exit 2 ;;
esac

df -h /
purge_node_dumps "$mode"
rotate_node_sandbox "$mode"
journalctl --disk-usage
if [[ $mode == apply ]]; then
  journalctl --vacuum-size=1G
fi
if [[ -S /var/run/docker.sock ]]; then
  unset DOCKER_CONTEXT BUILDX_BUILDER
  export DOCKER_HOST=unix:///var/run/docker.sock
  if [[ $mode == preview ]]; then
    docker system df
  else
    exec 8>/run/lock/linnex-build-space.lock
    if flock -n 8 && ! pgrep -x docker-buildx >/dev/null; then
      # Some Docker versions leave all records behind on a filtered prune.
      # Only use a full cache prune on an empty engine with no recent records.
      all=$(docker buildx du --builder default --format '{{.ID}}' | sort)
      expired=$(docker buildx du --builder default --filter until=168h --format '{{.ID}}' | sort)
      if [[ -n $expired ]]; then
        args=(--filter until=168h)
        containers=$(docker ps -aq)
        images=$(docker image ls -aq)
        if [[ $all == "$expired" && -z $containers && -z $images ]] && ! pgrep -x docker-buildx >/dev/null; then
          args=()
        fi
        docker buildx prune --builder default --all --force "${args[@]}" | tail -1
      fi
    fi
  fi
fi
# Same inventory and safety checks as gpu_prune_release_images.sh.
apply=0
if [[ $mode == apply ]]; then apply=1; fi
python3 -I release_cache.py 3 "$apply"
df -h /
