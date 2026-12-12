#!/usr/bin/env bash
set -euo pipefail
umask 077

: "${IRIS_RESTORE_DATABASE_URL:?Set a separate staging/restore target URL}"
: "${IRIS_BACKUP_FILE:?Set IRIS_BACKUP_FILE to a verified custom-format dump}"
: "${DATABASE_URL:?DATABASE_URL is required to detect an accidental production-target restore}"
command -v pg_restore >/dev/null 2>&1 || { echo "BLOCKED: pg_restore is not installed" >&2; exit 2; }
command -v psql >/dev/null 2>&1 || { echo "BLOCKED: psql is not installed" >&2; exit 2; }
test -s "$IRIS_BACKUP_FILE"
test -s "$IRIS_BACKUP_FILE.sha256"
(cd "$(dirname "$IRIS_BACKUP_FILE")" && sha256sum -c "$(basename "$IRIS_BACKUP_FILE").sha256")

source_identity="$(psql "$DATABASE_URL" -X -A -t -v ON_ERROR_STOP=1 -c "SELECT current_database() || '@' || COALESCE(inet_server_addr()::text,'local') || ':' || COALESCE(inet_server_port()::text,'local')")"
target_identity="$(psql "$IRIS_RESTORE_DATABASE_URL" -X -A -t -v ON_ERROR_STOP=1 -c "SELECT current_database() || '@' || COALESCE(inet_server_addr()::text,'local') || ':' || COALESCE(inet_server_port()::text,'local')")"
if [[ "$source_identity" == "$target_identity" ]]; then
  echo "BLOCKED: restore target resolves to the source database; use a separate staging database" >&2
  exit 3
fi

pg_restore --no-owner --no-acl --exit-on-error --dbname="$IRIS_RESTORE_DATABASE_URL" "$IRIS_BACKUP_FILE"
printf 'RESTORE_COMPLETED_TO_SEPARATE_TARGET=%s\n' "$target_identity"
