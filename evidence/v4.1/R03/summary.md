Outcome: PASS

# R03 · Enforce versioned capability arguments and provenance

Audit items **A5-03**, **A5-04** and **A5-06**. **A5-01, A5-02 and A5-08 preserved**:
no decoder, observation, citation-storage or execution-boundary code was touched; the
existing citation checks were strengthened, not replaced. Replay: **B14 PASS** (7
checks, 0 skipped). No Figma work was involved.

## Baseline measured before the change

`proposals.py` accepted `steps[].args` as any mapping (audit A5-03) and held only a
shallow `_shape_issue`; `confirmed_literal` needed a stored segment citation but no user
decision; the seeded cards carried shallow maps such as `{"target":"string"}` with no
versioned schema; there was no exact key/operation lookup in the API or internally
(A5-06); no decision store existed; and all model responses were deterministic fixtures
(A5-04, live model due later).

## Changes

| Path | Change |
| --- | --- |
| `services/api/app/capability_schema.py` (new) | closed `flowforge.arg/1` validator: typed objects/arrays/scalars, `additionalProperties: false` at every depth, booleans rejected as integers, money pairs, enums/bounds/patterns, typed `$ref` versus literal, source allowlists and expression guards; one function shared with the future B15 compiler |
| `services/api/app/proposals.py` | eligibility by role, active state, latest revision and surface profile; generation-, track- and interval-checked evidence; decisions required for confirmed values with forged/missing/stale/mismatch codes; secret/variable guards; opposing claims kept with `conflicting_claim`; exact internal `resolve_capability`; `record_decision` append/supersede; step arguments validated through the shared module |
| `supabase/migrations/20261223120016_capability_argument_schemas_and_proposal_decisions.sql` (new) | adds `schema_version`; inserts 11 immutable revisions with closed schemas and retrieval chunks; creates `app.proposal_decisions` (forced RLS, API-only grants); quarantines legacy drafts as `needs_manual` with `schema_upgraded` exactly once |
| `services/api/tests/test_proposals.py` | B14 fixtures use the new revisions and real decision records; no assertion was weakened |
| `services/api/tests/test_capability_arguments.py` (new) | valid invoice and lead, full rejection matrix with exact paths, exact-version lookup, clean install and an upgrade that keeps `condition.if@1` byte-identical and quarantines a legacy draft |
| `services/api/tests/test_capacity.py` | R02’s upgrade proof derives the pre-R02 migration set by name instead of a hard-coded count (R03 added a migration; no criterion changed) |
| `docs/capability-arguments.md` (new) | dialect, eligibility, provenance, rejection matrix and the B15 handoff |

## Verification (measured from the logs)

| Check | Result | Log |
| --- | --- | --- |
| Focused R03 + B14 proposal suites | 10 passed in 7.56 s | `logs/r03-focused-pytest.log` |
| Full API suite (inside B14) | 178 passed | `logs/b14-replay.log` |
| B14 replay | REPLAY OK, checks=7, tests=2, skipped=0 | `logs/b14-replay.log` |

The focused suite proves: a valid invoice (`invoice.extract@3`, file reference, enum)
and a valid lead (`lead.capture@2`, event reference) reach `draft`; missing, extra,
boolean-integer, malformed nested, unknown row key, negative money, missing currency,
invalid enum, literal-instead-of-reference, question reference, disallowed origin,
expression literal, old revision and disabled operation are each refused at a precise
argument path with the step non-executable; a confirmed value without a decision, an
invented decision id, a superseded decision and a value mismatch each leave the field
unresolved; hostile OCR text stays evidence; a citation from another generation and a
citation from another track are refused; two opposing claims are both kept and flagged;
the exact lookup returns the latest revision, pins version 1 on request, and refuses an
unknown or deprecated operation. A clean install carries the new revisions; an upgrade
from the 15 pre-R03 migrations keeps `condition.if@1` exactly `{"predicate":"object"}`
with `schema_version = 'legacy/0'`, quarantines the legacy draft once, and a repeated
upgrade does not duplicate the notice.

## Disclosures

- **B14 fixture updates:** the closed revisions are `invoice.extract@3`,
  `condition.if@2`, `sheets.append@2`, `slack.post@2`, `finish@2`, `lead.capture@2`;
  confirmed fields now cite a real decision id. The B14 claims (origin separation,
  allowlist, variable handling, invalid money, invented citation, malicious clip,
  repeated malformed output) are unchanged and still asserted.
- **R02 test maintenance:** R02 is closed; its upgrade proof now selects migrations by
  name instead of asserting a fixed file count, because R03 adds a migration. The R02
  criteria and evidence are untouched.
- **Live model (A5-04) remains due in R08**, exactly as the R03 brief states. Every
  response here is a deterministic fixture; the negative fixtures are the corpus a real
  run must reproduce.
- **Decision surfaces:** `record_decision` is an authenticated service function with no
  HTTP route yet; the clarification UI (D06/B16) will expose it. No API model changed,
  so the contract check is green.
- **Profiles:** `desktop` and `api` are the seeded eligible surfaces; any other profile
  is refused with `unsupported_profile`.
- **Ledger rows:** `sheets.append` row values are typed literals (money, currency,
  formats, closed keys) rather than `$ref`s; policy, notification and condition
  arguments require references to validated fields. B15’s compile step will bind rows
  to fields and must reuse this validator.
- The stale B11 sign-in Playwright assertion recorded under R02 is unrelated and still
  outstanding for a separate UI repair.

## B15 handoff

- Schema version: `flowforge.arg/1` (`capability_schema.SCHEMA_VERSION`).
- Validator: `capability_schema.validate_arguments(schema, args, fields=..., path=...)`
  returning `(clean_args, issues, executable)`; `SchemaError` refuses an invalid card.
- Test vectors: `services/api/tests/test_capability_arguments.py`, including the
  rejection matrix and the upgrade proof.
- Decisions: `app.proposal_decisions` is append-only with `superseded_by`; a compile
  must require a live decision for every `confirmed_literal`/`confirmed_answer`.

## Rollback

Revert `capability_schema.py`, `proposals.py`, the new migration, both test files and
the doc; restore the R02 migration-test line. The new column, table and revisions are
additive; a code-only rollback can leave them and the legacy validator will ignore
`schema_version`. Existing legacy drafts stay readable; quarantined drafts remain
editable.

## Next handoff

R04’s gate is B16, so the next eligible item is **B15** (typed graph compiler and
canonical digests), which must consume `flowforge.arg/1` at both proposal and
compilation boundaries.

