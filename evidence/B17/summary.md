# B17 · Safe list editor and scenarios — PASS

Run `decdc2db35eaf1ab` (scope `dcefef69bb45345d`), started 2026-12-24 14:08:35 +06:00 and verified
before the 17:00 cutoff. `npm run verify -- B17` **PASS**: 9 registered checks, 21 counted tests,
0 skipped (raw output `verify.log`, report `verification.json`).

## Scope delivered

1. **Migration** `supabase/migrations/20261224120021_versions_scenarios_test_reports.sql`:
   `app.versions` (immutable envelope, canonical hash, both identities, unique version number per
   flow, update refused by `app.reject_version_mutation()`), `app.scenarios` (typed `inputs`,
   computed `expected`, `computed_revision`, compare-and-set `revision`, unique name per flow,
   bounded JSONB) and `app.test_reports` (verifier, status `not_run`, append-only outcome). Forced
   RLS, tenant policies for `flowforge_api`, no browser grants. Applied cleanly twice on throwaway
   databases (21 files) and forward-applied to the populated development database by the proof
   driver's real migration step.
2. **`services/api/app/scenarios.py`**: typed sample-value validation against the pinned capability
   output schema of the family (`bill.amount_minor` integer money, `bill.currency` `^[A-Z]{3}$`,
   dates, strings; floats and booleans refused; `capability_schema.EXPRESSION` refuses pasted
   `${}`, `{{}}`, `eval(`, `javascript:`, `data:`, `file://`, `http(s)://`), deterministic
   expectation walk of the closed `flowforge.arg/1` grammar over the compiled draft (path, effects,
   rendered `money_2dp` message text, `rows`/`messages`, boundary cases, first threshold condition).
   A mismatch or missing currency or missing sample blocks before any effect; a draft that does not
   compile yields no expectation. CRUD: member list, builder create/preview/update/delete with
   If-Match revision, current-ETag 412 and duplicate-name 409.
3. **`services/api/app/routers/scenarios.py`** (registered in `main.py`): the four contract routes
   `GET/POST /api/v1/workspaces/{workspace_id}/flows/{flow_id}/scenarios`,
   `PATCH/DELETE /api/v1/workspaces/{workspace_id}/scenarios/{scenario_id}` plus one protected
   read-only `POST …/flows/{flow_id}/scenarios/preview` used by the editor's boundary-case
   generator (documented design decision: no existing read can evaluate unsaved sample values).
4. **`services/api/tests/test_scenarios.py`**: 3 async tests covering the boundary cases
   99,999 / 100,000 / 100,001 cents (1 row 0 messages; 1 row + “Review invoice INV-044 for USD
   1000.00”; both), `gte → gt` moving only equality, seven typed refusals with their exact field
   paths, currency mismatch and missing currency blocking with no effects, a money draft without
   policy currency refusing to save, the immutable version envelope, the `not_run` report row,
   viewer 403, anonymous 401, foreign neutral 404 and stale 412 with ETag.
5. **Contracts**: OpenAPI snapshot and generated TypeScript client regenerated
   (`node scripts/contracts/generate.mjs --write`).

## Changed paths

- `supabase/migrations/20261224120021_versions_scenarios_test_reports.sql` (new)
- `services/api/app/scenarios.py`, `services/api/app/routers/scenarios.py` (new), `services/api/app/main.py`
- `services/api/tests/test_scenarios.py` (new)
- `packages/contracts/openapi/openapi.json`, `packages/contracts/src/generated/openapi.ts`
- `apps/web/src/lib/editor-rules.ts` (new), `apps/web/src/lib/api/scenarios.ts` (new),
  `apps/web/src/lib/api/flows.ts` (draft read, compile, conditional save),
  `apps/web/src/lib/api/client.ts` (typed field issues on a rejected call)
- `apps/web/app/(app)/workspace/flows/[flowId]/edit/{page.tsx,workflow-editor.tsx,actions.ts,editor.module.css}` (new)
- `apps/web/app/(app)/workspace/page.tsx`, `apps/web/app/(app)/workspace/workspace.module.css`
- `apps/web/src/motion/inventory.ts`, `apps/web/tests/editor-rules.test.mjs` (new),
  `apps/web/tests/editor.spec.ts` (new), `scripts/web/seed-editor.py` (new)
- `scripts/checks/registry.json`

## Web editor and motion

6. **Web editor (D07)** at `/workspace/flows/[flowId]/edit`: guarded server page loading flow,
   draft, scenarios and a real compile; client island `workflow-editor.tsx` with a 280 px step
   navigator (240 px at 1280, keyboard ArrowUp/ArrowDown), inspector that owns the selected step
   (operation with version, provenance chips shaped and labelled for variable, confirmed constant,
   secret handle, typed expression and unresolved mapping), readable comparator radios that keep
   their target, exact-decimal threshold entry stored as integer minor units, boundary table
   highlighting only the affected row, simulation-target selector from the policy allowlist,
   inline diagnostics, Undo/Redo with Ctrl+Z/Ctrl+Shift+Z, save by If-Match revision, visible
   conflict banner with “Load revision N” recovery, evidence drawer reading the linked citations,
   saved-scenario table with expected effects and status pill, typed scenario form with per-field
   diagnostics, boundary-case generator, inline delete confirmation and a disabled Run control.
   `src/lib/editor-rules.ts` holds the pure rules; `apps/web/tests/editor-rules.test.mjs` has 12
   node:test cases. Workspace list gained an “Open editor” link.
7. **Motion inventory**: five entries (`editor-steps`, `editor-inspector`, `editor-comparison`,
   `editor-evidence-drawer`, `editor-scenario-panel`) with tiers 120/180 ms and the 1 ms reduced
   equivalent; `inventory.test.mjs` still passes (19 tests with the rules suite).
8. **Browser proof** `apps/web/tests/editor.spec.ts` + synthetic fixture
   `scripts/web/seed-editor.py`: 25 recorded checks, screenshots `editor-1440.png`,
   `editor-768.png`, `editor-390.png`, `editor-reduced.png` and `browser.json` in this folder.

## Commands and results (this run)

- `node scripts/db/migrations.mjs` → exit 0, 21 files, identical catalogs.
- `node scripts/db/run-tenant-tests.mjs` → exit 0, 17 passed.
- `node scripts/api/run-tests.mjs` → exit 0, 205 passed (includes the 3 new scenario tests).
- `node scripts/contracts/generate.mjs` → exit 0 (drift 0 after regeneration).
- `node scripts/web/build.mjs` → exit 0; route table includes `/workspace/flows/[flowId]/edit`.
- `node scripts/web/secret-scan.mjs` → exit 0 (this check rewrites `evidence/B07/bundle-scan.json` by design).
- `node --test --test-reporter=tap apps/web/tests/editor-rules.test.mjs apps/web/tests/inventory.test.mjs` → 19 passed.
- `node node_modules/typescript/bin/tsc -p apps/web/tsconfig.json --noEmit` → exit 0.
- `npm run verify -- B17` → PASS (9 checks, 21 tests, 0 skipped), `evidence/B17/verification.json`.

## Manual evidence

- Inspected `editor-1440.png`, `editor-768.png` and `editor-390.png`: no clipped text, no overlap
  and no page-level horizontal scroll. At 768 the inspector replaces the navigator with a visible
  return control whose click returned focus to the `large` step (`data-step-id` asserted). At 390
  the scenario table scrolls inside its own `overflow-x: auto` region; the document does not scroll
  horizontally.
- The saved scenarios show `stale` after a later draft save — the truthful computed state
  (`computed_revision` older than the draft revision), asserted through the browser flow.

## Design decisions

- Sample values live in `app.scenarios.inputs` and are typed against the producer schema; the
  editor distinguishes them from variables (`{ref}`) inside steps, which is why the labels read
  “sample value”, “Variable”, “Confirmed constant”, “Secret handle”, “Typed expression”,
  “Unresolved mapping”.
- The evidence drawer renders the draft's `layout.evidence` link records (node → answer/citation
  references with timecodes and segment ids from the same workspace). The layout is design-space
  data excluded from the canonical identity, is never touched by node edits, and survives undo and
  redo. No new column was added to `flows`.
- A compiled decision carries the epoch of the last save; any edit, undo or redo makes it stale
  until a fresh save recompiles, so a result is never shown as current after user activity.
- `POST …/scenarios/preview` is the one route beyond the printed contract; it writes nothing,
  needs builder role and exists because no existing read can evaluate unsaved sample values.
- The comparator is a labelled radio group rather than a symbol, so it is operable with Space and
  ArrowRight, and the boundary table marks the moved row with `data-affected`.

## Known limitations

- Scenario execution is disabled by design; `app.test_reports` stores only the `not_run` shape and
  no verifier run was performed (B18 owns the persistent simulator).
- The boundary generator and expected effects are deterministic computations over the closed
  grammar, not a simulation; no provider, connector or network call is made.
- The scenario form offers the invoice sample fields; a lead draft needs the same typed field list
  extended (the API already accepts any produced field).
- The running API on the dev workstation was started for this session: Docker Desktop was not
  running at session start and was started before the local Supabase stack.

## Next handoff

B18 · Persistent simulation and recovery. Use the saved scenario expectations (`rows`, `messages`,
rendered message text, blocked reasons) as the reference for the isolated initial state per
comparison, force the crash between append and receipt, and keep the repeated-command and
repeated-business-key cases separate. Migration 21 has already applied forward to the development
database; no reset is needed.
