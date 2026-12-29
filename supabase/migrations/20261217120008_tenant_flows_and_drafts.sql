-- B08 · Tenant-scoped flows, versioned drafts and append-only draft operations.
--
-- Drafts are provisional data: strictly shaped JSONB, one revisioned row per
-- flow and a permanent `executable = false` guard so nothing here can trigger an
-- effect before B15 compiles a typed graph. Every row carries the workspace key,
-- and the sample is namespaced per workspace by `source_sample_key`.

create table if not exists app.flows (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null references app.workspaces (id) on delete cascade,
  name text not null check (char_length(btrim(name)) between 1 and 120),
  tags text[] not null default '{}'::text[],
  lifecycle text not null default 'draft' check (lifecycle in ('draft', 'review', 'published', 'archived')),
  source_kind text not null default 'manual' check (source_kind in ('manual', 'sample', 'analysis', 'clone')),
  source_sample_key text check (source_sample_key is null or char_length(source_sample_key) between 1 and 64),
  version integer not null default 1 check (version > 0),
  created_by uuid not null references auth.users (id) on delete cascade,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (id, workspace_id)
);

-- One sample per workspace and namespace; the reset command targets exactly it.
create unique index if not exists flows_one_sample_key
  on app.flows (workspace_id, source_sample_key)
  where source_sample_key is not null;

create index if not exists flows_workspace_updated
  on app.flows (workspace_id, updated_at desc);

create table if not exists app.drafts (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null,
  flow_id uuid not null,
  revision integer not null default 1 check (revision > 0),
  graph jsonb not null default '{"nodes": [], "edges": []}'::jsonb,
  layout jsonb not null default '{"positions": {}}'::jsonb,
  validation jsonb not null default '[]'::jsonb,
  status text not null default 'pending' check (status in ('pending', 'validated', 'rejected')),
  executable boolean not null default false check (executable = false),
  updated_by uuid not null references auth.users (id) on delete cascade,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (flow_id),
  unique (id, workspace_id),
  foreign key (flow_id, workspace_id) references app.flows (id, workspace_id) on delete cascade
);

-- Strict shape: objects and arrays only, bounded size, no execution flag.
do $checks$
begin
  if not exists (
    select 1 from pg_constraint
    where conname = 'drafts_graph_object' and conrelid = 'app.drafts'::regclass
  ) then
    alter table app.drafts
      add constraint drafts_graph_object check (jsonb_typeof(graph) = 'object');
  end if;
  if not exists (
    select 1 from pg_constraint
    where conname = 'drafts_layout_object' and conrelid = 'app.drafts'::regclass
  ) then
    alter table app.drafts
      add constraint drafts_layout_object check (jsonb_typeof(layout) = 'object');
  end if;
  if not exists (
    select 1 from pg_constraint
    where conname = 'drafts_validation_array' and conrelid = 'app.drafts'::regclass
  ) then
    alter table app.drafts
      add constraint drafts_validation_array check (jsonb_typeof(validation) = 'array');
  end if;
  if not exists (
    select 1 from pg_constraint
    where conname = 'drafts_graph_bounded' and conrelid = 'app.drafts'::regclass
  ) then
    alter table app.drafts
      add constraint drafts_graph_bounded check (pg_column_size(graph) <= 524288);
  end if;
  if not exists (
    select 1 from pg_constraint
    where conname = 'drafts_layout_bounded' and conrelid = 'app.drafts'::regclass
  ) then
    alter table app.drafts
      add constraint drafts_layout_bounded check (pg_column_size(layout) <= 262144);
  end if;
end
$checks$;

create table if not exists app.draft_ops (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null,
  draft_id uuid not null,
  revision integer not null check (revision > 0),
  op_type text not null check (op_type in ('create', 'save', 'rename', 'reset')),
  payload jsonb not null default '{}'::jsonb,
  actor_user_id uuid not null references auth.users (id) on delete cascade,
  created_at timestamptz not null default now(),
  unique (draft_id, revision),
  foreign key (draft_id, workspace_id) references app.drafts (id, workspace_id) on delete cascade
);

create index if not exists draft_ops_workspace
  on app.draft_ops (workspace_id, created_at desc);


alter table app.flows enable row level security;
alter table app.flows force row level security;
alter table app.drafts enable row level security;
alter table app.drafts force row level security;
alter table app.draft_ops enable row level security;
alter table app.draft_ops force row level security;

-- Any active member reads within the request workspace; writes stay in the same
-- workspace. The builder-or-above role rule is enforced by the API after it
-- resolves the membership, and the RLS predicate is the second guard.
drop policy if exists flows_api_select on app.flows;
create policy flows_api_select on app.flows for select to flowforge_api
  using (
    workspace_id = app.current_workspace_id()
    and app.is_workspace_member(workspace_id, app.current_user_id())
  );

drop policy if exists flows_api_insert on app.flows;
create policy flows_api_insert on app.flows for insert to flowforge_api
  with check (
    workspace_id = app.current_workspace_id()
    and app.is_workspace_member(workspace_id, app.current_user_id())
  );

drop policy if exists flows_api_update on app.flows;
create policy flows_api_update on app.flows for update to flowforge_api
  using (
    workspace_id = app.current_workspace_id()
    and app.is_workspace_member(workspace_id, app.current_user_id())
  )
  with check (
    workspace_id = app.current_workspace_id()
    and app.is_workspace_member(workspace_id, app.current_user_id())
  );

drop policy if exists drafts_api_select on app.drafts;
create policy drafts_api_select on app.drafts for select to flowforge_api
  using (
    workspace_id = app.current_workspace_id()
    and app.is_workspace_member(workspace_id, app.current_user_id())
  );

drop policy if exists drafts_api_insert on app.drafts;
create policy drafts_api_insert on app.drafts for insert to flowforge_api
  with check (
    workspace_id = app.current_workspace_id()
    and app.is_workspace_member(workspace_id, app.current_user_id())
  );

drop policy if exists drafts_api_update on app.drafts;
create policy drafts_api_update on app.drafts for update to flowforge_api
  using (
    workspace_id = app.current_workspace_id()
    and app.is_workspace_member(workspace_id, app.current_user_id())
  )
  with check (
    workspace_id = app.current_workspace_id()
    and app.is_workspace_member(workspace_id, app.current_user_id())
  );

drop policy if exists draft_ops_api_select on app.draft_ops;
create policy draft_ops_api_select on app.draft_ops for select to flowforge_api
  using (
    workspace_id = app.current_workspace_id()
    and app.is_workspace_member(workspace_id, app.current_user_id())
  );

drop policy if exists draft_ops_api_insert on app.draft_ops;
create policy draft_ops_api_insert on app.draft_ops for insert to flowforge_api
  with check (
    workspace_id = app.current_workspace_id()
    and app.is_workspace_member(workspace_id, app.current_user_id())
  );

-- The API owns these rows; the operation log is append-only and no other role can
-- reach them.
grant select, insert, update on app.flows to flowforge_api;
grant select, insert, update on app.drafts to flowforge_api;
grant select, insert on app.draft_ops to flowforge_api;

revoke all on app.flows from anon;
revoke all on app.flows from authenticated;
revoke all on app.drafts from anon;
revoke all on app.drafts from authenticated;
revoke all on app.draft_ops from anon;
revoke all on app.draft_ops from authenticated;
