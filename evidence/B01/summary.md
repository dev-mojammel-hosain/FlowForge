# B01 · Repository and honest verification

## Scope

First batch. Created the npm workspace skeleton and the verification protocol.
No screens, no Docker services, no vendor integrations, no connector writes.

## Changed paths

- `package.json`, `package-lock.json` — private root workspace, `engines` pinned to
  Node `>=24.0.0 <25.0.0` and npm `>=11.0.0 <12.0.0`, four workspaces, pinned
  `typescript@5.9.3` and `@types/node@24.19.5`.
- `apps/web`, `services/api`, `workers`, `packages/contracts` — private workspace
  manifests plus one typed entry file each. `packages/contracts` holds shared
  transport shapes and states that authority stays in the FastAPI service.
- `tsconfig.base.json`, `tsconfig.json` — strict TypeScript baseline (strict,
  NodeNext, noUncheckedIndexedAccess, exactOptionalPropertyTypes, noEmit).
- `.editorconfig`, `.gitignore` — utf-8/lf baseline; ignores caches, secrets,
  raw/private evidence and scratch files while keeping the ledger, controller and
  sanitized evidence tracked.
- `scripts/verify.mjs`, `scripts/lib/ledger.mjs`, `scripts/lib/registry.mjs`,
  `scripts/lib/runner.mjs`, `scripts/checks/registry.json` — the verification
  protocol: targeted ledger row parse, run token, per-ID registry, checked exit
  status, skip refusal, stale-token refusal, atomic evidence write.
- `scripts/add-check.mjs` — documented command that registers a check for the
  next batch.
- `tests/repo-layout.test.mjs`, `tests/package-consistency.test.mjs`,
  `tests/verify-runner.test.mjs` — real `node:test` checks.
- `README.md`, `evidence/README.md` — usage, evidence rules, boundaries.

## Commands and results

| Command | Result |
| --- | --- |
| `node --version` | v24.21.0 |
| `npm --version` | 11.19.0 |
| `npm install` | 12 packages audited, 0 vulnerabilities |
| `npm run verify -- B01` | PASS run=8caac95b06f5f966, 4 checks, 26 tests, 0 skipped |
| `node scripts/verify.mjs B09` | FAIL "Unknown batch ID: B09 (no registry entry)", exit 1 |
| `node scripts/verify.mjs --check B01` | FAIL "B01 is ACTIVE, not DONE. Replay only closes batches.", exit 1 |
| `node scripts/add-check.mjs --help` | Usage printed, exit 0 |
| `node scripts/add-check.mjs --dry-run B02 ...` | Entry printed, registry reported unchanged, exit 0 |
| `node scripts/add-check.mjs --dry-run B99 ...` | FAIL "Unknown batch ID: B99 (no ledger row)", exit 1 |

Registered checks, all exit 0: repository layout (8 tests), workspace package
consistency (6 tests), verification runner protocol (12 tests), strict
TypeScript project check.

Required failure modes proved by `tests/verify-runner.test.mjs`: unknown batch ID,
no registered checks, nonzero child command, skipped required test, changed run
token, check without required assertions, inactive batch refused by verify mode,
stale success deleted before checks run, replay refused on a non-DONE batch.
Each fixture is built in the OS temp directory, so no fixture enters this folder.

## Manual evidence

- `npm run verify -- B01` printed the PASS line above and wrote
  `evidence/B01/verification.json` with `run` equal to this batch's token.
- A dry-generated B02 check entry was printed and the registry file was reported
  unchanged; no speculative B02 check was written.
- Root tree inspected: only skeleton packages, scripts, tests, evidence and the
  root config files. No Dockerfile, no compose file, no Next.js config, no
  screens, no vendor SDKs.

## Known limitations

- `apps/web` is a placeholder package: Next.js is not installed yet, because B01
  excludes screens and stacks. Its UI batch owns that install.
- `services/api` is a Node-side stub only; the FastAPI service and its locked
  Python environment arrive with the batch that owns backend rules.
- `workers` carries no Temporal workflow yet.
- No commit, push or deployment was made. Files remain untracked or modified in
  the working tree by design.
- TypeScript is pinned at 5.9.3 while npm reports 7.x as latest; 5.9.x was chosen
  as the stable line for Node 24 types. Changing it is a deliberate batch action.

## Next handoff

B02 registers its first real check before implementing anything:

```
node scripts/add-check.mjs B02 "check name" "required assertion" -- node --test --test-reporter=tap tests/example.test.mjs
```

then `node .flowforge/batch.mjs start B02` and `npm run verify -- B02`. The
runner, registry and evidence rules are in place; do not weaken them per batch.
