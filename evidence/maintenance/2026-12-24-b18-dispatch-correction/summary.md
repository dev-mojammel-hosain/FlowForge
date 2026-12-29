# 2026-12-24 · B18 dispatch correction

## Cause

After B17 was closed, `node .flowforge/v41.mjs next` was run and printed
`17/66 complete. - [ ] B18 | TODO | Persistent simulation and recovery | —` followed by
`Repairs 5/8. Selected R06.` The selector therefore chose the pending repair **R06**, whose gate is
B18 (`v41.mjs` line 89: `const due = pending && Number(pending[3]) <= n`).

In the same shell call, without first reading that output, `node .flowforge/batch.mjs start B18` was
executed. The session clock was still inside the deadline at that moment
(`can-start` exit 0, 140 s remaining, 2026-12-24 16:57:39 +06:00), so the B controller accepted the
start and wrote `B18 | ACTIVE | 2026-12-24T10:57:53.333Z run=e92895f24afc33d4 scope=e18b7b88b812328a`.

No B18 implementation, migration, test, build or evidence was produced under that run token.

## Decision

Do not carry an out-of-order ACTIVE row into the next session. `v41.mjs next` states for this exact
state (`state === 'ACTIVE' && due`): *"Existing ACTIVE item. Do not start other work. Review the
missing R06 prerequisite. Save a safe handoff and block if needed."* The B controller's own
`block` command was used, so no ledger row was edited by hand.

## Commands and results

- `node .flowforge/v41.mjs next` → `Repairs 5/8. Selected R06.` (selector output, run before the start)
- `node .flowforge/batch.mjs start B18` → wrote `B18 | ACTIVE | 2026-12-24T10:57:53.333Z run=e92895f24afc33d4 scope=e18b7b88b812328a`
- `node .flowforge/batch.mjs block B18 "Prerequisite repair R06 is pending and gated at B18; ..."` →
  `- [ ] B18 | BLOCKED | Persistent simulation and recovery | 2026-12-24T10:58:29.375Z ...`
- `node .flowforge/batch.mjs status B18` → read-back shows `BLOCKED` with the R06 prerequisite note
- `node .flowforge/v41.mjs status` → `17/66 complete ... Repairs 5/8. Selected R06.`

## Regression coverage

The dispatch order is enforced by the existing `v41.mjs` selector (`due` gate) and by the printed
`Existing ACTIVE item ... Review the missing Rnn prerequisite` branch. No code changed in this
correction. The operational guard adopted for later sessions: read the full `v41.mjs next` output and
confirm the selected ID before calling `batch.mjs start`.

## Files

- `FLOWFORGE.md` (B18 row written by `batch.mjs block`; B17 row written earlier by `batch.mjs done`)
- `evidence/maintenance/2026-12-24-b18-dispatch-correction/summary.md` (this note)

## Evidence integrity note

`node scripts/local/evidence-integrity.mjs B17` was attempted and exited 1: the script is
repair-scoped (it reads `evidence/v4.1/<item>/checks.json` and `evidence/v4.1/<item>/logs/attempt*-*.log`
with hard-coded R01 claim expectations), so it has no layout for a batch or for this maintenance note.
It was not modified. Every claim in this note comes from the controller and clock outputs quoted above.

## Next action

`node .flowforge/v41.mjs next` in a fresh authorized session → complete **R06**, then start **B18**
with a fresh run token.
