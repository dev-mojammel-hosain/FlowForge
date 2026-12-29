Outcome: PASS

# R06 · Bound admission, fence leases and page long jobs (A2-03, A2-05, A2-06, A2-07)

## Baseline

- Analysis creation planned every window up front and inserted all of them in one
  request transaction; `MAX_WINDOWS = 10_000` was the only bound, with no
  per-workspace or host admission limit, no dedupe before charging work, no queue
  state in a refusal and no backlog signal (A2-03).
- `run_window` set `lease_owner`/`lease_until` without checking an existing lease,
  `retry_window` only required `status <> 'succeeded'` so a retry could steal a
  live lease, and there was no reaper and no fence check on completion (A2-06).
- The dispatcher loaded every window id into one workflow input and the workflow
  looped a job-wide array in history: no paging, cursor or rollover (A2-07).
- Baseline before editing: `pytest tests/test_analysis.py` → 7 passed
  (`baseline-analysis-tests.log`).

## Changes

- `supabase/migrations/20261228120022_analysis_admission_fences_and_pagination.sql`
  (new) — `analysis_admissions` (wait state, queue position, timestamps),
  `analyses.coverage_plan` and `analyses.plan_cursor`, `analysis_windows.fence` +
  `attempt_identity` and a partial lease index; forced RLS with member and worker
  policies; narrowed grants; `app.admit_analysis` (atomic, advisory-locked,
  returns only the caller's own waiting count and queue position),
  `app.release_analysis_admission` (releases once) and
  `app.workspaces_with_expired_leases` (identifiers only).
- `services/api/app/analysis.py` — durable source descriptor and coverage plan,
  `ensure_window_page` (≤100 rows per page, stable `(analysis_id, window_index)`
  key, idempotent insert, monotonic cursor), admission helpers, fenced
  `claim_window` / `renew_lease` / `reap_expired_leases` / `run_claimed`
  (checkpoint, result merge, promotion and finish all require the fence;
  `StaleAttempt` when superseded), paginated `run_analysis`, and
  `refresh_progress` deriving the total from the plan, accepting a fence guard and
  freeing terminal capacity once. `MAX_WINDOWS` removed; `MAX_PAGE` /
  `WINDOW_PAGE_SIZE` remain as the page-size safety limit.
- `services/api/app/config.py` — `analysis_max_waiting_per_workspace` (2),
  `analysis_max_waiting_host` (8), `analysis_lease_seconds` (30),
  `analysis_lease_renew_seconds` (10), `analysis_window_page_size` (100), validated.
- `services/api/app/analysis_workflow.py` — cursor/reference-only state
  (`initial_state`, `next_step`, `is_legacy_request`), paged branch with
  Continue-As-New rollover carrying cursors, integer counts and the last result
  reference only, and the original loop preserved for pre-R06 in-flight histories.
- `services/api/app/temporal_worker.py` — `worker_spec` (one heavy slot, one
  independent control queue), `plan_window_page` activity, `observe_window` that
  claims a fenced lease and renews it from a second connection, `reap_once`, and a
  dispatcher that starts the paged workflow with a cursor.
- `services/api/app/routers/analyses.py` — 429 `analysis_capacity` with
  `Retry-After`; retry refused on a live lease (`409 window_leased`); unexpected
  route errors logged with a traceback.
- `services/api/tests/test_analysis_scheduling.py` (new, 6 tests);
  `conftest.py` teardown retries a transient cluster backend;
  `scripts/api/run-tests.mjs` timeout and short Windows basetemp;
  `packages/contracts/*` regenerated for the two new `429` responses.

## Commands and results

- `python -m pytest tests/test_analysis_scheduling.py -q` — **6 passed**
  (`scheduling-tests.log`).
- `python -m pytest tests/test_analysis.py -q` — **7 passed**
  (`replay-analysis-tests.log`), the B12 replay of durable job behaviour.
- `python -m pytest tests/test_observation.py -q` — **6 passed**
  (`b13-observation.log`), the B13 replay (F-015 and OCR masking).
- `npm run api:test` — **211 passed, 0 failed** in 524.76 s (`api-suite.log`).
- `node scripts/db/migrations.mjs` — 22 migrations apply twice with an identical
  catalog (46 tables, 133 policies, 17 functions).
- `node scripts/db/run-tenant-tests.mjs` — catalog isolation, 17 passed.
- `node scripts/contracts/generate.mjs` — `CONTRACTS OK`.

## Measured results

- 10,001-window plan (`long-plan-metrics.log`): 101 pages of at most 100
  references, 100 rollovers, restart at a page edge with 0 duplicates, every
  window visited exactly once, last core `600_000_000 → 600_030_000` ms (the real
  30 s tail), `plan_cursor = 10001`. Peak traced memory 159,752 bytes against
  17,312 bytes for the 4-window plan; largest rollover payload 454 bytes against
  246 bytes; largest page activity result 16,228 bytes.
- Admission: limits 1 per workspace / 2 host. The second job in a workspace
  answered `429 analysis_capacity` with `Retry-After: 30` and "Waiting jobs in
  this workspace: 1"; a third tenant got `host_full` with its own count 0; neither
  body contained another tenant's workspace, job or count; refused requests left
  0 job rows and 0 charged slots; after the drain the admission was `released`
  once and a second terminal refresh left `released_at` unchanged.
- Leases: three racing claims → exactly one owner (fence 1, attempt 1, new attempt
  identity); renewal worked while live and failed after expiry; the reaper marked
  the attempt `pending`/attempt 2/fence 2/`lease_expired` and kept the attempt-1
  checkpoint; the next claim took fence 3; the superseded attempt's checkpoint,
  finish, result merge and promotion were refused and `result_links` stayed empty
  until the live claim finished.
- Retry race: a live lease answered `409 window_leased` while the heartbeat still
  renewed; after expiry the heartbeat returned False and the retry (202, attempt
  2) bumped the fence, after which the old worker's finish was refused and the
  job still completed 4/4.

## Scope notes and residual risks

- Scheduling tests only: no real elapsed media or model measurement (B28).
- The 10,001-window run drives the workflow's own rollover decision in-process
  against the real database, not through a Temporal server.
- Initial waiting limits come from the measured single heavy slot and the B13
  decode benchmark; re-measure against real model latency in B28.
- Environment note: `test_ocr_pipeline_masks_text` failed with `FileNotFoundError`
  when the default pytest temp directory pushed the derived `.ocr.txt` name to
  ~257 Windows path characters. It passes with a short basetemp (proved in
  `ocr-short-temp.log`), which the runner now supplies; no assertion was changed.
- The B13 registry's shared steps (migrations, tenant catalog, contracts,
  typecheck, web build, secret scan) are the same commands as B12's and ran once
  here; the B13-specific test module ran directly.

## Rollback

Revert the Python files, the two contract files and the new test; migration
20261228120022 only adds columns, one table, indexes, policies and three
functions, and deletes no row.

## Next handoff

Next selector item after R06 is B18 (gated at 18); its R06 prerequisite is now
satisfied and its v41 amendment is available. Notion sync was not performed in
this session (this was not the daily-wrapper request; the repair ledger stays the
only progress source). Local pending note: `R06|x` recorded in
`FLOWFORGE-v4.1.md`; a Notion repair row may be created on a later authorized
sync. Run `node .flowforge/v41.mjs next` in a fresh session.
