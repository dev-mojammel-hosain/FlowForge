-- B17 · Version envelopes, saved scenarios and verifier reports.
--
-- A version is an immutable envelope of one compiled draft revision with its
-- canonical hash and both identities; the version number is unique per flow and
-- no update path exists for the API role. A scenario stores typed sample inputs
-- and the expected path and effects computed from the compiled graph, revisioned
-- with compare-and-set and unique by name per flow. A test report keeps the
-- verifier and the scenario outcome; execution stays disabled until the
-- persistent simulator exists, so only the report shape is stored here. Every
-- table is tenant-scoped with forced row level security and no browser grants,
-- exactly like the rest of app.

create table if not exists app.versions (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null,
  flow_id uuid not null,
  version_number integer not null check (version_number > 0),
  draft_revision integer not null check (draft_revision > 0),
  ir_schema text not null check (ir_schema = 'flowforge.ir/1'),
  envelope jsonb not null check (jsonb_typeof(envelope) = 'object'),
  canonical_hash text not null check (canonical_hash ~ '^[a-f0-9]{64}$'),
  workflow_identity text not null check (workflow_identity ~ '^[a-f0-9]{64}$'),
  decision_identity text not null check (decision_identity ~ '^[a-f0-9]{64}$'),
  created_by uuid not null references auth.users (id) on delete cascade,
  created_at timestamptz not null default now(),
  unique (flow_id, version_number),
  unique (id, workspace_id),
  foreign key (flow_id, workspace_id) references app.flows (id, workspace_id) on delete cascade
);

create index if not exists versions_flow_idx
  on app.versions (flow_id, version_number desc);

create table if not exists app.scenarios (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null,
  flow_id uuid not null,
  name text not null check (char_length(btrim(name)) between 1 and 120),
  inputs jsonb not null default '{}'::jsonb check (jsonb_typeof(inputs) = 'object'),
  expected jsonb not null default '{}'::jsonb check (jsonb_typeof(expected) = 'object'),
  computed_revision integer not null check (computed_revision > 0),
  revision integer not null default 1 check (revision > 0),
  created_by uuid not null references auth.users (id) on delete cascade,
  updated_by uuid not null references auth.users (id) on delete cascade,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (id, workspace_id),
  foreign key (flow_id, workspace_id) references app.flows (id, workspace_id) on delete cascade
);

-- One scenario name per flow; a second scenario with the same name is refused.
create unique index if not exists scenarios_flow_name
  on app.scenarios (flow_id, lower(name));

create index if not exists scenarios_flow_idx
  on app.scenarios (workspace_id, flow_id, updated_at desc);

do $checks$
begin
  if not exists (
    select 1 from pg_constraint
    where conname = 'scenarios_inputs_bounded' and conrelid = 'app.scenarios'::regclass
  ) then
    alter table app.scenarios
      add constraint scenarios_inputs_bounded check (pg_column_size(inputs) <= 32768);
  end if;
  if not exists (
    select 1 from pg_constraint
    where conname = 'scenarios_expected_bounded' and conrelid = 'app.scenarios'::regclass
  ) then
    alter table app.scenarios
      add constraint scenarios_expected_bounded check (pg_column_size(expected) <= 65536);
  end if;
  if not exists (
    select 1 from pg_constraint
    where conname = 'versions_envelope_bounded' and conrelid = 'app.versions'::regclass
  ) then
    alter table app.versions
      add constraint versions_envelope_bounded check (pg_column_size(envelope) <= 262144);
  end if;
end
$checks$;

create table if not exists app.test_reports (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null,
  flow_id uuid not null,
  scenario_id uuid,
  scenario_revision integer check (scenario_revision is null or scenario_revision > 0),
  draft_revision integer not null check (draft_revision > 0),
  verifier text not null check (char_length(btrim(verifier)) between 1 and 64),
  status text not null check (status in ('not_run', 'passed', 'failed', 'blocked')),
  outcome jsonb not null default '{}'::jsonb check (jsonb_typeof(outcome) = 'object'),
  created_by uuid not null references auth.users (id) on delete cascade,
  created_at timestamptz not null default now(),
  unique (id, workspace_id),
  foreign key (flow_id, workspace_id) references app.flows (id, workspace_id) on delete cascade,
  foreign key (scenario_id, workspace_id) references app.scenarios (id, workspace_id) on delete set null (scenario_id)
);

create index if not exists test_reports_flow_idx
  on app.test_reports (flow_id, created_at desc);

-- A version envelope is immutable: an update is refused by the trigger below.
-- Deletion is left to the cascade from its flow and account, and the API role
-- holds no delete grant on this table.
create or replace function app.reject_version_mutation() returns trigger
language plpgsql as $$
begin
  raise exception 'immutable_version' using errcode = '23514';
end
$$;

drop trigger if exists versions_immutable on app.versions;
create trigger versions_immutable before update on app.versions
  for each row execute function app.reject_version_mutation();
revoke all on function app.reject_version_mutation() from public;

alter table app.versions enable row level security;
alter table app.versions force row level security;
alter table app.scenarios enable row level security;
alter table app.scenarios force row level security;
alter table app.test_reports enable row level security;
alter table app.test_reports force row level security;

drop policy if exists versions_api_select on app.versions;
create policy versions_api_select on app.versions for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists versions_api_insert on app.versions;
create policy versions_api_insert on app.versions for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

drop policy if exists scenarios_api_select on app.scenarios;
create policy scenarios_api_select on app.scenarios for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists scenarios_api_insert on app.scenarios;
create policy scenarios_api_insert on app.scenarios for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists scenarios_api_update on app.scenarios;
create policy scenarios_api_update on app.scenarios for update to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()))
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists scenarios_api_delete on app.scenarios;
create policy scenarios_api_delete on app.scenarios for delete to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

drop policy if exists reports_api_select on app.test_reports;
create policy reports_api_select on app.test_reports for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists reports_api_insert on app.test_reports;
create policy reports_api_insert on app.test_reports for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

grant select, insert on app.versions to flowforge_api;
grant select, insert, update, delete on app.scenarios to flowforge_api;
grant select, insert on app.test_reports to flowforge_api;

revoke all on app.versions from anon;
revoke all on app.versions from authenticated;
revoke all on app.scenarios from anon;
revoke all on app.scenarios from authenticated;
revoke all on app.test_reports from anon;
revoke all on app.test_reports from authenticated;
