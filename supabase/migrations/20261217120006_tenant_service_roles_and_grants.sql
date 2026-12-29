-- B04 · Service roles, narrowed grants and function hardening.
-- The API, worker and relay are services: they still need a transaction-local
-- workspace identity, but never a membership. No role may see another workspace.

drop policy if exists events_worker_select on app.events;
create policy events_worker_select on app.events for select to flowforge_worker
  using (workspace_id = app.current_workspace_id());
drop policy if exists outbox_worker_select on app.outbox;
create policy outbox_worker_select on app.outbox for select to flowforge_worker
  using (workspace_id = app.current_workspace_id());
drop policy if exists outbox_worker_update on app.outbox;
create policy outbox_worker_update on app.outbox for update to flowforge_worker
  using (workspace_id = app.current_workspace_id())
  with check (workspace_id = app.current_workspace_id());
drop policy if exists inbox_worker_select on app.inbox_receipts;
create policy inbox_worker_select on app.inbox_receipts for select to flowforge_worker
  using (workspace_id = app.current_workspace_id());
drop policy if exists inbox_worker_insert on app.inbox_receipts;
create policy inbox_worker_insert on app.inbox_receipts for insert to flowforge_worker
  with check (workspace_id = app.current_workspace_id());
drop policy if exists counters_worker_select on app.event_counters;
create policy counters_worker_select on app.event_counters for select to flowforge_worker
  using (workspace_id = app.current_workspace_id());

drop policy if exists outbox_relay_select on app.outbox;
create policy outbox_relay_select on app.outbox for select to flowforge_relay
  using (true);
drop policy if exists outbox_relay_update on app.outbox;
create policy outbox_relay_update on app.outbox for update to flowforge_relay
  using (status in ('pending', 'claimed'))
  with check (status in ('claimed', 'sent', 'failed'));

-- API: tenant tables it owns end to end; append-only tables stay append-only.
grant select, insert, update, delete on app.workspaces to flowforge_api;
grant select, insert, update, delete on app.profiles to flowforge_api;
grant select, insert, update, delete on app.memberships to flowforge_api;
grant select, insert, update, delete on app.session_controls to flowforge_api;
grant select, insert on app.events to flowforge_api;
grant select, insert on app.outbox to flowforge_api;
grant select, insert on app.inbox_receipts to flowforge_api;
grant select, insert on app.idempotency_keys to flowforge_api;
grant select, insert on app.trigger_deliveries to flowforge_api;

-- Worker: reads events, appends receipts, moves outbox retry columns only.
grant select on app.event_counters to flowforge_worker;
grant select on app.events to flowforge_worker;
grant select on app.outbox to flowforge_worker;
grant update (status, attempts, next_attempt_at) on app.outbox to flowforge_worker;
grant select, insert on app.inbox_receipts to flowforge_worker;

-- Relay: the outbox only.
grant select, update on app.outbox to flowforge_relay;

-- Functions are never executable by PUBLIC, anon or authenticated. Trigger
-- functions need no grant at all.
do $revoke$
declare
  fn regprocedure;
begin
  for fn in
    select p.oid::regprocedure
    from pg_proc p
    join pg_namespace n on n.oid = p.pronamespace
    where n.nspname = 'app'
  loop
    execute format('revoke all on function %s from public', fn);
    execute format('revoke all on function %s from anon', fn);
    execute format('revoke all on function %s from authenticated', fn);
  end loop;
end
$revoke$;

grant execute on function app.current_workspace_id() to flowforge_api;
grant execute on function app.current_workspace_id() to flowforge_worker;
grant execute on function app.current_user_id() to flowforge_api;
grant execute on function app.current_user_id() to flowforge_worker;
grant execute on function app.set_request_identity(uuid, uuid) to flowforge_api;
grant execute on function app.set_request_identity(uuid, uuid) to flowforge_worker;
grant execute on function app.is_workspace_member(uuid, uuid) to flowforge_api;
grant execute on function app.next_workspace_position(uuid) to flowforge_api;
grant execute on function app.next_workspace_position(uuid) to flowforge_worker;
