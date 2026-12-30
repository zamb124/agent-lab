#!/usr/bin/env bash
# Read to EOF before psql sees any SQL. A valid gzip stream can still contain a partial pg_dumpall.
read_cluster_dump() {
  if [[ "$1" == *.gz ]]; then
    gzip -cd < "$1"
  else
    cat < "$1"
  fi
}

check_cluster_dump() {
  read_cluster_dump "$1" | LC_ALL=C awk '
    /^-- PostgreSQL database cluster dump$/ && NR <= 5 { header = 1 }
    !db && /^CREATE ROLE platform_user;$/ { owner = 1 }
    /^-- Databases$/ { db = 1 }
    /^-- PostgreSQL database cluster dump complete$/ { end = NR }
    END { exit !(header && owner && db && end && NR - end < 12) }
  '
}

restore_cluster_stream() {
  # pg_dumpall --clean drops the user running psql before it restores any data.
  # Keep the bootstrap role and its ALTER statements. Never filter COPY rows or function bodies.
  read_cluster_dump "$1" | LC_ALL=C sed '1,/^-- Databases$/ {
    /^DROP ROLE IF EXISTS platform_user;$/d
    /^DROP ROLE platform_user;$/d
    /^CREATE ROLE platform_user;$/d
  }'
}

cluster_dump_digest() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum < "$1" | cut -d ' ' -f1
  else
    shasum -a 256 < "$1" | cut -d ' ' -f1
  fi
}
