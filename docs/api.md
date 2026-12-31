# API Reference

Complete HTTP API reference derived from [app/main.py](../app/main.py), [app/schemas/\_\_init\_\_.py](../app/schemas/__init__.py), [app/routers/accounts.py](../app/routers/accounts.py), [app/routers/devices.py](../app/routers/devices.py), [app/routers/controls.py](../app/routers/controls.py), and the live OpenAPI schema (`GET /openapi.json`).

All JSON examples use **synthetic data only**.

## Global Conventions

- **Base URL (local Docker Compose):** `http://127.0.0.1:8000`
- **Interactive OpenAPI docs:** `http://127.0.0.1:8000/docs` (ReDoc: `/redoc`, schema: `/openapi.json`)
- **Static client routes:** `GET /` serves `app/static/index.html` with `Content-Security-Policy: default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'`. Static assets are mounted at `/assets`.
- **Global response headers (`privacy_headers` and `MaxBodySizeMiddleware`):**
  - `Cache-Control: no-store`
  - `X-Content-Type-Options: nosniff`
  - `Referrer-Policy: no-referrer`
- **Global request body limit (`MaxBodySizeMiddleware`):**
  - Max `1,048,576` bytes (1 MiB) before FastAPI parses JSON.
  - Duplicate, negative, or non-integer `Content-Length` → `400 {"detail": "Invalid Content-Length header."}`.
  - Declared or streamed body `> 1,048,576` bytes → `413 {"detail": "Request body exceeds the 1 MiB limit."}`.
- **Global validation rules (`Input` base model in [app/schemas/\_\_init\_\_.py](../app/schemas/__init__.py)):**
  - `extra="forbid"` (unknown fields rejected with `422`).
  - `allow_inf_nan=False`.
  - All string inputs reject NUL (`\x00`), whitespace-only strings, and lone UTF-16 surrogates (`U+D800`–`U+DFFF`).
  - `RequestValidationError` always returns a fixed body with **no echoed input or field path**:
    ```json
    {"detail": "Invalid request. Check fields, lengths and timestamps with offsets."}
    ```
- **Global database error response (`database_error`):**
  - `SQLAlchemyError` returns `503 {"detail": "Storage temporarily unavailable."}`.
- **Auth dependencies ([app/services/access.py](../app/services/access.py)):**
  - `owner`: requires valid `Authorization: Bearer <token>` matching a non-expired row in `logins` (`expires_at > clock_timestamp()`). Missing/invalid/expired → `401 {"detail": "Sign in again."}`.
  - `guarded`: runs `owner`, acquires transaction-scoped `pg_advisory_xact_lock` on `uid.int & ((1 << 63) - 1)`, and checks `users.erasing is False`. Otherwise → `409 {"detail": "Account erased or erasure in progress."}`.
  - `paired`: runs `guarded`, looks up `devices` by `(device_id, user_id)`, and checks `X-Device-Secret` digest via `secrets.compare_digest`. Missing/wrong owner/wrong secret → `404 {"detail": "Device unavailable."}`.

---

## Health Checks

### `GET /health`

- **Purpose:** Verify API process health and PostgreSQL connectivity (`SELECT id FROM users LIMIT 1`).
- **Auth:** None.
- **Required headers:** None.
- **Request schema:** None.
- **Success (`200 OK`):**
  ```json
  {"status": "ok"}
  ```
- **Errors:** `503` if PostgreSQL is unreachable or schema is unavailable (`{"detail": "Storage temporarily unavailable."}`).
- **Ownership enforcement:** Not applicable (returns no user data).

---

## Authentication

### `POST /api/signup`

- **Purpose:** Create a new owner account with an Argon2id password hash and issue a 12-hour opaque session token.
- **Auth:** None.
- **Required headers:** `Content-Type: application/json`.
- **Request schema (`Account`):**
  - `email` (`string`, required, 3–254 chars, matches `^[^\s@]+@[^\s@]+\.[^\s@]+$`, lowercased; post-lowercasing length `<= 254`).
  - `password` (`SecretStr`, required, 8–256 chars; non-blank, no NUL/surrogates).
- **Example request:**
  ```json
  {
    "email": "alice@example.test",
    "password": "example-synthetic-password"
  }
  ```
- **Success (`201 Created`):**
  ```json
  {
    "token": "<opaque-urlsafe-32-byte-token>",
    "email": "alice@example.test",
    "user_id": "11111111-1111-4111-8111-111111111111"
  }
  ```
- **Errors:**
  - `409 {"detail": "Could not create this account."}` (duplicate lowercased email via `ON CONFLICT DO NOTHING`).
  - `413` (body > 1 MiB).
  - `422` (fixed validation message; never echoes password or unknown keys).
  - `503` (storage unavailable).
- **Ownership enforcement:** Assigns a fresh server-generated UUID `user_id`; client-supplied IDs are rejected by `extra="forbid"`.

### `POST /api/login`

- **Purpose:** Authenticate an existing account and issue a new 12-hour opaque session token.
- **Auth:** None.
- **Required headers:** `Content-Type: application/json`.
- **Request schema (`Account`):** Same as `POST /api/signup`.
- **Example request:**
  ```json
  {
    "email": "alice@example.test",
    "password": "example-synthetic-password"
  }
  ```
- **Success (`200 OK`):**
  ```json
  {
    "token": "<opaque-urlsafe-32-byte-token>",
    "email": "alice@example.test",
    "user_id": "11111111-1111-4111-8111-111111111111"
  }
  ```
- **Errors:**
  - `401 {"detail": "Incorrect email or password."}` (unified response for unknown email, wrong password, `erasing=True`, or account deleted concurrently during Argon2 verification).
  - `409 {"detail": "Account erased or erasure in progress."}` (if `finish()` sees erasure start right after lock check).
  - `413` / `422` / `503`.
- **Validation & concurrency:** Verifies against a dummy Argon2 hash when email is unknown. Acquires `lock_owner` only **after** Argon2 finishes and re-reads `users.erasing` before issuing the token.
- **Ownership enforcement:** Returns a token bound exclusively to the authenticated `user_id`.

### `POST /api/logout`

- **Purpose:** Revoke the caller's current bearer token immediately.
- **Auth:** `owner` (`Authorization: Bearer <token>`).
- **Required headers:** `Authorization: Bearer <token>`.
- **Request schema:** None.
- **Success (`204 No Content`):** Empty body.
- **Errors:** `401 {"detail": "Sign in again."}`.
- **Ownership enforcement:** Deletes only where `logins.user_id == uid AND logins.digest == caller_token_digest`.

---

## Devices

### `GET /api/devices`

- **Purpose:** List all devices owned by the authenticated user along with each device's current switch state and full timestamped switch history (newest first).
- **Auth:** `guarded`.
- **Required headers:** `Authorization: Bearer <token>`.
- **Request schema:** None.
- **Success (`200 OK`):**
  ```json
  [
    {
      "id": "22222222-2222-4222-8222-222222222222",
      "name": "Studio locket",
      "registered_at": "2026-12-31T15:00:00.123456+00:00",
      "is_on": false,
      "history": [
        {
          "is_on": false,
          "reported_at": "2026-12-31T15:00:00.123456+00:00",
          "report_id": "33333333-3333-4333-8333-333333333333"
        }
      ]
    }
  ]
  ```
- **Errors:** `401`, `409` (erasing/erased), `503`.
- **Ownership enforcement:** Filtered by `Device.user_id == uid`. Never returns `secret_digest`.

### `POST /api/devices`

- **Purpose:** Register a new device owned by the authenticated user. Creates an initial `switch_reports` entry with `is_on = false`. Returns the plaintext device secret **once**.
- **Auth:** `guarded`.
- **Required headers:** `Authorization: Bearer <token>`, `Content-Type: application/json`.
- **Request schema (`Registration`):**
  - `name` (`string`, required, max 80 chars, non-blank; server strips leading/trailing whitespace).
- **Example request:**
  ```json
  {"name": "Studio locket"}
  ```
- **Success (`201 Created`):**
  ```json
  {
    "id": "22222222-2222-4222-8222-222222222222",
    "name": "Studio locket",
    "registered_at": "2026-12-31T15:00:00.123456+00:00",
    "is_on": false,
    "history": [
      {
        "is_on": false,
        "reported_at": "2026-12-31T15:00:00.123456+00:00",
        "report_id": "33333333-3333-4333-8333-333333333333"
      }
    ],
    "secret": "<one-time-urlsafe-32-byte-device-secret>"
  }
  ```
- **Errors:** `401`, `409`, `413`, `422` (e.g., extra `user_id` field rejected), `503`.
- **Ownership enforcement:** Owner `user_id` is taken strictly from the verified bearer session.

---

## Switch Management

### `POST /api/devices/{device_id}/switch`

- **Purpose:** Record an idempotent, server-timestamped switch state report (`on` or `off`) for a registered device.
- **Auth:** `paired` (`Authorization: Bearer <token>` + `X-Device-Secret`).
- **Required headers:** `Authorization: Bearer <token>`, `X-Device-Secret: <device-secret>`, `Content-Type: application/json`.
- **Path parameter:** `device_id` (`UUID`).
- **Request schema (`Switch`):**
  - `report_id` (`UUID`, required, unique per device).
  - `is_on` (`StrictBool`, required — rejects strings/integers like `"true"` or `1`).
- **Example request:**
  ```json
  {
    "report_id": "44444444-4444-4444-8444-444444444444",
    "is_on": true
  }
  ```
- **Success (`200 OK`):** Updated device object (`id`, `name`, `registered_at`, `is_on`, `history`). Replaying an identical `(device_id, report_id, is_on)` is a no-op and returns the current device state without adding a row.
- **Errors:**
  - `401` (invalid/expired/erased user token).
  - `404 {"detail": "Device unavailable."}` (unknown ID, foreign owner, or missing/wrong `X-Device-Secret`).
  - `409 {"detail": "A report ID cannot change state."}` (same `report_id` replayed with opposite `is_on`).
  - `409 {"detail": "Account erased or erasure in progress."}`.
  - `413` / `422` / `503`.
- **Validation note:** `reported_at` is assigned by PostgreSQL `clock_timestamp()` (devices cannot backdate switch-on timestamps).
- **Ownership enforcement:** Enforced by `paired` (`Device.user_id == uid` and constant-time `secret_digest` comparison).

---

## Events

### `POST /api/devices/{device_id}/events`

- **Purpose:** Atomically ingest a batch of 1–100 capture events for a device, enforce historical and current switch consent, deduplicate identical retries, reject conflicts/deleted-ID replays, and rebuild owner memories when new rows are inserted.
- **Auth:** `paired` (`Authorization: Bearer <token>` + `X-Device-Secret`).
- **Required headers:** `Authorization: Bearer <token>`, `X-Device-Secret: <device-secret>`, `Content-Type: application/json`.
- **Path parameter:** `device_id` (`UUID`).
- **Request schema (`Batch`):**
  - `events` (`array[Capture]`, required, 1–100 items).
- **`Capture` fields:**
  - `event_id` (`string`, required, max 128 chars, non-blank; unique per device).
  - `captured_at` (`AwareDatetime` string, required, must include `"T"` and explicit timezone offset such as `Z` or `+05:30`; sub-minute offsets rejected by Pydantic).
  - `text` (`string`, required, non-blank, `<= 4096` UTF-8 bytes enforced in Python and DB `CHECK`).
  - `sequence` (`int`, strict, required, `0 <= sequence <= 2^63 - 1`; booleans/strings rejected).
- **Example request:**
  ```json
  {
    "events": [
      {
        "event_id": "evt-001",
        "captured_at": "2026-12-30T10:15:00+05:30",
        "text": "I decided to visit Pune last Tuesday.",
        "sequence": 1
      },
      {
        "event_id": "evt-002",
        "captured_at": "2026-12-30T10:16:00+05:30",
        "text": "I will call Sam tomorrow.",
        "sequence": 2
      }
    ]
  }
  ```
- **Success (`200 OK`):**
  ```json
  {"inserted": 2, "duplicates": 0}
  ```
- **Errors (all roll back the entire batch atomically):**
  - `401` (invalid/expired/erased user token).
  - `404 {"detail": "Device unavailable."}` (unknown/foreign device or bad secret).
  - `409 {"detail": "Capture is off."}` (latest switch state is off).
  - `409 {"detail": "This event ID was removed. Batch cancelled."}` (HMAC tombstone exists in `removed_sources`).
  - `409 {"detail": "Capture must fall within an enabled interval and cannot be in the future."}` (`captured_at` earlier than registration, during an off interval, or `> clock_timestamp()`).
  - `409 {"detail": "Event ID already exists with different data. Batch cancelled."}` (`text`, `captured_at`, `offset_minutes`, or `sequence` differs from stored row).
  - `409 {"detail": "Account erased or erasure in progress."}` (including in-flight erasure overlap detected at `finish()`).
  - `413 {"detail": "Transcript exceeds the 4096 UTF-8 byte limit."}` or `413 {"detail": "Request body exceeds the 1 MiB limit."}`.
  - `422` (fixed validation message) / `503`.
- **Ownership enforcement:** `paired` scopes every write strictly to the owner's device.

### `GET /api/events`

- **Purpose:** Return all live events owned by the authenticated user, ordered by `(captured_at, sequence, device_id, event_id)` (oldest first).
- **Auth:** `guarded`.
- **Required headers:** `Authorization: Bearer <token>`.
- **Success (`200 OK`):**
  ```json
  [
    {
      "id": "55555555-5555-4555-8555-555555555555",
      "device_id": "22222222-2222-4222-8222-222222222222",
      "event_id": "evt-001",
      "text": "I decided to visit Pune last Tuesday.",
      "captured_at": "2026-12-30T10:15:00+05:30",
      "received_at": "2026-12-30T04:45:01.200000+00:00",
      "sequence": 1
    }
  ]
  ```
- **Errors:** `401`, `409`, `503`.
- **Ownership enforcement:** `events_for(uid)` joins `devices` and filters `Device.user_id == uid`.

### `DELETE /api/events/{event_pk}`

- **Purpose:** Delete one event owned by the caller, record a per-device HMAC tombstone in `removed_sources` to prevent replay resurrection, recompute owner memories, and append a counts-only entry to `erase_audit` and `AUDIT_FILE`.
- **Auth:** `guarded`.
- **Required headers:** `Authorization: Bearer <token>`.
- **Path parameter:** `event_pk` (`UUID`, server-assigned `events.id`).
- **Success (`204 No Content`):** Empty body.
- **Errors:**
  - `401`.
  - `404 {"detail": "Event unavailable."}` (missing or belongs to another user).
  - `409 {"detail": "Account erased or erasure in progress."}`.
  - `422` (malformed UUID).
  - `503 {"detail": "Audit storage unavailable. Retry erasure."}` (if `AUDIT_FILE` write fails; DB transaction rolls back).
- **Ownership enforcement:** Event lookup uses `events_for(uid).where(Event.id == event_pk)`.

---

## Memory Recall

### `POST /api/recall`

- **Purpose:** Answer a plain-language question strictly from the authenticated user's live memories (up to 5 most recent matching memories) with verifiable event citations.
- **Auth:** `guarded`.
- **Required headers:** `Authorization: Bearer <token>`, `Content-Type: application/json`.
- **Request schema (`Question`):**
  - `question` (`string`, required, max 500 chars, non-blank).
- **Example request:**
  ```json
  {"question": "What did I decide?"}
  ```
- **Success (`200 OK` — supported):**
  ```json
  {
    "answer": "I decided to visit Pune 2026-12-29.",
    "citations": [
      {
        "memory_id": "66666666-6666-4666-8666-666666666666",
        "kind": "explicit",
        "statement": "I decided to visit Pune 2026-12-29.",
        "sources": [
          {
            "id": "55555555-5555-4555-8555-555555555555",
            "event_id": "evt-001",
            "device_id": "22222222-2222-4222-8222-222222222222",
            "captured_at": "2026-12-30T10:15:00+05:30",
            "quote": "I decided to visit Pune last Tuesday.",
            "resolved": "I decided to visit Pune 2026-12-29."
          }
        ]
      }
    ]
  }
  ```
- **Success (`200 OK` — unsupported):**
  ```json
  {
    "answer": "I found no supporting memory.",
    "citations": []
  }
  ```
- **Errors:** `401`, `409`, `413`, `422`, `503`.
- **Ownership enforcement:** `memories(db, uid)` joins `evidence -> events -> devices` with `Device.user_id == uid`. No cross-user entity table exists.

---

## Exports

### `POST /api/exports`

- **Purpose:** Freeze a point-in-time snapshot of the owner's account, devices, switch history, events (`captured_at <= start`), and memories (all sources `<= start`), persist a `pending` export row, and enqueue asynchronous JSON serialization (`materialize`).
- **Auth:** `guarded`.
- **Required headers:** `Authorization: Bearer <token>`.
- **Request schema:** None.
- **Success (`202 Accepted`):**
  ```json
  {
    "id": "77777777-7777-4777-8777-777777777777",
    "status": "pending",
    "started_at": "2026-12-31T15:30:00.000000+00:00"
  }
  ```
- **Errors:** `401`, `409`, `503`.
- **Ownership enforcement:** Snapshot queries filter strictly by `uid` under `lock_owner`. Never includes `password_hash`, `secret_digest`, or foreign data.

### `GET /api/exports/{job_id}`

- **Purpose:** Check the status (`pending`, `ready`, or `failed`) of an owned export job.
- **Auth:** `guarded`.
- **Required headers:** `Authorization: Bearer <token>`.
- **Path parameter:** `job_id` (`UUID`).
- **Success (`200 OK`):**
  ```json
  {
    "id": "77777777-7777-4777-8777-777777777777",
    "status": "ready",
    "started_at": "2026-12-31T15:30:00.000000+00:00"
  }
  ```
- **Errors:** `401`, `404 {"detail": "Export unavailable."}` (missing or foreign owner), `409` (erasing), `422`, `503`.
- **Ownership enforcement:** `owned_job` filters `Export.id == job_id AND Export.user_id == uid`.

### `GET /api/exports/{job_id}/download`

- **Purpose:** Download the materialized JSON snapshot for a `ready` export job.
- **Auth:** `guarded`.
- **Required headers:** `Authorization: Bearer <token>`.
- **Path parameter:** `job_id` (`UUID`).
- **Success (`200 OK`, `Content-Type: application/json`, `Content-Disposition: attachment; filename="chronis.json"`):**
  ```json
  {
    "started_at": "2026-12-31T15:30:00.000000+00:00",
    "owner": {
      "id": "11111111-1111-4111-8111-111111111111",
      "email": "alice@example.test",
      "created_at": "2026-12-31T15:00:00.000000+00:00"
    },
    "devices": [],
    "events": [],
    "memories": []
  }
  ```
- **Errors:**
  - `401`, `404 {"detail": "Export unavailable."}`, `422`, `503`.
  - `409 {"detail": "Export is not ready."}` (while `pending` or `failed`).
- **Ownership enforcement:** Enforced via `owned_job`.

---

## Erasure

### `DELETE /api/account`

- **Purpose:** Permanently erase the owner's account, sessions, devices, switch reports, events, derived evidence rows, tombstones, and exports; append a counts-only audit row and independent receipt digest.
- **Auth:** `owner` (intentionally uses `owner` instead of `guarded` so a previously fenced erasure that failed on audit I/O can be retried).
- **Required headers:** `Authorization: Bearer <token>`.
- **Request schema:** None.
- **Success (`200 OK`):**
  ```json
  {
    "user_id": "11111111-1111-4111-8111-111111111111",
    "erased_at": "2026-12-31T15:47:19.954980+00:00",
    "counts": {
      "devices": 1,
      "switch_reports": 2,
      "events": 1,
      "memories": 1,
      "removed_sources": 0,
      "exports": 1,
      "sessions": 1
    }
  }
  ```
- **Errors:**
  - `401 {"detail": "Sign in again."}`.
  - `409 {"detail": "Already erased."}` (concurrent duplicate erase already removed the user).
  - `503 {"detail": "Audit storage unavailable. Retry erasure."}` (DB delete rolled back; `users.erasing` remains `true` so retry succeeds while all other routes refuse with `409`).
- **Ownership enforcement:** Deletes strictly the caller's `user_id` derived from the verified bearer session.
