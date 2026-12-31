# The caller owns both SDK update locks. Restrict removal to installer products.
rotate_sandbox_files() (
  set -euo pipefail
  local root=$1 cache=$2 mode=$3 path previous latest='' newest=0 mtime changed
  local -a candidates=() releases=()
  [[ $mode == preview || $mode == apply ]] || exit 2
  [[ $(realpath -e "$root") == "$root" && $(realpath -e "$cache") == "$cache" ]]
  [[ -d $root/environments && ! -L $root/environments ]]

  for path in "$root"/.activation.????????; do
    [[ -d $path && ! -L $path && ${path##*/} =~ ^\.activation\.[[:alnum:]]{8}$ ]] || continue
    # Keep the node configuration and controller even after an unsuccessful switch.
    candidates+=("$path/rejected" "$path/probe")
    [[ ! -e $path/rejected && ! -e $path/rejected-controller && -s $path/previous ]] || continue
    [[ ! -L $path/previous ]] || continue
    read -r previous < "$path/previous"
    [[ $previous == "$root"/.environments.???????? && -d $previous && ! -L $previous ]] || continue
    [[ ${previous##*/} =~ ^\.environments\.[[:alnum:]]{8}$ ]] || continue
    releases+=("$previous")
    mtime=$(stat -c %Y "$path/previous")
    if (( mtime > newest )); then newest=$mtime; latest=$previous; fi
  done
  # Never remove the most recent rollback or unreferenced SDK directories.
  if [[ -n $latest && -f $latest/python/environment.json && -f $latest/rust/environment.json ]]; then
    echo "Keep rollback $latest"
    for path in "${releases[@]}"; do
      [[ $path == "$latest" ]] || candidates+=("$path")
    done
  fi
  candidates+=("$cache/inputs" "$cache/sdk" "$cache"/candidate-????????)
  candidates+=("$cache"/kata-static-*-amd64.tar.zst "$cache"/containerd-*-linux-amd64.tar.gz
    "$cache"/{js,py}.tar.zst "$cache"/{sdk-previous,verified-cpu-kit,verified-first-kit}.tar.gz)
  for path in "${candidates[@]}"; do
    [[ -e $path && ! -L $path && $(realpath -e "$path") == "$path" ]] || continue
    [[ $path != "$cache"/candidate-* || ${path##*/} =~ ^candidate-[[:xdigit:]]{8}$ ]] || continue
    if grep -Fq -- "$path" /proc/self/mountinfo; then echo "Mounted: $path"; continue; fi
    changed=$(find "$path" -xdev -newermt '7 days ago' -print -quit)
    [[ -z $changed ]] || continue
    echo "Expired sandbox files: $path"
    if [[ $mode == apply ]]; then rm -rf --one-file-system -- "$path"; fi
  done
)

rotate_node_sandbox() (
  set -euo pipefail
  local root=/var/lib/linnex cache=/var/cache/linnex/sandbox
  [[ -d $cache && -f $root/.activation.lock && -f $root/.environments.lock ]] || exit 0
  systemctl is-active --quiet linnex-worker.service || { echo "Sandbox not ready, skipping"; exit 0; }
  exec 7<"$root/.activation.lock" 8<"$root/.environments.lock"
  if ! flock -n 7 || ! flock -n 8; then echo "Sandbox upgrade in progress, skipping"; exit 0; fi
  # An SDK build may be using the cache before activation acquires its lock.
  if { find /proc/[0-9]*/fd /proc/[0-9]*/cwd -maxdepth 1 -type l -printf '%l\n' 2>/dev/null || true; } |
      grep -E '^/var/(lib/linnex/\.(activation|environments)\.[[:alnum:]]{8}|cache/linnex/sandbox)(/|$)' >/dev/null; then
    echo "Sandbox installer files open, skipping"; exit 0
  fi
  rotate_sandbox_files "$root" "$cache" "$1"
)
