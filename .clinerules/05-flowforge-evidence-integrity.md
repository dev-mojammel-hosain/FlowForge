# FlowForge • deterministic time and evidence integrity

Applies to every FlowForge session, batch, repair and report. Where this rule
differs from `01-flowforge.md`, `02-flowforge-daily.md` or `03-flowforge-v41.md`
on *reporting*, this rule wins; where it differs on *permissions or sequence*,
those rules win and the difference is reported. It never authorizes extra scope.

## Time is measured, never reasoned

- Read the clock only from a command, never from memory, transcript position or
  an estimate of how long work "should" have taken. The canonical reads are
  `node .flowforge/session-clock.mjs status` and
  `node .flowforge/session-clock.mjs can-start`.
- Convert zones only through `Intl` inside `.flowforge/session-clock.mjs`.
  Never add or subtract an offset by hand, and never re-convert a value that is
  already local. The display form is `YYYY-MM-DD HH:mm:ss +06:00`.
- Prefer artifact timestamps (log contents, `Get-Item` mtimes, controller
  writes, Notion's own edit time) over wall-clock prose. This host's clock is
  not NTP-synchronised, so a file timestamp is the stronger record.
- Never restate a timestamp from an earlier message as if it were current.

## Continuous sessions

- Begin with `node .flowforge/session-clock.mjs begin --cutoff HH:MM` before the
  first item; the deadline is persisted as an absolute epoch, so context loss,
  interruption and midnight cannot move it.
- Run `can-start` immediately before every new item. It is the only authority on
  whether a new item may begin: exit 0 permitted, 1 cutoff reached, 2 invalid
  clock or session state.
- Dispatch through `npm run next`. `.flowforge/batch.mjs start` is gated by the
  same clock, so a B batch cannot be started past the deadline by any route.
- An item already in flight may finish after the cutoff, including its
  verification, evidence registration and Notion synchronization.
- Never renew, extend or reset an expired session automatically. A new session
  needs explicit user authorization and `--authorize-new`.
- Finish with `node .flowforge/session-clock.mjs finish`; the deadline stays in
  the state file for the audit trail.

## Evidence integrity

- Every factual claim must originate from a tool output or a verifiable artifact:
  an exit code, a command line, a file path, a count printed by the tool, or a
  timestamp inside an artifact.
- Never invent, round up or infer: the current time, execution duration, test
  counts, exit codes, performance or hardware measurements, completion
  percentages, or Notion synchronization timestamps.
- When a value is not available, write `UNKNOWN` or `UNVERIFIED` and say what
  would establish it. An unknown value is acceptable; a fabricated one is not.
- A timestamp you cannot derive is `UNKNOWN`, even when a nearby artifact
  suggests a plausible time.
- Summaries describe what the captured artifacts show. If a number changes,
  re-derive it from the artifact rather than editing the prose from memory.
- Capture logs as UTF-8 where possible. PowerShell `Tee-Object` writes
  **UTF-16LE**; decode by the byte-order mark before reading one.
- After any correction, run `node scripts/local/evidence-integrity.mjs <ID>` and
  keep its `integrity-review.json` with the evidence.

## Corrections and history

- Correct a wrong statement explicitly: keep the original record, add a dated
  correction that names what was wrong and what the artifact shows, and never
  rewrite machine-generated evidence.
- Never replace a fabricated timestamp with another estimate. Only a measured
  value or `UNKNOWN` may replace it.
- Never edit a closed batch row, a run token or a verification report to match a
  later narrative.
