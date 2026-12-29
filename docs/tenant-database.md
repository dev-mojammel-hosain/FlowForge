# Tenant database foundation · B04

Every business table lives in schema `app` with a workspace key, forced row
level security and restricted grants. Browser roles never reach it: the
Supabase REST API exposes only `public`, and `anon`/`authenticated` hold no
privilege on `app` at all.

## Migrations

Files live in `supabase/migrations/` and are idempotent, so applying them again
is safe:

| File | Purpose |
| --- | --- |
| `..._tenant_schemas_and_roles.sql` | schemas, guarded `auth.users` stand-in, `flowforge_api`/`worker`/`relay`, default denial |
| `..._tenant_tables_identity.sql` | workspaces, profiles, memberships, session controls, event counters |
| `..._tenant_tables_events.sql` | events, outbox, inbox receipts, idempotency keys, trigger deliveries |
| `..._tenant_functions_and_triggers.sql` | transaction identity, membership check, position assignment, immutable ids, version checks |
| `..._tenant_rls_policies.sql` | RLS enabled and forced, API policies |
| `..._tenant_service_roles_and_grants.sql` | service-role policies, narrowed grants, function hardening |
| `..._tenant_session_fence_and_workspace_defaults.sql` | session insert/update policies, workspace `kind`/`timezone`, one personal workspace per owner, scoped `current_user_workspaces()` |

Apply them to the local database with the locked environment:

```powershell
services/api/.venv/Scripts/python -m tools.db_admin apply --dsn postgresql://postgres:postgres@127.0.0.1:54322/postgres
```

`npm run db:migrate` proves the schema applies twice in two throwaway databases
and compares the resulting catalog.

## Tenancy rules

- Every tenant table carries `workspace_id`; child relations use composite keys
  such as `(event_id, workspace_id)` so a row cannot point across tenants.
- Identity is transaction-local: `app.set_request_identity(workspace, user)`
  sets `app.workspace_id` and `app.user_id` with `SET LOCAL` semantics. An unset
  setting reads as NULL and every policy denies by default, including when a
  pooled connection is reused after a rollback.
- `app.is_workspace_member` is a definer function with a pinned `search_path`;
  it is the only membership lookup a policy uses.
- `app.next_workspace_position` serializes positions per workspace inside the
  caller's transaction, so a rollback cannot skip an event.
- Ids are immutable and versioned updates must bump `version` by exactly one;
  both are enforced by triggers. The immutability guard reads `id`, or
  `session_id` on `session_controls`.
- One active `owner` membership per workspace is enforced by a partial unique
  index.
- An application session is a persisted row. `revoked_at` is a fence: the row is
  never deleted or reopened, so an unexpired token cannot replay a revoked
  session, and a revoke before the first open still fences it.
- `app.workspaces.kind` is `personal` by default; a partial unique index keeps
  exactly one active personal workspace per owner, and the API additionally
  serializes first sign-in with a per-user advisory lock.
- `app.current_user_workspaces()` is a definer function scoped to
  `app.current_user_id()` and executable only by `flowforge_api`.

## Roles

| Role | Access |
| --- | --- |
| `flowforge_api` | tenant tables it owns; events/outbox/receipts are append-only |
| `flowforge_worker` | reads events/outbox/counters, appends receipts, moves outbox retry columns only |
| `flowforge_relay` | the outbox only |
| `anon`, `authenticated` | no schema usage, no table grants, no executable functions |

## Proof

```powershell
npm run db:migrate        # schema up twice, catalogs identical
npm run db:tenant-tests   # catalog isolation (F-066), constraints, role behavior
npm run db:direct-access  # publishable key + signed-in user attempt everything directly
```

`db:direct-access` applies the migrations forward (never resets), creates a
synthetic local user, attempts direct schema reads, a direct membership write,
private object listing and download, and asserts the FastAPI liveness path is
the only positive answer. Keys and tokens stay in memory; evidence is sanitized
under `evidence/B04/`.

## Limitation

The migrations are applied with the workspace tool, not `supabase migration up`,
so the CLI's own migration ledger is not updated. The SQL is idempotent, so a
later CLI run is safe; the relationship should be reconciled when the operator
API batch starts owning migrations.
