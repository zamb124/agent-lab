#!/usr/bin/env bash
# Переписывает apt-источники Debian и PGDG на зеркала Яндекса.
# Если после замены в sources остался зарубежный хост — выход 1.

set -euo pipefail

found=0
shopt -s nullglob
for f in /etc/apt/sources.list /etc/apt/sources.list.d/*; do
  if [ ! -f "${f}" ]; then
    continue
  fi
  found=1
  sed -i \
    -e 's|https://deb.debian.org/debian-security|https://mirror.yandex.ru/debian-security|g' \
    -e 's|http://deb.debian.org/debian-security|https://mirror.yandex.ru/debian-security|g' \
    -e 's|https://security.debian.org/debian-security|https://mirror.yandex.ru/debian-security|g' \
    -e 's|http://security.debian.org/debian-security|https://mirror.yandex.ru/debian-security|g' \
    -e 's|https://deb.debian.org/debian|https://mirror.yandex.ru/debian|g' \
    -e 's|http://deb.debian.org/debian|https://mirror.yandex.ru/debian|g' \
    -e 's|https://apt.postgresql.org/pub/repos/apt|https://mirror.yandex.ru/mirrors/postgresql|g' \
    -e 's|http://apt.postgresql.org/pub/repos/apt|https://mirror.yandex.ru/mirrors/postgresql|g' \
    "${f}"
done
if [ "${found}" != 1 ]; then
  echo "apt: нет sources.list" >&2
  exit 1
fi
if grep -R -E 'deb\.debian\.org|security\.debian\.org|apt\.postgresql\.org' /etc/apt; then
  echo "apt source всё ещё смотрит за пределы РФ" >&2
  exit 1
fi
