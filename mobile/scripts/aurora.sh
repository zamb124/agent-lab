#!/usr/bin/env bash
# Runs in the isolated project produced by prepare.ts. The compiler never sees signing keys.
set -euo pipefail
set +x
umask 077
version=$1
build=$2
cd aurora
projects=(*.pro)
[[ ${#projects[@]} == 1 && -f ${projects[0]} ]] || exit 2
id=${projects[0]%.pro}
image=hub.omp.ru/public/sdk-build-tools:5.2.1.110
credentials="$HOME/.config/linnex/aurora"
cert="$credentials/developer-cert.pem"
mode=${AURORA_TEST:-0}
case "$mode" in
  0)
    [[ -r "$credentials/developer.pem" && -r "$cert" ]] || {
      echo "Для выпуска нужен сертификат Авроры в $cert. Для эмулятора укажите AURORA_TEST=1." >&2
      exit 2
    }
    set -- --nosign --novalidate
    ;;
  1) set -- ;;
  *) echo 'AURORA_TEST expects 0 or 1' >&2; exit 2 ;;
esac
runner=(docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp)
"${runner[@]}" -v "$PWD:/sources" -w /sources "$image" apptool build --arm32 --arm64 "$@"
packages=()
for arch in armv7hl aarch64; do
  file="$id-$version-$build.$arch.rpm"
  [[ -s RPMS/$file && ! -L RPMS/$file ]] || { echo "Missing RPMS/$file" >&2; exit 1; }
  packages+=("$file")
done
if [[ $mode == 0 ]]; then
  # Pipe the password into an offline signer. Decrypted material lives only in tmpfs.
  # The package arguments are expanded by Bash inside the signer.
  # shellcheck disable=SC2016
  security find-generic-password -s 'Linnex Aurora Release' -a linnex.io -w |
    "${runner[@]}" -i --network none --tmpfs /tmp:mode=1777 \
      -v "$cert:/cert.pem:ro" -v "$credentials/developer.pem:/encrypted.pem:ro" \
      -v "$PWD/RPMS:/packages" -w /packages "$image" bash -euc '
        umask 077
        openssl pkey -engine gost -in /encrypted.pem -passin stdin -out /tmp/sign.pem
        openssl x509 -engine gost -in /cert.pem -checkend 0 -noout
        openssl x509 -engine gost -in /cert.pem -pubkey -noout > /tmp/cert.pub
        openssl pkey -engine gost -in /tmp/sign.pem -pubout > /tmp/key.pub
        cmp /tmp/cert.pub /tmp/key.pub
        apptool sign -k /tmp/sign.pem -c /cert.pem "$@"
        for package in "$@"; do apptool validate -p regular "$package"; done
      ' bash "${packages[@]}"
  label="RuStore"
else
  label="Только эмулятор · тестовая подпись SDK"
fi
"${runner[@]}" --network none -v "$PWD/RPMS:/packages:ro" -w /packages \
  "$image" rpmsign-external verify "${packages[@]}"
echo "$label · $id $version ($build)"
for file in "${packages[@]}"; do echo "$PWD/RPMS/$file"; done
