# ADR 0011: A restricted database role, and backups that are proven

Status: Accepted (Phase 14, December 2026)

## Context

The application connected as the user that the PostgreSQL image creates, which is a superuser. One SQL injection could have
dropped tables or read files on the server. There were no backups.

## Decision

- The application connects as `railrush_app`, which may select, insert, update and delete rows. Migrations and backups use
  the owner, directly and not through PgBouncer.
- The one-shot service `db-roles` creates the role before every start. It works on existing volumes, which the image's own
  init scripts do not, and turns statement logging off for itself so the password does not reach the log.
- `backup` writes a `pg_dump` archive, reads it back and adds a checksum. `restore-check` loads it into a scratch database and
  checks the data. Old backups are deleted only after a new one succeeded.

## Consequences

- A new table is usable at once, through default privileges. A migration that needs more than row access in the application
  has to grant it.
- Everything since the last dump is lost if the disk fails. Point-in-time recovery needs WAL archiving or a managed
  PostgreSQL, and should be decided before real sales.
