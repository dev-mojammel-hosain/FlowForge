# FlowForge • daily development session

Applies only to a request that says “Run my FlowForge development session.” All other requests stay governed by `01-flowforge.md` alone. This rule is a daily wrapper. It never relaxes the one-batch rule, the controller, the verification protocol, the evidence protocol or the Figma read-only posture. Where the two rules differ, `01-flowforge.md` wins and the difference is reported.

## Session sequence

- Preflight: check `node --version` is Node 24. Confirm `01-flowforge.md` is enabled and `.flowforge/batch.mjs` is present. Run `git status --short`. Run `node .flowforge/batch.mjs status`. If the queue is complete, report that and stop.
- Select exactly one batch: `node .flowforge/batch.mjs next`. That oldest open ID is the whole session. Do not choose another ID, do not skip ahead, do not run two batches. A second batch needs a separate user message.
- Execute only that batch under `01-flowforge.md`. Resolve a required design reference first; if it is unbound, block and stop. No invented design links.
- Verify with the real registered checks, `npm run verify -- Bnn`, and keep sanitized evidence in `evidence/Bnn/` as `01-flowforge.md` requires. Never stub a check or weaken a criterion.
- Record the outcome with the controller only: `node .flowforge/batch.mjs done Bnn "actual tests and results" "brief handoff"`, or `node .flowforge/batch.mjs block Bnn "specific blocker and resume action"`. Never edit a checkbox by hand.
- Re-read the row with `node .flowforge/batch.mjs status Bnn` and quote it verbatim before reporting. A row is not confirmed until it has been read back.
- Then sync reporting, report, and stop.

## Notion reporting

- Destination is fixed and exclusive: the private FlowForge dashboard page and its FlowForge progress data source, `collection://43822cdd-855d-81a6-a090-000ba97d5cd7`. Never write progress to any other page, database, file or export.
- Every Notion MCP call carries `instructions_version=0.0.7` where the tool accepts that parameter. Tools that cannot carry it are called without it, and the omission is stated in the report. Never substitute a different transport, another MCP server or a non-Notion destination.
- The repository ledger `FLOWFORGE.md`, read through the controller, is the only progress source. Never derive counts or states from chat history, memory, practice or Notion itself.
- Row refresh: match on exact Key, which is the batch ID. Update existing rows only. Never create, rename, reorder or delete a row.
- If a row’s snapshot is stale against the repository, reconcile that Key before making any new progress claim, and reconcile only what the ledger can prove.
- Zero matching Key rows, or more than one, is a sync error. Stop all Notion writes for the run, leave the ledger untouched, and report the offending Key.
- Status block: refresh only the clearly delimited current-status block on the dashboard, using computed repository counts and the oldest open batch. Do not touch anything outside that block.
- Content: sanitized status and evidence summaries only. Never send terminal output, commands, implementation prompts, keys, tokens, customer data, raw private media or private URLs. The only link allowed out is an authorized Figma selection already bound in the registry.
- Re-read every written row and report it. Report the numeric counts as computed, never as expected.
- A Notion failure is a reporting failure, not a development failure. Leave the verified ledger exactly as it stands, do not re-mark or undo the batch, report the failure, and retry the same sync from the unchanged ledger on the next run.

## Figma writes

- Default remains read-only, exactly as `01-flowforge.md` and the `figma`/`bind` controller commands define.
- A write is permitted only when all four gates pass for the named file: the user supplies a private editable Figma Design file URL and explicitly instructs that design drafts be enabled there; the connected remote Figma server actually exposes `use_figma` in this session; the official Figma write guidance is loaded before the first write; and the target is a designated draft section inside that named file.
- This is a narrow, per-request exception for the named file and its designated draft sections only. It expires with the request and never extends to other files, other sections, libraries or published components.
- Never mark a draft, section, variant or component as approved. Approval is only ever the user’s.
- Bind a selection with `node .flowforge/batch.mjs bind Dnn "URL"` only for a draft or revision the user approved, or under explicit standing permission to auto-approve a named brief once its design checklist passes. Otherwise leave it unbound and report it as unbound.
- Use the read-only Figma tools, metadata, variables, screenshot, interaction and motion context, for verification and implementation context. Writes are confined to the designated draft.

## Boundaries

- Stay inside the selected batch’s own scope. `01-flowforge.md` governs what that batch may add or install.
- No second batch, no manual ledger edit, no progress write outside the two authorized Notion objects, no automatic commit, push or deploy, no destructive migration, no paid service, no real connector write.
- This rule is not to be edited, extended or regenerated during a daily session.

## Verified at setup

- Notion MCP is connected. The Agent Operating Guide reports version `0.0.7`, published 7 December 2026, which matches the pinned `instructions_version`. Pass `instructions_version=0.0.7` on every Notion call that accepts the parameter (currently `get_context`), and state plainly which calls could not carry it.
- Dashboard: `FlowForge · Development and Design Dashboard`. Data source: `FlowForge progress`, `collection://43822cdd-855d-81a6-a090-000ba97d5cd7`. Verified 17 December 2026: 94 rows — 66 `Cline` and 28 `Figma` — with no blank and no duplicate `Key` values, so exact-Key matching is safe.
- Status block to refresh: the `Current status` heading and the paragraphs beneath it, stopping at the next `##` heading. Touch nothing outside that run of blocks.
- Batch row fields: `State`, `Evidence and handoff`, `Source snapshot`. Design row fields: `State` (`Design draft`, `MCP readable`, `Written brief`), `Selection`, `Designs`, `First needed`.
- Delta to reconcile on the first run: `D01` is bound locally to its Figma selection, but its Notion row still reads `Pending` with an empty `Selection`. Reconcile that single row by exact Key before claiming new progress.
- The dashboard’s Daily development and design handoff section was read through step 4, which ends by registering with `node .flowforge/batch.mjs bind Dnn "URL"` and recording MCP readability and the selection. The transport truncated the remainder of that page section, so any later steps are unmapped here; read them before the first run and report a difference rather than inventing one.
