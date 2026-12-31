# Only published PostgreSQL dumps from the platform's former backup scripts.
purge_dump_directory() (
  set -euo pipefail
  local dir=$1 mode=$2 file
  [[ $mode == preview || $mode == apply ]] || exit 2
  [[ -d $dir ]] || exit 0
  [[ $(realpath -e "$dir") == "$dir" && ! -L $dir/.lock ]]
  cd "$dir"
  if [[ -f .lock ]]; then
    exec 9<.lock
    flock -n 9 || { echo "Backup in progress, retry on next run"; exit 0; }
  fi
  for file in dump-*.sql.gz; do
    [[ $file =~ ^dump-([0-9]{8}T[0-9]{6}Z|pre-catalog|predeploy)\.sql\.gz$ ]] || continue
    [[ -f $file && ! -L $file ]] || continue
    echo "PostgreSQL dump: $dir/$file"
    if [[ $mode == apply ]]; then rm -- "$file"; fi
  done
)

purge_node_dumps() (
  set -euo pipefail
  local claim volume
  claim=$(microk8s kubectl --request-timeout=20s -n platform get pvc data-postgres-0 -o jsonpath='{.spec.volumeName}')
  [[ $claim =~ ^pvc-[0-9a-f-]{36}$ ]]
  volume=/var/snap/microk8s/common/default-storage/platform-data-postgres-0-$claim
  [[ -f $volume/pgdata/PG_VERSION ]]
  purge_dump_directory "$volume/backups" "$1"
  purge_dump_directory /root/backups/platform "$1"
  purge_dump_directory /root/agent-lab-backups "$1"
  purge_dump_directory /root/backups "$1"
)
