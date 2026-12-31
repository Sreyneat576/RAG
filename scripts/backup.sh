#!/bin/sh
# Saves the database (passages, vectors, chats, settings) to data/backups. Run: docker compose exec db sh /scripts/backup.sh
set -e
file="/backups/rag-$(date +%Y-%m-%d-%H%M%S).dump"
pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f "$file.part"
mv "$file.part" "$file"
echo "Saved: data/backups/$(basename "$file")"
echo "Copy the folder data/documents too. It holds the original files."
