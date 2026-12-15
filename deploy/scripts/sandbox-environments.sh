#!/usr/bin/env bash
# Установка полного проверенного комплекта OCI до привязки тома.
set -euo pipefail
source_dir=$(realpath "${1:?path to the SDK directory}")
manifest=$(realpath deploy/sandbox/environments-amd64.sha256)
destination=/var/lib/linnex/environments
verify() (
    cd "$1"
    for name in python javascript typescript node go csharp dotnet ruby rust java php generic; do
        [[ $(realpath "$name") == "$PWD/"* ]]
        test -f "$name/environment.json"
    done
    find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | cmp "$manifest" -
)
if [[ -n $(ls -A "$destination") ]]; then
    verify "$destination"
    exit
fi
stage=$(mktemp -d /var/lib/linnex/.environments.XXXXXXXX)
trap 'rm -rf "$stage"' EXIT
cp -a --reflink=auto "$source_dir/." "$stage/"
chown -hR root:root "$stage"
chmod 0750 "$stage"
verify "$stage"
mv -T "$stage" "$destination"
