-- B10 · Bounded import: assets, one recording epoch, durable parts and capacity.
--
-- Bytes live on disk, never in Postgres. Every row carries the workspace key and
-- composite relationships keep an asset, its session, its epoch and its parts in
-- one tenant. A reservation is the only thing that admits new bytes, so a full
-- volume fails recoverably before a file is created.

create table if not exists app.volumes (
  id text primary key,
  physical_device text not null,
  workload text not null default 'media' check (workload in ('media', 'scratch', 'database')),
  usable_reserve_bytes bigint not null default 0 check (usable_reserve_bytes >= 0),
  created_at timestamptz not null default now()
);

create table if not exists app.storage_usage (
  volume text primary key references app.volumes (id) on delete cascade,
  usable_bytes bigint not null check (usable_bytes >= 0),
  reserved_bytes bigint not null default 0 check (reserved_bytes >= 0),
  used_bytes bigint not null default 0 check (used_bytes >= 0),
  updated_at timestamptz not null default now()
);

create table if not exists app.assets (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null references app.workspaces (id) on delete cascade,
  created_by uuid not null references auth.users (id) on delete cascade,
  generation integer not null default 1 check (generation = 1),
  purpose text not null default 'recording' check (purpose in ('recording')),
  declared_bytes bigint not null check (declared_bytes > 0),
  verified_bytes bigint check (verified_bytes is null or verified_bytes > 0),
  sha256 text check (sha256 is null or sha256 ~ '^[a-f0-9]{64}$'),
  state text not null default 'admitted' check (state in ('admitted', 'uploading', 'verified', 'failed', 'deleted')),
  volume text not null default 'local' references app.volumes (id),
  locator text not null check (char_length(locator) between 1 and 200),
  deletion_deadline timestamptz,
  version integer not null default 1 check (version > 0),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (id, workspace_id),
  unique (workspace_id, locator)
);

create table if not exists app.upload_sessions (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null,
  asset_id uuid not null,
  actor_user_id uuid not null references auth.users (id) on delete cascade,
  generation integer not null check (generation = 1),
  part_size integer not null check (part_size between 1024 and 67108864),
  state text not null default 'open' check (state in ('open', 'closed', 'abandoned')),
  revision integer not null default 1 check (revision > 0),
  created_at timestamptz not null default now(),
  closed_at timestamptz,
  unique (asset_id),
  foreign key (asset_id, workspace_id) references app.assets (id, workspace_id) on delete cascade
);

create table if not exists app.recording_epochs (
  workspace_id uuid not null,
  asset_id uuid not null,
  epoch integer not null check (epoch >= 1),
  codec text not null check (char_length(codec) between 1 and 32),
  state text not null default 'open' check (state in ('open', 'sealed', 'verified', 'failed')),
  total_bytes bigint check (total_bytes is null or total_bytes > 0),
  part_count integer check (part_count is null or part_count > 0),
  index_revision integer not null default 1 check (index_revision > 0),
  source_sha256 text check (source_sha256 is null or source_sha256 ~ '^[a-f0-9]{64}$'),
  manifest_sha256 text check (manifest_sha256 is null or manifest_sha256 ~ '^[a-f0-9]{64}$'),
  source_range jsonb not null default '{}'::jsonb,
  active_time_map jsonb not null default '[]'::jsonb,
  probe jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  closed_at timestamptz,
  primary key (workspace_id, asset_id, epoch),
  foreign key (asset_id, workspace_id) references app.assets (id, workspace_id) on delete cascade
);

create table if not exists app.media_parts (
  workspace_id uuid not null,
  asset_id uuid not null,
  epoch integer not null,
  ordinal integer not null check (ordinal >= 0),
  offset_bytes bigint not null check (offset_bytes >= 0),
  length_bytes bigint not null check (length_bytes > 0 and length_bytes <= 67108864),
  sha256 text not null check (sha256 ~ '^[a-f0-9]{64}$'),
  receipt uuid not null default gen_random_uuid(),
  created_at timestamptz not null default now(),
  primary key (workspace_id, asset_id, epoch, ordinal),
  unique (workspace_id, asset_id, epoch, offset_bytes),
  foreign key (workspace_id, asset_id, epoch)
    references app.recording_epochs (workspace_id, asset_id, epoch) on delete cascade
);

create table if not exists app.capacity_reservations (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null,
  asset_id uuid not null,
  volume text not null references app.volumes (id),
  reserved_bytes bigint not null check (reserved_bytes > 0),
  owner_user_id uuid not null references auth.users (id) on delete cascade,
  state text not null default 'active' check (state in ('active', 'committed', 'released', 'expired')),
  expires_at timestamptz not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (asset_id),
  foreign key (asset_id, workspace_id) references app.assets (id, workspace_id) on delete cascade
);


-- Edit intents, redaction plans and worker leases belong to later edit and worker
-- batches, but the shapes are admitted now so no later batch has to invent a
-- tenant relationship under pressure.
create table if not exists app.media_write_intents (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null references app.workspaces (id) on delete cascade,
  asset_id uuid not null,
  lease_key text not null check (char_length(lease_key) between 1 and 120),
  fence bigint not null default 1 check (fence > 0),
  actor_user_id uuid not null references auth.users (id) on delete cascade,
  source_generation integer not null check (source_generation >= 1),
  edit_revision integer not null check (edit_revision > 0),
  interval_start_ms bigint,
  interval_end_ms bigint,
  state text not null default 'active' check (state in ('active', 'completed', 'released', 'expired')),
  expires_at timestamptz not null,
  created_at timestamptz not null default now(),
  unique (workspace_id, asset_id, lease_key),
  foreign key (asset_id, workspace_id) references app.assets (id, workspace_id) on delete cascade
);

create table if not exists app.redaction_plans (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null references app.workspaces (id) on delete cascade,
  asset_id uuid not null,
  source_generation integer not null check (source_generation >= 1),
  edit_revision integer not null check (edit_revision > 0),
  masks jsonb not null default '[]'::jsonb check (jsonb_typeof(masks) = 'array'),
  render_sha256 text check (render_sha256 is null or render_sha256 ~ '^[a-f0-9]{64}$'),
  preview_decision text check (preview_decision is null or preview_decision in ('pending', 'approved', 'rejected')),
  created_at timestamptz not null default now(),
  foreign key (asset_id, workspace_id) references app.assets (id, workspace_id) on delete cascade
);

create table if not exists app.worker_leases (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null references app.workspaces (id) on delete cascade,
  volume text not null references app.volumes (id),
  job_id uuid,
  operation text not null check (char_length(operation) between 1 and 64),
  owner text not null check (char_length(owner) between 1 and 120),
  fence bigint not null default 1 check (fence > 0),
  renew_deadline timestamptz not null,
  created_at timestamptz not null default now(),
  unique (workspace_id, volume, operation)
);

-- Volume provisioning. The usable number is the declared capacity of the local
-- media volume; the database volume keeps its own reserve.
insert into app.volumes (id, physical_device, workload, usable_reserve_bytes)
values
  ('local', 'local-disk', 'media', 268435456),
  ('database', 'local-disk', 'database', 1073741824)
on conflict (id) do nothing;

insert into app.storage_usage (volume, usable_bytes, reserved_bytes, used_bytes)
values
  ('local', 8589934592, 0, 0),
  ('database', 8589934592, 0, 0)
on conflict (volume) do nothing;

alter table app.volumes enable row level security;
alter table app.volumes force row level security;
alter table app.storage_usage enable row level security;
alter table app.storage_usage force row level security;
alter table app.assets enable row level security;
alter table app.assets force row level security;
alter table app.upload_sessions enable row level security;
alter table app.upload_sessions force row level security;
alter table app.recording_epochs enable row level security;
alter table app.recording_epochs force row level security;
alter table app.media_parts enable row level security;
alter table app.media_parts force row level security;
alter table app.capacity_reservations enable row level security;
alter table app.capacity_reservations force row level security;
alter table app.media_write_intents enable row level security;
alter table app.media_write_intents force row level security;
alter table app.redaction_plans enable row level security;
alter table app.redaction_plans force row level security;
alter table app.worker_leases enable row level security;
alter table app.worker_leases force row level security;


-- Volume rows are installation-wide facts, not tenant data: the API may read and
-- update the counters, and nothing else can reach them.
drop policy if exists volumes_api_select on app.volumes;
create policy volumes_api_select on app.volumes for select to flowforge_api using (true);

drop policy if exists storage_api_select on app.storage_usage;
create policy storage_api_select on app.storage_usage for select to flowforge_api using (true);
drop policy if exists storage_api_update on app.storage_usage;
create policy storage_api_update on app.storage_usage for update to flowforge_api
  using (true) with check (true);

drop policy if exists assets_api_select on app.assets;
create policy assets_api_select on app.assets for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists assets_api_insert on app.assets;
create policy assets_api_insert on app.assets for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists assets_api_update on app.assets;
create policy assets_api_update on app.assets for update to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()))
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

drop policy if exists sessions_api_select on app.upload_sessions;
create policy sessions_api_select on app.upload_sessions for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists sessions_api_insert on app.upload_sessions;
create policy sessions_api_insert on app.upload_sessions for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists sessions_api_update on app.upload_sessions;
create policy sessions_api_update on app.upload_sessions for update to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()))
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

drop policy if exists epochs_api_select on app.recording_epochs;
create policy epochs_api_select on app.recording_epochs for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists epochs_api_insert on app.recording_epochs;
create policy epochs_api_insert on app.recording_epochs for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists epochs_api_update on app.recording_epochs;
create policy epochs_api_update on app.recording_epochs for update to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()))
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

drop policy if exists parts_api_select on app.media_parts;
create policy parts_api_select on app.media_parts for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists parts_api_insert on app.media_parts;
create policy parts_api_insert on app.media_parts for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));


drop policy if exists reservations_api_select on app.capacity_reservations;
create policy reservations_api_select on app.capacity_reservations for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists reservations_api_insert on app.capacity_reservations;
create policy reservations_api_insert on app.capacity_reservations for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists reservations_api_update on app.capacity_reservations;
create policy reservations_api_update on app.capacity_reservations for update to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()))
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

drop policy if exists intents_api_all on app.media_write_intents;
create policy intents_api_all on app.media_write_intents for all to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()))
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

drop policy if exists redaction_api_all on app.redaction_plans;
create policy redaction_api_all on app.redaction_plans for all to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()))
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

drop policy if exists leases_api_all on app.worker_leases;
create policy leases_api_all on app.worker_leases for all to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()))
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

grant select on app.volumes to flowforge_api;
grant select, update on app.storage_usage to flowforge_api;
grant select, insert, update on app.assets to flowforge_api;
grant select, insert, update on app.upload_sessions to flowforge_api;
grant select, insert, update on app.recording_epochs to flowforge_api;
grant select, insert on app.media_parts to flowforge_api;
grant select, insert, update on app.capacity_reservations to flowforge_api;
grant select, insert, update on app.media_write_intents to flowforge_api;
grant select, insert, update on app.redaction_plans to flowforge_api;
grant select, insert, update on app.worker_leases to flowforge_api;

-- The worker only sees its own tenant's epochs, parts and leases.
grant select on app.recording_epochs to flowforge_worker;
grant select on app.media_parts to flowforge_worker;
grant select, update on app.worker_leases to flowforge_worker;

revoke all on app.volumes from anon;
revoke all on app.volumes from authenticated;
revoke all on app.storage_usage from anon;
revoke all on app.storage_usage from authenticated;
revoke all on app.assets from anon;
revoke all on app.assets from authenticated;
revoke all on app.upload_sessions from anon;
revoke all on app.upload_sessions from authenticated;
revoke all on app.recording_epochs from anon;
revoke all on app.recording_epochs from authenticated;
revoke all on app.media_parts from anon;
revoke all on app.media_parts from authenticated;
revoke all on app.capacity_reservations from anon;
revoke all on app.capacity_reservations from authenticated;
revoke all on app.media_write_intents from anon;
revoke all on app.media_write_intents from authenticated;
revoke all on app.redaction_plans from anon;
revoke all on app.redaction_plans from authenticated;
revoke all on app.worker_leases from anon;
revoke all on app.worker_leases from authenticated;
