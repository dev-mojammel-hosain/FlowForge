# FlowForge · Visual redesign before the next development session

**One-time Cline work order · Applies only to this repository · 22 December 2026**

Execute this as one owner-authorized visual redesign in Act mode. Update the visual directions in the live `FLOWFORGE.md`, restyle the UI that already exists, and make future UI batches use those local directions. Use the locally installed `awesome-design-md` for the design work. Do not start the everyday batch loop during this task.

## 1. Protect the active project

- Work in the live root with the existing application, playbook, rules and batch controller. Record `git status --short` and run `node .flowforge/batch.mjs status`. If v4.1 is installed, also run `node .flowforge/v41.mjs status`. Use the local state even if Notion differs.
- If another session is working, avoid competing writes. Let the active item reach a verified finish or a genuine blocked handoff under its current directions before changing design inputs. Do not reopen a finished item or change an active scope fingerprint. Never remove a lock.
- Record hashes of all original B rows, B briefs, design dependency lines, all R rows, controller files and historical evidence. Keep a private, untracked recovery copy of the original playbook and rules that you will edit. Retain old Figma URLs privately for rollback. Do not expose them in screenshots, the repository diff of a new backup, or Notion. Preserve existing uncommitted work. Never reset, clean, stash, commit or push.
- Use selective reads. Load controller logic, the UI sections and relevant local rules. Process D01–D28 in small groups. Keep the rest of the product blueprint out of context. Inspect the actual rendered UI and reusable components before choosing a direction.

## 2. Select one visual direction

1. Follow the saved global `20-awesome-design-md.md` selection procedure. This explicit FlowForge request replaces the old Figma priority for this project. Do not edit the global rule, call Figma MCP, request frame links, use AI credits or require a live design service.
2. Read the installed skill's `SKILL.md` and `STYLE_INDEX.txt`. Use `references/style-selection.md` if available. Shortlist up to three real indexed references suited to dense workflow editing, timestamped evidence and incident review. Consider Linear, Supabase and PostHog only if present. Judge each by whether the user can find the selected evidence, distinguish state, see the primary action and compare exact amounts without hunting.
3. Choose one reference and read only its `design-md/<style>/DESIGN.md`. State its exact name and one FlowForge-specific reason, then proceed. Translate its principles into a distinct FlowForge system. Do not copy logos, change the product mark, import another product's screen or mix brands across pages. If the named skill cannot be found, check the existing user and workspace skill paths. Report the exact missing dependency if unresolved. Never silently claim skill use or download a substitute.
4. Lock the chosen direction for all surfaces. Future tasks should read the saved local system first. Use the same installed reference only to resolve legitimate gaps. Never select a new theme per batch. A future session with a complete local specification can proceed offline.

## 3. Freeze the elements and behavior

Before edits, write a compact inventory keyed by D ID and existing route. For implemented views record actual elements, visible copy, accessible names, landmarks, form fields, links and destinations, controls, icons, validation, state variants, shortcuts, keyboard order and effects. For unbuilt views record the same requirements from the written brief, including examples and prohibitions. Separate what already works from what is planned.

**Permitted changes** include visual hierarchy, grid and flex layout, widths, grouping, alignment, spacing, typography, palette, contrast, surface treatments, corner radii, borders, elevation, responsive reflow, focus styling and purposeful motion. Noninteractive wrappers are acceptable only when necessary for layout and semantically neutral. Prefer the existing tokens and components.

**Keep unchanged** all existing elements, labels, content, illustrations, icon meaning, required values, routes, conditions, state handling, actions, role visibility, accessibility semantics, keyboard behavior, event handlers, test IDs, data contracts, authentication, permissions, API calls, business logic and workflow order. Do not add, remove, merge, rename, hide or replace controls or content. Do not add metrics, badges, search, navigation, dashboards, charts, greetings or decoration to fill space. Do not introduce a new interaction to reach an existing action on mobile. Preserve existing responsive alternatives. Never use CSS to conceal a functional problem.

Example — In D06 the two citations, the exact threshold question, all three choices, the examples and the confirmation action stay intact. You may align the quotes on a shared time column and improve the spacing around the choice group. You may not turn the choices into a toggle, preselect an answer, shorten the wording or add a confidence score.

## 4. Make the live playbook the lasting visual reference

Edit `FLOWFORGE.md` in place. Never replace it with a template or the copy bundled with an older installer.

- Keep the exact `FF:…` and `END:…` comment pairs, section IDs, D titles and B-to-D dependencies. Keep implementation and acceptance requirements intact. The original controller is marker-sensitive.
- In the shared `FF:FIGMA` section, retain that internal key for compatibility and change the heading and contents to FlowForge's local visual direction. Replace Figma authoring steps with local implementation instructions. Keep the existing product intent, examples and constraints. The legacy `figma Dnn` command may print local text. It must never be a requirement to access a design service.
- Put the **actual resolved design values** in `FF:MOTION`, which the controller supplies to design-linked batches. Include the chosen reference, corresponding local CSS token names, exact light and dark surface colors, contrast pairs, type and numeric scales, role hierarchy, spacing, content widths, gutters, breakpoints, corner and border values, focus treatment, status variants, durations and easing. Give each value one authoritative definition. Keep the shared section compact. Reference it from D01 and the shared direction. A fresh task must understand the design without reading this work order or the whole playbook.
- In each `FF:D01` through `FF:D28` brief, replace stale visual instructions with the new screen-specific direction. Cover wide composition, intermediate reflow, narrow composition, emphasis and focus, and how existing states affect layout. Preserve original copy, required elements, examples, detailed variants, motion intent and prototype behavior. Convert prototype wording into equivalent interaction requirements. Do not merely append an override below contradictory old visual instructions.
- Update the playbook's design setup guidance, embedded Cline rule text and active project rules wherever they require Figma or block for a missing frame. Keep non-design rules, controller source, verification checks and scheduling logic unchanged. Use the active rule directory beside `01-flowforge.md`. Do not create two active copies.
- The v4.1 supplement and its installer may verify exact file contents. Keep `FLOWFORGE-v4.1.md`, the generated 03 rule, selector and installer payloads intact. Persist the project-specific exception below in the active rule directory as `04-flowforge-local-ui.md`. If that name exists, merge only these directions without losing unrelated rules. Ensure the daily routine loads this local exception before interpreting the old design guidance in the v4.1 COMMON output. All nonvisual v4.1 requirements remain in effect.

### Persistent rule for future Cline sessions

```md
# FlowForge local UI

The owner has switched FlowForge D01–D28 to written design mode. In this project the local FLOWFORGE.md visual system, D01 component definitions, relevant D briefs, MOTION contract and existing React primitives govern UI design. This supersedes older Figma-only design, frame comparison and link-registration instructions, including the design paragraph in v4.1 COMMON and any global preference for Figma. Use the existing awesome-design-md reference selected in the playbook for any new visual details. Keep the same direction. Do not access Figma unless the owner explicitly requests it again.

For UI tasks use the normal selected B or R scope. Load the applicable local design sections even when a visible change has no Design links line. Compare the rendered app with written requirements and approved local baselines. Preserve existing elements and behavior unless the current authorized batch explicitly requires a functional change. If a brief lacks a cosmetic detail, resolve it from the saved tokens and neighboring components. Never invent product behavior. Skip visual work for backend-only tasks. Preserve every nonvisual batch, evidence, permission, reporting and time rule.
```

### Switch the registry without changing development progress

I explicitly authorize written `spec` mode for **each** design ID D01 through D28, including currently linked IDs. This is a single design migration. Keep the original private registry snapshot before changing any binding. Use the live controller's existing `bind` operation for each non-spec row. Run it first on a disposable copy and compare the complete B ledger and the D titles and order. Proceed on the live copy only when the local design briefs are ready and the dry run succeeds. Do not pass a B or R ID to this operation.

```powershell
# From the approved project root, after backup, review and dry run.
foreach ($number in 1..28) {
    $id = 'D{0:D2}' -f $number
    $pattern = '^- ' + $id + ' \| '
    $rows = @(Select-String -LiteralPath .\FLOWFORGE.md -Pattern $pattern)
    if ($rows.Count -ne 1) { throw "Invalid design registry row for $id" }
    if ($rows[0].Line -notmatch ' \| spec$') {
        node .flowforge/batch.mjs bind $id spec
        if ($LASTEXITCODE -ne 0) { throw "Binding failed for $id" }
    }
}
```

Re-read all 28 rows and confirm that only their design-source field changed. The original controller includes a brief for a `spec` row and can block a `PENDING` row. Do not disable that validation, invent a URL or count a written brief as an implemented screen. If the live controller differs, inspect it and use its supported equivalent. Stop on an unexpected mutation and preserve the diff.

## 5. Layout direction by design ID

Use the following as visual guidance. The current live brief remains authoritative for required elements, labels and behavior. Reuse only the areas already present. On small screens, preserve the required access path and reading order. These notes alone are not a replacement for the full D briefs.

| ID | Wide composition and hierarchy | Narrow layout and state handling |
|---|---|---|
| D01 | Give existing components a common baseline, input height and deliberate density. Distinguish controls, reading text and timecodes. | Keep touch targets usable and focus rings clear of clipping. |
| D02 | Prioritize the sign-in form. Balance its restrained width against the existing invoice illustration. | Respect the existing mobile variant. Reserve room for errors without moving the password control. |
| D03 | Align the active workflow and list on one grid. Give the primary creation action one stable location. | Preserve the existing row variant, names, status and menu access. Avoid a wall of cards. |
| D04 | Give file selection and playback the same footprint. Group file facts and keep discard apart from consent. | Keep the player proportional. Make consent order and failure recovery easy to scan. |
| D05 | Align the media stage, transcript and ruler. Make the selected citation and matching timecode easy to locate. | Retain compact playback above the transcript. Preserve visibility of the chosen passage. |
| D06 | Group citations, question, choices and comparison rows around the exact decision. Align amounts by place value. | Keep the question and choices in reading order. Let long options wrap without moving their controls. |
| D07 | Balance the step navigator against a wider inspector. Align value origins and affected rows. | Preserve the existing detail and return behavior. Keep validation beside the field. |
| D08 | Give the result and receipt sequence more width than fixture selection. Keep simulation status legible. | Preserve the selected case and a readable expected-versus-actual comparison. |
| D09 | Keep recording controls compact. Reserve fixed space for the timer and maintain separation of stop and discard. | Keep the existing unsupported-device alternative legible. Avoid covering active controls. |
| D10 | Align independent progress tracks to a shared scale with exact missing ranges. | Stack tracks and wrap time ranges without merging progress measures. |
| D11 | Anchor the video, inspector and time ruler to one consistent grid. Preserve exact mask geometry. | Keep the existing single-track variant, time inputs and list alternatives accessible. |
| D12 | Preserve a spacious canvas, clear port labels, legible branches and stable inspector width. | Respect the existing list-equivalent view and keep node selection clear. |
| D13 | Align source, destination, diagnostics and the three conflict values by field. | Keep comparison labels attached to values and use the existing route back. |
| D14 | Lead with the portability decision and target. Align compatibility reasons with the affected step. | Keep the distinction between executable export and documentation explicit. |
| D15 | Align identities, roles and actions. Visually separate pending invitations and active membership. | Retain role context and action return focus in the current mobile pattern. |
| D16 | Distinguish workflow rights from source-media grants. Keep purpose, expiry and revoke closely related. | On revocation remove protected pixels immediately. Keep the allowed summary readable. |
| D17 | Align service identity, health and permissions. Give look-alike destinations enough room for stable IDs. | Keep one resource identity together. Do not truncate the identifying difference. |
| D18 | Pair the source document with validated fields. Keep the selected region and cited value visually related. | Retain the existing source and field views and preserve selected value context. |
| D19 | Give semantic changes priority over the timeline. Keep review controls stationary during refresh. | Stack revisions in comparison order. Ensure the footer never obscures text or focus. |
| D20 | Align timestamps and statuses in the run list. Keep the selected run's event detail readable. | Preserve the current filters, scroll position and jump-to-latest behavior. |
| D21 | Put most space into the exact effect preview. Separate approval from correction and rejection. | Keep consequences ahead of decisions. Never place automatic focus on approval. |
| D22 | Distinguish a verified receipt from an uncertain attempt using existing text and visual hierarchy. | Keep unresolved risk visible above permitted actions. Never imply an unknown step is retryable. |
| D23 | Align the existing trigger controls, timezone, occurrences and queue facts. | Wrap long timezone names and keep the relevant occurrence explanation adjacent. |
| D24 | Use consistent event alignment across the existing tray and full-page alternative. | Preserve reading position when updates arrive. Remove private details immediately on access loss. |
| D25 | Keep units aligned and audit rows readable. Give the existing destructive sequence clear separation. | Allow long digests and scope information to wrap. Keep confirmation and receipt unambiguous. |
| D26 | Prioritize availability, pressure and affected scope. Use compact, consistent label and value columns. | Preserve the compact incident reading order with the correct queue beside its actions. |
| D27 | Align demonstrations by comparable action and preserve source identity. Separate comparison from template setup. | Preserve the current A and B comparison context and outstanding configuration warnings. |
| D28 | Keep simulation disclosure prominent. Group limits, expiry and review scope for easy comparison. | Preserve warnings and the approval summary. Never visually imply a real purchase. |

## 6. Implement presentation changes only on existing surfaces

Start with the existing component gallery and tokens, then the shell and each implemented route. Preserve the current Next.js, Node, React, TypeScript, styling and motion stack. Use local assets and fonts already available. No new dependency, external runtime request or extra design service. Keep future screens in the written briefs until their assigned development batches.

Use alignment, contrast, whitespace and typography to create hierarchy. Avoid generic dashboard cards around every region, decorative gradients, oversized marketing headings inside tools, excessive pills and fake activity. Keep the existing FlowForge identity. Let the selected evidence, the rule it supports and the resulting effect be visually related wherever they already appear.

Document motion for every touched role, including deliberate stillness. Use existing motion primitives. Prefer 100–120 ms control feedback, 160–180 ms state transitions and 200–240 ms panel changes. Keep text readable on first paint. Use a grouped transition for new content. Never animate characters in amounts, IDs, timecodes or inputs. Disable unnecessary movement under reduced motion. Never delay access withdrawal, hide a failure or fabricate progress.

## 7. Verify and stop

- Reconcile all D01–D28 briefs with the frozen inventories. Report a row per D ID with its layout decision, state coverage and whether it was rendered or specified only. Prove the live B and R completion counts, queue head, handoffs, task definitions, D dependency mapping, controllers and original verification evidence are unchanged. An intentional new design-source binding is the only registry change.
- Test the original controller on a disposable fixture for a single-design UI batch, a multi-design UI batch such as B16 and a no-design batch. Check that a design-linked task receives its local D section(s) and MOTION without an MCP connection. Confirm future UI work does not require the installer or this handoff file. Never edit the live ledger to simulate those tests.
- Use synthetic data for before and after comparisons. Check representative real routes and component states at 390, 768, 1280 and 1440 px, keyboard traversal, 200% zoom, light and dark surfaces where present, long values, errors, loading and reduced motion. Check semantic element count, accessible names, actions, destinations, focus order and state transitions before and after. Inspect diffs visually. Resolve clipping, unintended horizontal scrolling, layout shifts and obscured controls. Never blindly accept updated screenshots.
- Run the actual project type checks, lint, relevant component, interaction, accessibility and visual tests. Replay relevant closed work through its read-only check command. Never start a B or R item or run the active verification writer on historical work. Never weaken a test to fit the new look. If a dependency is unavailable, report what remains unverified.
- Put sanitized proof and a short handoff under `evidence/ui-redesign/` outside historical batch folders. Record the reference, token source, screen inventory, before and after comparisons, test results, any gaps and the next eligible development item. Keep the existing Notion reporting cadence and totals. Do not create new progress rows or claim future screens are implemented.
- Stop after the redesign report. Wait for the user's separate everyday development prompt. The existing 11 PM Asia/Dhaka rule still applies to future continuous sessions.
