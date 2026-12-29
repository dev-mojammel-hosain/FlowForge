# B09 · Private preview and submission

## Scope

The choose → preview → send → allow-analysis boundary for one supported
sanitized recording, entirely on the device until a separate decision, plus a
metadata-only submission boundary whose sink is in-process and development-only.
D04 was bound as `spec` under the standing written-brief authorization. No
recording, editing, cloud upload or inference exists in this batch.

## Changed paths

- `services/api/app/imports.py`, `services/api/app/routers/imports.py`,
  `services/api/app/main.py` — metadata-only submission, explicit affirmative
  decision, supported-type and size rules, builder-or-above role, in-process
  development sink, production 404.
- `services/api/tests/test_imports.py` — F-011.
- `packages/contracts/...` — regenerated for the new route.
- `apps/web/src/components/import/{import-rules.ts,import-studio.tsx}` — the
  acceptance rules and the choose/preview/discard island.
- `apps/web/app/(app)/workspace/import/{page.tsx,import.module.css}` — the guarded
  import screen.
- `apps/web/src/components/shell/destinations.ts` — Import is an implemented
  destination.
- `apps/web/tests/{import.spec.ts,import-rules.test.mjs,auth-guard.test.mjs,shell.spec.ts}`
  — the new proof and the destination count updates.
- `scripts/checks/registry.json` — seven B09 checks.
- `docs/private-import.md`, `evidence/B09/` — documentation and proof.

## Commands and results

| Command | Result |
| --- | --- |
| `npm run verify -- B09` | PASS run=52eadba639deeac8, 7 checks, 4 counted TAP tests, 0 skipped |
| `npm run api:test` | 65 passed (including F-011) |
| `node --test apps/web/tests/import-rules.test.mjs` | 4 passed |
| `npm run typecheck:web` | exit 0 |
| `node scripts/web/build.mjs` | compiled, import page dynamic |
| `npm run contracts:check` | match |
| `node scripts/web/signin-proof.mjs B09` | 44 Playwright tests, 12 B09 assertions, exit 0 |

## Manual evidence

- `browser.json` (12 checks): real filename from a chosen file, local object URL
  preview, local seek, zero `/api/` or submission requests during preview and
  discard, object URL revocation on discard, focus returned to the chooser, a
  refused PDF before any preview, a cancelled chooser leaving the empty state, no
  metadata submitted for refused or cancelled files, unavailable submission and
  analysis with their reasons, and 390 px reflow.
- `live.json`: FastAPI on `127.0.0.1:8013`, migrations applied, a synthetic
  account created and removed, Playwright exit 0.
- Screenshots: `import-preview-1440.png`, `import-390.png`.
- F-011 (pytest): a discard answers `submitted: false` and never reaches the sink;
  an unauthorized send is refused; extra keys (media) are refused with 422; an
  unsupported type is refused; a viewer and a foreign identity are refused; an
  authorized send records metadata only and reports `inference_state`
  `not_requested`; `/inference` does not exist (404).

## Known limitations and next handoff

- The browser test uses a synthetic MP4 byte buffer, so the player reports that it
  could not read the duration. A real duration frame is measured only once a
  media fixture or FFmpeg probe exists (B11). The UI states the unknown duration
  honestly instead of guessing.
- The development sink is process-scoped metadata with no durability; durable
  parts, receipts and verification arrive in B10/B11.
- The Send and analysis controls stay disabled by design; nothing queues work.
- Next batch: B10 (bounded import and durable parts) has no design link.
