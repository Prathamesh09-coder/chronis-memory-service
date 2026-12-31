# Chronis — Personal Memory Service

Full-stack privacy-preserving personal memory service and web client built for the Chronis SDE Internship Assignment. It enforces owner-controlled capture consent (server-side switch history), owner-isolated deterministic memory recall with live source citations, snapshot exports, and verifiable counts-only erasure against PostgreSQL.

![Python 3.12.16](https://img.shields.io/badge/Python-3.12.16-3776AB?style=flat-square)
![FastAPI 0.141.1](https://img.shields.io/badge/FastAPI-0.141.1-009688?style=flat-square)
![PostgreSQL 16.16](https://img.shields.io/badge/PostgreSQL-16.16-336791?style=flat-square)
![SQLAlchemy 2.0.46](https://img.shields.io/badge/SQLAlchemy-2.0.46-D71F00?style=flat-square)
![Alembic 1.18.4](https://img.shields.io/badge/Alembic-1.18.4-6E4AFF?style=flat-square)
![pytest 9.2.0](https://img.shields.io/badge/pytest-9.2.0-0A9EDC?style=flat-square)
![Docker Compose](https://img.shields.io/badge/Docker%20Compose-ready-2496ED?style=flat-square)

## Table of Contents

- [Overview](#overview)
- [Key Features](#key-features)
- [Technology Stack](#technology-stack)
- [System Architecture](#system-architecture)
- [Database Design](#database-design)
- [Project Directory Structure](#project-directory-structure)
- [Installation and Setup](#installation-and-setup)
- [API Documentation](#api-documentation)
- [Core Algorithms and Business Rules](#core-algorithms-and-business-rules)
- [Engineering Design Decisions (Section 4)](#engineering-design-decisions-section-4)
- [Concurrency and Data Consistency](#concurrency-and-data-consistency)
- [Security and Privacy Review (Section 5)](#security-and-privacy-review-section-5)
- [Testing and Verification](#testing-and-verification)
- [Requirement-to-Test Traceability Matrix](#requirement-to-test-traceability-matrix)
- [Frontend Demonstration](#frontend-demonstration)
- [Known Limitations](#known-limitations)
- [Video Demonstration](#video-demonstration)
- [Sources and Acknowledgements](#sources-and-acknowledgements)

---

## Overview

Chronis models a wearable capture service around three public promises:

1. **Capture stops when the switch is off:** Devices default to `off`. Switch state changes are recorded server-side with timestamps; ingestion rejects batches when the device is currently off or when any event's `captured_at` falls outside an enabled interval.
2. **Owners can export and erase their data:** Owners can start an asynchronous point-in-time snapshot export, delete individual events (triggering memory recomputation and replay blocking), or erase their entire account and derived data while preserving an append-only, counts-only audit record.
3. **Bystanders are not profiled:** Mentions of other people or places remain literal text inside the owning user's tables. No cross-user entity graph or shared profile table exists.

**Scope and boundaries:** This repository implements a local backend API, PostgreSQL schema, Alembic migrations, deterministic rule-based memory extraction/recall, synthetic seed script, automated test/review suite, and plain HTML/CSS/JS web client. It does **not** record real microphone audio, integrate an LLM, deploy multi-node infrastructure, or connect to any external service. All tests and screenshots use synthetic data on loopback (`127.0.0.1`).

---

## Key Features

| Feature | Summary | Implementation |
|---|---|---|
| User registration and authentication | Lowercased email signup, login with dummy Argon2 check on unknown users, explicit logout | [app/routers/accounts.py](app/routers/accounts.py) |
| Secure password storage | Argon2id PHC hashing via `argon2-cffi` `PasswordHasher` | [app/services/access.py](app/services/access.py) |
| Token-based authorization | 256-bit opaque bearer tokens stored as SHA-256 digests with 12-hour TTL (`clock_timestamp()`) | [app/services/access.py](app/services/access.py), [app/models/\_\_init\_\_.py](app/models/__init__.py) |
| Device registration | Owner-scoped devices with UUID ID, default `is_on = false`, initial off report | [app/routers/devices.py](app/routers/devices.py) |
| Device secret management | Random 256-bit secret returned once at registration, stored as SHA-256 digest, checked via `secrets.compare_digest` | [app/routers/devices.py](app/routers/devices.py), [app/services/access.py](app/services/access.py) |
| Capture switch history | Append-only, idempotent `report_id`, server-assigned `clock_timestamp()` timestamps, conflict `409` on opposite state | [app/routers/devices.py](app/routers/devices.py), [app/models/\_\_init\_\_.py](app/models/__init__.py) |
| Batch event ingestion | Atomic batches of 1–100 events with device-scoped `event_id`, `captured_at`, `text`, and `sequence` | [app/routers/devices.py](app/routers/devices.py), [app/schemas/\_\_init\_\_.py](app/schemas/__init__.py) |
| Duplicate prevention | `uq_device_event` + `ON CONFLICT DO NOTHING`; identical retries count as duplicates, conflicting payloads return `409` | [app/routers/devices.py](app/routers/devices.py), [app/models/\_\_init\_\_.py](app/models/__init__.py) |
| Late event handling | Ordered by `(captured_at, sequence, device_id, event_id)`, not arrival time; validated against historical switch intervals | [app/services/memories.py](app/services/memories.py), [app/routers/devices.py](app/routers/devices.py) |
| Deterministic memory generation | Explicit statements (`"I decided "`, `"I will "`) and normalized repeats on ≥3 distinct local days within 30 days | [app/services/memories.py](app/services/memories.py) |
| Natural-language recall | Deterministic keyword/intent matcher supporting decisions, plans, combined decision+plan, repeats, and exact ISO dates | [app/services/memories.py](app/services/memories.py) |
| Source citations | Every memory exists only via `evidence` rows pointing to live `events`; answers cite owner-scoped quotes and IDs | [app/models/\_\_init\_\_.py](app/models/__init__.py), [app/services/memories.py](app/services/memories.py) |
| Relative time resolution | Resolves `yesterday`, `today`, `tomorrow`, and `last <weekday>` against the event's local date (`offset_minutes`) | [app/services/memories.py](app/services/memories.py) |
| Asynchronous data exports | Snapshots frozen under owner lock (`202`), serialized in background task (`materialize`), resumed on startup | [app/routers/controls.py](app/routers/controls.py), [app/main.py](app/main.py) |
| Account and data erasure | Pre-committed `erasing=true` fence, advisory lock, cascading delete across all user data, immediate token/device refusal | [app/routers/controls.py](app/routers/controls.py), [app/services/access.py](app/services/access.py) |
| Audit integrity | Counts-only `erase_audit` protected by PostgreSQL trigger + separate `/audit/receipts` SHA-256 append-only file | [app/services/audit.py](app/services/audit.py), [migrations/versions/9c31a7871fa2_protect_audit.py](migrations/versions/9c31a7871fa2_protect_audit.py) |
| Responsive web interface | Plain HTML/CSS/JS client with strict CSP, in-memory token storage, secret copy control, resolved dates, loading/error states | [app/static/index.html](app/static/index.html), [app/static/app.js](app/static/app.js), [app/static/app.css](app/static/app.css) |
| Automated security regression testing | Offline pytest review suite (`-m review`), Compose `review` target, and `scripts/attack.sh` | [scripts/attack.sh](scripts/attack.sh), [tests/](tests/) |

---

## Technology Stack

All versions below were read directly from the running `chronis-verify` Docker containers (and local scratch Playwright venv).

| Technology | Verified Version | Responsibility | Location |
|---|---|---|---|
| Python | `3.12.16` | Backend runtime and test scripts | [Dockerfile](Dockerfile) |
| FastAPI | `0.141.1` | HTTP routing, DI, OpenAPI schema | [app/main.py](app/main.py), [app/routers/](app/routers/) |
| Starlette | `1.11.2` | ASGI framework underlying FastAPI | [app/main.py](app/main.py) (`MaxBodySizeMiddleware`) |
| Uvicorn | `0.52.1` | ASGI server (`--no-access-log`) | [Dockerfile](Dockerfile) |
| Pydantic | `2.14.4` | Strict request schema validation | [app/schemas/\_\_init\_\_.py](app/schemas/__init__.py) |
| PostgreSQL | `16.16` | Relational storage, constraints, advisory/row locks, triggers | [docker-compose.yml](docker-compose.yml) |
| SQLAlchemy | `2.0.46` | ORM models, parameterized SQL, session management | [app/database.py](app/database.py), [app/models/\_\_init\_\_.py](app/models/__init__.py) |
| psycopg | `3.3.11` | PostgreSQL driver (`psycopg[binary]`) | [requirements.txt](requirements.txt) |
| Alembic | `1.18.4` | Forward/backward schema migrations on startup | [migrations/](migrations/), [alembic.ini](alembic.ini) |
| argon2-cffi | `25.1.0` | Memory-hard password hashing (Argon2id) | [app/services/access.py](app/services/access.py) |
| Docker Compose | `postgres:16-alpine` + `python:3.12-slim` | One-command local startup, volumes, health checks, test runner | [docker-compose.yml](docker-compose.yml), [Dockerfile](Dockerfile) |
| pytest / httpx | `9.2.0` / `0.28.1` | Unit, integration, concurrency, and security regression tests | [tests/](tests/), [requirements-test.txt](requirements-test.txt) |
| Playwright (optional host tool) | `1.66.1` | Headless Chromium desktop & mobile E2E checks (not in app image) | [scripts/check_browser.py](scripts/check_browser.py) |
| HTML / CSS / JS | Vanilla (no framework) | Single-page client, zero build step, DOM-safe rendering | [app/static/](app/static/) |

---

## System Architecture

### High-Level System Architecture

```mermaid
flowchart LR
    Browser["Web Client (HTML/CSS/JS)<br/>In-memory Bearer + X-Device-Secret"]
    API["FastAPI + Uvicorn (--no-access-log)<br/>non-root uid 10001<br/>MaxBodySizeMiddleware (1 MiB)"]
    DB["PostgreSQL 16.16 (pgdata volume)<br/>log_error_verbosity=terse"]
    Audit["Separate Volume (/audit/receipts)<br/>SHA-256 append-only receipts"]

    Browser -- "HTTP 127.0.0.1:8000" --> API
    API -- "SQLAlchemy 2.0 + psycopg3" --> DB
    API -- "O_APPEND + fsync" --> Audit
```

### Backend Component Architecture

```mermaid
flowchart TD
    Main["app/main.py<br/>lifespan, MaxBodySizeMiddleware,<br/>privacy_headers, error handlers, static"]
    AccR["routers/accounts.py<br/>/signup, /login, /logout"]
    DevR["routers/devices.py<br/>/devices, /switch, /events, /recall"]
    CtrlR["routers/controls.py<br/>/exports, /account"]
    AccessS["services/access.py<br/>passwords, owner, guarded,<br/>paired, lock_owner, finish"]
    MemS["services/memories.py<br/>local_time, resolve, rebuild,<br/>memories, recall"]
    AuditS["services/audit.py<br/>fingerprint, witness, verify, record"]
    DBMod["database.py + models/__init__.py<br/>SessionLocal, 9 ORM tables"]

    Main --> AccR
    Main --> DevR
    Main --> CtrlR
    AccR --> AccessS
    DevR --> AccessS
    DevR --> MemS
    DevR --> AuditS
    CtrlR --> AccessS
    CtrlR --> MemS
    CtrlR --> AuditS
    AccessS --> DBMod
    MemS --> DBMod
    AuditS --> DBMod
```

### Authentication and Authorization Flow

```mermaid
flowchart TD
    Req["Incoming Request"] --> Body["MaxBodySizeMiddleware<br/>(<= 1 MiB, valid Content-Length)"]
    Body --> Owner["owner(): SHA-256(Bearer token)<br/>lookup in logins where expires_at > clock_timestamp()"]
    Owner -- "missing / invalid / expired" --> E401["401 Sign in again."]
    Owner -- "valid uid" --> Route{"Route type"}
    Route -- "/logout or DELETE /account" --> Action1["Proceed without guarded lock"]
    Route -- "All other protected routes" --> Lock["guarded(): pg_advisory_xact_lock(uid)<br/>check users.erasing is False"]
    Lock -- "erasing / erased" --> E409["409 Account erased or erasure in progress."]
    Lock -- "active" --> DevCheck{"Device route?"}
    DevCheck -- "No" --> Run["Execute owner-scoped handler"]
    DevCheck -- "Yes" --> Pair["paired(): load device where id & user_id<br/>compare_digest(secret_digest, sha256(X-Device-Secret))"]
    Pair -- "mismatch / foreign" --> E404["404 Device unavailable."]
    Pair -- "match" --> Run
```

### Event Ingestion Pipeline

```mermaid
flowchart TD
    In["POST /api/devices/{id}/events"] --> Auth["paired(): owner token + lock_owner<br/>+ erasing=false + device secret"]
    Auth --> Schema["Pydantic Batch (1-100 Capture items)<br/>strict int seq, aware ISO date, no NUL/surrogates"]
    Schema --> CurState{"Latest switch report<br/>is_on == true?"}
    CurState -- "No" --> R409Off["409 Capture is off. (rollback)"]
    CurState -- "Yes" --> Loop["For each item in batch"]
    Loop --> Tomb{"HMAC(secret_digest, event_id)<br/>in removed_sources?"}
    Tomb -- "Yes" --> R409Rm["409 Event ID removed. (rollback)"]
    Tomb -- "No" --> Size{"UTF-8 bytes <= 4096?"}
    Size -- "No" --> R413["413 Payload limit exceeded. (rollback)"]
    Size -- "Yes" --> Hist{"Latest report <= captured_at is ON<br/>and captured_at <= clock_timestamp()?"}
    Hist -- "No" --> R409Hist["409 Outside enabled interval. (rollback)"]
    Hist -- "Yes" --> Ins["INSERT ... ON CONFLICT (device_id, event_id) DO NOTHING"]
    Ins -- "Inserted" --> Inc["inserted += 1"]
    Ins -- "Conflict" --> Cmp{"text, captured_at, offset_minutes,<br/>sequence all identical?"}
    Cmp -- "Yes" --> Dup["Count as duplicate"]
    Cmp -- "No" --> R409Cfg["409 Different payload. (rollback)"]
    Inc --> Next["Next item"]
    Dup --> Next
    Next --> Rebuilt{"inserted > 0?"}
    Rebuilt -- "Yes" --> Rebuild["rebuild(db, uid)"]
    Rebuilt -- "No" --> Finish["finish(): flush + FOR SHARE erasing check + commit"]
    Rebuild --> Finish
```

### Memory Generation and Recall Flow

```mermaid
flowchart TD
    Events["events_for(uid)<br/>ordered by (captured_at, sequence, device_id, event_id)"] --> Split["Split sentences on [.!?]+space or newline<br/>normalize via NFKC + casefold + word tokens"]
    Split --> Explicit{"Starts with<br/>'i decided ' or 'i will '?"}
    Split --> Days["Collect distinct local dates per normalized phrase<br/>qualifying_days: any consecutive triple (c - a).days < 30"]
    Explicit -- "Yes" --> EvE["Insert Evidence(uuid5(uid, explicit:pk:key), 'explicit')"]
    Days -- "Day in qualifying set" --> EvR["Insert Evidence(uuid5(uid, repeat:key), 'repeat')"]
    EvE --> Store["evidence table (FK events.id CASCADE)"]
    EvR --> Store
    Q["POST /api/recall {question}"] --> Filter["Extract topics, ISO dates, intent<br/>(decision / plan / repeat)"]
    Store --> Join["memories(db, uid): join evidence -> events -> devices<br/>filtered by Device.user_id == uid"]
    Join --> Filter
    Filter --> Res["Resolve relative dates against each event's local date<br/>return up to 5 matches or 'I found no supporting memory.'"]
```

### Export Lifecycle

```mermaid
stateDiagram-v2
    [*] --> Pending: POST /api/exports (202)
    Pending --> Pending: download returns 409
    Pending --> Ready: materialize() or resume_pending()
    Pending --> Failed: ValueError or TypeError
    Ready --> Ready: download returns 200 JSON
    Pending --> Erased: DELETE /api/account (CASCADE)
    Ready --> Erased: DELETE /api/account (CASCADE)
    Failed --> Erased: DELETE /api/account (CASCADE)
    note right of Pending
        Snapshot frozen in exports.snapshot JSONB
        under lock_owner; cleared to NULL once
        materialize() writes document bytes.
    end note
```

### Erase and Concurrent Ingestion Interaction

See the sequence diagram under [Concurrency and Data Consistency](#ingestion-overlapping-account-erasure).

---

## Database Design

Chronis uses 9 application tables managed by 4 Alembic migrations (plus `alembic_version`). See **[docs/database.md](docs/database.md)** for the full Mermaid ER diagram, column-by-column PostgreSQL types, constraints, indexes, cascade rules, and migration chain.

| Table | Primary Key | Owner Scope | Role |
|---|---|---|---|
| `users` | `id` | Root owner | Email (unique), Argon2id hash, `erasing` fence |
| `logins` | `digest` | `user_id` (`CASCADE`) | SHA-256 bearer token digests with 12h expiry |
| `devices` | `id` | `user_id` (`CASCADE`) | Device name and SHA-256 `secret_digest` |
| `switch_reports` | `(device_id, report_id)` | via `devices` (`CASCADE`) | Append-only, server-timestamped `on`/`off` history |
| `events` | `id` (`UQ(device_id, event_id)`) | via `devices` (`CASCADE`) | Capture instant, `offset_minutes`, payload (1–4096 B), `sequence` |
| `evidence` | `(memory_id, event_pk)` | via `events` (`CASCADE`) | Combined memory & provenance table (no empty memories) |
| `exports` | `id` | `user_id` (`CASCADE`) | Frozen JSONB snapshot until materialized into `document` bytes |
| `removed_sources` | `(device_id, fingerprint)` | via `devices` (`CASCADE`) | Per-device HMAC tombstones blocking replay resurrection |
| `erase_audit` | `(user_id, erased_at)` | No FK (survives erase) | Counts-only JSONB protected by `immutable_audit` trigger |

---

## Project Directory Structure

```text
chronis-memory-service/
├── .dockerignore
├── .env.example                          # Optional port/password override template
├── .gitignore
├── Dockerfile                            # Multi-stage runtime, app, and tests images (non-root uid 10001)
├── EVIDENCE.md                           # Requirement test index & historical regression commit map
├── README.md                             # This document
├── alembic.ini                           # Alembic configuration pointing to migrations/
├── docker-compose.yml                    # db (Postgres 16), api (FastAPI), review (pytest profile)
├── pytest.ini                            # Pytest testpaths, strict-markers, review marker
├── requirements.txt                      # Pinned runtime dependencies
├── requirements-test.txt                 # Runtime deps + pytest and httpx
├── app/
│   ├── database.py                       # Engine (hide_parameters=True, pool_pre_ping) & SessionLocal
│   ├── main.py                           # FastAPI app, MaxBodySizeMiddleware, CSP/privacy headers, health
│   ├── models/__init__.py                # 9 SQLAlchemy ORM models and constraints
│   ├── schemas/__init__.py               # Strict Pydantic v2 input models (extra="forbid")
│   ├── routers/
│   │   ├── accounts.py                   # /api/signup, /api/login, /api/logout
│   │   ├── devices.py                    # /api/devices, /switch, /events, /recall
│   │   └── controls.py                   # /api/exports, /api/account erasure, background materialize
│   ├── services/
│   │   ├── access.py                     # Argon2id, opaque tokens, owner/guarded/paired locks
│   │   ├── audit.py                      # Counts-only audit persistence & external receipt verification
│   │   └── memories.py                   # Ordering, NFKC normalization, 3-in-30 repeats, date resolution, recall
│   └── static/
│       ├── index.html                    # Single-page markup (Auth, Capture, Recall, Data controls, dialog)
│       ├── app.js                        # Vanilla JS API client, in-memory token, copy control, batching
│       ├── app.css                       # Responsive desktop/mobile styling & reduced-motion support
│       └── mark.svg                      # App icon/logo
├── docs/
│   ├── api.md                            # Complete endpoint-by-endpoint API reference
│   ├── database.md                       # Column-level schema reference & migration chain
│   ├── traceability.md                   # Section 3–8 requirement-to-test traceability matrix
│   ├── demo/
│   │   └── Chronis-Docker-Demo.mp4       # Screen demo (3m 31s, synthetic data, secret masked)
│   └── screenshots/                      # Real Playwright screenshots (synthetic data, secrets masked)
├── migrations/
│   ├── env.py                            # Alembic runner bound to app.database.engine
│   ├── script.py.mako
│   └── versions/                         # 4 sequential schema migrations
├── scripts/
│   ├── attack.sh                         # One-command offline Section 5 regression suite
│   ├── check_browser.py                  # Optional host Playwright E2E exercise
│   ├── seed.py                           # Repeatable synthetic demo data script (never auto-run)
│   └── verify_audit.py                   # Compares erase_audit rows against AUDIT_FILE receipts
└── tests/
    ├── conftest.py                       # Per-run isolated PostgreSQL schema + temp AUDIT_FILE
    ├── test_accounts.py                  # Auth, hash, expiry, cross-user logout, login race tests
    ├── test_controls.py                  # Snapshot export, erase cascade, audit integrity, race tests
    ├── test_ingestion.py                 # Pairing, switch history, idempotency, batch rollback, body limit
    ├── test_memories.py                  # Repeat windows, last Tuesday, recomputation, recall, NFKC
    ├── test_privacy.py                   # Redaction, Reg A, bystander isolation, DB log verbosity
    └── test_seed.py                      # Seed repeatability and recall sanity test
```

---

## Installation and Setup

### Prerequisites

- **Docker Engine** with **Docker Compose v2** (`docker compose version`).
- Optional (only for host browser test): Python 3.12+, `playwright`, and local Chromium/Google Chrome.
- **No manual PostgreSQL installation or database configuration is required** when running with Docker Compose.

### Clean-Machine Startup

```sh
git clone https://github.com/Prathamesh09-coder/chronis-memory-service.git
cd chronis-memory-service

# Optional: copy .env.example to .env if you want to override port or demo DB password
# cp .env.example .env

# One-command build, DB health wait, Alembic migration, and API startup
docker compose up --build -d --wait
```

On startup:
1. `db` (`postgres:16-alpine`) starts with `log_statement=none`, `log_min_error_statement=panic`, `log_parameter_max_length_on_error=0`, and `log_error_verbosity=terse`. Its health check runs `pg_isready`.
2. `api` waits for `db` to be `healthy`, runs `alembic upgrade head`, resumes any `pending` exports (`lifespan`), and starts Uvicorn on port `8000` with `--no-access-log`.
3. `api` is bound strictly to `127.0.0.1:${CHRONIS_PORT:-8000}:8000`.

### Verification, URLs, and Optional Seed Data

| Task | Command / URL |
|---|---|
| Health check (proves DB connectivity + migrations) | `curl http://127.0.0.1:8000/health` → `{"status":"ok"}` |
| Web client | `http://127.0.0.1:8000` |
| OpenAPI interactive docs | `http://127.0.0.1:8000/docs` (ReDoc: `/redoc`) |
| Check current Alembic revision | `docker compose exec api alembic current` → `c5a109ec43bb (head)` |
| Insert optional repeatable demo data | `docker compose exec api python -m scripts.seed` *(prompts for a demo password of 8–256 chars; creates `alice@example.test` and `bob@example.test` with historical devices)* |
| Full pytest suite against PostgreSQL 16 | `docker compose run --build --rm -T review` |
| Section 5 offline review checks only | `sh scripts/attack.sh` |
| Verify audit table vs receipt file | `docker compose exec api python -m scripts.verify_audit` |
| Optional browser exercise (host Playwright) | `python scripts/check_browser.py` |

*(Seeded devices discard their generated secrets intentionally; register a new device in the UI to send new events.)*

### Environment Variables

| Variable | Default | Purpose |
|---|---|---|
| `POSTGRES_PASSWORD` | `chronis-local-demo-only` (Compose only) | Local PostgreSQL password; override in `.env` for non-demo use |
| `CHRONIS_PORT` | `8000` | Loopback host port mapped to container port `8000` |
| `DATABASE_URL` | Built from `POSTGRES_PASSWORD` (`host=db`) | Direct SQLAlchemy URL (used by `tests/conftest.py` and non-Compose runs) |
| `AUDIT_FILE` | `.state/receipts` (`/audit/receipts` in Compose `api`) | Separate append-only receipt file path |
| `SEED_PASSWORD` | Interactive `getpass` prompt | Non-interactive password override for `scripts/seed.py` |

### Stopping Containers (Safe vs Destructive)

```sh
# Safe shutdown: stops containers, KEEPS database (pgdata) and audit receipts (receipts)
docker compose down

# DESTRUCTIVE shutdown: permanently deletes pgdata and receipts named volumes
docker compose down -v
```

### Troubleshooting

- **Port `8000` already in use:** Set `CHRONIS_PORT=8001` in `.env` or run `CHRONIS_PORT=8001 docker compose up --build -d --wait`.
- **Docker daemon not running:** Start Docker Desktop / `dockerd` before running Compose commands.
- **Changed `POSTGRES_PASSWORD` after first init:** PostgreSQL initializes its password only on an empty `pgdata` volume. Either restore the previous password or run `docker compose down -v` (destroys local demo data) before restarting.
- **`Audit storage unavailable. Retry erasure.` (`503`):** Ensure `/audit` inside `api` is writable by uid `10001` (`chronis`). Your session can retry `DELETE /api/account` while other routes remain fenced with `409`.
- **Browser shows `Device unavailable.`:** Cached device secrets live only in the active tab; refreshing clears them. Re-enter the secret saved during registration or register a new device.

---

## API Documentation

Complete endpoint contracts, headers, Pydantic schemas, synthetic JSON payloads, error codes, and ownership rules are in **[docs/api.md](docs/api.md)**.

| Group | Method & Path | Auth | Success |
|---|---|---|---|
| Health | `GET /health` | None | `200` |
| Auth | `POST /api/signup` | None | `201` |
| Auth | `POST /api/login` | None | `200` |
| Auth | `POST /api/logout` | Bearer (`owner`) | `204` |
| Devices | `GET /api/devices` | Bearer (`guarded`) | `200` |
| Devices | `POST /api/devices` | Bearer (`guarded`) | `201` |
| Switch | `POST /api/devices/{device_id}/switch` | Bearer + `X-Device-Secret` | `200` |
| Events | `POST /api/devices/{device_id}/events` | Bearer + `X-Device-Secret` | `200` |
| Events | `GET /api/events` | Bearer (`guarded`) | `200` |
| Events | `DELETE /api/events/{event_pk}` | Bearer (`guarded`) | `204` |
| Recall | `POST /api/recall` | Bearer (`guarded`) | `200` |
| Exports | `POST /api/exports` | Bearer (`guarded`) | `202` |
| Exports | `GET /api/exports/{job_id}` | Bearer (`guarded`) | `200` |
| Exports | `GET /api/exports/{job_id}/download` | Bearer (`guarded`) | `200` |
| Erasure | `DELETE /api/account` | Bearer (`owner`) | `200` |

---

## Core Algorithms and Business Rules

| Rule | Implemented Behavior | Boundary / Example |
|---|---|---|
| Device-scoped event identity | Unique constraint `uq_device_event (device_id, event_id)` | Same `event_id` on two different devices stores two rows; same device stores one |
| Event ordering & tie-breaking | Sorted by `(captured_at, sequence, device_id, event_id)` ascending in `events_for(uid)` | Late event from 20 days ago appears before newer events; equal timestamps break ties by `sequence`, `device_id`, `event_id` |
| Database-enforced idempotency | `INSERT ... ON CONFLICT (device_id, event_id) DO NOTHING RETURNING id` | Sending `[e1, e1]` yields `{"inserted": 1, "duplicates": 1}` |
| Conflicting duplicate handling | On conflict, compares `(text, captured_at, offset_minutes, sequence)` against stored row | Any difference (including `Z` vs `+05:30` for the same instant) raises `409` |
| Atomic batch processing | Single DB transaction; any error raises before `finish()` commits | `[valid, forbidden_off]`, `[valid, conflict]`, or `[valid, oversized]` stores `0` rows |
| Historical switch validation | Latest report must have `is_on = true`; for each event, latest report with `reported_at <= captured_at` must have `is_on = true` and `captured_at <= clock_timestamp()` | Event captured while ON, uploaded while OFF → `409`; captured while OFF, uploaded after reactivation → `409`; captured while ON, uploaded after reactivation → `200` |
| Event payload limit | `len(text.encode("utf-8")) <= 4096` in Python + DB `CHECK (octet_length(text) BETWEEN 1 AND 4096)` | `"🙂" * 1024` (4096 UTF-8 bytes) → `200`; `"🙂" * 1024 + "a"` (4097 bytes) → `413` |
| HTTP request-size limit | `MaxBodySizeMiddleware` enforces `<= 1,048,576` bytes (1 MiB) before JSON parsing | Oversized `Content-Length` or streamed chunked body → `413`; duplicate/negative/invalid `Content-Length` → `400` |
| Unicode normalization | `unicodedata.normalize("NFKC", text).casefold()`, tokenized with `re.findall(r"\w+", ...)` | `"Café walk."`, `"Cafe\u0301 walk."`, `"CAFÉ WALK!"` normalize identically to `"café walk"` |
| Explicit statement extraction | Sentence split on `(?<=[.!?])\s+` or `[\r\n]+`; matches normalized prefix `"i decided "` or `"i will "` | `"I decided to visit Pune."` → `explicit`; bare `"I decided."` → excluded (no trailing word) |
| Repeat detection (3 days in 30) | `qualifying_days` sorts unique local dates and checks consecutive triples `(a, b, c)` where `(c - a).days < 30` | `(0, 0, 1)` → not qualified; `(0, 1, 29)` → qualified (`29 < 30`); `(0, 1, 30)` → not qualified |
| Memory provenance | `evidence` PK `(memory_id, event_pk)` with `FK events.id ON DELETE CASCADE` | No standalone `memories` table, so an empty memory cannot exist |
| Memory recomputation after delete | Deleting an event writes tombstone, deletes event (cascading `evidence`), calls `rebuild(db, uid)` | Days `(0, 1, 2, 29, 30)` deleting day `2` retains `{0, 1, 29, 30}` (`29-0=29`, `30-1=29`); days `(0, 15, 29)` deleting day `15` removes memory |
| Replay prevention after deletion | `removed_sources` stores `(device_id, HMAC-SHA256(device.secret_digest, event_id))` | Re-uploading a deleted `event_id` on the same device returns `409`; cascades on full device/account erase |
| Relative time resolution | `local_time(event)` shifts UTC instant by `offset_minutes`; regex replaces `yesterday`, `today`, `tomorrow`, `last <weekday>` (catches `OverflowError`) | `"tomorrow"` on `2026-12-20T12:00Z` → `2026-12-21` |
| Honest unsupported answers | Empty `matches` returns `{"answer": "I found no supporting memory.", "citations": []}` | `"What did I decide about Mars?"` → no citations, no invented claim |

### Exact `"last Tuesday"` Behavior

Formula in [app/services/memories.py](app/services/memories.py):

```python
delta = -((day.weekday() - target) % 7 or 7)  # Tuesday has weekday index 1
```

| Event Local Day | Example Local Date | Offset Applied | Resolved `"last Tuesday"` |
|---|---|---:|---|
| Monday (`weekday = 0`) | `2027-01-04` | `-6` days | `2026-12-29` |
| Tuesday (`weekday = 1`) | `2027-01-05` | `-7` days | `2026-12-29` (strictly preceding Tuesday, never same day) |
| Wednesday (`weekday = 2`) | `2027-01-06` | `-1` day | `2027-01-05` |

Timezone example tested in `test_days_and_last_tuesday`: UTC instant `2027-01-05T18:45:00Z` resolves `"last Tuesday"` to **`2027-01-05`** with offset `+05:30` (local date is Wednesday `2027-01-06`), and to **`2026-12-29`** with offset `0` (local date is Tuesday `2027-01-05`).

### Complexity Notes (Justified from Implementation)

- `qualifying_days(D)` for `D` unique local dates: `O(D log D)` time (sort) and `O(D)` space (single sliding-window pass over consecutive triples).
- `rebuild(db, uid)` for `E` live events and `S` extracted sentences: `O(E + S)` memory and `O(S log S)` worst-case time (dominated by sorting unique days per phrase); runs synchronously inside the write transaction.
- `recall(db, uid, question)` for `M` owner memories: `O(M)` scan over `memories(db, uid)` stopping once `5` matches are found.

---

## Engineering Design Decisions (Section 4)

Decisions 1–4 cover the four mandatory Section 4 topics; Decisions 5, 7, 8, and 9 cover the additional Section 3 explanations. Decisions 6, 10, and 11 summarize the remaining implementation mechanisms concisely.

### 1. Event ordering and deduplication
- **Problem:** Events arrive late, out of order, duplicated within batches, or concurrently across retries.
- **Implemented mechanism:** `uq_device_event (device_id, event_id)` with `ON CONFLICT DO NOTHING` under `pg_advisory_xact_lock(uid)`; `events_for` orders by `(captured_at, sequence, device_id, event_id)`.
- **Alternatives considered:** I would consider ordering events by arrival time, checking for duplicates at the application level, enforcing globally unique event IDs, and using a last-write-wins strategy for conflicting payloads.
- **Why rejected:** Arrival-time ordering produces an incorrect timeline when devices operate offline. Application-level duplicate checks alone are vulnerable to race conditions, while globally unique event IDs introduce unnecessary conflicts between independent devices. Last-write-wins could silently modify historical evidence and compromise memory citations.
- **Decisive edge case:** Consider a device capturing an event on Monday but uploading it on Friday, alongside two simultaneous retries of the same batch. The system must preserve the original chronology while storing the event exactly once.
  The implementation orders events using `(captured_at, sequence, device_id, event_id)` for deterministic retrieval. PostgreSQL enforces uniqueness through `(device_id, event_id)`, combined with `ON CONFLICT DO NOTHING`. Identical retries are safely ignored, while conflicting payloads trigger HTTP `409` and roll back the entire batch, preserving data integrity and memory provenance.
- **Trade-offs:** Per-owner advisory lock serializes writes cleanly across devices of one user, though high concurrent throughput across many devices of one owner would queue.
- **Source & test:** [app/routers/devices.py](app/routers/devices.py), [app/services/memories.py](app/services/memories.py); `test_scope_late_and_conflict`, `test_simultaneous_batches`, `test_equal_timestamps_ordered_deterministically`.

### 2. Memory validity after source erasure
- **Problem:** Erasing a supporting event must never leave an orphaned memory or stale citation, and replaying the deleted batch must not resurrect it.
- **Implemented mechanism:** No `memories` table; `evidence` rows FK `events.id ON DELETE CASCADE`. `remove_event` records an HMAC tombstone in `removed_sources`, deletes the event, and calls `rebuild(db, uid)`.
- **Alternatives considered:** I would consider deleting every memory associated with an erased event, removing only the corresponding source link, or maintaining a counter of remaining supporting events.
- **Why rejected:** Deleting the entire memory could remove information that still has sufficient supporting evidence. Removing only the source link could leave an invalid memory accessible. A simple counter also fails to account for distinct capture dates and the 30-day qualification window.
- **Decisive edge case:** Consider a repeated phrase captured on January 1, 2, 30 and 31. If January 2 is erased, three distinct dates remain, but they no longer fit within a single 30-day calendar window. A counter-based approach would incorrectly retain the memory.
  The implementation combines three mechanisms: `ON DELETE CASCADE` automatically removes evidence linked to deleted events; `rebuild()` recomputes the owner's memories from surviving events, ensuring every memory still satisfies its qualification rules; and `removed_sources` HMAC fingerprints prevent replayed requests from restoring deleted events under the same device and event ID without retaining their original content. This approach prioritizes correctness, privacy and traceability, accepting the additional computational cost of rebuilding memories.
- **Trade-offs:** Full per-owner recomputation guarantees exact consistency at the cost of `O(E)` work per event write/delete.
- **Source & test:** [app/models/\_\_init\_\_.py](app/models/__init__.py), [app/routers/devices.py](app/routers/devices.py), [app/services/memories.py](app/services/memories.py); `test_recompute_after_source_removal`, `test_replay_cannot_restore_erased_source`, `test_nfkc_repeats_and_middle_day_requalification`.

### 3. Cross-user isolation and bystander privacy
- **Problem:** Two users can mention the same person or place (e.g., `"Sam"`, `"Pune"`) without leaking existence, attributes, or timing across accounts.
- **Implemented mechanism:** No global `entities` table exists; all mentions remain literal text in owner-scoped tables joined via `Device.user_id == uid`.
- **Alternatives considered:** I would consider maintaining a global entity table, creating shared identity graphs across users, or extracting structured profiles of people mentioned in conversations.
- **Why rejected:** A global entity table introduces unnecessary privacy risks through shared identifiers, reference counts and entity relationships. Even with access controls, metadata could reveal another user's activity. Creating structured bystander profiles would also conflict with Chronis's privacy commitments.
- **Decisive edge case:** Suppose Alice and Bob independently mention a person named Rahul. A shared entity model could incorrectly assume they are referring to the same individual. Additionally, changes in reference counts could reveal that someone else mentioned Rahul, exposing information across accounts.
  The implementation keeps mentions literal within owner-scoped events and evidence. Every recall query, citation and export is restricted to the authenticated owner's data through server-side ownership checks. This ensures that deleting Alice's data does not affect Bob's memories, and avoids constructing persistent identity profiles of bystanders.
- **Trade-offs:** Reduced semantic entity resolution, which is acceptable because Chronis prioritizes personal memory retrieval, privacy and data isolation.
- **Source & test:** [app/models/\_\_init\_\_.py](app/models/__init__.py), [app/services/memories.py](app/services/memories.py); `test_bystander_mentions_remain_literal_and_private`, `test_shared_word_response_comparison`.

### 4. Concurrent ingestion and erasure
- **Problem:** An in-flight ingestion batch that started before account erasure must not commit data after erasure begins or leave rows behind.
- **Implemented mechanism:** `announce()` commits `users.erasing = true` separately before waiting on `pg_advisory_xact_lock(uid)`; `finish()` flushes writes and executes `SELECT erasing FROM users WHERE id = :uid FOR SHARE` before committing.
- **Alternatives considered:** I would consider direct database deletion, application-level Python locks, PostgreSQL advisory locks alone, and asynchronous background deletion.
- **Why rejected:** Direct deletion introduces race conditions with ongoing ingestion requests. Python locks cannot coordinate across multiple workers or containers. Advisory locks alone serialize operations but allow an already-running ingestion request to complete successfully before erasure. Background deletion introduces a window during which the system could continue accepting events.
- **Decisive edge case:** Suppose a device submits a batch of events and successfully passes authentication. Before the transaction commits, the owner initiates permanent erasure. Simply deleting the records afterward would still allow the ingestion request to report success.
  The implementation combines three mechanisms: a pre-committed `erasing=True` flag publishes the owner's erasure intent independently of ongoing ingestion; `pg_advisory_xact_lock` serializes conflicting operations for the same owner across workers; and a pre-commit `FOR SHARE` check revalidates account availability before committing. If erasure has already been announced, ingestion returns HTTP `409` and rolls back the batch.
- **Trade-offs:** Reduced concurrency for individual owners in exchange for stronger consistency and privacy guarantees.
- **Source & test:** [app/services/access.py](app/services/access.py), [app/routers/controls.py](app/routers/controls.py); `test_erase_refuses_overlapping_ingest`.

### 5. Opaque tokens versus JWT
- **Problem:** Need token-based authentication with expiration and immediate revocation on logout and account erasure.
- **Implemented mechanism:** 256-bit `secrets.token_urlsafe(32)` opaque token; SHA-256 digest stored in `logins` with 12-hour `expires_at` checked against `clock_timestamp()`.
- **Alternatives considered:** I considered stateless signed JWTs and storing raw opaque tokens directly in PostgreSQL.
- **Why rejected:** Stateless JWTs remain valid until expiration unless additional revocation mechanisms are introduced. This complicates immediate session invalidation during logout and account erasure. Storing raw tokens would also expose active sessions if the database were compromised.
- **Chosen approach and trade-off:** I chose cryptographically random, 256-bit opaque bearer tokens with SHA-256 digests stored in PostgreSQL. This allows immediate revocation for subsequent requests without storing reusable credentials in the database. The 12-hour expiry balances session convenience with limiting the exposure window of a stolen token. The trade-off is an additional database lookup for every authenticated request. Given Chronis's privacy requirements and existing database dependency, I consider this an acceptable cost for centralized session management and reliable revocation.
- **Source & test:** [app/services/access.py](app/services/access.py), [app/routers/accounts.py](app/routers/accounts.py); `test_login_logout_and_hash`, `test_expired_token_and_cross_user_logout`.

### 6. Device authentication
- **Problem:** Bind device capture/switch actions strictly to the owning account and a registered device credential.
- **Implemented mechanism:** `paired()` requires both valid owner bearer token (`guarded`) and `X-Device-Secret` matched against `secret_digest` via `secrets.compare_digest`; returns `404` on any failure.
- **Trade-offs:** Strong defense against stolen device secret alone; an unattended hardware wearable would need a separate device-only auth flow or long-lived grant.
- **Source & test:** [app/services/access.py](app/services/access.py), [app/routers/devices.py](app/routers/devices.py); `test_owner_and_pairing`.

### 7. Payload-size selection
- **Problem:** Reject oversized event payloads and oversized HTTP bodies safely before DB errors or memory exhaustion.
- **Implemented mechanism:** `4096` UTF-8 bytes per event (`store_batch` + DB `CHECK`) and `1 MiB` (`1,048,576` bytes) pre-parse HTTP limit (`MaxBodySizeMiddleware`).
- **Alternatives considered:** I considered character-based limits, relying exclusively on database constraints, and allowing significantly larger event payloads without restricting the overall HTTP request size.
- **Why rejected:** Character-based limits are unreliable because UTF-8 characters can occupy multiple bytes. Database-only validation occurs too late, after the application has already received and parsed the request. An oversized request could therefore consume unnecessary memory before rejection.
- **Chosen approach and trade-off:** I chose a limit of 4096 UTF-8 bytes per event because Chronis is designed to capture short textual observations and statements. This provides a predictable storage boundary while accommodating multilingual content. I also introduced a 1 MiB HTTP request limit before JSON parsing. A batch of 100 maximum-sized events contains approximately 400 KiB of raw transcript data, leaving sufficient room for typical metadata and JSON overhead. Both limits return HTTP `413` when exceeded, with an additional database constraint protecting data integrity. The trade-off is that unusually long transcripts or heavily escaped batches may require splitting into smaller requests.
- **Source & test:** [app/main.py](app/main.py), [app/routers/devices.py](app/routers/devices.py); `test_size_dates_and_private_fields`, `test_request_body_size_limit`.

### 8. Conflict handling
- **Problem:** Same `event_id` submitted with modified payload (or same `report_id` with flipped `is_on`).
- **Implemented mechanism:** Rejects entire batch/request with `409` and rolls back; compares `(text, captured_at, offset_minutes, sequence)`.
- **Alternatives considered:** I considered silently ignoring conflicting payloads, overwriting existing events using a last-write-wins strategy, and storing multiple versions of the same event.
- **Why rejected:** Silently ignoring conflicting data could conceal device errors or data corruption. Overwriting existing events could invalidate previously generated memories and citations, while storing multiple versions would violate event uniqueness and introduce ambiguity.
- **Chosen approach and trade-off:** I chose to return HTTP `409 Conflict` whenever an existing `(device_id, event_id)` pair arrives with different text, capture time, timezone offset or sequence number. Exact matches are treated as idempotent retries. The entire batch is rolled back to guarantee atomicity, preventing partial ingestion and allowing the device to correct and resubmit the batch consistently. Even a different timezone offset matters because it can change the event's local calendar date and affect memory qualification. The same principle applies to switch reports with conflicting `report_id` values. The trade-off is that one conflicting event can reject an otherwise valid batch, which I accept to preserve data integrity and reliable memory provenance.
- **Source & test:** [app/routers/devices.py](app/routers/devices.py); `test_scope_late_and_conflict`, `test_same_batch_conflict_and_oversized_rollback`, `test_offset_conflict_and_switch_report_conflict`.

### 9. Time-zone interpretation
- **Problem:** Resolve `"yesterday"`, `"today"`, `"tomorrow"`, and `"last Tuesday"` against the speaker's local capture date, not server UTC.
- **Implemented mechanism:** Stores `captured_at` (`timestamptz`) and `offset_minutes` (`int`); resolves regex tokens using `local_time(event).date()`.
- **Author rule & rationale:** I define "last Tuesday" as the most recent Tuesday strictly preceding the event's local date, meaning an event captured on Tuesday refers to the Tuesday seven days earlier. I use the event's stored `offset_minutes` to preserve the original local calendar date, ensuring consistent time resolution regardless of server location or delayed uploads.
- **Trade-offs:** Exact local offset preserved without requiring an IANA timezone DB on device; DST transitions are frozen at capture time via fixed offset.
- **Source & test:** [app/services/memories.py](app/services/memories.py); `test_days_and_last_tuesday`.

### 10. Export snapshot consistency
- **Problem:** Events arriving after export starts (including backdated late events) must not enter the export; foreign data must never appear.
- **Implemented mechanism:** `start_export` runs under `lock_owner`, filters `captured_at <= start`, freezes `snapshot` JSONB in `exports`, then `materialize` renders bytes asynchronously (`FOR UPDATE`) and clears `snapshot = None`.
- **Trade-offs:** Simple, crash-resumable (`resume_pending`), no broker required; stores snapshot inside PostgreSQL briefly until materialized.
- **Source & test:** [app/routers/controls.py](app/routers/controls.py); `test_snapshot_ignores_late_arrival_and_foreign_data`, `test_export_empty_account_clean`.

### 11. Audit integrity
- **Problem:** Keep a counts-only record of every erasure with zero deleted content and detect tampering.
- **Implemented mechanism:** `erase_audit` has only `(user_id, erased_at, counts)`, trigger `immutable_audit` blocks `UPDATE`/`DELETE`/`TRUNCATE`, and `witness()` appends each row's SHA-256 digest to a separate volume (`/audit/receipts`) checked by `scripts/verify_audit.py`.
- **Trade-offs:** Detects DB-only or file-only tampering; cannot detect compromise of both PostgreSQL and `/audit` together, and `witness()` fsyncs before `db.commit()`.
- **Source & test:** [app/services/audit.py](app/services/audit.py), [migrations/versions/9c31a7871fa2_protect_audit.py](migrations/versions/9c31a7871fa2_protect_audit.py); `test_erase_and_integrity`, `test_one_receipt_per_erasure`.

---

## Concurrency and Data Consistency

### Simultaneous Identical Batches

```mermaid
sequenceDiagram
    participant C1 as Request 1
    participant C2 as Request 2
    participant PG as PostgreSQL (advisory lock)
    C1->>PG: guarded() -> pg_advisory_xact_lock(uid) [acquired]
    C2->>PG: guarded() -> pg_advisory_xact_lock(uid) [waits]
    C1->>PG: INSERT 5 events ON CONFLICT DO NOTHING -> inserted=5
    C1->>PG: rebuild() + finish() + COMMIT [releases lock]
    C2->>PG: lock acquired -> INSERT 5 events ON CONFLICT DO NOTHING -> inserted=0
    C2->>PG: verify payloads identical -> duplicates=5 + COMMIT
```

### Ingestion Overlapping Account Erasure

```mermaid
sequenceDiagram
    participant Ing as POST /devices/{id}/events
    participant Er as DELETE /account
    participant PG as PostgreSQL
    Ing->>PG: guarded(): acquire lock_owner(uid), read erasing=false
    Er->>PG: announce(): UPDATE users SET erasing=true; COMMIT
    Er->>PG: lock_owner(uid) [waits for Ing]
    Ing->>PG: INSERT event (uncommitted)
    Ing->>PG: finish(): SELECT erasing FROM users FOR SHARE -> sees true
    Ing-->>Ing: Raise 409; transaction rolled back [releases lock]
    Er->>PG: lock acquired -> count=0 -> DELETE users (CASCADE)
    Er->>PG: audit.record() + COMMIT -> 200
```

### Export Running While Late Event Arrives

```mermaid
sequenceDiagram
    participant U as Owner
    participant API as FastAPI
    participant BG as BackgroundTask materialize()
    participant PG as PostgreSQL
    U->>API: POST /api/exports
    API->>PG: lock_owner + freeze events/memories <= start into exports.snapshot
    API-->>U: 202 {status: "pending"}
    U->>API: POST /devices/{id}/events (late event with captured_at < start)
    API->>PG: lock_owner + INSERT late event + COMMIT -> 200
    BG->>PG: SELECT exports WHERE status='pending' FOR UPDATE
    BG->>PG: serialize frozen snapshot (excludes late event) -> status='ready', snapshot=NULL
    U->>API: GET /api/exports/{id}/download -> 200 (only pre-export rows)
```

### Memory Recalculation After Source Removal

```mermaid
sequenceDiagram
    participant U as Owner
    participant API as FastAPI
    participant PG as PostgreSQL
    U->>API: DELETE /api/events/{event_pk}
    API->>PG: guarded() -> load owned event
    API->>PG: INSERT removed_sources(device_id, HMAC(secret_digest, event_id))
    API->>PG: DELETE event (cascades referencing evidence rows)
    API->>PG: rebuild(db, uid) (recomputes 3-days-in-30 repeat windows)
    API->>PG: available(final=True) FOR SHARE + audit.record() + COMMIT -> 204
```

### Consistency Mechanisms & Exact Guarantees

| Mechanism | Where Used | Guarantee | Limitation |
|---|---|---|---|
| `pg_advisory_xact_lock` (63-bit masked UUID) | `access.py` (`lock_owner`), `controls.py` (`erase`), `accounts.py` (`login`) | Serializes writes/erasure/export per owner within a single Postgres cluster | Hash truncation to 63 bits has negligible (~`2^-63`) benign lock-sharing collision risk |
| Pre-committed `users.erasing = true` + `FOR SHARE` | `controls.py` (`announce`), `access.py` (`available`, `finish`) | Blocks both new and in-flight requests once erasure announces | Leaves account fenced on audit I/O `503` until erasure retries |
| `ON DELETE CASCADE` + `evidence` PK | `models/__init__.py` | Zero orphaned memories/devices/sessions/exports on delete | Full-owner `rebuild()` scales linearly with event count |
| `SELECT ... FOR UPDATE` on `exports` | `controls.py` (`materialize`) | Prevents duplicate serialization across restarts/workers and coordinates with erase | Single-process `BackgroundTasks` (no external queue) |
| Transaction rollback on any batch error | `devices.py` (`store_batch`) + `get_db()` | All-or-nothing batch atomicity | None within Postgres |
| `os.open(O_APPEND)` + `os.fsync` | `audit.py` (`witness`) | Receipt flushed to separate volume before `record()` returns | Not two-phase-commit with `db.commit()` (see [Known Limitations](#known-limitations)) |

---

## Security and Privacy Review (Section 5)

All checks ran strictly against local disposable PostgreSQL schemas and synthetic data. No external or live systems were tested. Detailed index: [EVIDENCE.md](EVIDENCE.md).

| ID | Area | Local Synthetic Scenario | Expected | Actual | Implementation | Regression Test | Status |
|---|---|---|---|---|---|---|---|
| S1 | 1. Cross-user access | Submit event/switch under foreign `device_id`; read/delete foreign event/export; supply `user_id` body field; cross-user logout | `404` on foreign IDs, `422` on extra field, Alice token unaffected by Bob logout | Matched expected | `access.py`, `devices.py`, `controls.py`, `schemas/__init__.py` | `test_owner_and_pairing`, `test_expired_token_and_cross_user_logout`, `test_snapshot_ignores_late_arrival_and_foreign_data` | VERIFIED |
| S2 | 2. Request replay | Replay deleted `event_id`; replay switch `report_id` (same & opposite); ingest on off/erased device | Deleted `event_id`: `409`; same switch replay: no-op; opposite switch: `409`; off: `409`; erased: `401` | Before fix: deleted `event_id` returned `200` (Reg B). After: `409` | `devices.py`, `Removed`, `access.py` | `test_replay_cannot_restore_erased_source`, `test_switch_history_and_replay`, `test_offset_conflict_and_switch_report_conflict`, `test_erase_and_integrity` | VERIFIED |
| S3 | 3. Invalid/oversized input | 4096/4097 UTF-8 bytes, invalid dates, missing fields, NUL, lone surrogate, invalid JSON, >1 MiB body & streaming chunks, duplicate `Content-Length` | 4096: `200`; 4097: `413`; >1 MiB: `413` pre-parse; malformed: `422`/`400`; stored count unchanged | Before fix: 15 MiB body parsed into RAM before `413`. After: rejected pre-parse | `schemas/__init__.py`, `main.py` (`MaxBodySizeMiddleware`), `devices.py` | `test_size_dates_and_private_fields`, `test_request_body_size_limit`, `test_same_batch_conflict_and_oversized_rollback` | VERIFIED |
| S4 | 4. Sensitive data exposure | Short password + unknown field on signup; invalid/conflict events; DB `CHECK` constraint violation; login on `erasing=True` | No password, token, device secret, transcript, or DB row `DETAIL` in HTTP or logs; uniform login `401` | Before fixes: 422 echoed password (Reg A); PG `CHECK` logged `DETAIL: Failing row contains (...)`; login returned `"Account unavailable."`. After: all suppressed/unified | `main.py`, `docker-compose.yml` (`log_error_verbosity=terse`), `database.py`, `accounts.py` | `test_invalid_request_does_not_echo_secrets`, `test_tokens_secrets_and_transcripts_stay_out_of_errors_and_logs`, `test_db_error_details_suppressed_in_pg_and_http`, `test_login_erasing_message_and_concurrent_delete` | VERIFIED |
| S5 | 5. Audit record integrity | Attempt `UPDATE`/`DELETE`/`TRUNCATE` on `erase_audit`; simulate trigger bypass and check `audit.verify(db)` | Normal SQL raises `'The audit is append only'`; bypassed mutations fail `verify()` | Matched expected | `audit.py`, `migrations/versions/9c31a7871fa2_protect_audit.py` | `test_erase_and_integrity`, `test_one_receipt_per_erasure` | VERIFIED |
| S6 | 6. Race conditions | Two simultaneous identical 5-event batches; erase overlapping ingest before/after insert; login overlapping user delete | Insert counts `[0, 5]`; both erase interleavings refuse ingest with `409`; concurrent delete during login returns `401` | Matched expected (10/10 concurrency runs) | `access.py`, `controls.py`, `accounts.py` | `test_simultaneous_batches`, `test_erase_refuses_overlapping_ingest`, `test_login_erasing_message_and_concurrent_delete` | VERIFIED |

### Verified Before-and-After Historical Regressions

Both regressions were independently replayed from detached Git worktrees against PostgreSQL 16.16:

| Regression | Issue | Failing Commit | Observed Before | Passing Commit | Observed After |
|---|---|---|---|---|---|
| **A** | Default FastAPI 422 echoed submitted password (`"pw-Q19"`) and unknown field (`"unknown-field-M313"`) | `80f62ed` | `FAILED` (`test_invalid_request_does_not_echo_secrets`) | `199d42b` | `PASSED` (fixed 422 message) |
| **B** | Replaying a deleted event's batch restored it as a live source and memory | `c1afd20` | `FAILED` (`assert 200 == 409` in `test_replay_cannot_restore_erased_source`) | `8b17aa5` | `PASSED` (`409`, `removed_sources` HMAC tombstone) |

### Recent Hardening Commits (`6972e16` – `2a48f83`)

- **`6972e16`:** Added `-c log_error_verbosity=terse` to PostgreSQL in [docker-compose.yml](docker-compose.yml) (eliminated `DETAIL: Failing row contains (...)` in DB logs) and `MaxBodySizeMiddleware` (1 MiB pre-parse body cap) in [app/main.py](app/main.py).
- **`2c28797`:** Unified `login()` 401 message, acquired `lock_owner` after Argon2 verification, switched expiry check to `clock_timestamp()`, fixed combined decision+plan recall, added exact ISO date matching, and added `"make"`/`"made"` stopwords.
- **`d453057`:** Added device-secret copy button, `Resolved:` date display on citations, UTF-8 over-limit visual/ARIA state, `datetime-local` validation guard, `?expired=1` session-expiry message, and per-event `Remove` `aria-label`.
- **`2a48f83`:** Added 12 regression tests covering the findings above.

### Personal Investigation Narrative (Section 5 & Section 8)

The last security issue addressed during the audit was a race condition between login and account erasure. What stood out was that successful password verification could still lead to a database error if the account was deleted before session creation. The fix introduced an owner-level lock and a second account availability check after password verification. With another day, I would test this behavior across multiple concurrent application workers to verify that erased accounts cannot receive new sessions, even under heavy concurrent traffic.

---

## Testing and Verification

> Counts are reported per suite and **not summed**, because `scripts/attack.sh` runs the `-m review` subset of the full pytest suite.

| Check | Command | Label | Result |
|---|---|---|---|
| Clean Docker startup | `docker compose up --build -d --wait` (fresh clone) | Previously reported (`2a48f83`, same code) | Exit `0` (`db` Healthy 3.2s, `api` Healthy 8.2s, migration `c5a109ec43bb`) |
| Full pytest suite (unit, integration, DB constraints, auth, ownership, concurrency, privacy, seed) | `docker compose run --build --rm -T review python -m pytest -v -p no:cacheprovider` | Previously reported (`2a48f83`) | **32 passed, 0 failed, 0 skipped**, 1 upstream warning (`StarletteDeprecationWarning`), 1.75s |
| Section 5 review suite (`-m review`) | `sh scripts/attack.sh` | Previously reported (`2a48f83`) | **28 passed, 4 deselected, 0 failed, 0 skipped**, 1 upstream warning, 1.61s |
| Concurrency repeat loop (`test_simultaneous_batches`, `test_erase_refuses_overlapping_ingest[True/False]`) | 10 consecutive runs inside `review` | Previously reported (`2a48f83`) | **10/10 runs passed** (30/30 test executions, 0.20–0.27s/run) |
| Live DB log check (`CHECK` violation) | `docker compose logs db` | Previously reported (`2a48f83`) | Zero `DETAIL:` lines; zero `PRIVATE-DB-LOG-MARKER` occurrences |
| Live audit receipt verification | `docker compose exec api python -m scripts.verify_audit` | Freshly verified (after screenshot capture) | Matched (`3` receipts = `3` rows in `erase_audit`; `users = 0`) |
| Desktop & mobile Playwright E2E | `scripts/check_browser.py` + extended capture (`1365×840`, `390×844`) | Freshly run (screenshot capture at `2a48f83`) / Previously reported (`check_browser.py`) | Passed; 0 `pageerror`s; 0 horizontal overflow on mobile; 3 expected console HTTP errors from intentional `401`/`409` negative checks |

*(The 4 tests deselected by `-m review` are `test_days_and_last_tuesday`, `test_recompute_after_source_removal`, `test_nfkc_repeats_and_middle_day_requalification`, and `test_seed_is_repeatable`.)*

---

## Requirement-to-Test Traceability Matrix

See **[docs/traceability.md](docs/traceability.md)** for every individual bullet in Section 3 (23 bullets) plus Sections 1, 4, 5, 6, 7, and 8 mapped with relative GitHub links.

---

## Frontend Demonstration

Real screenshots captured via headless Chromium (Playwright `1.66.1`) against the running local Docker stack with synthetic accounts. All secrets are masked.

| Login & Signup (Desktop) | Register Device Modal |
|---|---|
| ![Login and signup page](docs/screenshots/01-auth-login.png) | ![Register device modal](docs/screenshots/02-device-register.png) |

| One-Time Secret Masked + Copy Control | Capture Switch On, Event Form & History |
|---|---|
| ![Device secret masked with Copied status](docs/screenshots/03-device-secret-masked.png) | ![Capture switch on and event history](docs/screenshots/04-capture-switch-and-batch.png) |

| Switch History Modal | Recall, Citations & Resolved Date |
|---|---|
| ![Timestamped switch history modal](docs/screenshots/05-switch-history.png) | ![Recall answer and source citation](docs/screenshots/06-recall-citations.png) |

| Export Snapshot Controls | Account Erasure Confirmation |
|---|---|
| ![Data controls export ready](docs/screenshots/07-export-controls.png) | ![Erase confirmation modal](docs/screenshots/08-erase-confirm.png) |

| Mobile Capture (`390×844`) | Mobile Recall (`390×844`) |
|---|---|
| ![Mobile capture view](docs/screenshots/09-mobile-capture.png) | ![Mobile recall view](docs/screenshots/10-mobile-recall.png) |

---

## Known Limitations

This implementation is an assignment/local-evaluation system and is **not claimed to be production-ready**.

| Limitation | Practical Impact | Proposed Future Improvement |
|---|---|---|
| Deterministic lexical recall (`STOP` list + prefix match) | Misses paraphrases, contractions (`"I'll"`), abbreviations (`"Dr."` splits sentence), verbs not in `STOP` (e.g., `"happened"`), and silently caps results at `5` | Add stemming/synonym expansion, smarter sentence segmentation, and return `truncated: true` or pagination |
| Synchronous full-owner `rebuild()` | Every event insert/delete deletes and recomputes all `evidence` rows for that user (`O(E)`) | Incremental per-phrase recomputation keyed by normalized phrase hash |
| Device-clock trust assumptions | `captured_at` and `offset_minutes` come from the device (only future times `> clock_timestamp()` are rejected); `switch_reports` uses server clock (network lag can misclassify boundary captures) | Document clock-skew tolerance and consider signed monotonic device counters |
| Audit DB-vs-filesystem dual-write gap | `witness()` fsyncs `/audit/receipts` **before** `db.commit()`; a crash between them leaves an extra file digest with no DB row | Outbox table or external append-only log sink with idempotent receipt IDs |
| Audit integrity threat model | Independent SHA-256 digests detect tampering of **either** Postgres or `/audit`, not simultaneous root compromise of both; no hash chain or signing | Hash-chain receipts (`prev_hash`) and sign/ship digests to an external WORM store |
| Single-process export materialization & missing list route | `BackgroundTasks` runs inside the API process; reloading the browser forgets the export `job_id` (no `GET /api/exports`) | Dedicated worker queue plus `GET /api/exports` owner listing endpoint |
| Unpruned expired sessions & missing minor DB `CHECK`s | Expired rows remain in `logins`; `exports.status`, `evidence.kind`, `events.sequence >= 0`, `events.offset_minutes` rely on app validation rather than DB `CHECK`s | Scheduled cleanup job and Alembic migration adding the missing `CHECK` constraints |
| Worst-case JSON-escaped batch > 1 MiB | 100 events filled solely with `\u0001`-style escaped bytes exceed the 1 MiB HTTP cap even though each is ≤ 4096 UTF-8 bytes | Reject raw control characters early or document per-request limit clearly |
| `os.write` single-call assumption in `audit.py` | Assumes all 65 bytes write in one syscall (unlikely to split on local FS, still non-looping) | Loop until all bytes are written before `os.fsync` |
| Auth card minor visual overlap | On desktop login, `"Capture on your terms"` slightly overlaps the decorative canvas wave | Add subtle bottom-gradient or offset wave height |
| `StarletteDeprecationWarning` in tests | Upstream warning about `httpx` with `starlette.testclient` | Track FastAPI/Starlette guidance for `httpx2` when stable |

---

## Video Demonstration

- **Google Drive (shareable link, anyone with link can view):** [Chronis-Docker-Demo.mp4](https://drive.google.com/file/d/193AeQlD392_OdNefFwxKVpGaZvuRY8pj/view?usp=drivesdk)
- **Repository copy:** [docs/demo/Chronis-Docker-Demo.mp4](docs/demo/Chronis-Docker-Demo.mp4) (`3m 31s`, `21.7 MiB`, well within the 10-minute assignment limit)
- **Covers:** Clean Docker Compose startup and `/health`, synthetic signup and device registration (secret masked), batch capture, capture-off refusal, recall with resolved date and source citations, Regression B before (`c1afd20`) and after (`8b17aa5`), full pytest suite (`32 passed`), export snapshot download, account erasure (`401` post-erase + `erase_audit` count `1`), and three known limitations.
- *(Uses synthetic data only; device secret is masked; narration is AI-generated as labeled on the title card.)*

---

## Sources and Acknowledgements

### Permitted Chronis Public Pages
- https://chronis.in/
- https://chronis.in/how-it-works
- https://chronis.in/ethics
- https://chronis.in/locket

### Official Tooling Documentation
- FastAPI: https://fastapi.tiangolo.com/
- Starlette: https://www.starlette.io/
- Pydantic v2: https://docs.pydantic.dev/
- SQLAlchemy 2.0: https://docs.sqlalchemy.org/
- Alembic: https://alembic.sqlalchemy.org/
- psycopg 3: https://www.psycopg.org/psycopg3/docs/
- PostgreSQL 16: https://www.postgresql.org/docs/16/
- argon2-cffi: https://argon2-cffi.readthedocs.io/
- pytest: https://docs.pytest.org/
- Playwright for Python: https://playwright.dev/python/

### Contribution and AI-Assistance Disclosure (Section 8)

Git history truthfully preserves **18 initial commits** authored by `Codex <codex@openai.com>` and **4 hardening/test/frontend commits** authored by `Prathamesh Nawale <prathameshnawale19@gmail.com>`.

I used Codex to generate the initial implementation, comprising 18 commits covering the backend, database, web client, Docker configuration and automated tests. Four subsequent commits under my name incorporated security hardening, authentication and recall improvements, UI refinements and additional regression tests with Antigravity assistance. I selected the technology stack, identified edge cases and directed the review process, while ChatGPT assisted with technical explanations and drafted the design decisions, security review narrative and this disclosure. I am continuing to review the implementation independently to ensure I can explain and defend every submitted component.
