# B15 · Typed graph compiler and canonical digests

## Scope

A draft revision now compiles to `flowforge.ir/1`: a closed typed graph with one
start input, directed acyclic edges, named condition ports, one terminal `finish`,
typed references that only read a dominating producer, a `before_effects` policy
with a business key, and bounded size (`<= 30` nodes, `<= 50` edges, `<= 10`
terminal paths, `<= 5` effects per path). Compilation returns blocking issues or
canonical bytes and two SHA-256 identities: `decision_identity` over the
executable projection (trigger, policy, sorted nodes and edges) and
`workflow_identity` that additionally covers the human name. Design coordinates
and labels stay outside the decision identity.

The earlier block (`blocked.md`) was resolved by the owner choosing option (a):
extend the single `flowforge.arg/1` dialect with explicit `literal`, `ref`,
`concat`, `money_2dp` and allowlisted predicate nodes, then insert immutable
capability revisions that match the IR instead of translating IR expressions at
compile time. The pinned revisions are `input.document@3`, `input.record@2`,
`invoice.extract@4`, `condition.if@3`, `sheets.append@3`, `slack.post@3` and the
existing `finish@2`.

The builder-only route `POST /api/v1/workspaces/{workspace}/flows/{flow}/validate`
returns `valid` with issues or identities, refuses stale revisions (412), stores
one immutable `app.flow_projections` row per flow and draft revision when asked to
approve (idempotent; a differing stored identity answers `409
projection_immutable`), and refuses non-empty `scenario_ids` with `422
scenario_run_unavailable` rather than ignoring them.

## Changed paths

- `services/api/app/ir.py` (new) — closed IR structure, DAG/branch/dominance,
  argument validation through `capability_schema`, policy and currency checks,
  canonical bytes and identities.
- `services/api/app/capability_schema.py` — expression nodes (`ref`, `literal`,
  `concat`, `money_2dp`, predicate), dotted reference names, ordering predicates
  require integer operands, a sibling `currency` reference is accepted for money.
- `services/api/app/flows.py` — `ProjectionView`, `ProjectionConflict` and
  `validate_draft` (role check, revision compare-and-set, immutable insert).
- `services/api/app/routers/flows.py` — validate route and request/response models.
- `supabase/migrations/20261223120017_ir_expression_capability_revisions.sql`
  (new) — eight immutable revisions with catalog chunks, `app.flow_projections`
  with forced RLS and API select/insert grants only.
- `services/api/tests/fixtures/ir/{invoice,lead}.json` (new) — the two reference
  graphs pinned to the revisions above.
- `services/api/tests/test_ir.py` (new) — F-028, F-090, E42 and strict JSON.
- `services/api/tests/test_ir_route.py` (new) — route role, stale, scenario,
  approval, idempotence and immutability.
- `services/api/tests/test_proposals.py`,
  `services/api/tests/test_capability_arguments.py` — re-pinned to the new latest
  revisions (`invoice.extract@4`, `sheets.append@3`, `slack.post@3`) and the
  condition assertions rewritten for the predicate grammar without relaxing them.
- `packages/contracts/ir/flowforge-ir-1.json` (new, Python-built vectors),
  `packages/contracts/src/ir/flowforge-ir-1.generated.ts` (new, generated),
  `packages/contracts/openapi/*` and `src/generated/openapi.ts` (regenerated).
- `scripts/contracts/{build_ir_vectors.py,generate-ir.mjs,ir-validator.template.ts}`
  (new), `tests/ir-parity.test.mjs` (new), `scripts/checks/registry.json`,
  `docs/flow-ir.md` (new).

## Commands and results

- `npm run api:test` — **183 passed** (includes `test_ir.py`, `test_ir_route.py`,
  re-pinned R03/proposal tests).
- `node --test tests/ir-parity.test.mjs` — **4 passed**.
- `node scripts/contracts/generate-ir.mjs` — `IR CONTRACTS OK (4 vectors, 5 negatives)`.
- `node scripts/db/migrations.mjs` — 17 migrations applied twice with identical
  catalogs (39 tables, 112 policies, 12 functions).
- `node scripts/db/run-tenant-tests.mjs` — **17 passed**.
- `node scripts/contracts/generate.mjs` — `CONTRACTS OK`.
- `tsc --noEmit --strict --exactOptionalPropertyTypes --noUncheckedIndexedAccess`
  on the generated validator — exit 0.
- `npm run verify -- B15` — `PASS B15 run=f6ae0dccadec8a13 checks=6 tests=2
  skipped=0` (log in `verify.log`, artifact `verification.json`).

The verification runner reports `testsRun: 0` for the Node-based checks because it
only parses pytest counts; the actual Node counts were 4 parity tests and 0 for
the generator and contracts drift checks (they exit 0 on success).

## Decisions

- `date` is an output kind that satisfies a string expectation (`_kind_matches`).
- `fields` is optional on the invoice `sheets.append@3` so the existing R03
  proposal matrix keeps exercising the same row guards; the IR fixtures still
  declare it.
- `score` is an integer field but not money, so it does not require a policy
  currency.
- Literal Slack destinations must be listed in `policy.allowed_targets`; the
  fixtures list `ledger`/`finance` and `sales`.
- The app is inferred from the graph (`input.record` ⇒ lead-qualification,
  invoice input/extract ⇒ invoice-intake, mixed ⇒ `app_mismatch`).
- The generated TypeScript module is a transport-side structural guard; the
  Python compiler remains the authority for arguments, provenance and policy.

## Known limitations

- Scenario runs are not executed here; non-empty `scenario_ids` answers 422.
- `npm run typecheck` at the repo root still reports pre-existing `apps/web`
  errors under the root config; B14 used `typecheck:web`, and the generated
  validator was type-checked under strict flags.
- Notion sync for the ledger rows stays blocked: the `FlowForge progress` data
  source has no repair rows (`R02`, `R03` exact-Key lookup = 0 rows); creating
  rows is not permitted.
- The earlier UI repair (`apps/web/tests/shell.spec.ts` 420 → 400, D02) is
  unaffected by B15 and still pending.

## Next handoff

- Start a fresh authorized session and dispatch the next item with
  `node .flowforge/v41.mjs next`; B15 is complete in the ledger.
- Owner action needed: add repair rows `R01`–`R08` to `FlowForge progress`, then
  sync R02, R03 and B15 by exact Key from the unchanged ledger.

