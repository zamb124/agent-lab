#!/usr/bin/env bash
# Install a verified SDK before its local volume is mounted.
set -euo pipefail
source_dir=$(realpath "${1:?path to the SDK directory}")
manifest=$(realpath deploy/sandbox/environments-amd64.sha256)
destination=/var/lib/linnex/environments
test "$(uname -sm)" = 'Linux x86_64'
exec 9>/var/lib/linnex/.environments.lock
flock -n 9
verify() (
    cd "$1" || exit 1
    for name in python javascript go csharp ruby rust java php-semver generic; do
        [[ ! -L $name && -f "$name/environment.json" ]] || exit 1
    done
    [[ $(readlink node) == javascript && $(readlink typescript) == javascript &&
       $(readlink dotnet) == csharp && $(readlink php) == php-semver ]] || exit 1
    [[ -z $(find . ! -type d ! -type f ! -path ./node ! -path ./typescript ! -path ./dotnet ! -path ./php -print -quit) ]] || exit 1
    find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | cmp -s "$manifest" -
)
[[ -d $destination && ! -L $destination ]]
if verify "$destination"; then exit 0; fi
workers=$(systemctl list-units --no-legend --plain --state=active,activating,deactivating,reloading 'linnex-worker*')
[[ -z $workers ]] || { echo 'Drain Sandbox and stop worker units first' >&2; exit 1; }
stage=$(mktemp -d /var/lib/linnex/.environments.XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT
cp -a --reflink=auto "$source_dir/." "$stage/"
verify "$stage" || { echo 'SDK does not match the release manifest' >&2; exit 1; }
chown -hR root:root "$stage"
chmod 0750 "$stage"
# RENAME_EXCHANGE on a single filesystem keeps the previous SDK intact for rollback.
trap - EXIT
python3 -I - "$stage" "$destination" <<'PY'
import ctypes
import os
import sys

source, target = map(os.fsencode, sys.argv[1:])
libc = ctypes.CDLL(None, use_errno=True)
if libc.renameat2(-100, source, -100, target, 2):
    err = ctypes.get_errno()
    raise OSError(err, os.strerror(err))
PY
printf 'Previous SDK retained at %s\n' "$stage"
