#!/bin/sh
# One full backup of the database into /backups, then removal of backups older than BACKUP_KEEP_DAYS.
#   docker compose --profile backup run --rm backup
# Schedule it on the host (cron or Task Scheduler) and copy the files to another machine. See docs/RUNBOOK.md.
set -eu
umask 077
export PGHOST=postgres PGUSER="$POSTGRES_USER" PGPASSWORD="$POSTGRES_PASSWORD" PGDATABASE="$POSTGRES_DB"

case "$BACKUP_KEEP_DAYS" in
    '' | *[!0-9]* | 0) echo "BACKUP_KEEP_DAYS must be a whole number above 0." >&2; exit 2 ;;
esac

file="/backups/railrush-$(date -u +%Y%m%dT%H%M%SZ).dump"
trap 'rm -f "$file.part"' EXIT
pg_dump --format=custom --no-owner --no-privileges --file="$file.part"
# Reads the archive's table of contents: a truncated file fails here, before it counts as a backup.
pg_restore --list "$file.part" > /dev/null
mv "$file.part" "$file"
(cd /backups && sha256sum "$(basename "$file")" > "$(basename "$file").sha256")

# Only after a good new backup, so a failing job never deletes the last ones.
find /backups -maxdepth 1 -type f -name 'railrush-*.dump*' -mtime "+$BACKUP_KEEP_DAYS" -delete
echo "Backup written: $file ($(wc -c < "$file") bytes)"
