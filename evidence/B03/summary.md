# B03 · FastAPI boundary and shared contracts

## Scope

The internal FastAPI boundary and the generated TypeScript contract client.
No operator API, no migrations, no connector writes. Everything binds
127.0.0.1 and uses the local Supabase Postgres only.

## Changed paths

- `services/api/app/` — config validation, typed error envelope, structured
  redacted logging, request-context middleware (ids, origin rejection,
  disconnect cancellation), lifespan Postgres pool, liveness/readiness probes,
  typed diagnostics and a deterministic OpenAPI exporter.
- `services/api/tests/` — 22 pytest checks, one isolated schema per database
  fixture, real ASGI requests.
- `services/api/requirements.txt` + `requirements.lock.txt` — exact pins and
  the full transitive freeze for Python 3.14.4.
- `packages/contracts/src/client.ts`, `config.ts`, `index.ts` — typed client
  with timeout, caller-abort propagation and envelope parsing; public
  (`NEXT_PUBLIC_*`) and server-only (`FF_API_*`) configuration stay separate.
- `packages/contracts/openapi/openapi.json` and
  `packages/contracts/src/generated/openapi.ts` — generated, never hand-edited.
- `scripts/api/`, `scripts/contracts/generate.mjs` — dev boot, pytest wrapper,
  live probe and byte-stable drift check.
- `docs/api-setup.md`, `README.md`, `package.json` scripts, `.gitignore`
  (`.venv/`, caches), `tsconfig.base.json` (`allowImportingTsExtensions`).

## Commands and results

| Command | Result |
| --- | --- |
| `npm run api:test` | 22 pytest passed |
| `npm run contracts:check` | CONTRACTS OK, byte-identical |
| `node --test tests/contracts-client.test.mjs` | 10 pass, 0 skipped |
| `npm run api:probe` | LIVE PASS, 8 protocol checks |
| `npm run verify -- B03` | PASS run=8cf1defc6daf3b36, 4 checks, 18 assertions, 0 skipped |
| `npm run typecheck` | exit 0, strict |
| `node --test` (whole repo) | 72 pass, 0 failed |

## Manual evidence

- Live probe (`evidence/B03/api-live.json`): caller request id preserved and a
  generated 32 character hex id echoed in the header; malformed JSON 400
  `json_invalid`; foreign origin 403 `origin_denied`; declared loopback origin
  200; client abort logged as `request_cancelled` while the process kept
  serving; 14 log lines with correlation ids and no probe secret; a second
  instance with a dead database answered live 200 and ready 503
  `database_unavailable`.
- Findings fixed during the batch: psycopg cannot use the Windows Proactor loop
  (selector loop selected before app creation), and uvicorn does not cancel a
  sleeping handler on disconnect, so the middleware now watches
  `http.disconnect` for bodyless methods and logs the cancellation without a
  fabricated 500.
- Isolation: each database fixture created and dropped its own `ff_test_*`
  schema; no table outside it was touched and nothing was reset.

## Known limitations and next handoff

Only the internal boundary exists; `/api/v1`, authorization and migrations
arrive with their own batch. Diagnostics default to enabled locally and are
configurable off. Pytest is not TAP, so the runner counts 0 tests for that
check while its 22 tests still ran and passed. Supabase was left running; the
Temporal dev database is unchanged. Next batch: B04.

## Evidence files

- `evidence/B03/verification.json` — run-bound report (token 8cf1defc6daf3b36).
- `evidence/B03/api-live.json` — sanitized live protocol proof.