#!/usr/bin/env bash
# Убрать лишнее ожидание networkd на ноде под управлением NetworkManager.
# Запуск локально: bash deploy/scripts/network-wait-online.sh root@master [--apply]
set -euo pipefail
source "$(dirname "$0")/_common.sh"

if [[ $# -lt 1 || $# -gt 2 || $1 != root@* || ( $# == 2 && $2 != --apply ) ]]; then
  log_error "Нужны root@host и при необходимости --apply"
  exit 2
fi
require_command ssh
log_info "Проверка владельца сетевого интерфейса на $1"
ssh -o BatchMode=yes -o ConnectTimeout=8 "$1" bash -se -- "${2:---check}" <<'REMOTE'
set -euo pipefail
export LC_ALL=C
waiter=systemd-networkd-wait-online.service
owner=NetworkManager-wait-online.service
property() { systemctl show "$1" -p "$2" --value; }
check_owner() {
  systemctl is-active --quiet NetworkManager.service
  systemctl is-enabled --quiet NetworkManager.service
  [[ $(property "$owner" UnitFileState) == enabled ]]
  [[ $(property "$owner" ActiveState) == active ]]
  [[ $(property "$owner" Result) == success ]]
  [[ $(property "$owner" WantedBy) == network-online.target ]]
  local device
  device=$(ip -o -4 route show default | awk '{for(i=1;i<NF;i++) if($i=="dev")print $(i+1)}')
  [[ -n $device && $device != *$'\n'* ]]
  [[ $(nmcli -g GENERAL.STATE device show "$device") == "100 (connected)" ]]
  networkctl --no-pager --no-legend list | awk '$NF!="unmanaged"{exit 1} END{if(!NR)exit 1}'
}
check_owner
state=$(property "$waiter" UnitFileState)
if [[ $state == disabled && $(property "$waiter" ActiveState) == inactive ]]; then
  echo 'NetworkManager-wait-online уже единственный активный обработчик'
  exit 0
fi
[[ $state == enabled && $(property "$waiter" ActiveState) == failed ]]
[[ $(property "$waiter" Result) == exit-code ]]
[[ $(property "$waiter" WantedBy) == network-online.target ]]
[[ -z $(property "$waiter" RequiredBy) && -z $(property "$waiter" DropInPaths) ]]
journalctl -b -u "$waiter" --no-pager | grep -F 'Timeout occurred while waiting for network connectivity.' >/dev/null
echo 'Сетью управляет NetworkManager, все интерфейсы вне управления networkd, обнаружен таймаут ожидания'
[[ $1 == --apply ]] || exit 0
systemctl disable "$waiter"
systemctl reset-failed "$waiter"
check_owner
[[ $(property "$waiter" UnitFileState) == disabled && $(property "$waiter" ActiveState) == inactive ]]
REMOTE
log_ok "Сеть и ожидание NetworkManager проверены"
