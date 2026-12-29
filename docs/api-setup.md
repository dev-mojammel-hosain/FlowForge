# FastAPI boundary setup · LOCAL_ZERO

`services/api` owns business rules and authorization. It exposes the internal
loopback boundary (typed error envelopes, request correlation ids, origin
rejection, liveness/readiness, typed diagnostics) and, since B05, the verified
session and workspace commands under `/api/v1`:

| Route | Authority |
| --- | --- |
| `POST /api/v1/session/open` | Verified Supabase token → active application session |
| `POST /api/v1/session/revoke` | Persists a fence; an unexpired replay cannot reopen |
| `GET /api/v1/me` | Signed-in user; own memberships only |
| `POST /api/v1/workspaces` | Creates (or returns) the caller's personal workspace |
| `GET /api/v1/workspaces/{id}` | Active member read with the current revision |
| `PATCH /api/v1/workspaces/{id}` | Owner/admin edit under `If-Match`, bumps `version` |

Access tokens are verified against the local Supabase JWKS with `ES256` pinned;
issuer, audience, expiry, subject and `session_id` are all required before a
database query runs. A revoked application session stays refused even while its
token is still unexpired.

## Locked Python environment

Pins live in `services/api/requirements.txt`; `services/api/requirements.lock.txt`
holds the exact transitive freeze recorded on this host (Python 3.14.4).

```powershell
python -m venv services/api/.venv
services/api/.venv/Scripts/python -m pip install -r services/api/requirements.txt
```

On WSL2 use `services/api/.venv/bin/python`. The environment is ignored by Git;
it is rebuilt from the two requirement files, never committed.

## Configuration

Server-only values use the `FF_API_` prefix and never reach a browser bundle:

| Variable | Meaning |
| --- | --- |
| `FF_API_HOST` | Must be `127.0.0.1`; any other host fails validation |
| `FF_API_PORT` | Loopback port, default 8000 |
| `FF_API_DATABASE_URL` | Local Supabase Postgres; remote hosts fail validation |
| `FF_API_ALLOWED_ORIGINS` | JSON list of http(s) `127.0.0.1` origins |
| `FF_API_DIAGNOSTICS_ENABLED` | Internal diagnostics routes, local default true |
| `FF_API_SUPABASE_URL` | Local Supabase origin; issuer and JWKS URL are derived |
| `FF_API_SUPABASE_JWT_AUDIENCE` | Expected token audience, default `authenticated` |
| `FF_API_SUPABASE_JWKS_JSON` | Offline/test inline JWKS instead of the live endpoint |

The browser-safe client reads only `NEXT_PUBLIC_API_BASE_URL` and
`NEXT_PUBLIC_API_TIMEOUT_MS`. `packages/contracts/src/config.ts` keeps the two
readers separate, and no client helper stores a credential.

## Commands

```powershell
npm run api:dev            # uvicorn on 127.0.0.1:8000 with the locked venv
npm run api:test           # pytest; each database fixture uses an isolated schema
npm run api:probe          # real loopback proof incl. cancellation and a dead database
npm run api:session-probe  # real local sign-in, session fence and workspace proof
npm run contracts:check    # fail when the snapshot or generated client is stale
npm run contracts:generate # regenerate both from the app
```

The OpenAPI snapshot is `packages/contracts/openapi/openapi.json`; the generated
TypeScript types are `packages/contracts/src/generated/openapi.ts`. Never edit
either by hand: run the generator, which renders sorted keys so regeneration is
byte-stable.

## Platform note

psycopg's async pool cannot run on the Windows Proactor event loop. Two things
select a compatible loop:

- `app.platform_compat.ensure_windows_selector_loop()` runs when the app module
  is imported (tests and in-process clients).
- uvicorn 0.58 hard-codes `ProactorEventLoop` on Windows for its default
  asyncio factory, so the workspace scripts start it with
  `--loop app.platform_compat:selector_loop`. A manual
  `uvicorn app.main:app` on Windows needs the same flag before it can touch the
  database.
