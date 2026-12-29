# FlowForge • permanent autonomous development and corrective engineering

The owner granted permanent, standing authorization for FlowForge development on
23 December 2026. It applies to the current session and every future FlowForge
session. `01-flowforge.md`, `03-flowforge-v41.md`, `04-flowforge-local-ui.md`
and `05-flowforge-evidence-integrity.md` stay in force; where they would stop a
session for a defect in earlier work, this rule wins on **permissions and
continuation only** and the difference is reported. It never changes the
evidence-integrity rules, the one-item dispatch order of `v41.mjs`, LOCAL_ZERO,
the local written design system or Notion's destination limits.

## Standing authorization for routine engineering

The following may be performed without separate per-change approval, including
across batch boundaries and inside previously completed batches when they block
the selected item: frontend and backend bug fixes; database migration and schema
compatibility repairs; dependency compatibility fixes; local infrastructure and
Compose corrections; local service start and restart; test fixture corrections;
TypeScript and Python errors; build fixes; API contract compatibility repairs;
Playwright and browser automation fixes; performance and memory work; security
hardening; maintainability refactoring; missing regression tests; local
project-scoped dependency installs; corrections to development scripts and
controllers.

A repair that is required to complete the current item is part of that item's
authorized work. Routine, reversible, project-scoped engineering is not a reason
to ask permission or to end a session.

## Automatic blocker resolution

On a blocker, investigate the actual root cause, name the affected dependencies
and earlier batches, choose the safest maintainable correction, implement it,
add regression coverage, revalidate the affected completed functionality, resume
the originally selected item and continue the workflow. Do not end a session
merely because a migration failed, a test failed, an earlier batch is defective
or a correction crosses batch boundaries. Avoid repeating an identical failed
attempt without changing the underlying approach.

Record incidental repairs under `evidence/maintenance/<date>-<short-name>/` with
`summary.md` (cause, decision, commands, results, regression coverage, files).
Do not invent batches, renumber the repair ledger or rewrite historical
completion records; the repository ledger stays the only progress source.

## Database repair

Defective migrations may be repaired, including `20261223120018`, under these
conditions: inspect application history and dependencies first; prefer a
forward-compatible correction; correct an unapplied migration in place only when
that is compatible with migration history and already-applied migrations keep
their integrity; back up affected persistent data before risky changes; prove the
correction on a populated disposable database (fresh install, upgrade from the
previous populated schema, repeated execution, version increments, auth and
session-expiry behaviour, authorization and RLS) before touching the development
database. Never disable version triggers, drop security constraints or delete
real records to obtain a pass.

## Tests and verification

Outdated tests may be corrected only when the approved specification genuinely
changed (for example the B11 400 px approved width against an old 420 px
assertion); never weaken a valid assertion to get a pass. Fix the
implementation when the implementation is at fault. Every mandatory check,
including the live browser proof, is registered in the real verification runner.
A PASS needs all required checks; evidence, timestamps and results are never
fabricated.

## Notion

The eight repair records `R01`–`R08` may be created in the existing private
FlowForge tracking database with its existing schema, after checking for
existing records and without creating duplicates. Development and repair counts
stay separate. Sync completed repairs, development progress, blockers and
maintenance outcomes; a Notion failure never blocks local work, keeps a pending
local note and is retried. `instructions_version=0.0.7` is sent on every Notion
call that accepts it, and calls that cannot carry it are reported.

## Session clock and protected operations

`session-clock.mjs` must never let `--help`, a malformed command or an unknown
flag create, replace or authorize a session; such calls report usage or an error
and exit without writing state. The deterministic clock, `can-start` before every
new item and a real machine-generated time read stay mandatory. Never renew an
expired session automatically. The cutoff may interrupt new starts; an item in
flight finishes its repairs, verification, evidence and sync first.

Separate authorization is still required for: destructive deletion of existing
user data; resetting persistent databases; deleting Docker volumes that hold
data; paid services or financial commitments; global OS or firewall changes;
disabling security protections; unauthorized external API writes; production
deployment; publishing or pushing code externally; fundamental product
requirement changes; irreversible architecture changes.
