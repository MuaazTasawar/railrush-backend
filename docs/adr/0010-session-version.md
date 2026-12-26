# ADR 0010: Revoking sessions with a version number

Status: Accepted (Phase 11, December 2026)

## Context

Tokens are stateless, so nothing could end a session: a stolen refresh token worked for a day, even after a password change.

## Decision

`User.session_version` is copied into every token as the claim `sv`. `POST /api/auth/logout-all/`, a password change by the
user and a password set by staff raise it. The refresh and profile endpoints, which read the user row anyway, refuse a
token with another version. A token without the claim counts as version 0, so nobody was signed out by the upgrade.

## Alternatives

A blacklist of token ids (simplejwt offers one) can end a single session, but writes a row per sign-in and needs cleaning.

## Consequences

- No extra query and no new table.
- An access token keeps working on the other endpoints until it expires (15 minutes by default). Checking every request
  would cost a query on the busiest paths.
- One device cannot be signed out from another: it is all of them or none.
