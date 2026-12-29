# FlowForge · one-time visual redesign

**Date** 22 December 2026 · **Owner request** `FlowForge-UI-Redesign.md` · **Batch ledger** untouched at 14/66 with B15 at the head.

This folder is the sanitized proof for the redesign. It is not a batch folder: no B or R item was started, marked, or re-run, and no historical evidence was overwritten.

## 1. Scope

- Restyled every interface that exists in the repository: the D01 component library (`/gallery`), sign-in (`/sign-in`), the workspace (`/workspace` shell and its states) and the import studio (`/workspace/import`).
- Rewrote the visual direction in `FLOWFORGE.md`: the shared design section, the MOTION contract with resolved values, and all 28 D briefs. Retitled the registry, replaced the design-tool guidance, and embedded the new direction in the workspace rule.
- Added `.clinerules/04-flowforge-local-ui.md` and bound D01–D28 to their written briefs.
- Preserved every element, label, accessible name, route, action, state, event handler, data contract, permission and business behaviour. No backend file, no API call, no verification check and no progress row changed.

## 2. Reference and why

Reference chosen from the installed `awesome-design-md` library: **`linear.app`** — "dense, technical, quietly luxurious … measured negative tracking … cards live as charcoal panels with hairline borders … the accent appears on the brand mark, focus rings, and a few intentional CTAs — never decoratively."

Shortlist and the deciding test (can the reader find the selected evidence, distinguish state, see the primary action and compare exact amounts?):

| Candidate | Fit for FlowForge | Decision |
|---|---|---|
| `linear.app` | Dense record editing, hairline structure, one scarce accent, tabular mono for identifiers, keyboard-first | **Chosen** |
| `supabase` | Strong developer console, but its identity leans on code panels and a heavier dark treatment than these evidence screens need | Rejected |
| `posthog` | Built for analytics surfaces; its colour-led chart vocabulary would fight a screen whose job is comparing one amount to one rule | Rejected |

What was translated, not copied: a three-step light surface ladder with hairlines instead of card chrome, one pine accent reserved for the primary action, focus, true selection and the active destination, a tighter type ramp with negative tracking on display sizes, tabular mono for money, timecodes and identifiers, 44 px targets with 40 px dense data rows, and elevation only on transient layers. FlowForge keeps its own mark, wordmark, product copy and the graphite media stage; no other product's screen, logo or palette was imported.

## 3. Token source

`apps/web/src/styles/tokens.css` is the single place a value is defined, and `FF:MOTION` in `FLOWFORGE.md` restates the same values for a fresh session. Highlights: canvas `#F4F6F3`, editor `#FFFFFF`, raised `#FAFBF9`, neutral `#EBEEEA`, media `#0E1A17`; ink `#16211D` / `#4F5D58` / `#5F6C65`; pine `#006249` with mint `#9CF2BA` on graphite only; hairlines `#E5EAE4` / `#D9E0DA` / `#7C8983` / `#AEB9B3`; radii 8 / 12 / 999; ramp 28/36 → 21/28 → 16/24 → 14/21 → 13/18 mono → 12/16 caption; motion 120/180/240/140 ms over 4–6 px.

The tertiary ink was darkened from `#69766F` to `#5F6C65` during verification: axe measured 4.37:1 for `#69766F` on the canvas, below the 4.5:1 floor. The corrected pair is 4.8:1 on canvas and 5.5:1 on white, and the contract now states the floor explicitly.

## 4. Changed paths

- `apps/web/src/styles/tokens.css`, `globals.css`, `ui.module.css` — rewritten system, primitives and type roles.
- `apps/web/app/gallery/gallery.module.css`, `gallery.tsx` — spec-sheet layout, denser specimens, no card grid; palette and type specimens now cite the new values and the local direction.
- `apps/web/app/sign-in/sign-in.module.css` — 400 px form column, hairline stage, single trace, no gradient.
- `apps/web/src/components/shell/shell.module.css` — dense header and rail, flat current state, quieter notices and panels.
- `apps/web/app/(app)/workspace/workspace.module.css` — rule-separated sections, dense table with right-aligned mono columns.
- `apps/web/app/(app)/workspace/import/import.module.css` — steps as rule-separated sections, mono meta list, present error plates.
- `apps/web/tests/tokens.test.mjs` — expectations updated to the new authoritative values, plus a new guard that every `var(--token)` in every stylesheet resolves to a declared token.
- `apps/web/tests/gallery.spec.ts` — the two hard-coded colour expectations follow the new tokens; no assertion was relaxed.
- `apps/web/tests/design-system.spec.ts` — new layout-invariant proof at 1440/1280/768/390/720.
- `apps/web/tests/gallery.spec.ts-snapshots/*` — regenerated after inspecting the render.
- `FLOWFORGE.md` — shared design direction, MOTION contract, D01–D28, registry, design guidance, embedded rule.
- `.clinerules/01-flowforge.md` — regenerated from `FF:RULE` and verified identical.
- `.clinerules/04-flowforge-local-ui.md` — new local UI exception.

## 5. Commands and results

| Command | Result |
|---|---|
| `npm run typecheck:web` | exit 0 |
| `npm run build:web` | exit 0, `Compiled successfully`, 8 routes |
| `node --test apps/web/tests/tokens.test.mjs` | 7 pass, 0 fail |
| `node --test apps/web/tests/inventory.test.mjs tokens.test.mjs auth-guard.test.mjs` | 18 pass, 0 fail |
| `playwright test gallery design-system a11y motion` | **33 passed** (13 + 10 + 4 + 6) |
| Controller fixture: single-design batch (B17 / D07) | exit 0, head row reported, 1 design line, MOTION printed, no MCP/figma/`node-id` text |
| Controller fixture: multi-design batch (B16 / D05 D06) | exit 0, 2 design lines, MOTION printed |
| Controller fixture: no-design batch (B15) | exit 0, 0 design lines, no MOTION printed |
| `node .flowforge/batch.mjs figma D02` (no network) | exit 0, shared local direction + `### D02` |
| `node .flowforge/batch.mjs status` | `14/66 complete. - [ ] B15 | TODO …` |
| `node .flowforge/v41.mjs status` | `Repairs 0/8. Selected R01. Outcome: BLOCKED (unchecked)` |

Fixture runs used a temporary copy of the ledger under the OS temp directory. The live ledger was never edited to simulate those cases.

Both earlier Playwright failures were real and were fixed, not accommodated: the axe contrast violation above, and a strict-TypeScript error in the new spec. The Next.js dev overlay shows a pre-existing hydration warning (`style={{caret-color:"transparent"}}`) in development only; the same "1 Issue" badge is present in the pre-redesign `evidence/B06/gallery-light-1440.png`, no project file sets that style, and the console-error assertion still passes.

## 6. Pairs

| Surface | Before | After |
|---|---|---|
| D01 gallery 1440 | `before-gallery-1440.png` | `after-gallery-1440.png` |
| D01 gallery 390 | `before-gallery-390.png` | `after-gallery-390.png` |
| D01 evidence chips (graphite) | `evidence/B06/gallery-dark-chips.png` | `after-gallery-dark-chips.png` |
| D02 sign-in 1440 | `before-signin-1440.png` | `after-signin-1440.png` |
| D02 sign-in 390 | `before-signin-390.png` | `after-signin-390.png` |
| D03 workspace 1440 | `before-workspace-1440.png` | not rendered here (see §8) |
| D04 import 1440 | `before-import-1440.png` | not rendered here (see §8) |

What changed, concretely: the gallery moved from a bordered card around every specimen to a rule-separated spec sheet with a sticky 232 px index; the palette became a token table whose names cannot clip; the type ramp became one row per role with the spec right-aligned; the motion inventory gained fixed column widths and uppercase column heads; sign-in gained a hairline stage with a single trace instead of a gradient, and a 400 px form column with a reserved error plate; the workspace lost its container card and gained a dense table with right-aligned tabular mono revision and timestamp columns; import steps became numbered rule-separated sections.



## 7. D01–D28 reconciliation

“Rendered” means the surface exists and was compared in a browser at the named widths. “Restyled, not rendered” means the files exist and were rewritten, typechecked and compiled, but the route needs the local Supabase stack this machine cannot start (see §9). “Specified” means the screen is still a written brief for its future batch.

| ID | Layout decision | State coverage in the brief | Status |
|---|---|---|---|
| D01 | Spec sheet: sticky 232 px index, 720 px reading column, hairline sections; specimens as rules, not cards | default, hover, pressed, focus, disabled, loading, error, selected, open, confirmed; reduced motion; 1024/768/390 reflow | **Rendered** 1440/1280/768/390/720 |
| D02 | 400 px form column + graphite editorial stage; reserved error plate; single hairline trace | signed-out, invalid, submitting, expired callback, offline, reduced motion | **Rendered** 1440 + 390 signed-out; other states need the auth stack |
| D03 | Rail + reading column, table under a column rule, right-aligned mono revision/time | first visit, populated, no results, unavailable, stale edit, reset confirmation, drawer | Restyled, not rendered |
| D04 | Numbered rule-separated steps, 16:9 graphite player, mono meta list | empty, preview, consent, progress, failure, verified, low disk | Restyled, not rendered |
| D05 | Player + 360 px transcript + one full-width ruler; shared mono time column | selected, paused tail, pending OCR, offline model, missing span, expired, withdrawn | Specified |
| D06 | Citations on a shared time column above the choice group; amounts by place value | confirmed, conflicting, missing interval, unable to infer, expired, regeneration diff | Specified |
| D07 | Step navigator 280 px + inspector; operator as its own control | missing source, unresolved target, unsaved, conflict, scenario creation | Specified |
| D08 | Fixture list + wide ordered inspector; expected/actual columns | one-cent-above, missing currency, assertion failed, recovering, stale, duplicate | Specified |
| D09 | Preflight definition list; fixed-width timer in a compact bar | denied, muted, paused, active, finishing, browser-ended, low disk | Specified |
| D10 | Three independent tracks on one scale; exact interval as text | interrupted, unknown time, low space, changed file, consent withdrawn, deferred replica | Specified |
| D11 | Dark stage + pale inspector + multitrack ruler; list alternative | local edit, consent, rendering, failed verification, approved, edits-since-approval | Specified |
| D12 | Dotted canvas, compact shelf, reserved 320 px inspector | blank, sample, from recording, clone, selected route, invalid port, removal, undo | Specified |
| D13 | Configuration-led inspector; three aligned conflict columns | locked source, conflicting edit, revision warning, remap, discard | Specified |
| D14 | Portability decision as headline; per-step compatibility table | eligible, blocked, expired, revoked, pilot bridge | Specified |
| D15 | Identity / role / action on one row; queue separated by a rule | invite, resend, revoke, expired, role change, owner protection, transfer | Specified |
| D16 | Permissions summary beside a separate media grant | tightened policy, issuance, withdrawal mid-playback, expired, purge pending | Specified |
| D17 | One resource identity per line with immutable ID intact | consent declined, expired, revoked, renamed, no permission, schema mismatch | Specified |
| D18 | Document page beside validated fields; region chips beside values | conflicting totals, missing currency, encrypted, too large, changed revision | Specified |
| D19 | Semantic change first, timeline second, fixed review footer | submit, pending, stale test, rejected mapping, activation, pause, rollback | Specified |
| D20 | Dense run list, right-aligned mono timestamps, side-by-side detail | empty, admitted, review pending, running, partial, unresolved, canceled, duplicate | Specified |
| D21 | Queue + dominant effect preview + quiet decision footer | locked source, conflicting decision, expiry, reassignment, permission loss | Specified |
| D22 | Verified receipt structured, uncertainty bordered and above actions | confirmed unsent, unknown, delivered, cancelled, remediation, bulk pause | Specified |
| D23 | Tabs + aligned trigger/occurrence/queue grid; mono occurrences | timezone skip, repeated hour, empty queue, replay conflict, consumed ticket, invalid signature | Specified |
| D24 | Same data as tray and full page; aligned event columns | no alerts, duplicate hint, catching up, polling fallback, unavailable, access removed | Specified |
| D25 | Fixed unit/value columns; digests wrap instead of truncating | empty audit, filtered, denied, revoked download, deletion receipt | Specified |
| D26 | Availability → pressure → scope order; text and icon status | healthy, dependency down, throttled, partial outage, paused, auto-expiry | Specified |
| D27 | Aligned A/B columns; thresholds on a shared baseline | conflicting thresholds, removed bindings, stale template, update diff | Specified |
| D28 | Persistent simulation banner; limits/expiry/scope grouped | replay ignored, cap reached, unauthorized reviewer, withdrawal, expiry | Specified |

Every D row keeps its original title and “need by” batch; only the design-source field changed, from a remote link or `PENDING` to `spec`.

## 8. Ledger and evidence integrity

- Queue: `14/66 complete`, head `B15 | TODO`; all 66 B rows hash-identical to the pre-redesign snapshot. One B row was repaired during this audit after a stray character appeared in its handoff text; it now matches the snapshot exactly.
- Repairs: `0/8`, selected `R01`, outcome unchanged. `FLOWFORGE-v4.1.md`, `.flowforge/batch.mjs`, `.flowforge/v41.mjs`, `02-flowforge-daily.md` and `03-flowforge-v41.md` are byte-identical to the snapshot.
- Historical evidence: 74 files before and after, zero drift outside this new folder.
- Design rows: 28 of 28 read `spec`; titles and “need by” batches unchanged.
- Controller plumbing: a design-linked batch receives its local D section(s) plus the MOTION contract with no MCP connection; a no-design batch receives neither; the legacy `figma Dnn` command prints local text only.

## 9. Gaps and what was not verified

1. **D03 and D04 are not rendered here.** The local Supabase stack needs Docker, and no Docker runtime is installed on this machine (`com.docker.service` is absent; `npm run services:start` fails with “Docker daemon is not answering”). Those routes were rewritten, typechecked (`tsc` exit 0), compiled by `next build` (exit 0), and a token guard proves every `var(--token)` in those stylesheets resolves to a declared value. Their authenticated states stay visually unverified until the stack runs.
2. **B07 and B09 browser proofs were not re-run** for the same reason. No historical evidence was overwritten.
3. **The narrow motion-inventory table scrolls horizontally** inside its own container by design: six columns cannot be read at 390 px without either scrolling or dropping table semantics, and fixed column widths keep the row height stable. The page itself never scrolls sideways; `design-system.spec.ts` asserts both facts.
4. **The development-only hydration warning** described in §5 remains. It is not caused by this redesign and does not appear in a production build.

## 10. Next action

Nothing further is required for the redesign. The next eligible development item is unchanged: `node .flowforge/batch.mjs next` selects **B15 · Typed graph compiler and canonical digests**. Wait for the owner's separate development prompt; do not start it from here.

