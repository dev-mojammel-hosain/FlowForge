-- B04 · Tenant foundation: schemas, guarded auth stand-in and narrow roles.
-- LOCAL_ZERO only. Every statement is guarded so the migration is re-runnable.

create schema if not exists app;
-- Supabase already owns the auth schema; a disposable database needs both.
create schema if not exists auth;

do $bootstrap$
begin
  -- Supabase Auth owns the real table. A disposable database gets a stand-in so
  -- the same migration can be applied twice in isolated test databases.
  if to_regclass('auth.users') is null then
    create table auth.users (
      id uuid primary key,
      email text,
      created_at timestamptz not null default now()
    );
  end if;
end
$bootstrap$;

do $roles$
begin
  if not exists (select 1 from pg_roles where rolname = 'flowforge_api') then
    create role flowforge_api nologin;
  end if;
  if not exists (select 1 from pg_roles where rolname = 'flowforge_worker') then
    create role flowforge_worker nologin;
  end if;
  if not exists (select 1 from pg_roles where rolname = 'flowforge_relay') then
    create role flowforge_relay nologin;
  end if;
  if not exists (select 1 from pg_roles where rolname = 'anon') then
    create role anon nologin;
  end if;
  if not exists (select 1 from pg_roles where rolname = 'authenticated') then
    create role authenticated nologin;
  end if;
end
$roles$;

-- The migrating role needs membership to assume a service role and to prove
-- the isolation matrix. Guarded: a hosted environment may refuse a grant and
-- must not break the migration because of it.
do $membership$
declare
  target text;
begin
  foreach target in array array['flowforge_api', 'flowforge_worker', 'flowforge_relay', 'anon', 'authenticated']
  loop
    begin
      execute format('grant %I to postgres', target);
    exception when others then
      raise notice 'could not grant % to postgres: %', target, sqlerrm;
    end;
  end loop;
end
$membership$;

-- Default denial: nothing reaches app.* without an explicit grant, now or later.
revoke all on schema app from public;
revoke all on schema app from anon;
revoke all on schema app from authenticated;

alter default privileges in schema app revoke all on tables from public;
alter default privileges in schema app revoke all on tables from anon;
alter default privileges in schema app revoke all on tables from authenticated;
alter default privileges in schema app revoke all on functions from public;
alter default privileges in schema app revoke all on functions from anon;
alter default privileges in schema app revoke all on functions from authenticated;
alter default privileges in schema app revoke all on sequences from public;

grant usage on schema app to flowforge_api;
grant usage on schema app to flowforge_worker;
grant usage on schema app to flowforge_relay;
