-- R04 · Idle and absolute application session lifetimes, terminal expiry and
-- step-up enforcement.
--
-- `first_seen_at` is the first verified authentication and never moves.
-- `last_activity_at` is the last real user action and only moves on a
-- state-changing request. `last_seen_at` still records every verified request for
-- display, but it is not an expiry anchor. An expired session is terminal: the
-- trigger refuses any later change to its expiry fields and activity anchor, so a
-- replayed token cannot reopen it. A new sign-in creates a new session id.

alter table app.session_controls add column if not exists last_activity_at timestamptz;
alter table app.session_controls add column if not exists expired_at timestamptz;
alter table app.session_controls add column if not exists expire_reason text;

-- The backfill updates existing rows on an upgrade from the previous schema.
-- Every update to this table must advance `version` or the enforce_version
-- trigger refuses it, so the backfill increments the version with the value.
update app.session_controls
   set last_activity_at = coalesce(last_activity_at, last_seen_at, first_seen_at),
       version = version + 1
 where last_activity_at is null;

alter table app.session_controls alter column last_activity_at set default now();
alter table app.session_controls alter column last_activity_at set not null;

do $checks$
begin
  if not exists (
    select 1 from pg_constraint
    where conname = 'session_controls_expire_reason_check' and conrelid = 'app.session_controls'::regclass
  ) then
    alter table app.session_controls
      add constraint session_controls_expire_reason_check
      check (expire_reason is null or expire_reason in ('idle', 'absolute'));
  end if;
  if not exists (
    select 1 from pg_constraint
    where conname = 'session_controls_expiry_pair' and conrelid = 'app.session_controls'::regclass
  ) then
    alter table app.session_controls
      add constraint session_controls_expiry_pair
      check ((expired_at is null) = (expire_reason is null));
  end if;
end
$checks$;

create or replace function app.enforce_session_terminal() returns trigger
language plpgsql as $$
begin
  if new.session_id is distinct from old.session_id or new.user_id is distinct from old.user_id then
    raise exception 'immutable_session_identity' using errcode = '23514';
  end if;
  if new.first_seen_at is distinct from old.first_seen_at then
    raise exception 'immutable_first_seen' using errcode = '23514';
  end if;
  if old.revoked_at is not null and new.revoked_at is distinct from old.revoked_at then
    raise exception 'session_terminal_revoked' using errcode = '23514';
  end if;
  if old.expired_at is not null
     and (new.expired_at is distinct from old.expired_at or new.expire_reason is distinct from old.expire_reason) then
    raise exception 'session_terminal_expired' using errcode = '23514';
  end if;
  if old.expired_at is not null and new.last_activity_at is distinct from old.last_activity_at then
    raise exception 'session_terminal_expired' using errcode = '23514';
  end if;
  if old.revoked_at is not null and new.last_activity_at is distinct from old.last_activity_at then
    raise exception 'session_terminal_revoked' using errcode = '23514';
  end if;
  -- Expiring an active session freezes the idle anchor in the same statement.
  if old.expired_at is null and new.expired_at is not null then
    new.last_activity_at := old.last_activity_at;
  end if;
  return new;
end
$$;

drop trigger if exists session_controls_terminal on app.session_controls;
create trigger session_controls_terminal
  before update on app.session_controls
  for each row execute function app.enforce_session_terminal();

revoke all on function app.enforce_session_terminal() from public;
revoke all on function app.enforce_session_terminal() from anon;
revoke all on function app.enforce_session_terminal() from authenticated;

-- Idle sessions that were never seen again by the upgrade keep their expiry
-- decision at the next verified request; no row is rewritten here.
