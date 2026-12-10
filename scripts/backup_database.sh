#!/usr/bin/env bash
# Back up the E-Market PostgreSQL database from the compose "postgres" container.
#
#   scripts/backup_database.sh            # writes backups/emarket-YYYYmmdd-HHMMSS.dump, keeps the newest 7
#   KEEP=30 scripts/backup_database.sh    # keep more
#
# The dump uses pg_dump's custom format (compressed, restorable table by table) and is checked with
# pg_restore --list before older dumps are pruned, so a broken dump never replaces a good one.
# Restore: scripts/restore_database.sh backups/<file>.dump
set -euo pipefail
cd "$(dirname "$0")/.."

KEEP="${KEEP:-7}"
DIR="${BACKUP_DIR:-backups}"
DB="${POSTGRES_DB:-emarket}"
mkdir -p "$DIR"
file="$DIR/$DB-$(date -u +%Y%m%d-%H%M%S).dump"
tmp="$file.partial"
trap 'rm -f -- "$tmp"' EXIT  # Never leave a half-written dump behind.

docker compose exec -T postgres pg_dump -U emarket -d "$DB" --format=custom --no-owner > "$tmp"
docker compose exec -T postgres pg_restore --list < "$tmp" > /dev/null
mv "$tmp" "$file"
echo "Backup written: $file ($(du -h "$file" | cut -f1))"

ls -1t "$DIR"/"$DB"-*.dump | tail -n +"$((KEEP + 1))" | while read -r old; do
  rm -f -- "$old"
  echo "Pruned: $old"
done
