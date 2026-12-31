# Database Schema Reference

Verified directly against PostgreSQL 16.16 (`\d+`) running Alembic revision `c5a109ec43bb (head)` and SQLAlchemy models in [app/models/\_\_init\_\_.py](../app/models/__init__.py).

## Entity Relationship Diagram

```mermaid
erDiagram
    users ||--o{ logins : "user_id CASCADE"
    users ||--o{ devices : "user_id CASCADE"
    users ||--o{ exports : "user_id CASCADE"
    devices ||--o{ switch_reports : "device_id CASCADE"
    devices ||--o{ events : "device_id CASCADE"
    devices ||--o{ removed_sources : "device_id CASCADE"
    events ||--o{ evidence : "event_pk CASCADE"

    users {
        uuid id PK
        varchar_254 email UK
        varchar password_hash
        timestamptz created_at
        boolean erasing
    }
    logins {
        bytea digest PK
        uuid user_id FK
        timestamptz expires_at
    }
    devices {
        uuid id PK
        uuid user_id FK
        varchar_80 name
        bytea secret_digest
        timestamptz registered_at
    }
    switch_reports {
        uuid device_id PK, FK
        uuid report_id PK
        boolean is_on
        timestamptz reported_at
    }
    events {
        uuid id PK
        uuid device_id FK
        varchar_128 event_id
        timestamptz captured_at
        integer offset_minutes
        timestamptz received_at
        varchar text
        bigint sequence
    }
    evidence {
        uuid memory_id PK
        uuid event_pk PK, FK
        varchar_12 kind
        varchar sentence
    }
    exports {
        uuid id PK
        uuid user_id FK
        timestamptz started_at
        varchar_12 status
        jsonb snapshot
        bytea document
    }
    removed_sources {
        uuid device_id PK, FK
        bytea fingerprint PK
    }
    erase_audit {
        uuid user_id PK
        timestamptz erased_at PK
        jsonb counts
    }
```

Note: `erase_audit` intentionally has **no foreign key** to `users.id` so audit rows survive account erasure. PostgreSQL also stores Alembic's internal `alembic_version` table (1 column: `version_num`).

---

## Migration Chain

| Order | Revision | File | Purpose |
|---:|---|---|---|
| 1 | `b0b00bbadaf7` | [b0b00bbadaf7_create_owner_device_capture_evidence_.py](../migrations/versions/b0b00bbadaf7_create_owner_device_capture_evidence_.py) | Creates `erase_audit`, `users`, `devices`, `exports`, `logins`, `events`, `switch_reports`, `evidence` |
| 2 | `f95c2a7f09b4` | [f95c2a7f09b4_remember_deleted_event_ids_until_device_.py](../migrations/versions/f95c2a7f09b4_remember_deleted_event_ids_until_device_.py) | Adds `removed_sources` (Regression B fix) |
| 3 | `9c31a7871fa2` | [9c31a7871fa2_protect_audit.py](../migrations/versions/9c31a7871fa2_protect_audit.py) | Adds `protect_erase_audit()` and statement-level trigger `immutable_audit` |
| 4 | `c5a109ec43bb` | [c5a109ec43bb_each_erasure.py](../migrations/versions/c5a109ec43bb_each_erasure.py) | Changes `erase_audit` PK from `(user_id)` to `(user_id, erased_at)` so single-event erasures and final account erasure each write a row |

---

## Table-by-Table Specification

### `users`

- **Purpose:** Owner account identity, password hash, and erasure-fencing flag.
- **Columns:**

| Column | PostgreSQL Type | Nullable | Default | Notes |
|---|---|---|---|---|
| `id` | `uuid` | No | App `uuid4()` | Primary key |
| `email` | `character varying(254)` | No | — | Lowercased canonical email; unique |
| `password_hash` | `character varying` | No | — | Argon2id PHC string |
| `created_at` | `timestamp with time zone` | No | `clock_timestamp()` | Server registration timestamp |
| `erasing` | `boolean` | No | App `False` | Published in committed transaction before deletion begins |

- **Primary key:** `users_pkey (id)`.
- **Foreign keys:** None. Referenced by `devices`, `exports`, and `logins` (`ON DELETE CASCADE`).
- **Unique constraints:** `users_email_key (email)`.
- **Indexes:** `users_pkey`, `users_email_key`.
- **Cascade behavior:** Deleting a `users` row cascades through `logins`, `devices` (→ `switch_reports`, `events` → `evidence`, `removed_sources`), and `exports`.
- **Data ownership:** Root owner entity.
- **Behavior during erasure:** First updated to `erasing = true` and committed (`announce`); then deleted under `pg_advisory_xact_lock`.

### `logins`

- **Purpose:** Server-side revocable bearer sessions storing only SHA-256 token digests.
- **Columns:**

| Column | PostgreSQL Type | Nullable | Default | Notes |
|---|---|---|---|---|
| `digest` | `bytea` | No | — | SHA-256 digest of opaque bearer token |
| `user_id` | `uuid` | No | — | Owner FK |
| `expires_at` | `timestamp with time zone` | No | — | Set to `now + 12 hours` (UTC) |

- **Primary key:** `logins_pkey (digest)`.
- **Foreign keys:** `logins_user_id_fkey (user_id) REFERENCES users(id) ON DELETE CASCADE`.
- **Unique constraints:** Primary key only.
- **Indexes:** `logins_pkey`, `ix_logins_user_id (user_id)`.
- **Cascade behavior:** Deleted when parent `users` row is deleted.
- **Data ownership:** Scoped by `user_id`.
- **Behavior during erasure:** All rows for the owner cascade-delete; subsequent requests return `401`.

### `devices`

- **Purpose:** Registered capture devices belonging to an owner.
- **Columns:**

| Column | PostgreSQL Type | Nullable | Default | Notes |
|---|---|---|---|---|
| `id` | `uuid` | No | App `uuid4()` | Primary key |
| `user_id` | `uuid` | No | — | Owner FK |
| `name` | `character varying(80)` | No | — | Trimmed display name |
| `secret_digest` | `bytea` | No | — | SHA-256 digest of one-time device secret |
| `registered_at` | `timestamp with time zone` | No | `clock_timestamp()` | Also used as initial `off` report timestamp |

- **Primary key:** `devices_pkey (id)`.
- **Foreign keys:** `devices_user_id_fkey (user_id) REFERENCES users(id) ON DELETE CASCADE`. Referenced by `switch_reports`, `events`, `removed_sources` (`ON DELETE CASCADE`).
- **Unique constraints:** Primary key only.
- **Indexes:** `devices_pkey`, `ix_devices_user_id (user_id)`.
- **Cascade behavior:** Deleting a device cascades to all its switch reports, events (→ evidence), and tombstones.
- **Data ownership:** Scoped by `user_id`.
- **Behavior during erasure:** Deleted via `users` cascade; device credentials immediately fail authentication.

### `switch_reports`

- **Purpose:** Immutable, append-only history of device capture-switch state reports.
- **Columns:**

| Column | PostgreSQL Type | Nullable | Default | Notes |
|---|---|---|---|---|
| `device_id` | `uuid` | No | — | Device FK |
| `report_id` | `uuid` | No | — | Client-supplied idempotency key |
| `is_on` | `boolean` | No | — | `false` on registration |
| `reported_at` | `timestamp with time zone` | No | `clock_timestamp()` | Server-assigned timestamp |

- **Primary key:** `switch_reports_pkey (device_id, report_id)`.
- **Foreign keys:** `switch_reports_device_id_fkey (device_id) REFERENCES devices(id) ON DELETE CASCADE`.
- **Unique constraints:** `switch_reports_device_id_reported_at_key (device_id, reported_at)`.
- **Indexes:** `switch_reports_pkey`, `switch_reports_device_id_reported_at_key`.
- **Cascade behavior:** Deleted when parent `devices` row is deleted.
- **Data ownership:** Transitive via `device_id -> devices.user_id`.
- **Behavior during erasure:** Deleted via `users -> devices` cascade; count recorded in `erase_audit.counts.switch_reports`.

### `events`

- **Purpose:** Captured text events with device-scoped identity, capture instant, original timezone offset, arrival time, and sequence number.
- **Columns:**

| Column | PostgreSQL Type | Nullable | Default | Notes |
|---|---|---|---|---|
| `id` | `uuid` | No | App `uuid4()` | Internal surrogate PK |
| `device_id` | `uuid` | No | — | Device FK |
| `event_id` | `character varying(128)` | No | — | Device-scoped logical event ID |
| `captured_at` | `timestamp with time zone` | No | — | Instant captured (UTC stored) |
| `offset_minutes` | `integer` | No | — | Original UTC offset in minutes (e.g., `330` for `+05:30`) |
| `received_at` | `timestamp with time zone` | No | `clock_timestamp()` | Server arrival time |
| `text` | `character varying` | No | — | Transcript payload (1–4096 UTF-8 bytes) |
| `sequence` | `bigint` | No | — | Non-negative tie-breaker (`0..2^63-1` validated in Pydantic) |

- **Primary key:** `events_pkey (id)`.
- **Foreign keys:** `events_device_id_fkey (device_id) REFERENCES devices(id) ON DELETE CASCADE`. Referenced by `evidence.event_pk` (`ON DELETE CASCADE`).
- **Unique constraints:** `uq_device_event (device_id, event_id)`.
- **Check constraints:** `payload_size CHECK (octet_length(text::text) >= 1 AND octet_length(text::text) <= 4096)`.
- **Indexes:** `events_pkey`, `uq_device_event (device_id, event_id)`, `event_order (device_id, captured_at, sequence)`.
- **Cascade behavior:** Deleting an event cascades to all referencing `evidence` rows.
- **Data ownership:** Transitive via `device_id -> devices.user_id`.
- **Behavior during erasure:** Single-event delete adds a tombstone in `removed_sources`, deletes the event (cascading `evidence`), rebuilds remaining memories, and logs an audit row. Account erase removes all owner events via cascade.

### `evidence`

- **Purpose:** Combined memory-and-provenance table. A memory exists **if and only if** at least one `evidence` row shares its `memory_id`.
- **Columns:**

| Column | PostgreSQL Type | Nullable | Default | Notes |
|---|---|---|---|---|
| `memory_id` | `uuid` | No | App `uuid5(uid, ...)` | Deterministic ID per explicit event or repeat phrase |
| `event_pk` | `uuid` | No | — | Source event FK |
| `kind` | `character varying(12)` | No | — | `"explicit"` or `"repeat"` |
| `sentence` | `character varying` | No | — | Original extracted sentence |

- **Primary key:** `evidence_pkey (memory_id, event_pk)`.
- **Foreign keys:** `evidence_event_pk_fkey (event_pk) REFERENCES events(id) ON DELETE CASCADE`.
- **Unique constraints:** Primary key only.
- **Indexes:** `evidence_pkey`, `ix_evidence_event_pk (event_pk)`.
- **Cascade behavior:** Deleting a source event immediately removes its `evidence` rows (preventing orphaned memories). `rebuild()` then recomputes which repeat groups still meet the 3-days-in-30 rule.
- **Data ownership:** Transitive via `event_pk -> events.device_id -> devices.user_id`.
- **Behavior during erasure:** Removed automatically via cascade during both single-event and full-account erasure.

### `exports`

- **Purpose:** Tracks asynchronous export jobs, holding frozen JSON snapshot data until materialized into downloadable UTF-8 JSON bytes.
- **Columns:**

| Column | PostgreSQL Type | Nullable | Default | Notes |
|---|---|---|---|---|
| `id` | `uuid` | No | App `uuid4()` | Primary key |
| `user_id` | `uuid` | No | — | Owner FK |
| `started_at` | `timestamp with time zone` | No | — | Snapshot cutoff timestamp |
| `status` | `character varying(12)` | No | App `"pending"` | `"pending"`, `"ready"`, or `"failed"` |
| `snapshot` | `jsonb` | Yes | `NULL` | Frozen payload before materialization; cleared to `NULL` once rendered |
| `document` | `bytea` | Yes | `NULL` | Final pretty-printed JSON bytes |

- **Primary key:** `exports_pkey (id)`.
- **Foreign keys:** `exports_user_id_fkey (user_id) REFERENCES users(id) ON DELETE CASCADE`.
- **Unique constraints:** Primary key only.
- **Indexes:** `exports_pkey`, `ix_exports_user_id (user_id)`.
- **Cascade behavior:** Deleted when parent `users` row is deleted (including any unmaterialized `snapshot` or rendered `document`).
- **Data ownership:** Scoped by `user_id`.
- **Behavior during erasure:** Deleted via `users` cascade; `materialize()` locks rows `FOR UPDATE` so erasure waits briefly or removes the pending row cleanly.

### `removed_sources`

- **Purpose:** Per-device HMAC-SHA256 tombstones of deleted `event_id` values so replaying a deleted batch cannot resurrect erased memory sources.
- **Columns:**

| Column | PostgreSQL Type | Nullable | Default | Notes |
|---|---|---|---|---|
| `device_id` | `uuid` | No | — | Device FK |
| `fingerprint` | `bytea` | No | — | `HMAC-SHA256(device.secret_digest, event_id)` |

- **Primary key:** `removed_sources_pkey (device_id, fingerprint)`.
- **Foreign keys:** `removed_sources_device_id_fkey (device_id) REFERENCES devices(id) ON DELETE CASCADE`.
- **Unique constraints:** Primary key only.
- **Indexes:** `removed_sources_pkey`.
- **Cascade behavior:** Deleted when parent `devices` row (or `users` row) is deleted.
- **Data ownership:** Transitive via `device_id -> devices.user_id`.
- **Behavior during erasure:** Created on `DELETE /api/events/{event_pk}`; deleted on full account erasure (after counting in `erase_audit.counts.removed_sources`).

### `erase_audit`

- **Purpose:** Append-only, counts-only record of single-event and full-account erasures.
- **Columns:**

| Column | PostgreSQL Type | Nullable | Default | Notes |
|---|---|---|---|---|
| `user_id` | `uuid` | No | — | Owner UUID (intentionally no FK) |
| `erased_at` | `timestamp with time zone` | No | App `clock_timestamp()` | Erasure timestamp |
| `counts` | `jsonb` | No | — | Integer counts only; no content, email, device names, or event IDs |

- **Primary key:** `erase_audit_pkey (user_id, erased_at)`.
- **Foreign keys:** None (survives `DELETE FROM users`).
- **Unique constraints:** Primary key only.
- **Indexes:** `erase_audit_pkey`.
- **Triggers:** `immutable_audit BEFORE DELETE OR UPDATE OR TRUNCATE ON erase_audit FOR EACH STATEMENT EXECUTE FUNCTION protect_erase_audit()` raises `'The audit is append only'`.
- **Cascade behavior:** None — unaffected by `users` deletion.
- **Data ownership:** Retained as minimal system audit metadata (UUID, timestamp, counts).
- **Behavior during erasure:** New row appended (and SHA-256 digest appended to `AUDIT_FILE`).

---

## Optional Schema Review Questions (Interview Prep)

Use these prompts to practice defending the schema in the live interview:

1. Why was a separate `memories` table omitted in favor of grouping rows in `evidence`? What queries become simpler or harder?
2. Why does `events` store both `captured_at` (`timestamptz`, UTC) and `offset_minutes` (`integer`) instead of only `captured_at`?
3. Why does `erase_audit` drop the foreign key to `users` and allow multiple rows per `user_id`?
4. Why does `removed_sources` store `HMAC-SHA256(device.secret_digest, event_id)` instead of plaintext `event_id`? What happens if a database backup or read-only snapshot leaks?
5. Which additional DB `CHECK` constraints are currently absent (e.g., `exports.status`, `evidence.kind`, `events.sequence >= 0`, `events.offset_minutes BETWEEN -1439 AND 1439`), and would you add them next?
