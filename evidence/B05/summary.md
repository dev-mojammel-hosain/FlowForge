# B05 · Verified session and personal workspace

## Scope

Local Supabase bearer verification with the trusted issuer and JWKS, a persisted
application session with a revocation fence, and the six `/api/v1` session and
workspace routes. E21 verified identity and F-065 are proven with real local
sign-in plus synthetic control tokens. No operator UI, no invitations, no
connector writes and no database reset.

## Changed paths

- `supabase/migrations/20261217120007_tenant_session_fence_and_workspace_defaults.sql`
  — workspace `kind`/`timezone`, one personal workspace per owner (partial unique
  index), owner read/insert policies, session insert/update policies, the
  generalized immutability guard and the scoped `current_user_workspaces()`
  definer function.
- `services/api/app/config.py` — `FF_API_SUPABASE_URL`, audience, inline-JWKS
  override and TTL, all validated loopback-only.
- `services/api/app/auth.py` — ES256-only token verifier (JWKS, issuer,
  audience, expiry, subject, session id).
- `services/api/app/db.py` — `Database.request()`: one transaction, `SET LOCAL
  ROLE flowforge_api`, transaction-local identity.
- `services/api/app/accounts.py` — session open/revoke/touch, membership
  resolution, personal workspace creation with a per-user advisory lock, and
  revisioned edits with ordered event/outbox in the same commit.
- `services/api/app/dependencies.py`, `app/routers/session.py`,
  `app/routers/workspaces.py`, `app/main.py` — auth dependencies, the six routes
  and app wiring.
- `services/api/app/platform_compat.py`, `scripts/api/dev.mjs` — explicit
  selector-loop target for uvicorn on Windows (`--loop
  app.platform_compat:selector_loop`); uvicorn 0.58 otherwise forces a Proactor
  loop that psycopg cannot use.
- `services/api/tests/test_auth.py`, `tests/test_session_workspace.py`,
  `tests/conftest.py` — 20 new tests including `test_f065_jwt_scope`; ES256 test
  key/JWKS fixtures.
- `scripts/api/session-probe.mjs` — E21 live proof (16 checks), sanitized
  evidence and synthetic-account cleanup.
- `scripts/checks/registry.json` — five B05 checks.
- `services/api/tools/db_admin.py` — `purge-account` probe helper.
- `packages/contracts/openapi/openapi.json`, `src/generated/openapi.ts` —
  regenerated with the /api/v1 routes.
- `requirements.txt`/`requirements.lock.txt` — `PyJWT 2.15.1`,
  `cryptography 51.0.1` (plus `cffi`, `pycparser`); httpx is now runtime because
  JWKS fetch uses it.
- `docs/api-setup.md`, `docs/tenant-database.md`, `README.md`,
  `services/api/.env.example`, `package.json` (new `api:session-probe`; `npm
  test` now uses Node auto-discovery because `node --test tests/` fails on
  Node 24.21).
- `evidence/B05/` — this summary, `session.json`, `verification.json`.

## Commands and results

| Command | Result |
| --- | --- |
| pytest (whole API suite) | 59 passed |
| tenant pytest (schema/constraints/roles) | 17 passed |
| `npm run db:migrate` | 7 migrations, 10 tables, 28 policies, 9 functions, identical catalogs |
| `npm run db:tenant-tests` | 17 passed, exit 0 |
| `npm run db:direct-access` | 11 checks passed (shared E22 matrix re-run; see limitations) |
| `npm run contracts:generate` / `contracts:check` | regenerated; drift check exits 0 |
| `node scripts/api/session-probe.mjs` | 16 live checks passed |
| `npm run typecheck` | exit 0 |
| `npm test` | 72 passed |
| `npm run verify -- B05` | PASS run=5e3bc37a22b131e5, 5 checks, 18 counted tests, 0 skipped |

## Manual evidence

- E21 (`evidence/B05/session.json`): a real local sign-in (admin user + password
  grant) opens an active session; two racing first-workspace requests return one
  workspace (HTTP 201/200) and exactly one membership; an owner edit under
  `If-Match: "1"` advances to revision 2 with ETag `"2"`; a stale write answers
  412 without writing; revoke persists `revoked_at`; the unexpired token then
  fails `/me` and `/session/open` with `session_revoked`; the independent second
  session still lists its membership.
- F-065 (`tests/test_session_workspace.py::test_f065_jwt_scope`): a token signed
  by another project (unknown kid) and a revoked session both answer 401 with no
  workspace text; a valid identity without membership gets 404 `not_found` and
  an empty `/me`; the owner still reads their own workspace.
- Catalog after B05: every `app` table still forced-private with policies, no
  browser grants, no publicly executable function, and the new definer function
  pins `search_path`.
- Token checks: expired, wrong issuer, wrong audience, missing `session_id`,
  non-UUID subject, `role != authenticated`, HMAC and `alg: none` are all
  rejected by `tests/test_auth.py`.
- Cleanup verified after the live proof: 0 workspaces, 0 auth users and 0
  session rows remain in the local database.

## Known limitations and next handoff

- Migrations are still applied through the workspace tool, so the Supabase CLI
  migration ledger remains behind; the SQL is idempotent.
- The JWKS cache is in-process with a 300 s TTL and refreshes on an unknown kid;
  revocation is authoritative per request, not cached.
- `GET /api/v1/me` uses one definer function scoped to `app.current_user_id()`;
  invitation and member-management routes are a later batch.
- Running B04's shared `db:direct-access` matrix during B05 refreshed
  `evidence/B04/direct-access.json` with the current 7-migration list (same 11
  sanitized checks). B04's ledger row and summary were not changed.
- Next batch: B06.

## Evidence files

- `evidence/B05/verification.json` — run-bound report (token 5e3bc37a22b131e5).
- `evidence/B05/session.json` — sanitized E21 checklist from the live probe.
