# B08 · Draft library and resettable sample

## Scope

Tenant-scoped `flows`, versioned `drafts` and append-only `draft_ops`; list,
create, read, rename and conditional draft save; a namespaced synthetic sample
with a stable reset command; and the dashboard connected to those real lists,
search, reset confirmation and optimistic-concurrency feedback. D03 stays the
only design reference (bound as `spec`).

## Changed paths

- `supabase/migrations/20261217120008_tenant_flows_and_drafts.sql` — three
  tables, composite tenant keys, strict JSONB shape and size checks, forced RLS,
  API-only grants, one sample per workspace and namespace.
- `services/api/app/flows.py`, `services/api/app/routers/flows.py` — member reads
  and builder-or-above writes, `If-Match` compare-and-set, and the sample reset.
- `services/api/app/main.py` — the flows router is included.
- `services/api/tests/test_flows.py`, `services/api/tests/conftest.py` — F-001,
  F-002, stale save, role and foreign-workspace checks, rename conflict.
- `packages/contracts/openapi/openapi.json`,
  `packages/contracts/src/generated/openapi.ts` — regenerated from the app.
- `apps/web/src/lib/api/{flows.ts,client.ts}` — typed flow reads and commands,
  conditional headers.
- `apps/web/app/(app)/workspace/{page.tsx,actions.ts,flow-actions.tsx,workspace.module.css}`
  — real list, name search, create form, reset confirmation and rename form.
- `apps/web/src/components/shell/{app-shell,nav-drawer}.tsx`,
  `shell.module.css` — New workflow now leads to the real create form.
- `apps/web/tests/{drafts.spec.ts,shell.spec.ts}` — the new browser proof and the
  updated rail assertion.
- `scripts/web/signin-proof.mjs`, `scripts/checks/registry.json` — the shared
  live proof is batch-aware and eight B08 checks are registered.
- `docs/flows-and-drafts.md`, `evidence/B08/` — documentation and proof.

## Commands and results

| Command | Result |
| --- | --- |
| `npm run verify -- B08` | PASS run=b991776e4959fd97, 8 checks, 2 counted TAP tests, 0 skipped |
| `npm run api:test` | 64 passed (including F-001, F-002) |
| `npm run db:migrate` | 8 migrations apply twice, 13 tables, 36 policies, 9 functions |
| `npm run db:tenant-tests` | 17 passed |
| `npm run contracts:check` | match |
| `npm run typecheck:web` | exit 0 |
| `node scripts/web/signin-proof.mjs B08` | 41 Playwright tests, 11 B08 browser checks, exit 0 |
| `node scripts/web/secret-scan.mjs` | 24 client files, no secret material |

## Manual evidence

- `browser.json` (11 checks): sample row labelled Sample with
  `pending · not executable`, no run/execute/deploy control, a created draft in
  the real list, name search match and a real no-match state, a second tab
  renaming under the current revision, the stale form refused with a reload
  action, the refused write absent after reload, two resets completed, and the
  user's own workflow untouched.
- `live.json`: FastAPI on `127.0.0.1:8013`, migrations applied, a synthetic
  account created and removed, Playwright exit 0 over the full suite.
- Screenshots: `workspace-drafts-1440.png`, `workspace-reset-1440.png`.
- Invariants proved in pytest: a revoked session cannot read a draft with an
  unexpired token; a stale draft save returns 412 with the current revision and
  writes nothing; `draft_ops` grows by exactly one row per accepted change; a
  viewer cannot create, save or reset; a foreign workspace answers a neutral 404
  without leaking a name.
- Design decisions: the sample is an ordinary tenant row marked by
  `source_sample_key`, so reset never touches user flows; `executable` is a
  database check pinned to false, so no code path can make a draft runnable
  before B15; rename is a flow-level change and deliberately writes no
  `draft_ops` row, so the draft revision stays put; the rename message sits
  outside the disclosure so a conflict is visible after the panel collapses.

## Known limitations and next handoff

- Draft graph validation is structural (ids, arrays, size). Typed graph
  compilation, canonical digests and any execution arrive in B15.
- The sample fixture is one invoice workflow; additional fixtures belong to the
  batches that need them.
- Reset is builder-and-above, matching the role card; a viewer sees the sample
  read-only.
- The browser suite regresses the B07 shell checks on every run, so its evidence
  file is written per batch (`evidence/B07`, `evidence/B08`).
- Next batch: B09 (private preview and submission) — its D04 row is still
  PENDING; bind it as `spec` under the standing written-brief authorization
  before starting B09, and never pre-bind an ID this batch does not need.
