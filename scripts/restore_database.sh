#!/usr/bin/env bash
# Restore a dump made by scripts/backup_database.sh into the compose "postgres" container.
#
#   scripts/restore_database.sh backups/emarket-20261210-020000.dump
#
# Replaces the current contents of the database. Stop the API, relay, and workers first, and rebuild
# the search index afterwards (python -m scripts.rebuild_search_index --embeddings).
set -euo pipefail
cd "$(dirname "$0")/.."

dump="${1:?Usage: scripts/restore_database.sh <dump file>}"
DB="${POSTGRES_DB:-emarket}"
[ -f "$dump" ] || { echo "No such file: $dump" >&2; exit 1; }
read -r -p "Replace database '$DB' with $dump? Type the database name to confirm: " answer
[ "$answer" = "$DB" ] || { echo "Cancelled."; exit 1; }

docker compose exec -T postgres pg_restore -U emarket -d "$DB" --clean --if-exists --no-owner --single-transaction < "$dump"
echo "Restored $DB from $dump"
