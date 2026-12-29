# Capability arguments and provenance

R03 replaces shallow capability maps with closed, versioned argument schemas and
requires every confirmed value to cite an authenticated user decision. Capability
cards stay immutable: a new revision is inserted, never an edit. Older revisions
remain readable by exact version for existing drafts, and a draft that pinned a
legacy shallow schema is quarantined as `needs_manual` instead of being executed.

## Schema dialect · `flowforge.arg/1`

A card's `input_schema` declares `"schema_version": "flowforge.arg/1"` and is a small
subset of JSON Schema plus `x-` annotations:

| Key | Meaning |
| --- | --- |
| `type` | `object`, `array`, `string`, `integer`, `boolean`, or a list of types |
| `properties`, `required`, `additionalProperties: false` | closed objects; an unknown key is refused at every depth |
| `items`, `minItems`, `maxItems` | arrays; a string is never accepted as an array |
| `enum`, `minLength`, `maxLength`, `pattern`, `minimum`, `maximum` | value bounds and formats |
| `x-money` | integer minor units; a sibling `currency` matching `^[A-Z]{3}$` is required |
| `x-value-sources` | the field origins a `$ref` may point at |
| `x-reference-only` | the leaf must be `{"$ref": "field_name"}`, never a literal |
| `x-allow-url` | URL-looking strings are permitted (off by default) |

A typed reference is `{"$ref": "field_name"}` and must resolve to a validated
proposal field whose origin the schema permits. A boolean is never an integer, a
float is never money, and a literal is refused wherever `x-reference-only` or a
source list without `"literal"` applies. String literals that look like code or a
link (`${...}`, `{{...}}`, `eval(`, `javascript:`, `http://`) are refused as
`untrusted_expression`.

The validator lives in `services/api/app/capability_schema.py` and is the single
implementation used by proposal ingestion. B15 imports the same
`validate_arguments` function and the `SCHEMA_VERSION` constant; the rejection
vectors are in `services/api/tests/test_capability_arguments.py`.

## Eligible operations and revisions

- A workspace member with role `owner`, `admin` or `builder` may draft; a viewer
  cannot. A foreign workspace is a neutral 404.
- Only `state = 'active'` cards whose `profiles` contain the requested surface
  profile (`desktop` or `api`) are eligible.
- Only the maximum version per `(app, key)` is offered to a new draft. A step that
  pins an older active version is refused with `wrong_revision`; a deprecated
  operation is `operation_not_eligible`.
- `resolve_capability()` provides an exact internal lookup by operation and version.
  It is not exposed as a route until a protected surface needs it.

Current reference revisions: `invoice.extract@3`, `input.document@2`,
`sheets.append@2`, `condition.if@2`, `slack.post@2`, `finish@2`,
`lead.capture@2`, plus the lead `sheets.append@2`, `condition.if@2`,
`slack.post@2` and `finish@2`.

## Evidence and confirmation

- An `observed_fact` needs at least one stored citation. Each citation must exist
  in this analysis, belong to the analysis's `asset_generation`, name a real
  `abs_start_ms < abs_end_ms` interval, sit on the field's declared track when one
  is given, and contain no instruction text. Mixed tracks in one field are refused.
- A `confirmed_literal` or `confirmed_answer` must carry a `decision_id` that
  resolves to a live row in `app.proposal_decisions` for this workspace and
  analysis, with the same field name, origin and value (and currency for money). A
  decision is appended by an authenticated builder or above; recording a new one
  supersedes the previous live row by reference, so both claims remain on record.
- A missing decision is `confirmation_missing`, an invented one is
  `confirmation_forged`, a superseded one is `confirmation_stale`, and a mismatched
  value is `confirmation_mismatch`. All four leave the field `unresolved`.
- A policy-shaped field name (`threshold`, `cutoff`, `minimum`, `policy`) still
  requires a `confirmed_answer`; one observed amount never becomes the threshold.
- Model text cannot promote itself: a secret value is refused while its handle
  survives, a variable needs a source name, and a secret or link-looking literal is
  refused. An unresolved slot is kept as a question outside executable arguments.
- Two claims for the same field with different values are both kept and flagged
  `conflicting_claim`.

## Rejection matrix

Paths are exact: `steps[i].args...` for an argument, `fields[i].<slot>` for a field.
Every refusal keeps the draft editable (`needs_manual`) and the step is
`executable: false`.

| Case | Code | Example path |
| --- | --- | --- |
| required argument missing | `missing_argument` | `steps[0].args.row` |
| unknown argument at a closed object | `unknown_argument` | `steps[0].args.extra` |
| unknown nested row key | `unknown_argument` | `steps[0].args.row.extra` |
| boolean masquerading as an integer | `wrong_type` | `steps[0].args.row.amount_minor` |
| malformed nested object | `wrong_type` | `steps[0].args.row` |
| negative money | `out_of_bounds` / `invalid_money` | `steps[0].args.row.amount_minor` |
| missing money currency | `missing_argument` / `money_currency_missing` | `steps[0].args.row.currency` |
| invalid enum | `invalid_enum` | `steps[0].args.schema` |
| literal where a reference is required | `literal_not_allowed` | `steps[0].args.field` |
| reference to a question | `reference_unresolved` | `steps[0].args.field` |
| origin not allowed for the argument | `value_source_not_allowed` | `steps[0].args.target` |
| code or link in a literal | `untrusted_expression` | `steps[0].args.row.supplier_code` |
| older active revision | `wrong_revision` | `steps[0].op` |
| disabled operation | `operation_not_eligible` | `steps[0].op` |
| confirmed value without a decision | `confirmation_missing` | `fields[0].decision_id` |
| invented decision id | `confirmation_forged` | `fields[0].decision_id` |
| superseded decision | `confirmation_stale` | `fields[0].decision_id` |
| decision value mismatch | `confirmation_mismatch` | `fields[0].value` |
| instruction text in a citation | `injection_ignored` | `fields[0].evidence` |
| citation from another generation | `stale_evidence` | `fields[0].evidence` |
| citation from another track | `source_mismatch` | `fields[0].evidence` |
| opposing claims | `conflicting_claim` | `fields.<name>` |
| legacy schema pinned by a draft | `schema_upgraded` | `steps[i].args` |

## Deterministic proof vs live inference

The fixtures are deterministic scripted provider responses; no local model is
provisioned here. `services/api/tests/test_capability_arguments.py` proves the valid
invoice and lead, the full rejection matrix, the exact-version lookup, and a clean
install plus an upgrade that keeps `condition.if@1` byte-identical and quarantines a
legacy draft exactly once. Exercising these guards against a real model's failure
modes remains due in R08 (A5-04); the negative fixtures are the corpus that run must
reproduce.

