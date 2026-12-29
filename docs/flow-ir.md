# FlowForge typed flow IR (v1)

A flow draft is provisional JSON. B15 compiles a draft revision into
`flowforge.ir/1`: a closed, typed graph that later batches can execute, test and
approve. The compiler never executes anything; it decides whether a graph is
executable and gives it stable identities.

## Grammar

Values are explicit nodes, never a string expression language:

- `{"literal": value}` is a design-time value.
- `{"ref": "node.field"}` reads a field produced by another node.
- `{"concat": [part, ...]}` builds one string from literals, string references and
  `money_2dp` parts (1 to 20 parts).
- `{"money_2dp": {"ref": "node.amount_minor"}}` formats an integer minor amount.
- `{"gt" | "gte" | "lt" | "lte" | "eq": [left, right]}` is the only predicate form.
  Ordering comparisons take integer operands; `eq` accepts matching scalars.

`flowforge.arg/1` validates these nodes for every capability argument. The
dialect is closed at every depth; unknown keys, floats, booleans used as integers,
unsafe integers beyond 2^53-1 and duplicate JSON keys are refused.

## Graph rules

- One start input (`input.document@3` or `input.record@2`), directed acyclic edges,
  one terminal `finish@2`.
- A condition has exactly `true` and `false` ports; every other non-terminal node
  has exactly `next`; `finish` has no outgoing edge.
- At most 30 nodes, 50 edges, 10 terminal paths and 5 effects per path.
- A reference must name a declared producer, a declared output field, and a
  producer that dominates the consumer (present on every path from the start).
- Pinned operation revisions: `input.document@3`, `input.record@2`,
  `invoice.extract@4`, `condition.if@3`, `sheets.append@3`, `slack.post@3`,
  `finish@2`. Operations resolve only from the active catalog and only with
  `schema_version = flowforge.arg/1`; a legacy schema is a blocking
  `schema_upgraded` issue.
- Policy requires `approval: before_effects`, a business key of 1 to 5 scalar
  references that dominate every effect, and `on_missing` in
  `request_correction | stop`. Literal Slack destinations must be listed in
  `allowed_targets`; money needs an explicit policy `currency`.

## Canonical form and identities

`canonical_bytes` is UTF-8 JSON with sorted keys, no insignificant whitespace and
integers only. The executable projection contains the trigger, the policy, the
nodes sorted by id with their arguments, and the edges sorted by
`(from, port, to)`. The flow name, design coordinates and labels are outside the
projection.

- `decision_identity = sha256(canonical_bytes(projection))`. Changing a
  threshold, an operator, a recipient or any argument invalidates a decision.
- `workflow_identity = sha256(canonical_bytes(projection + name))`. Renaming a
  flow changes only this identity.

## Two validators, one authority

- `services/api/app/ir.py` is the authority: graph, provenance, policy, currency
  and arguments are checked there, inside the tenant schema and RLS.
- `packages/contracts/src/ir/flowforge-ir-1.generated.ts` is a generated
  transport-side structural guard (closed keys, limits, ids, edges, DAG, ports,
  canonical bytes and hashes). It is built by `scripts/contracts/generate-ir.mjs`
  from `scripts/contracts/ir-validator.template.ts` and the vectors in
  `packages/contracts/ir/flowforge-ir-1.json`.
- `scripts/contracts/build_ir_vectors.py` derives those vectors from the Python
  compiler. `tests/ir-parity.test.mjs` proves the generated module produces the
  same canonical bytes and identities for every vector.

## Draft contract

`POST /api/v1/workspaces/{workspace}/flows/{flow}/validate` (builder or above)
takes `{draft_revision, scenario_ids?, approve?}`. It answers `valid` with issues
or identities, or a blocking issue list. A stale revision answers 412. With
`approve: true` and a clean compile it stores one immutable row in
`app.flow_projections` per flow and draft revision; approving the same revision
again is idempotent, and a stored identity that differs from the compiled graph
answers `409 projection_immutable`.

Scenario runs are not part of this version: a non-empty `scenario_ids` answers
`422 scenario_run_unavailable` rather than being silently ignored.
