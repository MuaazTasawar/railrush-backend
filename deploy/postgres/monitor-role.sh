#!/bin/sh
# Creates or updates the role the PostgreSQL exporter connects with: statistics only, no access to the tables.
# Runs before the exporter starts (service "monitor-role" in docker-compose.observability.yml).
set -eu
export PGHOST=postgres PGUSER="$POSTGRES_USER" PGPASSWORD="$POSTGRES_PASSWORD" PGDATABASE="$POSTGRES_DB"

# The heredoc is quoted, so the shell puts no secret on a command line; psql reads it from the environment.
psql -X -q -v ON_ERROR_STOP=1 <<'SQL'
\getenv monitor_password POSTGRES_EXPORTER_PASSWORD
-- postgresql.conf logs schema statements; the ones below contain the password.
SET log_statement = 'none';
SET log_min_error_statement = 'panic';
SET log_min_duration_statement = -1;

SELECT 'CREATE ROLE railrush_monitor'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'railrush_monitor') \gexec
ALTER ROLE railrush_monitor WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS
    CONNECTION LIMIT 3 PASSWORD :'monitor_password';
ALTER ROLE railrush_monitor SET statement_timeout = '5s';
GRANT pg_monitor TO railrush_monitor;
SQL
echo "Role railrush_monitor is ready."
