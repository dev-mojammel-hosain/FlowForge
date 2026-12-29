# B16 · Evidence review and clarification — PASS after the authorized repair

Final run `cdb49c0c04d8a0d1` (scope `dee34f65c74e067c`), started 2026-12-23 22:51:46 +06:00.
`npm run verify -- B16` **PASS**: 11 registered checks, 38 tests, 0 skipped, including the live
browser proof on the local Supabase, FastAPI and Next.js stack (19 browser checks) and the
migration 18 upgrade proof on disposable databases. Raw output: `verify-run-3.log`;
evidence: `verification.json`, `browser.json`, `live.json`, `review-1440.png`, `review-768.png`,
`review-390.png`, `review-reduced.png`.

**History, kept as recorded.** An earlier run `0f00a7ddb5c425c4` passed its 8 checks and was
blocked on the browser proof because migration 20261223120018 failed to re-apply to the
populated development database (`version_conflict`). Under the permanent autonomy rule
(`.clinerules/05-flowforge-autonomy.md`) the unapplied migration's backfill was corrected to
advance `version`, the session rows were backed up and preserved, and the repair is recorded
in `evidence/maintenance/2026-12-23-migration-18-upgrade/summary.md`. The blocked record
below is retained unchanged as history; the resolution supersedes it.

## Scope delivered

1. **Migration** `supabase/migrations/20261223120020_questions_answers_feedback.sql`:
   `app.questions` (field path, reason, prompt, candidates, citations, evidence digest, state,
   revision, resolved operator/value/currency, consent revision, supersession), `app.answers`
   (append-only revisions with selected choice, value, evidence ids, author, supersedes) and
   `app.feedback` (private notes). Forced RLS, tenant policies for `flowforge_api`, no browser
   grants. Clean and repeated application proved on two throwaway databases (20 files,
   42 tables, 120 policies, 13 functions).
2. **`services/api/app/review.py`**: deterministic claim parsing (`over $1,000` → strict,
   `$1,000 or more` → inclusive), one question only when operators compete on one amount
   (a single claim never becomes a policy), boundary rows where `gt` changes only equality,
   adjacent identical observation merging with contradictory text kept apart, uncovered
   intervals including the missing tail, idempotent question materialisation keyed by an
   evidence digest (new evidence adds a revision and supersedes an open one), and
   `record_answer` with builder role, question-revision fence (`409 revision_conflict`),
   superseding revisions, draft-proposal invalidation (`answer_superseded`) and feedback.
3. **Routes** (`services/api/app/routers/review.py`, registered in `main.py`):
   `GET /api/v1/workspaces/{workspace_id}/analyses/{analysis_id}/review` (member read: the one
   protected exact read the UI needs, since the existing analysis read only returns question
   strings) and `POST …/analyses/{analysis_id}/answers` (builder). Anonymous 401, viewer
   answer 403 `insufficient_role`, foreign workspace neutral 404.
4. **Behaviour tests** `services/api/tests/test_review.py` — F-016, F-020, F-087 plus
   authorization and pure-rule tests (6 passed).
5. **Contracts**: OpenAPI snapshot and generated TypeScript client regenerated
   (`node scripts/contracts/generate.mjs --write`).
6. **Web surface**: `apps/web/src/lib/review-payload.ts` (shared parser), `src/lib/api/review.ts`
   (server client), `src/lib/evidence-rules.ts` (timecode, clamped seek, expired citation rule,
   boundary rows, ordered snapshot, virtual window, SSE framing), the guarded page
   `/workspace/analyses/[analysisId]/review` with the D05 evidence studio (graphite player with
   the typeset invoice crop, mint played portion, controls, full-width ruler, virtualized
   64 px transcript, status chips with dot + label, trace from crop to the selected line,
   preserved playhead) and the D06 rule panel (prompt, two timestamped quotes on one mono
   column, three unselected choices, mono right-aligned boundary table, one primary Confirm
   rule, confirmed rule chip, regeneration diff with locked destination, Accept change /
   Keep mine / private feedback, blocker list). SSE plus polling fallback against a same-origin
   review proxy route; server action `answerQuestionAction`.
7. **Motion inventory**: four new entries (`evidence-player`, `evidence-timeline`,
   `evidence-trace`, `evidence-question`) with trigger, tier, reduced equivalent and named test.
8. **Browser fixtures prepared but not executed**: `scripts/web/seed-review.py` and
   `apps/web/tests/review.spec.ts`.

## Commands and results (this run)

- `node scripts/api/run-tests.mjs` → exit 0 (includes the 6 new review tests).
- `node scripts/db/migrations.mjs` → exit 0, 20 files, identical catalogs.
- `node scripts/db/run-tenant-tests.mjs` → exit 0, 17 passed.
- `node scripts/contracts/generate.mjs` → exit 0 (drift 0).
- `node --test --test-reporter=tap apps/web/tests/evidence-rules.test.mjs apps/web/tests/inventory.test.mjs` → 13 passed.
- `node node_modules/typescript/bin/tsc -p apps/web/tsconfig.json --noEmit` → exit 0.
- `node scripts/web/build.mjs` → exit 0; route table includes `/api/workspaces/[workspaceId]/analyses/[analysisId]/review` and `/workspace/analyses/[analysisId]/review`.
- `node scripts/web/secret-scan.mjs` → 26 client files scanned, no secret material (this check rewrites `evidence/B07/bundle-scan.json` by design).
- `npm run verify -- B16` → PASS, `evidence/B16/verification.json`; raw output in `evidence/B16/verify.log`.

## Blocker: the live browser proof could not run

`node scripts/web/signin-proof.mjs B16 apps/web/tests/review.spec.ts` exited 1 during its own
migration step against the local dev database (`evidence/B16/proof-attempt.txt`):
`psycopg.errors.SerializationFailure: version_conflict` raised by `app.enforce_version()`.

Cause, narrowed by inspection of the live database (read-only):
- `app.session_controls` in the dev database has 15 rows and no `last_activity_at` column, so
  migration `20261223120018_session_lifetimes_and_terminal_expiry.sql` (R04) has never been
  applied there.
- That migration's backfill `update app.session_controls set last_activity_at = coalesce(…)
  where last_activity_at is null` updates existing rows without incrementing `version`, and the
  `session_controls_version` trigger (`enforce_version`, migration 04) refuses any update whose
  `version` is not `old.version + 1`. Applying each migration file in order with a read-only
  error report confirmed the first failure is exactly file 18.
- Every throwaway database used by the pytest fixtures starts empty, which is why the clean
  path passes and the upgrade path fails.
- The rows belong to real local accounts (3 users in `auth.users`, zero orphaned rows), so
  deleting them to pass is not acceptable. The old migration was not edited.

## Smallest resume action

1. Authorize one narrow repair (R item) for the upgrade path of migration 18 — for example
   `set last_activity_at = …, version = version + 1` in that backfill (or an equally safe
   forward fix) — because editing a closed repair's migration is outside B16's scope.
   Alternative: supply an authorized fresh local database for the browser proof.
2. Resume B16 (`start B16`), then run `node scripts/web/signin-proof.mjs B16` (the review spec
   is already written and seeds its own synthetic analysis). If the full suite is too long,
   diagnose with `node scripts/web/signin-proof.mjs B16 apps/web/tests/review.spec.ts` first,
   then register the browser proof check and re-run `npm run verify -- B16`.
3. Capture the four screenshots the spec writes (`review-1440.png`, `review-768.png`,
   `review-390.png`, `review-reduced.png`) and inspect them for clipping, overlap, horizontal
   scrolling and layout shift before `done B16`.

## Known limitations in what was delivered

- The studio is a typeset fictional invoice crop driven by the stored timeline, not decoded
  media: real segment observation still belongs to the worker pipeline (B12/B13/R08), and the
  prepared spec has never run end to end in this session.
- "Expired clip" and "access withdrawn" states are proven by the API tests (F-016) and by unit
  rules; they were not part of the prepared browser spec.
- The trace fade-out is immediate on deselect (the path unmounts) while the fade-in is the
  declared 140 ms; recorded here as a design decision.

