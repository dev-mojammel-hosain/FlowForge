-- R06 · Bounded analysis admission, fenced window leases and paged coverage plans.
--
-- Admission is bounded per workspace and per host. A waiting slot is charged
-- once per analysis request, deduplicated before it is charged, and released
-- exactly once when the job reaches a terminal state. The refusal carries only
-- the caller's own queue state; no other workspace's activity is readable.
--
-- A window lease is fenced. Every claim takes a new attempt identity and a
-- monotonically increasing fence, and renew, retry, result writes, promotion
-- and finish all have to present that fence, so a late completion from a
-- superseded attempt is rejected even when a process name is reused.
--
-- Coverage is paged. The analysis keeps a durable source descriptor, a coverage
-- plan and a page cursor, so a long recording is materialised one page of at
-- most 100 windows at a time instead of inserting every window in one request.

alter table app.analyses add column if not exists coverage_plan jsonb not null default '{}'::jsonb;
alter table app.analyses add column if not exists plan_cursor integer not null default 0;
alter table app.analyses drop constraint if exists analyses_plan_cursor_check;
alter table app.analyses add constraint analyses_plan_cursor_check check (plan_cursor >= 0);

alter table app.analysis_windows add column if not exists fence bigint not null default 0;
alter table app.analysis_windows add column if not exists attempt_identity uuid not null default gen_random_uuid();
alter table app.analysis_windows drop constraint if exists analysis_windows_fence_check;
alter table app.analysis_windows add constraint analysis_windows_fence_check check (fence >= 0);

-- Reaping looks only at running windows with a lease, in bounded pages.
create index if not exists windows_running_lease_idx
  on app.analysis_windows (workspace_id, lease_until)
  where status = 'running';

create table if not exists app.analysis_admissions (
  analysis_id uuid primary key,
  workspace_id uuid not null references app.workspaces (id) on delete cascade,
  state text not null default 'waiting' check (state in ('waiting', 'running', 'released')),
  queue_position integer not null default 0 check (queue_position >= 0),
  admitted_at timestamptz not null default now(),
  started_at timestamptz,
  released_at timestamptz,
  unique (analysis_id, workspace_id),
  foreign key (analysis_id, workspace_id) references app.analyses (id, workspace_id) on delete cascade
);

create index if not exists admissions_state_idx on app.analysis_admissions (state, admitted_at);
create index if not exists admissions_workspace_state_idx on app.analysis_admissions (workspace_id, state);

alter table app.analysis_admissions enable row level security;
alter table app.analysis_admissions force row level security;

drop policy if exists admissions_api_select on app.analysis_admissions;
create policy admissions_api_select on app.analysis_admissions for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists admissions_api_insert on app.analysis_admissions;
create policy admissions_api_insert on app.analysis_admissions for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists admissions_api_update on app.analysis_admissions;
create policy admissions_api_update on app.analysis_admissions for update to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()))
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

drop policy if exists admissions_worker_select on app.analysis_admissions;
create policy admissions_worker_select on app.analysis_admissions for select to flowforge_worker
  using (workspace_id = app.current_workspace_id());
drop policy if exists admissions_worker_update on app.analysis_admissions;
create policy admissions_worker_update on app.analysis_admissions for update to flowforge_worker
  using (workspace_id = app.current_workspace_id())
  with check (workspace_id = app.current_workspace_id());

grant select, insert, update on app.analysis_admissions to flowforge_api;
grant select, update on app.analysis_admissions to flowforge_worker;
grant update (state, started_at, released_at) on app.analysis_admissions to flowforge_worker;

-- New window columns the worker writes when it claims or reclaims a lease.
grant update (fence, attempt_identity) on app.analysis_windows to flowforge_worker;

revoke all on app.analysis_admissions from anon;
revoke all on app.analysis_admissions from authenticated;

-- Admission is decided atomically for the whole host, so the definer has to see
-- every tenant's waiting rows. It returns only a decision, the caller's own
-- waiting count and the caller's own queue position: no other workspace's row,
-- count or identifier is ever exposed. Limits arrive as parameters, never as
-- stored state.
create or replace function app.admit_analysis(
  p_workspace_id uuid,
  p_analysis_id uuid,
  p_per_workspace integer,
  p_host integer
)
returns table (result text, own_waiting integer, queue_position integer, retry_after_seconds integer)
language plpgsql volatile security definer set search_path = app, pg_temp as $$
declare
  v_own integer;
  v_own_limit integer := greatest(1, coalesce(p_per_workspace, 2));
  v_host_limit integer := greatest(1, coalesce(p_host, 8));
  v_host_waiting integer;
  v_state text;
begin
  perform pg_advisory_xact_lock(hashtext('flowforge.analysis.admission'));

  select a.state into v_state
    from app.analysis_admissions a
   where a.analysis_id = p_analysis_id and a.workspace_id = p_workspace_id;

  select count(*) into v_own
    from app.analysis_admissions a
   where a.workspace_id = p_workspace_id and a.state in ('waiting', 'running');

  -- The same request is recognised before any slot is charged.
  if v_state in ('waiting', 'running') then
    return query select 'duplicate'::text, v_own, v_own, 0;
    return;
  end if;

  select count(*) into v_own
    from app.analysis_admissions a
   where a.workspace_id = p_workspace_id and a.state = 'waiting';
  select count(*) into v_host_waiting
    from app.analysis_admissions a
   where a.state = 'waiting';

  if v_own >= v_own_limit then
    return query select 'workspace_full'::text, v_own, null::integer, 30;
    return;
  end if;
  if v_host_waiting >= v_host_limit then
    return query select 'host_full'::text, v_own, null::integer, 30;
    return;
  end if;

  insert into app.analysis_admissions (analysis_id, workspace_id, state, queue_position, admitted_at)
  values (p_analysis_id, p_workspace_id, 'waiting', v_own + 1, now())
  on conflict (analysis_id) do update
    set state = 'waiting',
        queue_position = excluded.queue_position,
        admitted_at = now(),
        started_at = null,
        released_at = null;

  return query select 'admitted'::text, v_own + 1, v_own + 1, 0;
end;
$$;

-- Freeing capacity happens exactly once per admission: the guarded update
-- matches a row only while it is not already released.
create or replace function app.release_analysis_admission(p_workspace_id uuid, p_analysis_id uuid)
returns boolean
language plpgsql volatile security definer set search_path = app, pg_temp as $$
declare
  v_updated integer;
begin
  update app.analysis_admissions a
     set state = 'released', released_at = now()
   where a.analysis_id = p_analysis_id
     and a.workspace_id = p_workspace_id
     and a.state <> 'released';
  get diagnostics v_updated = row_count;
  return v_updated = 1;
end;
$$;

-- The dispatcher needs the set of workspaces with an expired lease, not the
-- windows themselves. Identifiers only, executable by the worker role alone.
create or replace function app.workspaces_with_expired_leases(p_limit integer default 50)
returns setof uuid
language sql stable security definer set search_path = app, pg_temp as $$
  select w.workspace_id
  from app.analysis_windows w
  where w.status = 'running' and w.lease_until is not null and w.lease_until < now()
  group by w.workspace_id
  order by min(w.lease_until)
  limit greatest(1, least(coalesce(p_limit, 50), 200))
$$;

revoke all on function app.admit_analysis(uuid, uuid, integer, integer) from public;
revoke all on function app.admit_analysis(uuid, uuid, integer, integer) from anon;
revoke all on function app.admit_analysis(uuid, uuid, integer, integer) from authenticated;
grant execute on function app.admit_analysis(uuid, uuid, integer, integer) to flowforge_api;

revoke all on function app.release_analysis_admission(uuid, uuid) from public;
revoke all on function app.release_analysis_admission(uuid, uuid) from anon;
revoke all on function app.release_analysis_admission(uuid, uuid) from authenticated;
grant execute on function app.release_analysis_admission(uuid, uuid) to flowforge_api, flowforge_worker;

revoke all on function app.workspaces_with_expired_leases(integer) from public;
revoke all on function app.workspaces_with_expired_leases(integer) from anon;
revoke all on function app.workspaces_with_expired_leases(integer) from authenticated;
grant execute on function app.workspaces_with_expired_leases(integer) to flowforge_worker;
