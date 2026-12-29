# B15 · Blocked before implementation

Selected and started at `2026-12-23 19:31:58 +06:00` (run `ee2c53a85822f769`,
scope `85bb0a5300345914`). The checkbox stays open; no B15 code was written and no
verification was claimed.

## Specific blocker

B15 requires “Consume the R03 versioned argument contract at both proposal and
compilation boundaries” while compiling the printed `flowforge.ir/1` fixtures with a
single validator. The two printed contracts do not currently agree:

1. **Legacy fixture revisions.** The reference invoice and lead fixtures use
   `input.document@1`, `invoice.extract@1`, `sheets.append@1`, `condition.if@1`,
   `slack.post@1`, `finish@1` and `input.record@1`. After R03 those cards are
   `schema_version = 'legacy/0'`; `capability_schema.validate_arguments` refuses them
   with `schema_upgraded`. The current active revisions are `input.document@2`,
   `invoice.extract@3`, `sheets.append@2`, `condition.if@2`, `slack.post@2`,
   `finish@2` and `lead.capture@2`.
2. **Different condition shape.** The B15 executable grammar uses
   `"predicate": {"gte": [{"ref": "bill.amount_minor"}, {"literal": 100000}]}`.
   R03’s closed `condition.if@2` schema requires
   `{"field": {"$ref": ...}, "operator": "gte", "value": {"$ref": ...}}`.
3. **Expression nodes are not in the R03 dialect.** B15 needs `concat`, `money_2dp`
   and predicate arrays; `flowforge.arg/1` accepts scalars, closed objects and
   `{"$ref": field}` only. The single validator cannot accept the printed IR without
   extending the dialect.
4. **No generated TS IR artifact exists.** `packages/contracts` contains only the
   OpenAPI client; the brief’s “generated TS validators” and byte-identical
   canonicalization need a chosen generation contract (source artifact, output path,
   script) before implementation.

These are design choices, not mechanical gaps. Implementing one silently would either
break the printed fixtures or bypass the R03 validator, and the resulting digests and
rejection matrix would not be trustworthy.

## Inspected

`node .flowforge/batch.mjs next` (B15 brief), the B14 handoff, R03’s
`capability_schema.py` and `proposals.py` outputs, `scripts/checks/registry.json` (no
B15 entry), `packages/contracts` (OpenAPI client only), and the flows migration and
module sizes. No files were modified for B15.

## Smallest resume action

Choose and record one representation, then implement:

- **(a) Extend the dialect:** add `concat`, `money_2dp` and predicate-array nodes to
  `flowforge.arg/1`, insert immutable `condition.if@3` and `sheets.append@3` revisions
  that match the IR, and compile the fixtures against those revisions.
- **(b) Translate at compile time:** keep the IR grammar external, convert its
  predicates and expressions into R03’s `field/operator/value` and field references,
  and validate the translated form with the single validator.

Either choice must also pin the capabilities into the IR (schema and record revisions),
add the shared positive/negative vectors and the generated TS validator under
`packages/contracts`, then implement F-028, F-090 and E42, register the B15 checks and
run `npm run verify -- B15`.
