-- B11 · Preview approval, analysis consent and discard cleanup.
--
-- A verified source is not yet playable media. Playing it needs a persisted
-- approval of the immutable original; analysing it needs a separate consent
-- grant. Discard revokes both, marks the asset deleted and journals a purge job
-- so cleanup is traceable rather than implied.

create table if not exists app.preview_approvals (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null references app.workspaces (id) on delete cascade,
  asset_id uuid not null,
  approver_user_id uuid not null references auth.users (id) on delete cascade,
  source_generation integer not null check (source_generation >= 1),
  plan_revision integer not null default 1 check (plan_revision > 0),
  render_sha256 text not null check (render_sha256 ~ '^[a-f0-9]{64}$'),
  state text not null default 'active' check (state in ('active', 'revoked')),
  approved_at timestamptz not null default now(),
  revoked_at timestamptz,
  unique (asset_id),
  foreign key (asset_id, workspace_id) references app.assets (id, workspace_id) on delete cascade
);

create table if not exists app.consent_grants (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null,
  asset_id uuid not null,
  granted_by uuid not null references auth.users (id) on delete cascade,
  purpose text not null check (purpose in ('analysis')),
  revision integer not null default 1 check (revision > 0),
  state text not null default 'active' check (state in ('active', 'withdrawn')),
  granted_at timestamptz not null default now(),
  withdrawn_at timestamptz,
  unique (asset_id, purpose),
  foreign key (asset_id, workspace_id) references app.assets (id, workspace_id) on delete cascade
);

create table if not exists app.purge_jobs (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null,
  asset_id uuid not null,
  requested_by uuid not null references auth.users (id) on delete cascade,
  locator text not null check (char_length(locator) between 1 and 200),
  state text not null default 'scheduled' check (state in ('scheduled', 'done', 'failed')),
  reason text not null default 'discard' check (reason in ('discard', 'expired', 'admin')),
  scheduled_at timestamptz not null default now(),
  completed_at timestamptz,
  detail jsonb not null default '{}'::jsonb,
  unique (asset_id),
  foreign key (asset_id, workspace_id) references app.assets (id, workspace_id) on delete cascade
);

alter table app.preview_approvals enable row level security;
alter table app.preview_approvals force row level security;
alter table app.consent_grants enable row level security;
alter table app.consent_grants force row level security;
alter table app.purge_jobs enable row level security;
alter table app.purge_jobs force row level security;


drop policy if exists approvals_api_select on app.preview_approvals;
create policy approvals_api_select on app.preview_approvals for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists approvals_api_insert on app.preview_approvals;
create policy approvals_api_insert on app.preview_approvals for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists approvals_api_update on app.preview_approvals;
create policy approvals_api_update on app.preview_approvals for update to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()))
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

drop policy if exists consents_api_select on app.consent_grants;
create policy consents_api_select on app.consent_grants for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists consents_api_insert on app.consent_grants;
create policy consents_api_insert on app.consent_grants for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists consents_api_update on app.consent_grants;
create policy consents_api_update on app.consent_grants for update to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()))
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

drop policy if exists purges_api_select on app.purge_jobs;
create policy purges_api_select on app.purge_jobs for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists purges_api_insert on app.purge_jobs;
create policy purges_api_insert on app.purge_jobs for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists purges_api_update on app.purge_jobs;
create policy purges_api_update on app.purge_jobs for update to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()))
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

grant select, insert, update on app.preview_approvals to flowforge_api;
grant select, insert, update on app.consent_grants to flowforge_api;
grant select, insert, update on app.purge_jobs to flowforge_api;

revoke all on app.preview_approvals from anon;
revoke all on app.preview_approvals from authenticated;
revoke all on app.consent_grants from anon;
revoke all on app.consent_grants from authenticated;
revoke all on app.purge_jobs from anon;
revoke all on app.purge_jobs from authenticated;
