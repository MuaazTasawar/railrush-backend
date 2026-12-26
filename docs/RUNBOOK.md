# RailRush runbook

## Going live

The stack for a single server is `docker-compose.yml` plus `docker-compose.prod.yml`. It needs Docker Compose 2.24.4 or newer.

1. **A real payment gateway.** Only a mock exists. Write the provider's class in `apps/bookings/gateway.py` and set
   `PAYMENT_PROVIDER`. Until then the stack starts only with `PAYMENT_ALLOW_MOCK=true`, which is a demo where nobody pays.
2. **Secrets.** Copy `.env.example` to `.env` and replace every placeholder with its own random value. Production settings
   refuse placeholders and short values. Set `DJANGO_ALLOWED_HOSTS` to the public host name and `DJANGO_ADMIN_URL` to a
   path that is not `admin/`.
3. **Certificate.** Put `fullchain.pem` and `privkey.pem` in a folder that uid 101 can read, and set `TLS_CERT_DIR`. After
   each renewal: `docker compose exec nginx nginx -s reload`. HSTS is on for a year, so be sure HTTPS will stay.
4. **Capacity.** Size `WAITROOM_ADMIT_PER_SECOND` for the hardware (`docs/CAPACITY.md`) and repeat the load test there.
5. **Start:**

       docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build

6. **First staff account:** `docker compose exec web python manage.py createsuperuser`
7. **Backups:** schedule them, copy them to another machine, and run one restore check (next section).
8. **Alerts:** start the observability stack and connect an Alertmanager, so that somebody is told.

On a demo or staging stack, `python scripts/stack_smoke.py https://<host> --env-file .env` makes one full purchase. It
leaves a user and a booking behind, so do not run it on a real site.

### Upgrading a stack from before Phase 10

- `migrate` adds columns to users and payments, and marks refunds that were already due. Take a backup first.
- Production settings now refuse weak values: `DJANGO_SECRET_KEY` needs 50 characters and `PAYMENT_WEBHOOK_SECRET` 32.
- Set `POSTGRES_APP_PASSWORD` in `.env`. Without it the new restricted role gets the same password as the owner.
- `PGBOUNCER_IMAGE` can be removed from `.env`: the image is pinned in the compose file.

### Deploying and rolling back

`up -d --build` builds, migrates and then replaces `web`. With one web container, requests answer 503 for the seconds in
between, so do not deploy while a run is opening. To be able to go back, tag the image before each deploy
(`docker tag railrush-web railrush-web:<date>`), set `RAILRUSH_IMAGE` to that tag and run `up -d --no-build`. Migrations are
not undone: a release that removes a column has to come after the release that stops using it.

## Backups

    docker compose --profile backup run --rm backup           one backup into BACKUP_DIR (default ./backups)
    docker compose --profile backup run --rm restore-check    restore the newest one into a scratch database and check it

- Schedule `backup` on the host with cron or Task Scheduler, at least daily and more often while a sale is on. Everything
  since the last backup is lost if the disk fails. Files older than `BACKUP_KEEP_DAYS` (14) are removed, but only after a
  new backup succeeded.
- Backups hold names, email addresses and password hashes. Encrypt them, and copy them off the server.
- Run `restore-check` weekly. It fails when the file is damaged, the double-sale index is missing, or a confirmed booking
  has no payment.
- Redis is not backed up: it holds only queues, holds and counters.

**Restoring for real.** Stop everything that writes, restore, and start again:

    docker compose stop nginx web worker beat pgbouncer
    docker compose --profile backup run --rm --entrypoint sh restore-check
      export PGHOST=postgres PGUSER="$POSTGRES_USER" PGPASSWORD="$POSTGRES_PASSWORD"
      psql -d postgres -c "ALTER DATABASE $POSTGRES_DB RENAME TO before_restore"
      createdb "$POSTGRES_DB"
      pg_restore --exit-on-error --no-owner --no-privileges -d "$POSTGRES_DB" /backups/<file>.dump
      exit
    docker compose up -d

`up -d` gives the application role its rights again. Then compare the gateway's payments since the time of the backup with
the Payments screen: those buyers paid, but the restored database does not know it. Drop `before_restore` once all is well.

## Following one request

Every response has an `X-Request-ID` header. The same id is in the nginx log, the gunicorn access log and every application
log line: `docker compose logs nginx web | grep <id>`. A 5xx answer from the API also has a `reference`, which is in the log
line that describes the error.



## Bookings, payments and expiry (Phase 7)

### Unpaid bookings are not expiring

Exactly one `beat` container must run. It logs `Sending due task expire-pending-bookings` every 30 seconds,
and the worker logs the task as succeeded.

```powershell
docker compose ps beat worker
docker compose logs --tail 20 beat
docker compose logs --tail 20 worker
```


To expire overdue bookings once by hand:

```
docker compose exec -T web python manage.py shell

from apps.bookings import booking_services, holds
booking_services.expire_pending(holds.now())
```


### Payments waiting for a refund

Alert `RefundRequired` fires while a payment has `refund_status = required`: paid after cancelling, paid late when the
seats were gone, paid twice, paid with the wrong amount, or paid for a run that was cancelled later.

1. In the admin, open Payments and filter on "Refund required". `received_pkr` is what the buyer actually paid.
2. Send that amount back at the gateway, using `provider_ref`.
3. Open the payment, enter the gateway's reference in `refund_reference` and save. The payment becomes refunded, and so
   does the booking once none of its payments is waiting. The admin's history shows who recorded it.

### Cancelling a run

In the admin, open the run, set its status to Cancelled and save. New bookings and payments are refused at once. Within
about a minute its unpaid bookings are cancelled and its paid ones appear in the refund list above. Setting the run back
to Scheduled does not bring those bookings back.

Application logs carry `payments.refund_required`, `payments.duplicate_charge` and `payments.amount_mismatch`
lines (booking or payment ids only) for the same cases.

### Rotating secrets

Change the values in `.env`, then run `docker compose up -d` (with `-f docker-compose.prod.yml` in production).

| Secret | How | Effect |
|---|---|---|
| `PAYMENT_WEBHOOK_SECRET` | Move the old value to `PAYMENT_WEBHOOK_SECRET_PREVIOUS`, set the new one, deploy, change it at the gateway, then remove the previous value and deploy again | None: both are accepted in between |
| `DJANGO_SECRET_KEY` | Put the old value in `DJANGO_SECRET_KEY_FALLBACKS`, set the new one, remove the old one after a day | Everyone signs in again, unless `JWT_SIGNING_KEY` is set |
| `JWT_SIGNING_KEY` | Set a new value | Everyone signs in again |
| `POSTGRES_APP_PASSWORD` | Set a new value; `db-roles` applies it | Database errors for the seconds of the restart |

If a key has leaked, do not use the fallback settings: replace it at once.

## Load tests, overload and throttles (Phase 8)

### Running a load test

The harness is in `loadtest/`; tokens and results are written outside the repository, in `..\railrush-loadtest`.

    .\loadtest\up.ps1                                     load-test mode (nginx trusts X-Forwarded-For, 60 s payment window)
    .\loadtest\rushcheck.ps1 -Users 400 -Runs 2 -Label x  one run, one result row, data invariants checked
    .\loadtest\down.ps1                                   always finish with this: back to the production configuration

Never use load-test mode in production: it trusts a client-supplied address and shortens the payment window. Compare
only runs from the same session: `loadtest\bench_cpu.py` shows how fast the machine is at that moment.

### When the site is overloaded

Symptoms: p95 above a few seconds, nginx 503 or 504, a growing queue.

1. Check CPU per container with `docker stats --no-stream`. Web at its ceiling means too many admissions per second
   for this hardware (see docs/CAPACITY.md for the sizing formula).
2. Lower `WAITROOM_ADMIT_PER_SECOND` in `.env` (it is per run) and run `docker compose up -d web`. It applies to people
   who join afterwards; tickets already issued keep their admission time.
3. Scale web (more containers or more CPU) before PostgreSQL or Redis: web is about 70% of the CPU.
4. If throttling misbehaves, set `FAST_THROTTLES=false` in `.env` and recreate web to fall back to DRF's throttles.

## Observability (Phase 8, part 2)

Start it next to the main stack:

    docker compose -f docker-compose.yml -f docker-compose.observability.yml up -d

- **Grafana**: http://127.0.0.1:3030 (user `admin`; the password is `GRAFANA_ADMIN_PASSWORD` in `.env`, never paste it
  anywhere). The "RailRush overview" dashboard is provisioned from `deploy/grafana/dashboards`.
- **Prometheus** has no published port. Ask it from inside, for example the firing alerts:
  `docker compose -f docker-compose.yml -f docker-compose.observability.yml exec prometheus wget -qO- http://127.0.0.1:9090/api/v1/alerts`
- **What is measured**: django-prometheus request, response and latency series from all gunicorn workers combined
  (`PROMETHEUS_MULTIPROC_DIR`), `railrush_*` gauges read from PostgreSQL and Redis at scrape time, a counter of payment
  webhook results, and the Redis and PostgreSQL exporters. `/internal/metrics` is refused for anything that came
  through nginx (it carries X-Forwarded-For) and nginx answers 404 for `/internal/`.
- **Alerts** are in `deploy/prometheus/alerts.yml` and unit-tested in `alerts_test.yml`. After editing, check them with
  `docker run --rm --entrypoint promtool -v <repo>\deploy\prometheus:/etc/prometheus:ro <PROMETHEUS_IMAGE> test rules /etc/prometheus/alerts_test.yml`
  and restart the prometheus container. There is no Alertmanager here: firing alerts show in Prometheus and on the
  dashboard. A real deployment needs one (email, Telegram or similar).

| Alert | Meaning | First thing to check |
|---|---|---|
| ExpiryStalled | Unpaid bookings are past their deadline and not expiring | beat and worker containers (`docker compose ps`, their logs) |
| RefundRequired | A payment has to be sent back | the refund steps in this runbook |
| High5xxRate, SlowRequests | Errors or slow requests | web logs, then CPU per container |
| WebDown, RedisDown, PostgresDown | A scrape target is unreachable | that container's logs |
| RedisMemoryHigh | Redis never evicts, so at its limit writes fail | memory use, queue sizes |
| PostgresConnectionsHigh | Connection pressure | PgBouncer pools, long transactions |

The PostgreSQL exporter uses the `railrush_monitor` role (read-only `pg_monitor`, 3 connections, 5 s statement
timeout). If the database volume is ever recreated, rerun the observability bootstrap to create it again.
The tested image digests are recorded in `deploy/observability-images.env`: on a new machine, copy those lines into
`.env` instead of pulling `:latest` again.
