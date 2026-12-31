#!/bin/sh
# Puts a backup back. This REPLACES everything now in the database.
# Run: docker compose exec db sh /scripts/restore.sh <file name in data/backups>
set -e
[ -f "/backups/$1" ] && [ -n "$1" ] || { echo "Give the name of a file in data/backups."; ls /backups; exit 1; }
pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --single-transaction "/backups/$1"
# An older backup may not have the newest columns. These files are safe to run again.
for file in /docker-entrypoint-initdb.d/0[2-9]_*.sql; do
  psql -q -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -f "$file"
done
echo "Restored from $1"
echo "If the backup is from before 31 December 2026, also run: docker compose exec ingest python add_titles.py"
