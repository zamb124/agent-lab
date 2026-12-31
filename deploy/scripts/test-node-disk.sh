#!/usr/bin/env bash
# Linux test in the existing offline test image. No production mounts or credentials.
set -euo pipefail
cd "$(dirname "$0")"
# Check the production entry points before running the isolated filesystem cases.
if grep -nE '(^|[[:space:]/])pg_dump(all)?([[:space:]]|$)|^k8s-(backup|restore):' \
    ../../Makefile ./*.sh ../helm/agent-lab/templates/*/*.yaml; then
  echo "Production dump command found" >&2
  exit 1
fi
for component in postgres redis; do
  rc=0
  KUBECTL=false HELM=false bash migrate-pvc.sh "$component" unused 2>/dev/null || rc=$?
  [[ $rc == 2 ]] || { echo "Unexpected PVC migration path for $component"; exit 1; }
done
run=(docker run --rm -i --pull=never --network none --user postgres --entrypoint bash agentlab-postgres:local)
cat _node-dumps.sh _node-sandbox.sh - <<'TEST' | "${run[@]}" -seuo pipefail

dir=$(mktemp -d)
cd "$dir"
touch .lock
old=dump-20240101T000001Z.sql.gz
last=dump-20240103T000001Z.sql.gz
touch "$old" "$last" dump-predeploy.sql.gz dump-pre-catalog.sql.gz keep.sql.gz .dump-partial dump-unrelated.sql.gz
ln -s keep.sql.gz dump-20240102T000001Z.sql.gz
purge_dump_directory "$dir" preview
[[ -f $old && -f $last ]]
exec 6<.lock
flock -n 6
purge_dump_directory "$dir" apply
[[ -f $old && -f $last ]]
flock -u 6
purge_dump_directory "$dir" apply
purge_dump_directory "$dir" apply
[[ ! -e $old && ! -e $last && -f keep.sql.gz && -f .dump-partial && -f dump-unrelated.sql.gz ]]
[[ ! -e dump-predeploy.sql.gz && ! -e dump-pre-catalog.sql.gz ]]
[[ -L dump-20240102T000001Z.sql.gz ]]
root=$dir/linnex
cache=$dir/cache
mkdir -p "$root"/{programs,environments} "$cache"/{sdk,inputs,candidate-00000001,candidate-unrelated}
for key in 00000001 00000002; do
  previous=$root/.environments.$key
  mkdir -p "$root/.activation.$key/probe" "$previous"/{python,rust}
  touch "$previous"/{python,rust}/environment.json
  echo "$previous" > "$root/.activation.$key/previous"
done
ln -s "$root/programs" "$cache/candidate-00000003"
find "$root" "$cache" -exec touch -h -d '10 days ago' {} +
touch -d '9 days ago' "$root/.activation.00000002/previous"
touch "$cache/inputs/recent"
rotate_sandbox_files "$root" "$cache" preview
[[ -d $cache/sdk ]]
rotate_sandbox_files "$root" "$cache" apply
rotate_sandbox_files "$root" "$cache" apply
[[ ! -e $cache/sdk && ! -e $cache/candidate-00000001 && -e $cache/inputs/recent ]]
[[ -L $cache/candidate-00000003 && -d $cache/candidate-unrelated ]]
[[ -d $root/programs && -d $root/environments && -d $previous && ! -e $root/.environments.00000001 ]]
echo "Disk maintenance tests passed"
TEST
