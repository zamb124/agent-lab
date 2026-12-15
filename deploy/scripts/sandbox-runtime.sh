#!/usr/bin/env bash
# Проверенный автономный комплект Kata для Linux/amd64.
set -euo pipefail
test "$(uname -sm)" = 'Linux x86_64'
test -c /dev/kvm
test -c /dev/vhost-vsock
src=$PWD
root=/var/cache/linnex/sandbox
install -d -m 0700 "$root"
cd "$root"
fetch() {
    local url=$1 sha=$2 file=${1##*/}
    if ! echo "$sha  $file" | sha256sum --status -c - 2>/dev/null; then
        curl --fail --location --silent --show-error --retry 3 --max-time 1200 "$url" -o "$file.partial"
        echo "$sha  $file.partial" | sha256sum -c -
        mv "$file.partial" "$file"
    fi
    echo "$sha  $file" | sha256sum -c -
}
fetch https://github.com/kata-containers/kata-containers/releases/download/4.4.0/kata-static-4.4.0-amd64.tar.zst ccbc0cbc591089d0c57012b78da64b23ef43e0bac0f869dc7bfebe8588c33986
fetch https://github.com/containerd/containerd/releases/download/v2.4.3/containerd-2.4.3-linux-amd64.tar.gz 6dd3ba14eaf09019fc38e75a37943f1465d042044587919e3423214775c46f3c

stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
share=opt/kata/share/kata-containers
tar --zstd -xf kata-static-4.4.0-amd64.tar.zst -C "$stage" \
    ./opt/kata/{VERSION,runtime-rs/bin/containerd-shim-kata-v2,bin/cloud-hypervisor,libexec/virtiofsd} \
    ./"$share"/{vmlinux-6.18.62-211,kata-ubuntu-resolute.image,root_hash_base.txt}
tar -xzf containerd-2.4.3-linux-amd64.tar.gz -C "$stage" bin/containerd bin/ctr
cd "$stage"
profile="$src/deploy/sandbox"
bin/containerd --config "$profile/containerd.toml" config dump | python3 -I -c '
import sys, tomllib
config = tomllib.load(sys.stdin.buffer)
for kind, suffix in (("grpc", ""), ("ttrpc", ".ttrpc")):
    endpoint = config["plugins"]["io.containerd.server.v1." + kind]["address"]
    if endpoint != "/run/linnex/containerd.sock" + suffix:
        raise SystemExit("unexpected containerd endpoint")
if config["root"] != "/var/lib/linnex/containerd" or config["state"] != "/run/linnex/containerd":
    raise SystemExit("unexpected containerd directory")
'
install_file() {
    local source=$1 destination=$2 mode=$3
    if ! cmp -s "$source" "$destination"; then
        install -Dm "$mode" "$source" "$destination.new"
        mv -T "$destination.new" "$destination"
    fi
}
for file in opt/kata/bin/cloud-hypervisor opt/kata/libexec/virtiofsd; do
    install_file "$file" "/$file" 755
done
install_file opt/kata/runtime-rs/bin/containerd-shim-kata-v2 /opt/kata/bin/containerd-shim-kata 755
install_file opt/kata/VERSION /opt/kata/VERSION 644
install_file "$share/vmlinux-6.18.62-211" "/$share/vmlinux.container" 644
install_file "$share/kata-ubuntu-resolute.image" "/$share/kata-containers.img" 644
install_file "$share/root_hash_base.txt" "/$share/root_hash_base.txt" 644
for file in ctr containerd; do install_file "bin/$file" "/opt/linnex/bin/$file" 755; done
install_file "$profile/configuration-clh-runtime-rs.toml" /etc/kata-containers/runtime-rs/configuration.toml 644
install_file "$src/apps/sandbox/worker.py" /opt/linnex/worker.py 644
for file in capacity.toml containerd.toml; do install_file "$profile/$file" "/etc/linnex/$file" 644; done
install_file "$profile/worker_socket.py" /opt/linnex/worker_socket.py 644
for unit in linnex-containerd.service linnex-worker.socket linnex-worker@.service; do
    install_file "$profile/$unit" "/etc/systemd/system/$unit" 644
done
install -d -m 0750 /var/lib/linnex/{programs,environments}
systemctl daemon-reload
systemctl enable --now linnex-containerd linnex-worker.socket
/opt/linnex/bin/ctr --address /run/linnex/containerd.sock version
