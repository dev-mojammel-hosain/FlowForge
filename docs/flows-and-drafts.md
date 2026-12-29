# Flows, drafts and the resettable sample · B08

Business state for the workflow library lives in FastAPI under `/api/v1`; the
web app only reads and commands it with the verified session. Drafts are
provisional data until the typed compiler exists (B15).

## Tables

| Table | Key invariant |
| --- | --- |
| `app.flows` | `workspace_id` on every row, composite `(id, workspace_id)`, one row per `(workspace_id, source_sample_key)`, lifecycle `draft`/`review`/`published`/`archived`, integer `version` |
| `app.drafts` | exactly one per flow, integer `revision`, JSONB `graph`/`layout`/`validation` with object/array checks and size limits, `executable` constrained to `false` |
| `app.draft_ops` | append-only log, one row per accepted draft change, unique `(draft_id, revision)` |

All three are forced-private with RLS policies for `flowforge_api` only, and no
grants to `anon` or `authenticated`. Direct PostgREST access stays refused.

## Routes

| Method and path | Behaviour |
| --- | --- |
| `GET /api/v1/workspaces/{id}/flows?search=` | member read, newest first, bounded name match |
| `POST /api/v1/workspaces/{id}/flows` | builder or above; creates the flow, a pending draft and a `create` op in one commit |
| `GET /api/v1/workspaces/{id}/flows/{flow}` | member read; `ETag` is the flow version |
| `PATCH /api/v1/workspaces/{id}/flows/{flow}` | builder or above, `If-Match` required; a stale version answers 412 with the current `ETag` |
| `GET /api/v1/workspaces/{id}/flows/{flow}/draft` | member read; `ETag` is the draft revision |
| `PATCH /api/v1/workspaces/{id}/flows/{flow}/draft` | builder or above, `If-Match` required; compare-and-set, one `save` op, stale revision answers 412 and writes nothing |
| `POST /api/v1/workspaces/{id}/sample/reset` | builder or above; creates the sample once, then restores fixtures and bumps the draft revision; other flows are never touched |

Drafts always report `executable: false` and `status: pending` after a save. No
route starts work, and a pending or stale draft cannot reach an effect because
no effect path exists yet.

## Sample

`invoice-intake` is the sample namespace. The flow is named
“Invoice intake (sample)”, tagged `sample`/`synthetic`, and uses three fixture
nodes (trigger, `total ≥ $1,000` decision, approval action). Every UI surface
marks it with a Sample label.

## Web surface

The workspace page renders the real list with a search form (`?q=`), a create
form, a rename form per row (hidden `version` carried into `If-Match`) and a
reset confirmation dialog. A stale rename or save shows a conflict message and a
reload action; nothing is claimed green without an API answer.

## Proof

- `services/api/tests/test_flows.py` — F-001, F-002, stale save, roles, foreign
  workspace, rename conflict.
- `apps/web/tests/drafts.spec.ts` — the dashboard behaviours above.
- `npm run verify -- B08` registers eight checks including migrations, tenant
  isolation, contracts, build and the browser proof.
