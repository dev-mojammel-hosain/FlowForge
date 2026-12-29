-- B18 · Persistent simulation: effect ledger, business claims and the isolated
-- durable provider substitute.
--
-- A simulation is one compiled draft snapshot plus an ordered plan per saved
-- scenario. Its provider substitute lives in this database (sim_rows and
-- sim_messages) so a worker that dies between a provider write and its receipt
-- leaves evidence that can be read back and verified on restart. An effect is
-- recorded as a possible-send intent before any write, takes a lease fence and a
-- unique attempt number, and only becomes verified through a read-back of the
-- marker and payload. A verified effect is what a dependent notification waits
-- for; an unknown disposition blocks dependants. Business keys are claimed per
-- simulation and carry a version, so an exact duplicate returns the earlier
-- identity while different details under the same key stop for review.

create table if not exists app.simulations (
  id uuid primary key,
  workspace_id uuid not null,
  flow_id uuid not null,
  draft_revision integer not null check (draft_revision > 0),
  request_digest text not null check (request_digest ~ '^[a-f0-9]{64}$'),
  snapshot jsonb not null default '{}'::jsonb check (jsonb_typeof(snapshot) = 'object'),
  plan jsonb not null default '[]'::jsonb check (jsonb_typeof(plan) = 'array'),
  outcomes jsonb not null default '{}'::jsonb check (jsonb_typeof(outcomes) = 'object'),
  state text not null default 'pending'
    check (state in ('pending', 'running', 'completed', 'blocked', 'failed')),
  cursor integer not null default 0 check (cursor >= 0),
  result_digest text,
  report_id uuid,
  created_by uuid not null references auth.users (id) on delete cascade,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (workspace_id, flow_id, request_digest),
  unique (id, workspace_id),
  foreign key (flow_id, workspace_id) references app.flows (id, workspace_id) on delete cascade
);

create index if not exists simulations_flow_idx
  on app.simulations (workspace_id, flow_id, created_at desc);

create table if not exists app.effects (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null,
  simulation_id uuid not null,
  effect_key text not null check (char_length(effect_key) between 8 and 160),
  scenario_id uuid not null,
  node text not null check (char_length(node) between 1 and 64),
  slot integer not null check (slot >= 0),
  provider text not null check (provider in ('sheets', 'slack')),
  kind text not null check (kind in ('append_row', 'post_message')),
  target text not null check (char_length(target) between 1 and 120),
  business_key text,
  request_digest text not null check (request_digest ~ '^[a-f0-9]{64}$'),
  payload jsonb not null default '{}'::jsonb check (jsonb_typeof(payload) = 'object'),
  state text not null default 'intent'
    check (state in ('intent', 'attempting', 'committed', 'verified', 'blocked', 'failed')),
  lease_owner text,
  lease_until timestamptz,
  fence bigint not null default 0 check (fence >= 0),
  attempts integer not null default 0 check (attempts >= 0),
  marker text,
  receipt_id uuid,
  receipt_digest text check (receipt_digest is null or receipt_digest ~ '^[a-f0-9]{64}$'),
  detail jsonb not null default '{}'::jsonb check (jsonb_typeof(detail) = 'object'),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (simulation_id, effect_key),
  unique (id, workspace_id),
  foreign key (simulation_id, workspace_id) references app.simulations (id, workspace_id) on delete cascade
);

create index if not exists effects_simulation_idx
  on app.effects (simulation_id, scenario_id, slot);

create table if not exists app.effect_attempts (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null,
  effect_id uuid not null,
  attempt_number integer not null check (attempt_number >= 1),
  state text not null check (state in ('started', 'committed', 'verified', 'blocked', 'failed')),
  fence bigint not null default 0 check (fence >= 0),
  lease_owner text,
  marker text,
  provider_ref uuid,
  receipt_digest text check (receipt_digest is null or receipt_digest ~ '^[a-f0-9]{64}$'),
  detail jsonb not null default '{}'::jsonb check (jsonb_typeof(detail) = 'object'),
  started_at timestamptz not null default now(),
  finished_at timestamptz,
  unique (effect_id, attempt_number),
  foreign key (effect_id, workspace_id) references app.effects (id, workspace_id) on delete cascade
);

-- The isolated durable provider substitute. Nothing here reaches a real service:
-- a row is the simulated sheet append, a message is the simulated notification.
create table if not exists app.sim_rows (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null,
  simulation_id uuid not null,
  target text not null,
  marker text not null,
  business_key text not null,
  payload jsonb not null check (jsonb_typeof(payload) = 'object'),
  payload_digest text not null check (payload_digest ~ '^[a-f0-9]{64}$'),
  effect_id uuid,
  created_at timestamptz not null default now(),
  unique (simulation_id, marker),
  unique (simulation_id, target, business_key),
  foreign key (simulation_id, workspace_id) references app.simulations (id, workspace_id) on delete cascade
);

create table if not exists app.sim_messages (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null,
  simulation_id uuid not null,
  target text not null,
  marker text not null,
  text_value text not null check (char_length(text_value) between 1 and 2000),
  payload_digest text not null check (payload_digest ~ '^[a-f0-9]{64}$'),
  effect_id uuid,
  verified_receipt uuid,
  created_at timestamptz not null default now(),
  unique (simulation_id, marker),
  foreign key (simulation_id, workspace_id) references app.simulations (id, workspace_id) on delete cascade
);

-- A versioned business claim: one key per simulation and scope, never two.
create table if not exists app.business_claims (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null,
  simulation_id uuid not null,
  scope text not null check (char_length(scope) between 1 and 120),
  business_key text not null check (char_length(business_key) between 1 and 240),
  claim_version integer not null default 1 check (claim_version > 0),
  payload_digest text not null check (payload_digest ~ '^[a-f0-9]{64}$'),
  state text not null default 'claimed' check (state in ('claimed', 'conflict', 'duplicate')),
  effect_key text,
  effect_id uuid,
  row_id uuid,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (simulation_id, scope, business_key),
  unique (id, workspace_id),
  foreign key (simulation_id, workspace_id) references app.simulations (id, workspace_id) on delete cascade
);

alter table app.test_reports add column if not exists simulation_id uuid;
alter table app.test_reports add column if not exists result_digest text;
create unique index if not exists test_reports_simulation
  on app.test_reports (simulation_id) where simulation_id is not null;

-- Every new table is forced-private exactly like the rest of app: a member-scoped
-- policy set for the API role, a workspace-scoped set for the worker role, no
-- browser grant at all.
do $policies$
declare
  t text;
  tables text[] := array[
    'simulations', 'effects', 'effect_attempts', 'sim_rows', 'sim_messages', 'business_claims'
  ];
begin
  foreach t in array tables loop
    execute format('alter table app.%I enable row level security', t);
    execute format('alter table app.%I force row level security', t);

    execute format('drop policy if exists %I on app.%I', t || '_api_select', t);
    execute format(
      'create policy %I on app.%I for select to flowforge_api using '
      '(workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()))',
      t || '_api_select', t);
    execute format('drop policy if exists %I on app.%I', t || '_api_insert', t);
    execute format(
      'create policy %I on app.%I for insert to flowforge_api with check '
      '(workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()))',
      t || '_api_insert', t);
    execute format('drop policy if exists %I on app.%I', t || '_api_update', t);
    execute format(
      'create policy %I on app.%I for update to flowforge_api using '
      '(workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id())) with check '
      '(workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()))',
      t || '_api_update', t);

    execute format('drop policy if exists %I on app.%I', t || '_worker_select', t);
    execute format(
      'create policy %I on app.%I for select to flowforge_worker using (workspace_id = app.current_workspace_id())',
      t || '_worker_select', t);
    execute format('drop policy if exists %I on app.%I', t || '_worker_insert', t);
    execute format(
      'create policy %I on app.%I for insert to flowforge_worker with check (workspace_id = app.current_workspace_id())',
      t || '_worker_insert', t);
    execute format('drop policy if exists %I on app.%I', t || '_worker_update', t);
    execute format(
      'create policy %I on app.%I for update to flowforge_worker using (workspace_id = app.current_workspace_id()) '
      'with check (workspace_id = app.current_workspace_id())',
      t || '_worker_update', t);

    execute format('grant select, insert, update on app.%I to flowforge_api', t);
    execute format('grant select, insert, update on app.%I to flowforge_worker', t);
    execute format('revoke all on app.%I from anon', t);
    execute format('revoke all on app.%I from authenticated', t);
  end loop;
end
$policies$;

-- The worker records the immutable report; it never updates one.
grant select, insert on app.test_reports to flowforge_worker;
