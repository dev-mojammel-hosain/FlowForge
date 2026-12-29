Outcome: PASS

# R05 · Revoke discarded generations and purge derived data (A4-08, A2-05)

## Baseline

A discard marked the asset deleted, revoked approval and consent, journaled one
`purge_jobs` row and immediately removed the directory, but masked OCR text,
observations, segments, analysis windows, checkpoints and proposal rows stayed in
Postgres. `deletion_deadline` was written at admission and never enforced, there
was no durable queue state or retry, a stale worker could still checkpoint or
promote an analysis of a discarded source, and `GET /analyses/{id}` kept answering
after discard.

## Changes

- `supabase/migrations/20261223120019_generation_revocation_and_retention.sql`
  (new) — `purge_jobs.generation`, `attempts`, `next_attempt_at`, `updated_at`,
  state set includes `running` and `superseded`, due index.
- `services/api/app/sources.py` — `_verified_asset` refuses a source past
  `deletion_deadline` immediately (same non-disclosing `asset_deleted` response);
  `discard_asset` records the asset generation on the job in the same transaction
  as the tombstone; `finish_purge` keeps the task `scheduled` while derived rows
  exist and merges `bytes_removed` into the existing detail.
- `services/api/app/retention.py` (new) — `enqueue_due` tombstones assets at
  their deadline (and unsubmitted uploads idle beyond 24 h) with revoked decisions
  and one purge job; `run_purge` claims due jobs with `FOR UPDATE SKIP LOCKED`,
  deletes analyses in resumable pages (cascade reaches windows, checkpoints,
  segments, observations and proposals), records real counts, removes only that
  generation's directory inside the private root after refusing symlinks and
  escapes, marks a task `superseded` when the asset generation differs, and
  retries a failed task with a 60 s backoff. `python -m app.retention --once`
  runs it with its own maintenance connection, never a user session.
- `services/api/app/analysis.py` — `_promotable` requires a verified asset at the
  analysis generation, an active approval and consent, and a future deadline;
  `record_checkpoint` returns False, `run_window` refuses `source_revoked`,
  `refresh_progress` never promotes, and `read_analysis`/`coverage` refuse a
  discarded or expired source; a completed analysis tightens `deletion_deadline`
  to at most seven days after completion.
- `services/api/app/proposals.py` — drafting a proposal refuses a discarded or
  expired source.
- `services/api/tests/test_retention.py` (new, 5 tests).

## Commands and results

- `pytest tests/test_retention.py -q` — **5 passed** (`retention.log`).
- `npm run api:test` — **196 passed** (`api-suite.log`; covers the B10–B14
  readers and workers).
- `npm run db:migrate` — 19 migrations apply twice with identical catalogs
  (39 tables, 112 policies, 13 functions) (`migrations.log`).
- `node scripts/db/run-tenant-tests.mjs` — **17 passed** (`tenant-isolation.log`).
- `node scripts/contracts/generate.mjs` — `CONTRACTS OK` (`contracts.log`).

## Behaviour results

- Discard: analysis, timeline, segment and byte reads are refused immediately
  (`409 asset_deleted` or `404`), while the rows stay owned by the durable task;
  the worker deleted 1 analysis, its windows/checkpoints, the seeded segment and
  the seeded proposal, recorded those counts and `bytes_removed` in the job, and
  a second run claimed nothing and removed nothing (idempotent).
- Deadline: with `deletion_deadline` one second in the past, every read was
  refused before the worker ran; the worker tombstoned the asset, revoked approval
  and consent and wrote an `expired` job that completed and removed the rows. An
  admitted upload idle for 25 hours was tombstoned and purged as unsubmitted.
- Consent withdrawal: the timeline read answered `403 consent_required`
  immediately, no rows were deleted, no purge job was queued, and a late
  checkpoint was refused.
- Mid-purge crash: the first pass deleted the derived rows then failed at byte
  removal (`state=failed`, `attempts=1`, `detail.error=OSError`); after the backoff
  was due, the retry completed (`attempts=2`, `state=done`).
- Stale worker: `run_window` raised `source_revoked`, `record_checkpoint`
  returned False, and promotion through `refresh_progress` is blocked by
  `_promotable`.
- Generation: a delayed task queued for generation 0 against generation 1 was
  marked `superseded` with `superseded_by_generation=1` and deleted nothing.
- Another workspace kept its analysis and segment and stayed readable.

## Scope notes and residual risks

- The retention worker needs an external schedule (this build has no scheduler);
  until it runs, derived rows remain but are already unreachable.
- Search entries and vectors do not exist in this schema; the purge covers every
  table that does (analyses, windows, checkpoints, segments, observations,
  proposals, plus the generation directory). Nothing was invented for absent
  tables.
- No stricter approved-media retention policy is configured; the effective
  deadline is the earlier of submission + 14 days and completion + 7 days.
  Team-level retention remains B57.
- Byte removal is directory-atomic after a symlink/escape refusal; a crash between
  the row commit and byte removal leaves a retryable task, never a silent loss.

## Rollback

Revert the Python files and the test; migration 20261223120019 only adds columns,
widens one state check and adds an index. No existing row is deleted by rollback.

## Next handoff

Next selector item is R06; start a fresh session and run
`node .flowforge/v41.mjs next`. Notion sync remains pending (no repair rows).

