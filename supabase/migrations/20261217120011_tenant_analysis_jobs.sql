-- B12 · Durable local analysis jobs.
--
-- An analysis is a deterministic identity: its id is derived from the workspace,
-- the verified asset generation, the revision and the stage, so retrying a
-- request reuses the same row instead of creating a second one. Windows are
-- disjoint 60-second cores with at most two seconds of context; every window
-- carries its own status, attempt, heartbeat, coverage and result reference so a
-- restarted worker can checkpoint the same attempt without duplicating it.
--
-- Key material is stored as an encrypted reference with an issued key version,
-- and a model runtime is described by a versioned manifest with provenance,
-- licence, digest and evaluation disposition. No secret is stored in clear.

create table if not exists app.key_versions (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null references app.workspaces (id) on delete cascade,
  purpose text not null check (char_length(purpose) between 1 and 64),
  version integer not null check (version > 0),
  algorithm text not null check (char_length(algorithm) between 1 and 64),
  state text not null default 'issued' check (state in ('issued', 'retired')),
  issued_at timestamptz not null default now(),
  retired_at timestamptz,
  unique (workspace_id, purpose, version),
  unique (id, workspace_id)
);

create table if not exists app.secret_refs (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null references app.workspaces (id) on delete cascade,
  key_version_id uuid not null,
  purpose text not null check (char_length(purpose) between 1 and 64),
  encrypted_ref text not null check (char_length(encrypted_ref) between 20 and 4096),
  state text not null default 'issued' check (state in ('issued', 'retired')),
  issued_at timestamptz not null default now(),
  retired_at timestamptz,
  unique (workspace_id, purpose),
  foreign key (key_version_id, workspace_id) references app.key_versions (id, workspace_id) on delete restrict
);

create table if not exists app.model_manifests (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null references app.workspaces (id) on delete cascade,
  name text not null check (char_length(name) between 1 and 120),
  runtime text not null check (char_length(runtime) between 1 and 64),
  version text not null check (char_length(version) between 1 and 64),
  provenance text not null check (char_length(provenance) between 1 and 300),
  license text not null check (char_length(license) between 1 and 120),
  digest text not null check (digest ~ '^[a-f0-9]{64}$'),
  evaluation_disposition text not null default 'pending'
    check (evaluation_disposition in ('pending', 'accepted', 'rejected')),
  state text not null default 'active' check (state in ('active', 'retired', 'refused')),
  created_at timestamptz not null default now(),
  unique (workspace_id, name, version),
  unique (id, workspace_id)
);

create table if not exists app.analyses (
  id uuid primary key,
  workspace_id uuid not null references app.workspaces (id) on delete cascade,
  asset_id uuid not null,
  created_by uuid not null references auth.users (id) on delete cascade,
  asset_generation integer not null check (asset_generation >= 1),
  revision integer not null default 1 check (revision > 0),
  stage text not null default 'observation' check (stage in ('observation')),
  source_sha256 text not null check (source_sha256 ~ '^[a-f0-9]{64}$'),
  duration_ms bigint not null check (duration_ms > 0),
  consent_revision integer not null default 1 check (consent_revision > 0),
  questions jsonb not null default '[]'::jsonb,
  state text not null default 'queued'
    check (state in ('queued', 'running', 'completed', 'partial', 'failed', 'unavailable')),
  error_code text,
  progress jsonb not null default '{}'::jsonb,
  result_links jsonb not null default '{}'::jsonb,
  version integer not null default 1 check (version > 0),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (workspace_id, asset_id, revision, stage),
  unique (id, workspace_id),
  foreign key (asset_id, workspace_id) references app.assets (id, workspace_id) on delete cascade
);

create table if not exists app.analysis_windows (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null,
  analysis_id uuid not null,
  window_index integer not null check (window_index >= 0),
  core_start_ms bigint not null check (core_start_ms >= 0),
  core_end_ms bigint not null check (core_end_ms > core_start_ms),
  context_start_ms bigint not null check (context_start_ms >= 0),
  context_end_ms bigint not null check (context_end_ms >= context_start_ms),
  input_digest text not null check (input_digest ~ '^[a-f0-9]{64}$'),
  status text not null default 'pending'
    check (status in ('pending', 'running', 'succeeded', 'failed', 'unavailable')),
  attempt integer not null default 1 check (attempt >= 1),
  heartbeat_at timestamptz,
  lease_owner text,
  lease_until timestamptz,
  error_code text,
  result_ref text,
  coverage_observed_ms bigint not null default 0 check (coverage_observed_ms >= 0),
  unique (analysis_id, window_index),
  unique (analysis_id, core_start_ms, core_end_ms),
  unique (id, workspace_id),
  foreign key (analysis_id, workspace_id) references app.analyses (id, workspace_id) on delete cascade
);

create table if not exists app.analysis_checkpoints (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null,
  analysis_id uuid not null,
  window_id uuid not null,
  sequence integer not null default 1 check (sequence >= 1),
  stage text not null check (stage in ('started', 'completed', 'failed', 'unavailable')),
  status text not null check (status in ('ok', 'retryable', 'terminal')),
  attempt integer not null check (attempt >= 1),
  result_ref text,
  detail jsonb not null default '{}'::jsonb,
  recorded_at timestamptz not null default now(),
  unique (window_id, attempt, stage),
  foreign key (analysis_id, workspace_id) references app.analyses (id, workspace_id) on delete cascade,
  foreign key (window_id, workspace_id) references app.analysis_windows (id, workspace_id) on delete cascade
);

create index if not exists analyses_workspace_idx on app.analyses (workspace_id, created_at desc);
create index if not exists windows_analysis_idx on app.analysis_windows (analysis_id, window_index);
create index if not exists checkpoints_window_idx on app.analysis_checkpoints (window_id, recorded_at);

alter table app.key_versions enable row level security;
alter table app.key_versions force row level security;
alter table app.secret_refs enable row level security;
alter table app.secret_refs force row level security;
alter table app.model_manifests enable row level security;
alter table app.model_manifests force row level security;
alter table app.analyses enable row level security;
alter table app.analyses force row level security;
alter table app.analysis_windows enable row level security;
alter table app.analysis_windows force row level security;
alter table app.analysis_checkpoints enable row level security;
alter table app.analysis_checkpoints force row level security;

drop policy if exists key_versions_api_select on app.key_versions;
create policy key_versions_api_select on app.key_versions for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists key_versions_api_insert on app.key_versions;
create policy key_versions_api_insert on app.key_versions for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists key_versions_api_update on app.key_versions;
create policy key_versions_api_update on app.key_versions for update to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()))
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

drop policy if exists secret_refs_api_select on app.secret_refs;
create policy secret_refs_api_select on app.secret_refs for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists secret_refs_api_insert on app.secret_refs;
create policy secret_refs_api_insert on app.secret_refs for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists secret_refs_api_update on app.secret_refs;
create policy secret_refs_api_update on app.secret_refs for update to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()))
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

drop policy if exists models_api_select on app.model_manifests;
create policy models_api_select on app.model_manifests for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists models_api_insert on app.model_manifests;
create policy models_api_insert on app.model_manifests for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists models_api_update on app.model_manifests;
create policy models_api_update on app.model_manifests for update to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()))
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

drop policy if exists analyses_api_select on app.analyses;
create policy analyses_api_select on app.analyses for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists analyses_api_insert on app.analyses;
create policy analyses_api_insert on app.analyses for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists analyses_api_update on app.analyses;
create policy analyses_api_update on app.analyses for update to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()))
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

drop policy if exists windows_api_select on app.analysis_windows;
create policy windows_api_select on app.analysis_windows for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists windows_api_insert on app.analysis_windows;
create policy windows_api_insert on app.analysis_windows for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists windows_api_update on app.analysis_windows;
create policy windows_api_update on app.analysis_windows for update to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()))
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

drop policy if exists checkpoints_api_select on app.analysis_checkpoints;
create policy checkpoints_api_select on app.analysis_checkpoints for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists checkpoints_api_insert on app.analysis_checkpoints;
create policy checkpoints_api_insert on app.analysis_checkpoints for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

-- The worker reaches a job only through its transaction-local workspace identity.
drop policy if exists key_versions_worker_select on app.key_versions;
create policy key_versions_worker_select on app.key_versions for select to flowforge_worker
  using (workspace_id = app.current_workspace_id());
drop policy if exists secret_refs_worker_select on app.secret_refs;
create policy secret_refs_worker_select on app.secret_refs for select to flowforge_worker
  using (workspace_id = app.current_workspace_id());
drop policy if exists models_worker_select on app.model_manifests;
create policy models_worker_select on app.model_manifests for select to flowforge_worker
  using (workspace_id = app.current_workspace_id());
drop policy if exists analyses_worker_select on app.analyses;
create policy analyses_worker_select on app.analyses for select to flowforge_worker
  using (workspace_id = app.current_workspace_id());
drop policy if exists analyses_worker_update on app.analyses;
create policy analyses_worker_update on app.analyses for update to flowforge_worker
  using (workspace_id = app.current_workspace_id())
  with check (workspace_id = app.current_workspace_id());
drop policy if exists windows_worker_select on app.analysis_windows;
create policy windows_worker_select on app.analysis_windows for select to flowforge_worker
  using (workspace_id = app.current_workspace_id());
drop policy if exists windows_worker_update on app.analysis_windows;
create policy windows_worker_update on app.analysis_windows for update to flowforge_worker
  using (workspace_id = app.current_workspace_id())
  with check (workspace_id = app.current_workspace_id());
drop policy if exists checkpoints_worker_select on app.analysis_checkpoints;
create policy checkpoints_worker_select on app.analysis_checkpoints for select to flowforge_worker
  using (workspace_id = app.current_workspace_id());
drop policy if exists checkpoints_worker_insert on app.analysis_checkpoints;
create policy checkpoints_worker_insert on app.analysis_checkpoints for insert to flowforge_worker
  with check (workspace_id = app.current_workspace_id());

grant select, insert, update on app.key_versions to flowforge_api;
grant select, insert, update on app.secret_refs to flowforge_api;
grant select, insert, update on app.model_manifests to flowforge_api;
grant select, insert, update on app.analyses to flowforge_api;
grant select, insert, update on app.analysis_windows to flowforge_api;
grant select, insert on app.analysis_checkpoints to flowforge_api;

grant select on app.key_versions to flowforge_worker;
grant select on app.secret_refs to flowforge_worker;
grant select on app.model_manifests to flowforge_worker;
grant select on app.analyses to flowforge_worker;
grant update (state, error_code, progress, result_links, version, updated_at) on app.analyses to flowforge_worker;
grant select on app.analysis_windows to flowforge_worker;
grant update (status, attempt, heartbeat_at, lease_owner, lease_until, error_code, result_ref, coverage_observed_ms)
  on app.analysis_windows to flowforge_worker;
grant select, insert on app.analysis_checkpoints to flowforge_worker;

revoke all on app.key_versions from anon;
revoke all on app.key_versions from authenticated;
revoke all on app.secret_refs from anon;
revoke all on app.secret_refs from authenticated;
revoke all on app.model_manifests from anon;
revoke all on app.model_manifests from authenticated;
revoke all on app.analyses from anon;
revoke all on app.analyses from authenticated;
revoke all on app.analysis_windows from anon;
revoke all on app.analysis_windows from authenticated;
revoke all on app.analysis_checkpoints from anon;
revoke all on app.analysis_checkpoints from authenticated;

-- The dispatcher needs the set of workspaces with due rows, not the rows
-- themselves. This definer function returns identifiers only and stays
-- executable by the worker role alone.
create or replace function app.pending_outbox_workspaces(p_limit integer default 50)
returns setof uuid
language sql stable security definer set search_path = app, pg_temp as $$
  select workspace_id
  from app.outbox
  where status = 'pending' and next_attempt_at <= now()
  group by workspace_id
  order by min(created_at)
  limit greatest(1, least(coalesce(p_limit, 50), 200))
$$;

revoke all on function app.pending_outbox_workspaces(integer) from public;
revoke all on function app.pending_outbox_workspaces(integer) from anon;
revoke all on function app.pending_outbox_workspaces(integer) from authenticated;
grant execute on function app.pending_outbox_workspaces(integer) to flowforge_worker;
