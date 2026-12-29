-- B05 · Session revocation fence and personal workspace defaults.
--
-- Sessions become a persisted application object: a revoked row stays behind so
-- a still-unexpired bearer token can never reopen it. Workspaces gain the
-- profile defaults the account API returns and one personal workspace per owner.

alter table app.workspaces add column if not exists kind text not null default 'personal';
alter table app.workspaces add column if not exists timezone text not null default 'UTC';

do $checks$
begin
  if not exists (
    select 1 from pg_constraint
    where conname = 'workspaces_kind_check' and conrelid = 'app.workspaces'::regclass
  ) then
    alter table app.workspaces
      add constraint workspaces_kind_check check (kind in ('personal', 'team'));
  end if;
  if not exists (
    select 1 from pg_constraint
    where conname = 'workspaces_timezone_check' and conrelid = 'app.workspaces'::regclass
  ) then
    alter table app.workspaces
      add constraint workspaces_timezone_check check (char_length(timezone) between 1 and 64);
  end if;
end
$checks$;

-- The invariant behind concurrent first sign-in: even without the API's
-- per-user advisory lock, one active personal workspace per owner can exist.
create unique index if not exists workspaces_one_personal_owner
  on app.workspaces (owner_user_id)
  where kind = 'personal' and status = 'active';

-- B05 is the first batch to update app.session_controls, whose key is
-- session_id rather than id. Generalize the immutability guard so the same
-- trigger works for both key shapes.
create or replace function app.reject_identity_change() returns trigger
language plpgsql as $$
declare
  old_key text;
  new_key text;
begin
  old_key := to_jsonb(old) ->> 'id';
  new_key := to_jsonb(new) ->> 'id';
  if old_key is null then
    old_key := to_jsonb(old) ->> 'session_id';
    new_key := to_jsonb(new) ->> 'session_id';
  end if;
  if new_key is distinct from old_key then
    raise exception 'immutable_id' using errcode = '23514';
  end if;
  return new;
end
$$;

-- An owner can read their own workspace before a membership is materialised;
-- everyone still only reaches the workspace named by the request identity.
drop policy if exists workspaces_api_select on app.workspaces;
create policy workspaces_api_select on app.workspaces for select to flowforge_api
  using (
    owner_user_id = app.current_user_id()
    or (id = app.current_workspace_id() and app.is_workspace_member(id, app.current_user_id()))
  );

drop policy if exists workspaces_api_insert on app.workspaces;
create policy workspaces_api_insert on app.workspaces for insert to flowforge_api
  with check (owner_user_id = app.current_user_id());

-- The first membership is only ever the caller's own owner row, inside the
-- workspace identity that was just created. Invitations belong to a later batch.
drop policy if exists memberships_api_insert on app.memberships;
create policy memberships_api_insert on app.memberships for insert to flowforge_api
  with check (
    workspace_id = app.current_workspace_id()
    and user_id = app.current_user_id()
    and role = 'owner'
    and status = 'active'
  );

drop policy if exists session_controls_api_insert on app.session_controls;
create policy session_controls_api_insert on app.session_controls for insert to flowforge_api
  with check (user_id = app.current_user_id());

drop policy if exists session_controls_api_update on app.session_controls;
create policy session_controls_api_update on app.session_controls for update to flowforge_api
  using (user_id = app.current_user_id())
  with check (user_id = app.current_user_id());

-- One scoped lookup for GET /api/v1/me. It is a definer function so the caller
-- does not need a workspace identity per membership; the identity filter keeps
-- the result to the signed-in user. Hardened like the B04 guard functions.
create or replace function app.current_user_workspaces()
returns table (
  workspace_id uuid,
  name text,
  timezone text,
  kind text,
  role text,
  status text,
  version integer
)
language sql stable security definer set search_path = app, pg_temp as $$
  select w.id, w.name, w.timezone, w.kind, m.role, m.status, w.version
  from app.memberships m
  join app.workspaces w on w.id = m.workspace_id
  where m.user_id = app.current_user_id()
    and m.status = 'active'
  order by w.created_at
$$;

revoke all on function app.current_user_workspaces() from public;
revoke all on function app.current_user_workspaces() from anon;
revoke all on function app.current_user_workspaces() from authenticated;
grant execute on function app.current_user_workspaces() to flowforge_api;
