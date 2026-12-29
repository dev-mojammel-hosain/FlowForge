Outcome: PASS

# R04 · Enforce application session lifetimes (A4-03)

## Baseline

Before this repair `accounts.touch_session` extended `last_seen_at` on every
verified request, so polling, token refresh, stream keep-alive and repeated
`/session/open` calls extended a session indefinitely; there was no server-side
idle or absolute timeout, `step_up_at` existed but was never enforced, a stream
kept flowing after revocation/expiry, and the only 401 codes were `token_expired`,
`session_revoked` and `invalid_token`. `npm run check -- B05` and `-- B07` stop at
their live-service checks (local Supabase probe, browser sign-in proof) which are
not running in this environment; the directly runnable registered checks were
re-run and are recorded in `checks.json`.

## Changes

- `supabase/migrations/20261223120018_session_lifetimes_and_terminal_expiry.sql`
  (new) — `last_activity_at` (backfilled from `last_seen_at`), `expired_at`,
  `expire_reason` in (`idle`,`absolute`), pair check, `enforce_session_terminal`
  trigger (revoked/expired terminal, `first_seen_at` immutable, `last_activity_at`
  frozen once terminal or expired) with execute revoked from public/anon/authenticated.
- `services/api/app/config.py` — `session_idle_seconds=1800`,
  `session_absolute_seconds=43200`, `session_step_up_seconds=600`.
- `services/api/app/accounts.py` — `touch_session` decides expiry with server
  `now()` in the same statement as the touch (absolute anchor `first_seen_at`,
  idle anchor `last_activity_at`), marks an over-age session terminal, raises
  `SessionExpired(reason)`; `activity` flag; `session_valid`, `require_step_up`,
  `record_step_up`; `SessionState` carries the new fields.
- `services/api/app/dependencies.py` — `is_user_activity` (state-changing method
  and not a session command), 401 codes `session_idle_expired` /
  `session_absolute_expired`, and `stepped_up_identity` (`step_up_required`).
- `services/api/app/routers/session.py` — open never extends idle; response adds
  `last_activity_at`, `step_up_at`, `expired_at`, `expire_reason`,
  `idle_expires_at`, `absolute_expires_at`; `POST /session/step-up` (needs a
  configured verifier, fail-closed `503 reauth_unavailable`, bad proof
  `401 reauth_failed`) and `GET /session/step-up`.
- `services/api/app/main.py` (default `reauth = None`), `middleware.py`
  (`cache-control: no-store` on `/api/v1` responses that set no policy),
  `routers/sources.py` (stream re-checks `session_valid` before each chunk and
  stops on revoke/expiry).
- `services/api/tests/test_session_lifetime.py` (new, 8 tests);
  `packages/contracts/*` regenerated for the changed session response and routes.
- `docs` in `evidence/v4.1/R04/summary.md`.

## Commands and results

- `pytest tests/test_session_lifetime.py -q` — **8 passed** (`session-lifetime.log`).
- `npm run api:test` — **191 passed** (`api-suite.log`; includes B05 session tests
  and the B12 analysis tests).
- `npm run db:migrate` — 18 migrations apply twice with identical catalogs
  (39 tables, 112 policies, 13 functions) (`migrations.log`).
- `node scripts/db/run-tenant-tests.mjs` — **17 passed** (`tenant-isolation.log`).
- `node scripts/contracts/generate.mjs` — `CONTRACTS OK` (`contracts.log`).
- `node --test --test-reporter=tap apps/web/tests/auth-guard.test.mjs` — exit 0.
- `tsc -p apps/web/tsconfig.json --noEmit` — exit 0.
- `node scripts/web/build.mjs` — exit 0 (`b12-web-build.log`).
- `npm run check -- B05` — fails only at `scripts/api/session-probe.mjs` (live
  local Supabase not running); all runnable registered checks were re-run
  directly and pass (`b05-replay.log` keeps the attempt).
- `npm run check -- B07` — fails only at `scripts/web/signin-proof.mjs` (live
  app/browser not running); auth-guard and typecheck pass (`b07-replay.log`).

## Boundary and behaviour results

- Idle: 29m59s aged activity → 200 and the read did not move `last_activity_at`;
  exactly at 30m the touch predicate `now() < last_activity_at + 1800s` is false
  (evaluated in one transaction); 30m02s → 401 `session_idle_expired`, row
  `expired_at` set, `expire_reason='idle'`; a refreshed token and `/session/open`
  replay still 401.
- Absolute: `first_seen_at` 11h59m58s old with recent activity → 200; exactly at
  12h the predicate is false; 12h02s with activity 5s old → 401
  `session_absolute_expired`, `expire_reason='absolute'`.
- Non-extension: 3× `GET /me`, 3× `POST /session/open` and a refreshed token left
  `last_activity_at` unchanged; one `POST /workspaces/{id}/flows` advanced it.
- Terminal: trigger refuses clearing `expired_at`/`expire_reason`, rewriting the
  reason, moving `last_activity_at` or `first_seen_at` (CheckViolation); a second
  user's session stayed 200 while the first expired.
- Role removal: workspace read 404, `/me` 200 with empty memberships; both
  responses carry `cache-control: no-store`.
- Stream: `session_valid` false after revoke and after idle expiry; the route
  delivered only the first 65,536 bytes of a 204,800-byte window once the check
  failed between chunks.
- Step-up: no verifier → 503 `reauth_unavailable`; no stamp → 401
  `step_up_required`; wrong proof → 401 `reauth_failed`; refreshed token without
  proof → 401 `step_up_required`; verified proof → 200; 10m02s old stamp → 401
  `step_up_required`.
- Workers: `workers/src/index.ts` and `services/api/app/temporal_worker.py` hold
  no user session, so background work cannot inherit an indefinite user session.

## Measured values

- API suite 191 passed (was 183 before R04); new focused tests 8.
- Migrations 18 files, 39 tables, 112 policies, 13 functions.

## Residual risks

- Production must set `app.state.reauth` to a real reauthentication verifier; the
  default fails closed with 503. The verifier is a seam for the v4 action batches,
  not a Supabase password flow yet.
- Only state-changing requests are activity, so a purely read-only session idles
  out after 30 minutes by design.
- The live Supabase probe and browser sign-in proof could not run here; recorded as
  unproven scope, not as passes.
- A stream is cut between chunks (up to one 64 KiB chunk after expiry) and the
  client sees an early close after the headers were sent.

## Rollback

Revert the edited Python files and the migration; the new columns and trigger are
additive, no existing data is deleted. Existing rows received
`last_activity_at = last_seen_at` in the migration.

## Next handoff

Next selector item is R05; start a fresh session and run
`node .flowforge/v41.mjs next`. Notion sync remains pending (no repair rows in the
progress data source).

