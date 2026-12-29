# B11 · Verified upload and private playback

## Scope

Connected the browser to the B10 bounded-import pipeline and made an approved
source privately playable. Preview approval and analysis consent are separate
persisted decisions; every read re-checks scope; discard fences access and
journals the cleanup. Design: D04 and D05 bound as written briefs (no Figma
selection exists for either ID).

## Changed paths

- `services/api/app/sources.py` — approval, consent, source guard, byte ranges, discard and purge journaling.
- `services/api/app/routers/sources.py` — approve-preview, consents, content (206/416) and delete routes.
- `services/api/app/media.py` — the asset read now returns both decisions.
- `services/api/app/routers/media.py` — `approval` and `consent` summaries on the asset response.
- `services/api/app/main.py` — registers the sources router.
- `services/api/app/config.py`, `services/api/app/db.py` — pool max size 8 and a checkout probe, so an aborted read cannot strand a connection.
- `supabase/migrations/20261217120010_tenant_preview_approvals_and_consent.sql` — approvals, consents, purge jobs.
- `services/api/tests/test_sources.py` — F-085, F-086, F-091.
- `apps/web/app/api/media/[...path]/route.ts` — same-origin no-buffer proxy.
- `apps/web/src/components/import/upload-queue.ts`, `upload-client.ts` — slicing, retry, gap recovery, digest, decisions.
- `apps/web/src/components/import/import-studio.tsx`, `app/(app)/workspace/import/page.tsx`, `import.module.css` — send, verify, approve, play, consent, discard.
- `apps/web/src/lib/auth/session.ts` — `workspaceForImport` opens a missing personal workspace and retries one transient read.
- `apps/web/tests/upload.spec.ts` (new), `upload-rules.test.mjs` (new), `import.spec.ts` (B09 assertions revised because sending is now a real step).
- `scripts/web/signin-proof.mjs` (per-batch media root, isolated upload invocation), `scripts/checks/registry.json`, `packages/contracts/*` (regenerated).
- `docs/private-playback.md` (new).

## Commands and results

- `npm run api:test` — 70 passed (67 existing + F-085, F-086, F-091).
- `node --test apps/web/tests/upload-rules.test.mjs` — 6 passed.
- `npm run db:migrate` — 10 migrations applied twice with an identical catalog (26 tables, 65 policies, 9 functions).
- `node scripts/db/run-tenant-tests.mjs` — 17 passed (all app tables forced-private, no browser grants).
- `npm run typecheck:web` — clean.
- `node scripts/web/build.mjs` — production build succeeded.
- `node scripts/contracts/generate.mjs` — snapshot and client match.
- `node scripts/web/secret-scan.mjs` — no secret material in the client bundle.
- `node scripts/web/signin-proof.mjs B11` — PASS: regression suite 44 passed, then a fresh API and the upload spec; 16 browser checks.
- `npm run verify -- B11` — **PASS run=be634a914dec1d8c**, 9 checks, 8 counted TAP tests, 0 skipped.

## Manual evidence

- `evidence/B11/browser.json` — 16 sanitized browser assertions.
- `evidence/B11/playback-approved-1440.png` — approved source with the player at 1440 × 960.
- `evidence/B11/discarded-1440.png` — discarded state with the journaled purge.
- `evidence/B11/verification.json` — the registered check results.

The browser proof uploads 320 KiB through the proxy, aborts the first part and
retries it, compares the verified hash with the local digest, reads `206`
windows, `bytes=-64`, an unsatisfiable `416` with `bytes */327680`, checks
private no-store headers, approves, plays, grants and withdraws consent, discards
and confirms the next read is refused.

## Known limitations

- On this Windows host the single-worker API stops accepting loopback
  connections after a long uninterrupted browser run. The proof therefore runs
  the regression suite and the upload suite as two invocations with a real API
  restart between them; the underlying defect is a follow-up.
- Approval covers the verified original only; editable renders and the analysis
  handoff belong to later batches.
- The synthetic proof file is not decodable video, so playback is proven by
  byte-exact ranges rather than frames.
- B09's browser assertions were revised because sending is now an explicit,
  working step; the B09 registry text was updated to match the real surface.

## Next handoff

B12 follows the ledger. The new tables, the guard and the proxy are the only
places that must change for derivative approval or an analysis handoff.
