<div align="center">

# RailRush

**A train-ticket booking backend built for the Eid rush: thousands of buyers, one instant, and never the same seat sold twice.**

[![CI](https://github.com/MuaazTasawar/railrush-backend/actions/workflows/ci.yml/badge.svg)](https://github.com/MuaazTasawar/railrush-backend/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![Django](https://img.shields.io/badge/Django-5.2%20%2B%20DRF-092E20?logo=django&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16%20%2B%20PgBouncer-4169E1?logo=postgresql&logoColor=white)
![Redis](https://img.shields.io/badge/Redis-7%20%2B%20Lua-DC382D?logo=redis&logoColor=white)
![Celery](https://img.shields.io/badge/Celery-5-37814A?logo=celery&logoColor=white)
![nginx](https://img.shields.io/badge/nginx-edge-009639?logo=nginx&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![Grafana](https://img.shields.io/badge/Prometheus%20%2B%20Grafana-F46800?logo=grafana&logoColor=white)

[Quick start](#quick-start) · [Architecture](#architecture) · [API](#api-reference) · [Operations](docs/RUNBOOK.md) · [Decisions](docs/adr)

</div>

![The RailRush dashboard in Grafana during a simulated booking rush](docs/screenshots/grafana-overview.png)

> [!IMPORTANT]
> **Not ready to take real money.** The only payment gateway in the repository is a mock. Everything around it (signed
> webhooks, refunds, late payments) is built and tested, but a real provider has to be connected first. See
> [Known limits](#known-limits).

## Table of contents

1. [The problem](#the-problem)
2. [Highlights](#highlights)
3. [Screenshots](#screenshots)
4. [Architecture](#architecture)
5. [Quick start](#quick-start)
6. [Configuration](#configuration)
7. [API reference](#api-reference)
8. [Security](#security)
9. [Observability](#observability)
10. [Testing and CI](#testing-and-ci)
11. [Capacity](#capacity)
12. [Going to production](#going-to-production)
13. [Repository layout](#repository-layout)
14. [Known limits](#known-limits)
15. [Project history](#project-history)
16. [Documentation](#documentation)

---

## The problem

Before Eid, booking for the trains home opens at a fixed minute and everyone arrives at once. The design target here is
**35,000 people at the same moment**, on limited hardware. A simple booking site breaks in predictable ways:

| What goes wrong | What RailRush does |
|---|---|
| Two people buy the same seat | Four independent gates, the last of them a PostgreSQL unique index that holds even if all of Redis is lost |
| Everyone hits the database at once | A waiting room per train run admits people at a pace the servers can handle |
| Impatient clients retry and pay twice | Idempotent bookings, and payment events that are applied once |
| Seats stay blocked by people who never pay | Holds end after 5 minutes, unpaid bookings after 10 |
| Money arrives for a booking that is gone | The seats are given back if they are still free; otherwise the payment is marked for a refund |

## Highlights

- **No double sale, by construction.** Atomic Lua scripts take all requested seats or none. Behind them, a partial unique
  index in PostgreSQL has the last word.
- **A fair waiting room without polling.** Joining returns the exact admission time, so clients sleep until then. The pass
  is a signed token that needs no lookup to verify.
- **Money is never lost track of.** Double charges, wrong amounts, late payments and cancelled trains all end up in one
  refund list, and the database refuses a refund without a reference.
- **Fails cleanly.** When PostgreSQL or Redis is down, the API answers `503` with `Retry-After` in the same JSON shape as
  every other error, and recovers by itself.
- **Least privilege everywhere.** The app's database role cannot change the schema or empty a table, containers run
  without the Linux capabilities they don't need, and only nginx is reachable from outside.
- **Backups that are proven.** One command makes a backup; another restores it into a scratch database and checks the data.
- **Reproducible.** Python packages are locked by hash and images by digest.
- **Tested for real.** 276 tests run against real PostgreSQL and Redis, and CI builds the stack and buys a ticket in it.

---

## Screenshots

Taken from the running stack with fictional passengers and a simulated rush. The demo used a slow admission rate and a
short payment window so that queues and expiries show up; the numbers are not a benchmark.

| Prometheus: 13 alert rules, one of them firing for unpaid refunds | API documentation (development server) |
|---|---|
| ![Prometheus alerts](docs/screenshots/prometheus-alerts.png) | ![Swagger UI](docs/screenshots/api-docs.png) |

| Staff: bookings with their status | Staff: payments waiting for a refund |
|---|---|
| ![Bookings in the admin](docs/screenshots/admin-bookings.png) | ![Payments in the admin](docs/screenshots/admin-refunds.png) |

| Staff: recording a refund, the only thing that can be edited | Database and Redis panels |
|---|---|
| ![One payment in the admin](docs/screenshots/admin-payment.png) | ![Infrastructure panels in Grafana](docs/screenshots/grafana-infrastructure.png) |

---

## Architecture

### The system

```mermaid
flowchart TB
    client(["Buyers"])
    gateway(["Payment gateway<br/>(mock)"])

    subgraph edge["Edge: the only published service"]
        nginx["<b>nginx</b><br/>TLS, per-IP limits, request ids<br/>1-second micro-cache"]
    end

    subgraph app["Application"]
        web["<b>web</b><br/>Django + DRF on gunicorn<br/>3 workers x 16 threads"]
        worker["<b>worker</b><br/>Celery: expiry, cancelled runs"]
        beat["<b>beat</b><br/>schedules the jobs"]
    end

    subgraph data["Data: private network"]
        redis[("<b>Redis 7</b><br/>holds, waiting room,<br/>throttles, cache, queue")]
        pgb["<b>PgBouncer</b><br/>transaction pooling"]
        pg[("<b>PostgreSQL 16</b><br/>users, catalog,<br/>bookings, payments")]
    end

    subgraph obs["Observability (optional)"]
        prom["<b>Prometheus</b><br/>13 alert rules"]
        graf["<b>Grafana</b><br/>localhost only"]
    end

    client --> nginx --> web
    gateway -- "signed webhook" --> nginx
    web --> redis
    web --> pgb --> pg
    beat --> redis --> worker --> pgb
    prom -. metrics .-> web & redis & pg
    graf --> prom
```

PostgreSQL is the source of truth. Redis holds only what may be lost: a crash can cost someone their place in the queue
or a hold, never a sold seat.

### One purchase

```mermaid
sequenceDiagram
    autonumber
    participant B as Buyer
    participant W as RailRush
    participant R as Redis
    participant P as PostgreSQL
    participant G as Gateway

    B->>W: Join the queue for a run
    W->>R: Take the next slot (Lua)
    W-->>B: admit_at
    Note over B: sleeps until admit_at
    B->>W: Ask for the pass
    W-->>B: Signed pass, valid 10 minutes
    B->>W: Hold seats (with the pass)
    W->>R: All seats or none (Lua)
    B->>W: Book (with an idempotency key)
    W->>P: Booking and seats in one transaction
    W->>R: Release the holds after the commit
    B->>W: Pay
    B->>G: Pays at the gateway
    G->>W: Webhook signed with HMAC-SHA256
    W->>P: Settle under row locks
    B->>W: Booking is confirmed
```

### How a double sale is prevented

```mermaid
flowchart LR
    req(["Request for seat 3-12C"]) --> g1{"Valid<br/>waiting-room pass?"}
    g1 -- no --> x1["403"]
    g1 -- yes --> g2{"Free in Redis?<br/>atomic Lua script"}
    g2 -- no --> x2["409"]
    g2 -- yes --> g3{"Live hold of<br/>this same user?"}
    g3 -- no --> x3["409"]
    g3 -- yes --> g4{"PostgreSQL<br/>unique index"}
    g4 -- taken --> x4["409"]
    g4 -- free --> ok(["Seat reserved"])
```

The first gates are fast and absorb the crowd. The last one is slow and certain, and few requests reach it.

### The life of a booking

```mermaid
stateDiagram-v2
    [*] --> pending_payment: seats reserved for 10 minutes
    pending_payment --> confirmed: paid
    pending_payment --> cancelled: buyer cancels
    pending_payment --> expired: not paid in time
    expired --> confirmed: late payment, seats still free
    expired --> refund_required: late payment, seats gone
    cancelled --> refund_required: paid after cancelling
    confirmed --> refund_required: the run is cancelled
    refund_required --> refunded: staff record the refund
    confirmed --> [*]
    refunded --> [*]
```

### Data model

```mermaid
erDiagram
    USER ||--o{ BOOKING : makes
    TRAIN ||--o{ COACH : has
    TRAIN ||--o{ FARE : "priced by class"
    TRAIN ||--o{ TRAINRUN : "runs as"
    STATION ||--o{ TRAIN : "origin or destination of"
    TRAINRUN ||--o{ BOOKING : "is booked on"
    BOOKING ||--|{ BOOKINGSEAT : owns
    TRAINRUN ||--o{ BOOKINGSEAT : "seat sold on"
    BOOKING ||--o{ PAYMENT : "is paid by"
```

`BOOKINGSEAT` carries the index that matters: unique on `(run, seat_label)` while the row is active. More detail, including
what happens when each part fails, is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## Quick start

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) and Git. The commands are for PowerShell.

```powershell
git clone https://github.com/MuaazTasawar/railrush-backend.git
cd railrush-backend
.\scripts\init-env.ps1
docker compose up -d --build --wait
docker compose exec -T web python manage.py seed_demo
```

`init-env.ps1` writes `.env` with random secrets. Without PowerShell, copy `.env.example` to `.env` and replace every
`change-me` value yourself.

**Check it:** <http://127.0.0.1:8080/api/health/live/> should answer. If port 8080 is taken, change `NGINX_HOST_PORT` in `.env`.

**Buy a ticket.** This signs up, queues, holds a seat, books, pays through the mock gateway and checks the result (needs Python):

```powershell
python scripts/stack_smoke.py http://127.0.0.1:8080
```

**Open the staff screens** at <http://localhost:8080/admin/> after creating an account:

```powershell
docker compose exec web python manage.py createsuperuser
```

**Add the dashboard:**

```powershell
docker compose -f docker-compose.yml -f docker-compose.observability.yml up -d
```

Grafana is at <http://127.0.0.1:3030>. The user is `admin` and the password is `GRAFANA_ADMIN_PASSWORD` in `.env`.

**Stop everything** with `docker compose down`. Adding `--volumes` also deletes the data.

<details>
<summary><b>Troubleshooting</b></summary>

| Symptom | Cause and fix |
|---|---|
| `Set ... in .env` when starting | `.env` is missing or incomplete. Run `scripts/init-env.ps1` |
| `web` restarts, its log says a secret is too weak | Production settings refuse placeholders and short values. Generate new ones |
| `port is already allocated` | Change `NGINX_HOST_PORT` or `GRAFANA_HOST_PORT` in `.env` |
| Everything answers `429` | You passed a rate limit. Wait a minute; `Retry-After` says how long |
| Password errors from PostgreSQL after replacing `.env` | The database volume still has the old password. Restore the old `.env`, or start over with `docker compose down --volumes`, which deletes the data |

</details>

---

## Configuration

Everything is set in `.env`; [`.env.example`](.env.example) lists all settings with comments. The ones people change:

| Variable | Default | What it does |
|---|---|---|
| `WAITROOM_ADMIT_PER_SECOND` | `50` | People admitted per second, per run. **Size this for your hardware**, see [Capacity](#capacity) |
| `BOOKING_PAYMENT_SECONDS` | `600` | How long a booking keeps its seats while the buyer pays |
| `BOOKING_MAX_SEATS_PER_USER` | `4` | Seats one account may own on one run |
| `WEB_CONCURRENCY`, `GUNICORN_THREADS` | `3`, `16` | Web workers and threads per worker |
| `NGINX_HOST_PORT` | `8080` | Local port of the API |
| `PAYMENT_ALLOW_MOCK` | `true` locally | Production settings refuse the mock gateway without it |
| `POSTGRES_APP_PASSWORD` | falls back locally | Password of the restricted database role; required in production |

---

## API reference

All answers are JSON. Every error has the same shape, and every response an `X-Request-ID` that also appears in the logs:

```json
{"error": {"code": "throttled", "message": "Too many requests. Please slow down.", "details": {"retry_after": 9}}}
```

| Endpoint | Purpose | Needs |
|---|---|---|
| `POST /api/auth/register/` · `login/` · `refresh/` | Accounts and tokens | |
| `POST /api/auth/logout-all/` | Sign out on every device | Token |
| `GET` `PATCH /api/users/me/` | Your profile | Token |
| `POST /api/users/me/password/` | Change the password, ends all other sessions | Token |
| `GET /api/catalog/stations/` · `runs/` · `runs/<id>/` | Stations, search, one run | |
| `GET /api/catalog/runs/<id>/seats/` | Live seat map | |
| `GET /api/waitroom/<run>/status/` | The queue in numbers | |
| `POST /api/waitroom/<run>/join/` · `GET .../me/` | Join, then collect the pass | Token |
| `GET` `POST /api/holds/<run>/` · `POST .../release/` | Your holds, hold seats, release them | Token, pass to hold |
| `GET` `POST /api/bookings/` · `GET /api/bookings/<id>/` | Your bookings, book the held seats | Token, `Idempotency-Key` to book |
| `POST /api/bookings/<id>/pay/` · `.../cancel/` | Pay or cancel | Token |
| `POST /api/payments/webhook/` | Payment result from the gateway | HMAC signature |
| `GET /api/health/live/` · `ready/` | Health probes (`ready` is private) | |

Interactive documentation is off in the Docker stack. The development server has it at `/api/docs/`:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements/dev.lock
.\.venv\Scripts\python.exe manage.py runserver
```

---

## Security

| Area | What is in place |
|---|---|
| Sessions | 15-minute access tokens, 1-day refresh tokens, revoked everywhere by one call or a password change |
| Brute force | Atomic limits per account and per IP on sign-in, including the admin's |
| Payments | HMAC-SHA256 webhooks compared in constant time, refused without a secret, with a second secret during a rotation |
| Database | The app may only read and write rows; migrations and backups use a separate role |
| Containers | No root in the app, read-only file systems, dropped capabilities, memory limits, no route to the internet for the data network |
| Start-up | Placeholder or short secrets and an accidental mock gateway stop production from starting |
| Privacy | Other people's bookings answer 404; logs never contain query strings |
| Supply chain | Hash-locked packages, digest-pinned images, and audits of both in CI |

Found a vulnerability? Please report it privately to the repository owner instead of opening an issue.

---

## Observability

The optional stack adds Prometheus, Grafana and exporters for PostgreSQL and Redis. The dashboard has 19 panels covering
traffic, errors, latency, queues, holds, bookings, refunds and both databases. The [runbook](docs/RUNBOOK.md) says what to
check first for the main alerts.

Follow one request through every layer with its id:

```powershell
docker compose logs nginx web | Select-String <request-id>
```

---

## Testing and CI

| Check | Command |
|---|---|
| All tests on real PostgreSQL and Redis | `docker compose --profile test run --rm test` |
| Security gate: lint, bandit, audit, secrets scan, Django checks, tests | `.\scripts\security-check.ps1 -Phase local` |
| Compose files, alert rules and their unit tests, nginx syntax | `.\scripts\infra-check.ps1` |
| Build, purchase, backup and restore in a throwaway stack (Linux) | `./scripts/ci-stack.sh` |
| Load tests with k6 | see [loadtest/README.md](loadtest/README.md) |

```mermaid
flowchart LR
    push(["Push to main, pull request<br/>or weekly"]) --> gate["<b>Security gate</b><br/>276 tests, coverage of 90% or more,<br/>lock files in sync"]
    push --> infra["<b>Infrastructure</b><br/>compose, alerts, nginx"]
    push --> stack["<b>Full stack</b><br/>build, buy a ticket,<br/>back up, restore"]
    push --> audit["<b>Audit</b><br/>packages and image"]
```

To change dependencies, edit `requirements/base.txt` or `dev.txt` and run `.\scripts\lock.ps1` (add `-Upgrade` for updates; needs [uv](https://docs.astral.sh/uv/)).

---

## Capacity

Measured in October 2026 on one slow laptop (2 cores) that ran the whole stack and the load generator together:

- **6 new buyers per second** through the complete purchase was the highest clean rate; 12 per second saturated it.
- In 21 full-journey runs, about 6,700 journeys in total, **no seat was sold twice**, and every confirmed booking had
  exactly one successful payment of the right amount.
- The web tier used about 70% of the CPU, so it is the first thing to scale.

By the measured cost per buyer, 35,000 buyers in 30 minutes would need about **6 to 10 such cores**, and at least twice
that with headroom. This is an estimate, not a test result. The method and formula are in [docs/CAPACITY.md](docs/CAPACITY.md).

---

## Going to production

`docker-compose.prod.yml` adds HTTPS (TLS 1.2 and 1.3, HTTP/2, HSTS) and insists on real secrets:

```powershell
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```

Work through the **Going live** checklist in the [runbook](docs/RUNBOOK.md) first. It also covers upgrades, rollback,
secret rotation, cancelling a train, refunds and a full restore. Backups are two commands:

```powershell
docker compose --profile backup run --rm backup
docker compose --profile backup run --rm restore-check
```

---

## Repository layout

```text
railrush-backend/
├── apps/
│   ├── accounts/       Users, tokens, sessions
│   ├── catalog/        Stations, trains, runs, fares, demo data
│   ├── waitroom/       Queue per run, signed passes
│   ├── bookings/       Holds, bookings, payments, refunds, staff screens
│   └── common/         Errors, throttles, health, metrics, logging
├── config/             Django settings, URLs, Celery, health heartbeat
├── deploy/             nginx, PostgreSQL, Redis, Prometheus, Grafana
├── docs/               Architecture, runbook, capacity, decisions, phase reports
├── loadtest/           k6 scenarios and profiling tools
├── requirements/       Version ranges (.txt) and hashed locks (.lock)
├── scripts/            Setup, checks and smoke tests
└── docker-compose*.yml Main stack, plus production, observability and load-test overlays
```

---

## Known limits

- **Payments are simulated.** A real provider is one class in `apps/bookings/gateway.py`. Refunds are sent by hand and recorded in the admin.
- **One server.** PostgreSQL and Redis have no failover, and a disk failure loses everything since the last backup.
- **Alerts reach nobody** until you connect an Alertmanager.
- **Accounts are basic:** no password reset by email, no email verification, no second factor for staff.
- **Public pages are limited per IP address** (60 uncached requests a minute). Raise `THROTTLE_ANON` in the `web` environment
  if many buyers share one address, as they do behind mobile carriers.
- **No long load test.** The measurements are bursts of 400 users and were made before Phases 10 to 15.

The full list is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#12-known-gaps).

---

## Project history

| Phases | What was built |
|---|---|
| 0 to 2 | Django base, error format, health probes, hardened Docker stack |
| 3 to 4 | Accounts with JWT, train catalog |
| 5 to 6 | Waiting room, atomic seat holds |
| 7 | Bookings, signed payment webhooks, expiry |
| 8 | Load tests, capacity model, metrics and alerts |
| 9 | Decision records, architecture document, CI |
| 10 to 12 | Refunds and cancelled runs, session revocation, clean failures and tracing |
| 13 to 15 | Reproducible builds, HTTPS, restricted database role, verified backups, full-stack CI |

Reports for Phases 0 to 9 are in [docs/phase-reports](docs/phase-reports).

## Documentation

| Document | Read it for |
|---|---|
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, data, the purchase flow, failure behaviour |
| [RUNBOOK.md](docs/RUNBOOK.md) | Going live, backups, alerts, refunds, rotation |
| [CAPACITY.md](docs/CAPACITY.md) | Measurements and the sizing formula |
| [adr/](docs/adr) | 11 decision records: what was chosen, and why |

## License

There is no license file yet, so all rights are reserved by the author.
