# B14 · Capability retrieval and safe proposals

## Scope

Versioned capability cards exist for the invoice-intake and lead-qualification
reference workflows, with lexical catalog chunks ready for a local embedding
model. `GET /catalog` returns only active, latest card revisions for a member,
filtered by app, supported profile and a lexical term. A proposal is a draft
candidate in its own table: deterministic validation separates observed facts,
confirmed literals and answers, variable sources, secret handles, questions and
unresolved detail. One observed amount never becomes a threshold; secret values
are refused; fabricated operations and invented citations become unresolved.
Malformed output gets exactly one repair; a second failure or an unavailable
local model leaves a `needs_manual` proposal with the timeline unchanged.

## Changed paths

- `supabase/migrations/20261217120013_tenant_capabilities_and_proposals.sql` —
  capability cards, catalog chunks and draft proposals with RLS and grants.
- `supabase/migrations/20261217120014_seed_reference_capabilities.sql` —
  reviewed cards for both reference apps, including invoice.extract v2.
- `services/api/app/proposals.py` — catalog retrieval, deterministic validation,
  bounded repair, persistence and a loopback-only Ollama provider.
- `services/api/app/routers/catalog.py`, `app/main.py` — catalog read route.
- `services/api/app/config.py` — `proposal_model`.
- `services/api/tests/test_proposals.py` (new), `scripts/checks/registry.json`,
  `packages/contracts/*` (regenerated), `tests/test_analysis.py` (owner/viewer
  ids exposed for proposal tests).

## Commands and results

- `node scripts/db/migrations.mjs` — 14 migrations applied twice with identical
  catalogs (37 tables, 107 policies, 10 functions).
- `node scripts/db/run-tenant-tests.mjs` — 17 passed.
- `node scripts/api/run-tests.mjs` — 88 passed, including the five proposal
  tests (F-017, F-018, F-019, F-021, E16).
- `node scripts/contracts/generate.mjs --write` then check — snapshot and client
  match, including the catalog route.
- `npm run typecheck:web` — clean; `node scripts/web/build.mjs` — built;
  `node scripts/web/secret-scan.mjs` — clean.
- `npm run verify -- B14` — **PASS run=26a3b11d01966886**, 7 checks, 2 counted
  TAP tests, 0 skipped.

## Manual evidence

- `evidence/B14/verification.json` — registered check results.
- Test-proven negative fixtures: a fabricated `browser.click@1`, an invented
  citation, a hostile OCR instruction, a string amount (`"12.50"`), two
  malformed shapes and a provider outage. Each leaves a `needs_manual` proposal
  with no executable step, and the stored timeline row count is unchanged.
- A confirmed inclusive threshold (100000 minor units) is accepted as
  `confirmed_answer`; the single observed 125000 becomes a question instead.
- Draft candidates are counted separately from `flows` and `drafts`: all three
  failure paths leave both at zero.

## Known limitations

- No local proposal model or weights are provisioned (`analysis_provider_url`
  is empty and `offline:setup` reports the model missing), so no real model
  inference ran in this batch. Every model response in the tests is a labelled
  deterministic fixture, and the production path without a model returns
  `needs_manual` instead of pretending.
- Catalog chunks carry a nullable 384-dimension embedding slot; lexical search
  is the only retrieval implemented until an embedding model is provisioned.
- The catalog route is read-only; there is no public proposal-draft route in
  this batch's contract, so drafts are produced through the validated service
  module and persisted as candidates for a later review surface.
- The Ollama provider was not exercised against a live model; its request shape
  and no-cloud guard are covered by code, not by a live call.

## Next handoff

B15 follows the ledger. `proposals`, the deterministic validator and the
versioned card tables are the seams for questions, review and execution; do not
restyle unrelated screens.
