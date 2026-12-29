# B16 blocked — scope and environment do not fit the remaining window

- **Selected:** B16 (ACTIVE, run=a8e2e1f8c35795f7, scope=dee34f65c74e067c), started
  2026-12-23 21:22:49 +06:00 after R04 and R05 were checked.
- **Deadline:** 23:00:00 +06:00 (session 20261223T204105-413c7b); about 90 minutes
  remained at start.
- **Code written for B16:** none. No files were edited, no migration was added, no
  check was registered.

## Why this is blocked

1. **Scope.** B16 needs a new HTTP contract (`POST
   /api/v1/workspaces/{workspace_id}/analyses/{id}/answers`), persisted answers
   with author/evidence/revision/supersession, question generation from competing
   evidence, a Node SSE event stream with polling fallback, an evidence player, a
   virtualized timeline, claim badges, a one-question panel, F-016, F-020 and
   F-087 behavior tests, a motion inventory for every touched component and text
   role, and browser proof at 390, 768 and 1440 widths with keyboard seek,
   refresh durability, reconnect after backgrounding and reduced motion. That is
   several hours of work; it cannot be finished and verified before 23:00.
2. **Proof environment.** The required browser proof needs the local Next.js app
   and local Supabase sign-in stack running. They are not running in this session:
   `npm run check -- B07` already stops at `scripts/web/signin-proof.mjs` for that
   reason (logged in `evidence/v4.1/R04/b07-replay.log`). A browser click-and-seek
   proof could not be produced here without them.

## Smallest resume action

1. Authorize a fresh session with a window of at least three hours and start the
   local Supabase and web stack.
2. Run `node .flowforge/batch.mjs start B16` to resume this ACTIVE row (it
   requires a fresh `node .flowforge/session-clock.mjs can-start`).
3. Read the printed brief and the D05/D06 written briefs, implement the answers
   contract and the evidence review surface, register the F-016/F-020/F-087
   checks, run `npm run verify -- B16`, then `done B16` and read back `status B16`.

## Ledger state

The B16 checkbox stays open. R04 and R05 are checked; B15 is done; repairs 5/8.
