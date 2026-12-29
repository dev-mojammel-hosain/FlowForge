-- B13 · Timestamped observation pipeline.
--
-- A segment is a stable, ordered slice of the verified source: an absolute
-- interval, its core window bounds, the track it belongs to, the evidence type
-- and the frame or span reference that produced it. Observations attach masked
-- text and boxes to one segment. Both tables are forced-private; the worker can
-- read the source state and the two decisions because it rechecks the guard
-- before processing and again before promotion.

create table if not exists app.segments (
  id uuid primary key,
  workspace_id uuid not null,
  analysis_id uuid not null,
  asset_id uuid not null,
  asset_generation integer not null check (asset_generation >= 1),
  stage text not null default 'observation' check (stage in ('observation')),
  segment_index integer not null check (segment_index >= 0),
  track text not null check (track in ('visual', 'text', 'speech')),
  modality text not null check (modality in ('frame', 'ocr', 'narration')),
  task text not null check (task in ('scene', 'ocr', 'transcription')),
  evidence_type text not null check (evidence_type in ('frame', 'text', 'speech')),
  core_start_ms bigint not null check (core_start_ms >= 0),
  core_end_ms bigint not null check (core_end_ms > core_start_ms),
  abs_start_ms bigint not null check (abs_start_ms >= 0),
  abs_end_ms bigint not null check (abs_end_ms > abs_start_ms),
  frame_ref text,
  span_ref text,
  masked_text text,
  raw_ref text,
  model_manifest_id uuid,
  created_at timestamptz not null default now(),
  unique (analysis_id, track, segment_index),
  unique (id, workspace_id),
  foreign key (analysis_id, workspace_id) references app.analyses (id, workspace_id) on delete cascade,
  foreign key (asset_id, workspace_id) references app.assets (id, workspace_id) on delete cascade,
  foreign key (model_manifest_id, workspace_id) references app.model_manifests (id, workspace_id) on delete set null
);

create table if not exists app.observations (
  id uuid primary key,
  workspace_id uuid not null,
  analysis_id uuid not null,
  segment_id uuid not null,
  observation_index integer not null check (observation_index >= 0),
  task text not null check (char_length(task) between 1 and 64),
  evidence_type text not null check (char_length(evidence_type) between 1 and 64),
  text_masked text,
  boxes jsonb not null default '[]'::jsonb,
  raw_ref text,
  model_manifest_id uuid,
  created_at timestamptz not null default now(),
  unique (segment_id, observation_index),
  unique (id, workspace_id),
  foreign key (analysis_id, workspace_id) references app.analyses (id, workspace_id) on delete cascade,
  foreign key (segment_id, workspace_id) references app.segments (id, workspace_id) on delete cascade,
  foreign key (model_manifest_id, workspace_id) references app.model_manifests (id, workspace_id) on delete set null
);

create index if not exists segments_analysis_order_idx
  on app.segments (analysis_id, track, abs_start_ms, segment_index);
create index if not exists observations_segment_idx on app.observations (segment_id, observation_index);

alter table app.segments enable row level security;
alter table app.segments force row level security;
alter table app.observations enable row level security;
alter table app.observations force row level security;

drop policy if exists segments_api_select on app.segments;
create policy segments_api_select on app.segments for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists segments_api_insert on app.segments;
create policy segments_api_insert on app.segments for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

drop policy if exists observations_api_select on app.observations;
create policy observations_api_select on app.observations for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists observations_api_insert on app.observations;
create policy observations_api_insert on app.observations for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

drop policy if exists segments_worker_select on app.segments;
create policy segments_worker_select on app.segments for select to flowforge_worker
  using (workspace_id = app.current_workspace_id());
drop policy if exists segments_worker_insert on app.segments;
create policy segments_worker_insert on app.segments for insert to flowforge_worker
  with check (workspace_id = app.current_workspace_id());
drop policy if exists observations_worker_select on app.observations;
create policy observations_worker_select on app.observations for select to flowforge_worker
  using (workspace_id = app.current_workspace_id());
drop policy if exists observations_worker_insert on app.observations;
create policy observations_worker_insert on app.observations for insert to flowforge_worker
  with check (workspace_id = app.current_workspace_id());

-- The worker rechecks the verified source and both decisions on every window.
drop policy if exists assets_worker_select on app.assets;
create policy assets_worker_select on app.assets for select to flowforge_worker
  using (workspace_id = app.current_workspace_id());
drop policy if exists approvals_worker_select on app.preview_approvals;
create policy approvals_worker_select on app.preview_approvals for select to flowforge_worker
  using (workspace_id = app.current_workspace_id());
drop policy if exists consents_worker_select on app.consent_grants;
create policy consents_worker_select on app.consent_grants for select to flowforge_worker
  using (workspace_id = app.current_workspace_id());

grant select, insert on app.segments to flowforge_api;
grant select, insert on app.observations to flowforge_api;
grant select, insert on app.segments to flowforge_worker;
grant select, insert on app.observations to flowforge_worker;
grant select on app.assets to flowforge_worker;
grant select on app.preview_approvals to flowforge_worker;
grant select on app.consent_grants to flowforge_worker;

revoke all on app.segments from anon;
revoke all on app.segments from authenticated;
revoke all on app.observations from anon;
revoke all on app.observations from authenticated;

-- The analysis row now records which model produced its observation and which
-- tracks are genuinely available, so a read never guesses availability.
alter table app.analyses add column if not exists model_manifest_id uuid;
alter table app.analyses add column if not exists track_availability jsonb not null default '{}'::jsonb;
alter table app.analyses
  drop constraint if exists analyses_model_manifest_fk;
alter table app.analyses
  add constraint analyses_model_manifest_fk
  foreign key (model_manifest_id, workspace_id)
  references app.model_manifests (id, workspace_id) on delete set null;

grant update (model_manifest_id, track_availability) on app.analyses to flowforge_worker;
