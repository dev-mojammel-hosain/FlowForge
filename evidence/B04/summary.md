# B04 · Tenant database foundation

## Scope

Private tenant schema, narrow database roles, transaction-local identity with
default denial, catalog-driven isolation proof and the direct-access matrix.
No operator API, no connector writes and no database reset.

## Changed paths

- `supabase/migrations/` — six idempotent migrations: schemas/roles, identity
  tables, event/outbox/idempotency tables, guard functions and triggers, RLS
  policies, service-role policies and narrowed grants.
- `services/api/tools/db_admin.py` — apply, fingerprint and the disposable
  “schema up twice” verification.
- `services/api/tests/test_tenant_schema.py`, `test_tenant_constraints.py`,
  `test_tenant_roles.py` — 17 tenant tests including `test_f066_table_isolation`
  and the catalog discovery helper; tenant fixtures live in `conftest.py`.
- `scripts/db/migrations.mjs`, `run-tenant-tests.mjs`, `direct-access.mjs` — the
  three registered commands.
- `docs/tenant-database.md`, README section, `package.json` scripts.

## Commands and results

| Command | Result |
| --- | --- |
| `npm run db:migrate` | 2 databases, 6 migrations, identical catalogs |
| `npm run db:tenant-tests` | 17 passed |
| pytest (whole API suite) | 39 passed |
| `npm run db:direct-access` | 11 checks passed |
| `npm run verify -- B04` | PASS run=e8bb7205b19fded8, 3 checks, 13 assertions, 0 skipped |
| `npm run typecheck` | exit 0 |
| `node --test` | 72 passed |

## Manual evidence

- Catalog: 10 tables, 24 policies, 8 functions. Every discovered table has RLS
  enabled and forced plus at least one policy; `anon` and `authenticated` hold no
  privilege on any table; no function is executable by PUBLIC, anon or
  authenticated; every definer function pins `search_path`.
- Two synthetic tenants with owners, events and outbox rows. A cross-tenant
  insert is refused by RLS, a foreign-tenant outbox row is refused by the
  composite key, a second active owner is refused by the partial unique index,
  a version jump raises `version_conflict`, an id change raises `immutable_id`,
  and a rolled-back position is reassigned rather than skipped.
- Pool reuse: after an authorization rollback the same connection reports a NULL
  workspace and user, reads zero events and cannot insert without identity.
- Direct access (`evidence/B04/direct-access.json`): anon and signed-in reads of
  `app.workspaces` and a direct membership write answer 404 `PGRST205`; the
  public-schema probe also 404; a real private bucket with one object (service
  listing shows exactly 1) is invisible to anon and to the signed-in user
  (listing `[]`), and anon download answers 400 `NoSuchKey`; the FastAPI
  liveness path answers 200.
- Findings fixed during the batch: local `postgres` is not a superuser, so
  guarded membership grants let the migration role assume service roles; `SET
  ROLE` is rolled back with its transaction, so tests reassume it per request;
  Supabase Storage answers `200 []` for a denied private listing, so the proof
  seeds a real object and asserts zero exposure instead of expecting an error.
- Migrations were applied forward to the local database; nothing was reset.

## Known limitations and next handoff

Migrations are applied through the workspace tool, so the Supabase CLI migration
ledger is not updated; the SQL is idempotent for a later CLI run. The relay’s
outbox select policy is deliberately unscoped for the service role that claims
work; no business endpoints exist yet. Next batch: B05.

## Evidence files

- `evidence/B04/verification.json` — run-bound report (token e8bb7205b19fded8).
- `evidence/B04/direct-access.json` — sanitized direct-access matrix.