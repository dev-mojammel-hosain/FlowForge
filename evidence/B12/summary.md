# B12 · Durable local analysis jobs

## Scope

A consented, verified source is planned into disjoint 60-second cores with at
most two seconds of clipped context, stored with a deterministic analysis id
and per-window checkpoints. A leased outbox dispatcher starts one Temporal
workflow per job; the Python worker registers a control queue and a separate
heavy queue, heartbeats each activity and records an idempotent checkpoint so a
restarted worker completes the same attempt without duplicating a row. Progress
is computed from stored windows only, and an authenticated Next.js event stream
emits snapshots from authorized API reads. Observation adapters are local: an
explicit simulated fixture, or a local command over provisioned weights behind
an accepted manifest. Missing weights stop the job as unavailable; a public
provider or hosted Temporal is refused at configuration.

## Changed paths

- `supabase/migrations/20261217120011_tenant_analysis_jobs.sql` — analyses,
  windows, checkpoints, key versions, secret references, model manifests, RLS,
  narrowed grants and the worker-only pending-workspace function.
- `services/api/app/analysis.py` — deterministic ids, window planning, create,
  read, paged coverage, scoped retry, checkpoints, progress, outbox lease and
  dispatch, idempotency receipts, simulated and local adapters.
- `services/api/app/routers/analyses.py` — create, read, coverage and retry
  routes with `Idempotency-Key` replay handling.
- `services/api/app/analysis_workflow.py` — deterministic workflow definition
  (sandbox-safe, activities by name).
- `services/api/app/temporal_worker.py` — heartbeat activity, dispatcher loop,
  control/heavy workers on `flowforge-control` and `flowforge-analysis`.
- `services/api/app/config.py` — offline switch, provider guard, local roots and
  loopback Temporal discovery.
- `apps/web/app/api/workspaces/[workspaceId]/analyses/[analysisId]/events/route.ts`
  — cookie-authenticated SSE snapshots from authorized API reads.
- `scripts/local/offline-assets.mjs`, `services/api/offline-assets.lock.json`,
  `tests/offline-assets.test.mjs` — checksummed setup verification; nothing is
  downloaded.
- `services/api/tests/test_analysis.py` (new), `scripts/checks/registry.json`,
  `packages/contracts/*` (regenerated), `requirements*.txt` (temporalio pinned),
  `services/api/.env.example`, `workers/src/index.ts`.

## Commands and results

- `node scripts/db/migrations.mjs` — 11 migrations applied twice to throwaway
  databases with identical catalogs (32 tables, 91 policies, 10 functions).
- `node scripts/db/run-tenant-tests.mjs` — 17 passed.
- `node scripts/api/run-tests.mjs` — 76 passed (70 existing + 7 analysis tests
  minus overlap); includes F-081.
- `node --test tests/offline-assets.test.mjs` — 5 passed.
- `node scripts/contracts/generate.mjs --write` then check — snapshot and client
  match.
- `npm run typecheck:web` — clean; `node scripts/web/build.mjs` — built, and the
  route table lists `/api/workspaces/[workspaceId]/analyses/[analysisId]/events`.
- `node scripts/web/secret-scan.mjs` — clean.
- `npm run verify -- B12` — **PASS run=306b56caa453506d**, 8 checks, 7 counted
  TAP tests, 0 skipped.

## Manual evidence

- `evidence/B12/verification.json` — registered check results.
- `evidence/B12/temporal-worker-probe.txt` — the real Temporal Python worker
  registered the control and heavy queues against the local dev server at
  127.0.0.1:7233.
- F-081 runs with `socket.connect` and name resolution blocked outside loopback;
  the recorded egress attempt list is asserted empty after the whole simulated
  workflow. A restarted worker leaves exactly one `started` checkpoint for the
  interrupted attempt; a bad weight digest raises before a command can run; a
  public provider URL, `analysis_offline=false` and a hosted Temporal address
  all raise `ValidationError`.

## Known limitations

- No local model, FFmpeg, Tesseract or whisper.cpp asset is provisioned on this
  host; `npm run offline:setup` reports all five as unavailable, so real local
  inference is not exercised. The simulated adapter is labelled `simulated` and
  never reports a finding.
- The workflow's orchestration logic is exercised in-process; the live Temporal
  proof covers worker registration and sandbox determinism, not a full workflow
  execution through the cluster. The full pipeline recheck belongs to B19.
- The dispatcher enumerates due workspaces through a worker-only definer
  function and caps delivery at five attempts before marking a row failed.
- The Node event stream polls once a second and does not implement
  `Last-Event-ID` resume.

## Next handoff

B13 follows the ledger. The analysis tables, checkpoint uniqueness, outbox
lease and adapter boundary are the seams a later observation, review or export
batch should extend; do not restyle unrelated screens.
