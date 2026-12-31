#!/usr/bin/env bash
# Manage the host timer without a Kubernetes rollout. Default: preview.
set -euo pipefail
cd "$(dirname "$0")"
# shellcheck source=deploy/scripts/_common.sh
source ./_common.sh
check_step "SSH client" "command -v ssh"
remote=(ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=15
  -o ServerAliveInterval=30 "${SSH_USER}@${MASTER_HOST_IP}")
case ${1:-preview} in
  preview|install)
    payload=(_common.sh _node-dumps.sh _node-sandbox.sh _node-maintenance.sh release_cache.py)
    COPYFILE_DISABLE=1 tar --format=ustar -cf - "${payload[@]}" | "${remote[@]}" "set -eu
      test \"\$(hostname -s)\" = master
      stage=\$(mktemp -d)
      trap 'rm -rf -- \"\$stage\"' EXIT
      cd \"\$stage\"
      tar -xf -
      bash _node-maintenance.sh ${1:-preview}"
    ;;
  run)
    "${remote[@]}" "test \"\$(hostname -s)\" = master && systemctl start linnex-node-disk.service"
    ;;
  audit)
    "${remote[@]}" bash -seuo pipefail <<'AUDIT'
[[ $(hostname -s) == master ]]
echo "Scheduled PostgreSQL dump commands (filenames only)"
for path in /etc/cron* /var/spool/cron /etc/systemd/system; do
  [[ -e $path ]] || continue
  grep -rIlE 'pg_dump(all)?|backup-postgres|k8s-backup' "$path" || [[ $? == 1 ]]
done
microk8s kubectl get cronjob -A -o json | python3 -c '
import json, re, sys
for job in json.load(sys.stdin)["items"]:
    if re.search("pg_dump|backup-postgres|k8s-backup", json.dumps(job["spec"])):
        print(job["metadata"]["namespace"], job["metadata"]["name"])'
echo "PostgreSQL dump files on the node (excluding runtime layers)"
ionice -c3 nice -n 19 find / -xdev \( -name containerd -o -name kubelet \) -prune -o \
  -type f \( -name 'dump-*.sql*' -o -name '*.dump' -o -name 'dump.sql*' -o -name '.dump-??????' \) \
  -printf '%p %s bytes\n'
echo "Disk usage of the host Docker engine"
du -sh /var/lib/docker /var/lib/containerd
AUDIT
    ;;
  status)
    "${remote[@]}" bash -se <<'STATUS'
date -u
df -B1 /
df -h /
journalctl --disk-usage
systemctl is-enabled linnex-node-disk.timer
systemctl is-active linnex-node-disk.timer
systemctl list-timers linnex-node-disk.timer --no-pager
systemctl show -p Result -p ExecMainStatus -p ExecMainExitTimestamp linnex-node-disk.service
journalctl -u linnex-node-disk.service -n 16 --no-pager
STATUS
    ;;
  *) log_error "Usage: $0 [preview|install|run|status|audit]"; exit 2 ;;
esac
