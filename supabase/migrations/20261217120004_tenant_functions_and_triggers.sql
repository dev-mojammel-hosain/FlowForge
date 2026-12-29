-- B04 · Transaction-local identity, sequencing and immutability guards.
-- Identity is local to the transaction and defaults to denial: an unset setting
-- reads as NULL, so every tenant policy yields no rows. A rollback clears it.

create or replace function app.current_workspace_id() returns uuid
language sql stable as $$
  select nullif(current_setting('app.workspace_id', true), '')::uuid
$$;

create or replace function app.current_user_id() returns uuid
language sql stable as $$
  select nullif(current_setting('app.user_id', true), '')::uuid
$$;

create or replace function app.set_request_identity(p_workspace_id uuid, p_user_id uuid) returns void
language plpgsql as $$
begin
  perform set_config('app.workspace_id', coalesce(p_workspace_id::text, ''), true);
  perform set_config('app.user_id', coalesce(p_user_id::text, ''), true);
end
$$;

-- Membership lookup runs as the definer so the policy on memberships itself
-- cannot recurse.
create or replace function app.is_workspace_member(p_workspace_id uuid, p_user_id uuid) returns boolean
language sql stable security definer set search_path = app, pg_temp as $$
  select exists (
    select 1
    from app.memberships m
    where m.workspace_id = p_workspace_id
      and m.user_id = p_user_id
      and m.status = 'active'
  )
$$;

-- One counter row per workspace serializes assigned event positions. It runs in
-- the caller's transaction, so a rollback also rolls the counter back and no
-- position is ever skipped.
create or replace function app.next_workspace_position(p_workspace_id uuid) returns bigint
language plpgsql security definer set search_path = app, pg_temp as $$
declare
  assigned bigint;
begin
  insert into app.event_counters (workspace_id, last_position)
  values (p_workspace_id, 1)
  on conflict (workspace_id) do update
    set last_position = app.event_counters.last_position + 1,
        updated_at = now()
  returning last_position into assigned;
  return assigned;
end
$$;

create or replace function app.assign_event_position() returns trigger
language plpgsql security definer set search_path = app, pg_temp as $$
begin
  new.workspace_position := app.next_workspace_position(new.workspace_id);
  return new;
end
$$;

create or replace function app.reject_identity_change() returns trigger
language plpgsql as $$
begin
  if new.id is distinct from old.id then
    raise exception 'immutable_id' using errcode = '23514';
  end if;
  return new;
end
$$;

create or replace function app.enforce_version() returns trigger
language plpgsql as $$
begin
  if new.version is distinct from old.version + 1 then
    raise exception 'version_conflict' using errcode = '40001';
  end if;
  new.updated_at := now();
  return new;
end
$$;

drop trigger if exists workspaces_immutable_id on app.workspaces;
create trigger workspaces_immutable_id before update on app.workspaces
  for each row execute function app.reject_identity_change();
drop trigger if exists workspaces_version on app.workspaces;
create trigger workspaces_version before update on app.workspaces
  for each row execute function app.enforce_version();

drop trigger if exists profiles_immutable_id on app.profiles;
create trigger profiles_immutable_id before update on app.profiles
  for each row execute function app.reject_identity_change();
drop trigger if exists profiles_version on app.profiles;
create trigger profiles_version before update on app.profiles
  for each row execute function app.enforce_version();

drop trigger if exists memberships_immutable_id on app.memberships;
create trigger memberships_immutable_id before update on app.memberships
  for each row execute function app.reject_identity_change();
drop trigger if exists memberships_version on app.memberships;
create trigger memberships_version before update on app.memberships
  for each row execute function app.enforce_version();

drop trigger if exists session_controls_immutable_id on app.session_controls;
create trigger session_controls_immutable_id before update on app.session_controls
  for each row execute function app.reject_identity_change();
drop trigger if exists session_controls_version on app.session_controls;
create trigger session_controls_version before update on app.session_controls
  for each row execute function app.enforce_version();

drop trigger if exists events_immutable_id on app.events;
create trigger events_immutable_id before update on app.events
  for each row execute function app.reject_identity_change();
drop trigger if exists events_assign_position on app.events;
create trigger events_assign_position before insert on app.events
  for each row execute function app.assign_event_position();

drop trigger if exists outbox_immutable_id on app.outbox;
create trigger outbox_immutable_id before update on app.outbox
  for each row execute function app.reject_identity_change();
drop trigger if exists inbox_receipts_immutable_id on app.inbox_receipts;
create trigger inbox_receipts_immutable_id before update on app.inbox_receipts
  for each row execute function app.reject_identity_change();
drop trigger if exists idempotency_keys_immutable_id on app.idempotency_keys;
create trigger idempotency_keys_immutable_id before update on app.idempotency_keys
  for each row execute function app.reject_identity_change();
drop trigger if exists trigger_deliveries_immutable_id on app.trigger_deliveries;
create trigger trigger_deliveries_immutable_id before update on app.trigger_deliveries
  for each row execute function app.reject_identity_change();
