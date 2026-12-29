# FlowForge

Turn a screen recording into a workflow a person can inspect, correct and test.
Work lands one verified batch at a time, and the ledger in `FLOWFORGE.md` is the
only source of progress.

## Requirements

- Node.js 24 LTS (`node --version` must report `v24.x`). The root manifest pins
  `>=24.0.0 <25.0.0`.
- npm 11 (`>=11.0.0 <12.0.0`).
- Windows PowerShell or WSL2 with the same commands. Every script is a plain
  `node` invocation, so no Bash-only npm script is needed.

## Layout

| Path | Purpose |
| --- | --- |
| `apps/web` | Next.js App Router surface and the D01 design foundation. |
| `services/api` | Node-side stub; the FastAPI service owns business rules and authorization. |
| `workers` | Temporal worker skeleton. |
| `packages/contracts` | Shared transport shapes, never a source of authority. |
| `tests` | `node:test` files that the verification protocol runs for real. |
| `scripts` | Verification runner, registry and the check extender. |
| `evidence/Bnn/` | Sanitized per-batch proof: `verification.json` plus `summary.md`. |
| `.flowforge/batch.mjs` | Controller that reads and updates the ledger. |

## Verification

Progress claims come from the repository, not from chat history. The runner
reads only the matching ledger row, requires a live run token, deletes any stale
success first, runs the registered commands with checked exit status, refuses
skipped tests and a changed token, and writes evidence only on success.

```powershell
npm install
node .flowforge/batch.mjs start B01   # only for an authorized batch
npm run verify -- B01                 # ACTIVE batch: publishes evidence/B01/verification.json
npm run check -- B01                  # DONE batch: replays the checks, writes nothing
```

A run passes only when every registered check exits 0 with no skipped required
test. The runner never edits the ledger: only the controller checks a batch off,
and only after the evidence for that exact run token exists.

### Adding a check for the next batch

Register one real command with at least one named assertion:

```powershell
node scripts/add-check.mjs B02 "layout smoke" "required file exists" -- node --test --test-reporter=tap tests/example.test.mjs
```

Add `--dry-run` to preview the entry, or `--help` for usage. The batch ID must
already exist in `FLOWFORGE.md`, duplicate check names are refused, and the
entry is written to `scripts/checks/registry.json` atomically.

## Local services

The workspace runs locally only: loopback ports, local Supabase, a self-hosted
Temporal dev server and no paid service.

```powershell
npm run doctor            # read-only preflight with install or fix actions
npm run services:start    # idempotent: starts only what is missing
npm run services:status   # health, pid and Temporal dev database size
npm run services:stop     # stops what this profile started, keeps all data
```

Ports, private `data/` storage, install steps and troubleshooting are in
`docs/local-setup.md`. The profile itself lives in `scripts/local/profile.mjs`,
and the doctor exits non-zero while a core prerequisite is missing.

## Web foundation

`apps/web` holds the D01 design foundation: semantic tokens, local Inter/IBM Plex
Mono fonts, accessible primitives and a shared motion inventory. The component
gallery is development-only; no product routes exist yet.

```powershell
npm run dev:web        # gallery at http://127.0.0.1:3000/gallery
npm run build:web      # production build gate
npm run typecheck:web  # strict TypeScript including browser tests
npm run test:web       # Playwright: gallery, accessibility, motion, evidence
```

Details are in `docs/web-foundation.md`: token mapping, every primitive and its
states, the motion tiers (120/180/240 ms with drawn reduced variants) and the
sanitized evidence written to `evidence/B06/`.

## API and contracts

The FastAPI boundary in `services/api` exposes the internal loopback surface
(typed error envelopes, request ids, origin rejection, liveness/readiness and
typed diagnostics) plus the verified session and workspace commands under
`/api/v1`. Bearer tokens are verified against the local Supabase JWKS with
`ES256` pinned, and a revoked application session stays refused.

```powershell
python -m venv services/api/.venv
services/api/.venv/Scripts/python -m pip install -r services/api/requirements.txt
npm run api:dev            # boot on 127.0.0.1:8000 with the local database
npm run api:test           # pytest, one isolated schema per database fixture
npm run api:probe          # real loopback proof: success, malformed JSON, origin, cancellation, database down
npm run api:session-probe  # real local sign-in, session fence and workspace proof
npm run contracts:check    # OpenAPI snapshot and generated client drift
npm run contracts:generate # regenerate the snapshot and the typed client
```

`services/api/requirements.lock.txt` is the exact transitive freeze. The
snapshot `packages/contracts/openapi/openapi.json` and the typed client
`packages/contracts/src/generated/openapi.ts` are generated, never hand-edited.
Server-only settings use the `FF_API_` prefix; the browser-safe client reads
only `NEXT_PUBLIC_*` values. Details are in `docs/api-setup.md`.

## Tenant database

Migrations in `supabase/migrations/` create the private `app` schema: forced row
level security, transaction-local identity with default denial, per-workspace
event positions, narrow `flowforge_api`/`worker`/`relay` roles and no browser
privileges. Details are in `docs/tenant-database.md`.

```powershell
npm run db:migrate        # apply twice in two throwaway databases, compare catalogs
npm run db:tenant-tests   # catalog isolation (F-066), constraints and role behavior
npm run db:direct-access  # publishable key + signed-in user attempt direct access
```

## Evidence rules

- Tracked: the sanitized `verification.json` and `summary.md` for a batch.
- Not in Git: raw recordings, private media, `.env` files, caches and anything
  containing customer data or credentials (see `.gitignore`).
- Manual observations need a recorded, sanitized artifact. A script never
  signs for a person, and no check may be stubbed or weakened.

## Boundaries

No automatic commits, pushes or deployments. No real connector writes, no paid
services and no invented AI results, progress or permissions.
