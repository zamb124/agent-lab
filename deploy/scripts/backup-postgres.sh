#!/usr/bin/env bash
# Бэкап Postgres из K8s кластера: pg_dumpall → gzip → локальный файл (или S3).
# Запускать локально с настроенным kubectl или с master ноды.
#
# Использование:
#   bash deploy/scripts/backup-postgres.sh                        # → $HOME/backups/platform/dump-<ts>.sql.gz
#   bash deploy/scripts/backup-postgres.sh --out /tmp/dump.sql.gz # явный путь
#   bash deploy/scripts/backup-postgres.sh --on-pvc              # перед миграцией, на томе рядом с PGDATA
#   bash deploy/scripts/backup-postgres.sh --s3 s3://shvedzilla/backups/   # + загрузка в S3
#
# Безопасность:
#   - Использует kubectl exec (без проброса портов и пароля в командной строке).
#   - PGPASSWORD читается из Secret platform-secrets внутри пода.

set -euo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=_common.sh
source "$SCRIPT_DIR/_common.sh"
source "$SCRIPT_DIR/_postgres-dump.sh"

require_command kubectl 2>/dev/null || require_command microk8s || exit 1
K="$KUBECTL"

OUT_PATH=""
S3_PREFIX=""
ON_PVC=0
while [ $# -gt 0 ]; do
  case "$1" in
    --out) OUT_PATH="$2"; shift 2 ;;
    --on-pvc) ON_PVC=1; shift ;;
    --s3)  S3_PREFIX="$2"; shift 2 ;;
    -h|--help)
      sed -n '2,12p' "$0"
      exit 0
      ;;
    *)
      log_error "Unknown arg: $1"
      exit 1
      ;;
  esac
done

TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
if [ "$ON_PVC" = 1 ]; then
  if [ -n "$OUT_PATH$S3_PREFIX" ]; then
    log_error "--on-pvc несовместим с --out и --s3"
    exit 1
  fi
  # Копия для отката миграции на том же PVC. Защита от потери тома требует внешней копии.
  log_do "pg_dumpall на PVC postgres-0, проверка gzip и конца дампа"
  $K exec -i -n "$PLATFORM_NS" postgres-0 -- bash -s -- "$TIMESTAMP" <<'BACKUP'
set -euo pipefail
umask 077
volume=/var/lib/postgresql/data
test "${PGDATA:-}" = "$volume/pgdata"
mountpoint -q "$volume"
mkdir -p "$volume/backups"
cd "$volume/backups"
exec 9>.lock
flock -n 9
file="dump-$1.sql.gz"
test ! -e "$file"
available=$(df -Pk . | awk 'NR==2 {print $4}')
size=$(psql -XAt -U platform_user -d postgres -c 'SELECT sum(pg_database_size(datname))::bigint / 1024 FROM pg_database')
(( available > size + 5242880 )) || { echo "Недостаточно места на PVC" >&2; exit 1; }
tmp=$(mktemp .dump-XXXXXX)
trap 'rm -f "$tmp"' EXIT
pg_dumpall -U platform_user --clean --if-exists | gzip -1 > "$tmp"
gzip -cd "$tmp" | tail -n 12 | grep -Fxq -- '-- PostgreSQL database cluster dump complete'
mv "$tmp" "$file"
du -h "$PWD/$file"
sha256sum "$file"
BACKUP
  exit $?
fi
if [ -z "$OUT_PATH" ]; then
  # Дефолт — вне репозитория: дамп не должен попадать в git-дерево
  # даже случайно (repo_hygiene). Машина оператора — хозяин дампов.
  BACKUP_DIR="$HOME/backups/platform"
  mkdir -p "$BACKUP_DIR"
  OUT_PATH="$BACKUP_DIR/dump-${TIMESTAMP}.sql.gz"
fi

log_section "Backup Postgres → $OUT_PATH"

# Проверка пода
if ! $K get pod postgres-0 -n "$PLATFORM_NS" >/dev/null 2>&1; then
  log_error "Pod postgres-0 не найден в namespace $PLATFORM_NS"
  exit 1
fi

log_do "kubectl exec postgres-0 -- pg_dumpall | gzip > $OUT_PATH"

if [[ -e "$OUT_PATH" || -L "$OUT_PATH" || "$OUT_PATH" != *.gz ]]; then
  log_error "Нужен новый файл с расширением .gz"
  exit 1
fi
staging=$(mktemp -d "${OUT_PATH}.stage.XXXXXX")
trap 'rm -f "$staging/backup.gz"; rmdir "$staging"' EXIT
if ! $K exec -n "$PLATFORM_NS" postgres-0 -- \
  bash -lc 'pg_dumpall -U platform_user --clean --if-exists' \
  | gzip > "$staging/backup.gz" || ! check_cluster_dump "$staging/backup.gz"; then
  log_error "Не удалось получить полный дамп"
  exit 1
fi
digest=$(cluster_dump_digest "$staging/backup.gz")
ln "$staging/backup.gz" "$OUT_PATH"
log_info "SHA-256 $digest"

SIZE=$(du -h "$OUT_PATH" | cut -f1)
log_ok "Локальный дамп готов: $OUT_PATH ($SIZE)"

# S3 (опционально)
if [ -n "$S3_PREFIX" ]; then
  if ! command -v aws >/dev/null 2>&1; then
    log_error "Утилита 'aws' не найдена; нужна для --s3 (или используйте rclone)"
    exit 1
  fi
  S3_URL="${S3_PREFIX%/}/dump-${TIMESTAMP}.sql.gz"
  log_do "aws s3 cp $OUT_PATH $S3_URL"
  if [ -z "${AWS_ENDPOINT_URL:-}" ]; then
    log_warn "AWS_ENDPOINT_URL не задан — для Selectel S3 укажите https://s3.ru-3.storage.selcloud.ru"
  fi
  aws s3 cp "$OUT_PATH" "$S3_URL"
  log_ok "Загружено в $S3_URL"
fi

print_summary
