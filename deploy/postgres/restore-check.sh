#!/bin/sh
# Proves that a backup can be restored: loads it into a scratch database, checks the data, drops the scratch database.
# The live database is not touched.
#   docker compose --profile backup run --rm restore-check                     newest backup
#   docker compose --profile backup run --rm restore-check railrush-<time>.dump
set -eu
export PGHOST=postgres PGUSER="$POSTGRES_USER" PGPASSWORD="$POSTGRES_PASSWORD"
scratch=railrush_restore_check

name="${1:-}"
if [ -z "$name" ]; then
    for path in /backups/railrush-*.dump; do
        [ -f "$path" ] && name="$(basename "$path")"   # names sort by time, so the last one is the newest
    done
fi
[ -n "$name" ] && [ -f "/backups/$name" ] || { echo "No backup found in /backups." >&2; exit 2; }

(cd /backups && sha256sum -c "$name.sha256")
dropdb --if-exists --force "$scratch"
createdb "$scratch"
trap 'dropdb --if-exists --force "$scratch"' EXIT
pg_restore --exit-on-error --no-owner --no-privileges --dbname="$scratch" "/backups/$name"

psql -X -v ON_ERROR_STOP=1 -d "$scratch" <<'SQL'
SELECT (SELECT count(*) FROM accounts_user) AS users,
       (SELECT count(*) FROM bookings_booking) AS bookings,
       (SELECT count(*) FROM bookings_payment) AS payments,
       (SELECT max(created_at) FROM bookings_booking) AS newest_booking;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM django_migrations) THEN
        RAISE EXCEPTION 'the backup holds no migration history';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_indexes WHERE indexname = 'uniq_active_seat_per_run') THEN
        RAISE EXCEPTION 'the index that prevents double sales is missing';
    END IF;
    IF EXISTS (
        SELECT 1 FROM bookings_booking b
        WHERE b.status = 'confirmed'
          AND NOT EXISTS (SELECT 1 FROM bookings_payment p WHERE p.booking_id = b.id AND p.status = 'succeeded')
    ) THEN
        RAISE EXCEPTION 'a confirmed booking has no successful payment';
    END IF;
END $$;
SQL
echo "Restore check passed: $name"
