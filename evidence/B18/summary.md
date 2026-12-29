# B18 · Persistent simulation and recovery — PASS

Run `b2f6b9c14fc99264` (scope `e18b7b88b812328a`), started 2026-12-28 18:05:29 +06:00 in
session `20261228T180318-332327`. `npm run verify -- B18` result is recorded at the end of
this file and in `verification.json`.

## Scope delivered

1. **Migration** `supabase/migrations/20261228120023_simulation_effects_claims_and_reports.sql`:
   `app.simulations` (compiled snapshot, ordered per-scenario plan, cursor, outcomes, report
   link), the effect ledger `app.effects` and `app.effect_attempts` (stable `effect_key`,
   node, slot, provider, canonical `request_digest`, restricted `payload`, state, lease fence,
   attempt number, marker, receipt link), the isolated durable provider substitute
   `app.sim_rows` and `app.sim_messages`, and versioned `app.business_claims` (scope, key,
   `claim_version`, owning `effect_key`). `app.test_reports` gained `simulation_id` and
   `result_digest` with a unique index so one simulation has at most one immutable report.
   Every new table is forced-private with member-scoped API policies, workspace-scoped worker
   policies and no browser grant; the worker may insert but never update a report.
2. **`services/api/app/simulation.py`**: the compiled snapshot becomes a durable plan
   (taken path, chosen branch port, ordered effects, business key, request digest); the
   effect lifecycle is intent → lease fence + unique attempt → provider write committed in its
   own transaction → read-back verification of marker and payload → receipt; a dependent
   notification requires a *verified* predecessor and records the receipt it waited for; a
   business key claimed by another effect is either an exact duplicate (returns the earlier
   identity) or a conflict (blocks for review); a scenario whose currency is missing or
   mismatched stops before any effect; the report compares expected with actual (`rows`,
   `messages`, `path`, message text) and names skipped reasons.
3. **`services/api/app/simulation_workflow.py`** and **`temporal_worker.py`**: a sandbox-safe
   `SimulationWorkflow` that asks the `flowforge-simulation` queue for one committed step at a
   time, and a `simulation_step` activity on its own queue (`simulation_worker_spec`), never
   sharing the single heavy analysis slot.
4. **`services/api/app/routers/simulations.py`** (registered in `main.py`):
   `POST /api/v1/workspaces/{workspace_id}/flows/{flow_id}/simulate` (builder only; refuses a
   missing confirmation, a stale draft revision, an uncompilable draft and a live target) and
   `GET /api/v1/workspaces/{workspace_id}/test-reports/{report_id}` (authorized member).
5. **`services/api/tests/test_simulation.py`** (6 tests) covering F-029, F-089, E03 and E43.
6. **Contracts** regenerated for the two new routes; `scripts/checks/registry.json` B18 entry;
   `scripts/api/run-tests.mjs` accepts focused pytest targets; the verification runner's
   per-check ceiling follows the longer real suite.

## Commands and results (this run)

- `python -m pytest tests/test_simulation.py -q -s` → **6 passed** in 25.64 s
  (`amendment-proof.log`).
- `node scripts/api/run-tests.mjs` → **217 passed** in 583.80 s.
- `node scripts/db/migrations.mjs` → 23 migrations apply twice, identical catalogs
  (52 tables, 169 policies, 17 functions).
- `node scripts/db/run-tenant-tests.mjs` → 17 passed.
- `node scripts/contracts/generate.mjs` → `CONTRACTS OK`.
- `npm run verify -- B18` → **PASS run=b2f6b9c14fc99264 checks=8 tests=2 skipped=0**, every
  check exit 0 (focused simulation 26.7 s, API suite 539.3 s, migrations 32.1 s, catalog
  isolation 20.7 s, contracts 9.6 s, web typecheck 13.4 s, web build 58.0 s, bundle scan
  1.9 s). `verification.json` holds the report; the two counted TAP tests come from the
  migrations check, and the pytest counts are in `amendment-proof.log`.

## v4.1 amendment proof (`amendment-proof.log`, measured)

Same three cent amounts under each confirmed rule, each in its own isolated simulation
(`provider_calls` 0 everywhere):

| New invoice amount | Rule | Rows | Messages | Branch taken |
|---|---|---:|---:|---|
| INV-043 · 99,999 cents | gte | 1 | 0 | false |
| INV-044 · 100,000 cents | gte | 1 | 1 | true |
| distinct · 100,001 cents | gte | 1 | 1 | true |
| INV-043 · 99,999 cents | gt | 1 | 0 | false |
| INV-044 · 100,000 cents | gt | 1 | 0 | false |
| distinct · 100,001 cents | gt | 1 | 1 | true |

- **Isolated initial state per comparison**: the gte and gt runs are different simulations
  with their own provider rows (3 rows each, disjoint) and their own claims, so duplicate
  protection could not hide the equality change; a stale expectation under the new draft is
  reported as a difference (`messages` 1 → 0, `path`, `message_text`) instead of passing.
- **Crash window**: after the crash the simulation shows `rows=1`, the append effect
  `committed` on attempt 1, `messages=0`, `reports=0`, state `running`. After the restart:
  `rows=1`, append `verified` on attempt 2, `post_message` `verified`, the message's
  `verified_receipt` equals the append's receipt id, attempts `[1 committed, 1 verified,
  2 verified]`, report `passed`, `provider_calls=0`.
- **Duplicate command**: the same request returns `created=false` with the same report and
  counts `[1 row, 1 message, 1 report]`.
- **Repeated business key** (separate test): an exact duplicate scenario is `duplicate`
  (`business_duplicate`) with 0 rows and 0 messages, while the same key with a different
  amount is `blocked` (`business_key_conflict`) with 0 rows and 0 messages; the first
  scenario keeps its single row and message.
- **Currency**: a mismatched (`EUR`) and a missing currency both stop before effects —
  status `blocked`, reasons `currency_mismatch` and `missing_input`, and the database shows
  zero rows, zero messages and zero effects for that simulation.
- **No real providers**: the F-029 test blocks non-loopback sockets and asserts no attempt was
  made; `costs.provider_calls` and `costs.billable_calls` are 0 in every report.

## Design decisions

- A simulation is deduplicated by its own request digest, so one command is one job; every
  distinct comparison is therefore a fresh simulation. That keeps duplicate protection from
  masking a branch change and is why the gte and gt runs never share provider rows.
- The notification is a separate effect that refuses to run until its predecessor's receipt
  is verified, and it stores the receipt id it waited for. An unknown disposition therefore
  blocks the dependent action rather than sending.
- The substitute knows exactly two targets (`ledger`, `finance`). Any other effect target is
  refused at simulate time with `live_target_refused` rather than being faked, and the
  request must carry `confirm: "simulate"`.
- The report is written once per simulation (`ON CONFLICT (simulation_id) DO NOTHING`) and
  the API role holds no update grant on `app.test_reports`.

## Known limitations

- `POST …/simulate` runs the steps inside the request transaction; the restartable path is
  the `simulation_step` activity and `run_simulation`, proved in-process against the real
  database and through the Temporal sandbox rather than by killing a live worker process.
- The simulator models the two closed-grammar effect operations only; there is no generic
  connector simulation and no real provider is contacted.
- The invoice sample field list is unchanged from B17; a lead draft needs the same typed
  fields extended before it can be simulated.
