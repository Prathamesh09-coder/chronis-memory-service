# Chronis test index

Local reference implementation • synthetic fixtures • PostgreSQL 16 • no live targets

## Reproduce

| Task | Run from the repository root |
|---|---|
| Start the web client and API | `docker compose up --build -d --wait` |
| Open the client | [127.0.0.1:8000](http://127.0.0.1:8000) |
| Insert optional sample data | `docker compose exec api python -m scripts.seed` |
| Run the full PostgreSQL suite | `docker compose run --build --rm -T review` |
| Rerun Section 5 only | `sh scripts/attack.sh` |
| Check the independent receipts | `docker compose exec api python -m scripts.verify_audit` |
| Optional browser exercise | With Python Playwright and Chromium installed on the host, run `python scripts/check_browser.py` against this local service. |

The seed command prompts for a demo password. Try `alice@example.test` or `bob@example.test`. The seed devices are historical examples. Register a new device to send fresh data. Save its secret privately. Use synthetic data only.

## Section 3 coverage

Each number after the slash identifies a bullet within that subsection. Test names below are searchable with pytest's `-k` switch.

| Bullet | Requirement | Executable evidence |
|---|---|---|
| 3.1/1 | Signup, sign-in, hash and token | `test_login_logout_and_hash` |
| 3.1/2 | Ownership across API, memory and downloads | `test_owner_and_pairing`, `test_recall_scoped_and_citations_live`, `test_snapshot_ignores_late_arrival_and_foreign_data` |
| 3.2/1 | Registration with a secret and state | `test_owner_and_pairing`, `test_switch_history_and_replay` |
| 3.2/2 | Timestamped state reports | `test_switch_history_and_replay` |
| 3.2/3 | Refuse while off and reject off-interval uploads | `test_switch_history_and_replay` |
| 3.3/1 | Complete batches and device-scoped identity | `test_scope_late_and_conflict`, `test_size_dates_and_private_fields` |
| 3.3/2 | Retries and concurrency | `test_simultaneous_batches`, `test_scope_late_and_conflict` |
| 3.3/3 | Ordering by capture time | `test_scope_late_and_conflict` |
| 3.3/4 | Same ID with changed data | `test_scope_late_and_conflict` |
| 3.3/5 | UTF-8 size limit | `test_size_dates_and_private_fields` |
| 3.4/1 | Explicit statements and repeat windows | `test_days_and_last_tuesday`, `test_recompute_after_source_removal`, `test_recall_scoped_and_citations_live` |
| 3.4/2 | Provenance and source deletion | `test_recompute_after_source_removal`, `test_replay_cannot_restore_erased_source` |
| 3.4/3 | Same person or place, separate owners | `test_shared_word_response_comparison`, `test_bystander_mentions_remain_literal_and_private` |
| 3.4/4 | Supported plain-language answer with owner citations | `test_recall_scoped_and_citations_live` |
| 3.4/5 | Relative dates and offset boundaries | `test_days_and_last_tuesday` |
| 3.4/6 | No support, no citation | `test_recall_scoped_and_citations_live` |
| 3.5/1 | Pending job, status and download | `test_snapshot_ignores_late_arrival_and_foreign_data` |
| 3.5/2 | Remove one owner and preserve the other | `test_snapshot_ignores_late_arrival_and_foreign_data`, `test_erase_and_integrity` |
| 3.5/3 | Restricted audit contents | `test_one_receipt_per_erasure`, `test_erase_and_integrity` |
| 3.5/4 | In-flight and later requests refused | `test_erase_refuses_overlapping_ingest`, `test_erase_and_integrity` |
| 3.5/5 | Export cutoff and isolation | `test_snapshot_ignores_late_arrival_and_foreign_data` |
| 3.6/1 | Web journey including off, recall, export and erase | `scripts/check_browser.py` |
| 3.6/2 | Loading, failures and retries | `interrupted` in `scripts/check_browser.py` |

## Section 5 observations

Requests are abbreviated. All accounts, tokens, device credentials and transcripts in the tests are synthetic. Only the two regressions listed below are counted as before-and-after fixes.

| Area | Local operation | Observed outcome | Evidence or change |
|---|---|---|---|
| Ownership | Submit an event under the other owner’s device ID. Request the other owner's export. | 404 for both. No foreign events appear. | Owner and device checks passed. |
| Replay | Send an accepted batch again after deleting its source. Retry also with an off or erased device. | Deleted source originally returned 200. Now 409. Off returns 409 and erased credentials return 401. | Regression B |
| Inputs | Submit 4096 and 4097 UTF-8 bytes, invalid dates and incomplete events. | The boundary passes. Over-limit returns 413. Invalid structure returns 422. | Stored count stays unchanged on rejection. |
| Disclosure | Sign up with an invalid synthetic password. Check errors and captured logs for input markers. | The initial 422 echoed the password. The revised message omits the input. | Regression A |
| Audit | In an isolated schema, try an edit, row removal and truncation. Compare altered copies against separate receipts. | Ordinary changes are blocked. Simulated privileged changes produce mismatches. | Both stores must be protected. The check cannot establish integrity after both are replaced. |
| Races | Send five events from two simultaneous requests. Pause ingestion before and after the write and announce erase. | Insert counts are 5 and 0. Both erase interleavings refuse the in-flight request with 409. | Explicit barriers and signals in the tests, without timing sleeps. |

## Before and after

| Regression | Same test on both revisions | Failing commit | Passing commit |
|---|---|---|---|
| A | `tests/test_privacy.py::test_invalid_request_does_not_echo_secrets` | `80f62ed` | `199d42b` |
| B | `tests/test_ingestion.py::test_replay_cannot_restore_erased_source` | `c1afd20` | `8b17aa5` |

Each test was rerun from both clean source revisions. For a local replay, use a separate Git worktree per revision and run just the indicated pytest test against a disposable PostgreSQL database. The early revisions precede the Compose file. Set `DATABASE_URL` to your local SQLAlchemy PostgreSQL URL using the `postgresql+psycopg` driver.
