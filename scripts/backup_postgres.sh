#!/usr/bin/env bash
set -euo pipefail
umask 077

: "${DATABASE_URL:?DATABASE_URL must be set in the environment}"
command -v pg_dump >/dev/null 2>&1 || { echo "BLOCKED: pg_dump is not installed" >&2; exit 2; }

backup_dir="${IRIS_BACKUP_DIR:-./backups}"
mkdir -p "$backup_dir"
timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
output="$backup_dir/iris-postgres-$timestamp.dump"

pg_dump --format=custom --no-owner --no-acl --file="$output" "$DATABASE_URL"
test -s "$output"
sha256sum "$output" > "$output.sha256"
chmod 600 "$output" "$output.sha256"
printf 'BACKUP_CREATED=%s\n' "$output"
printf 'BACKUP_SHA256=%s\n' "$(cut -d ' ' -f1 "$output.sha256")"
