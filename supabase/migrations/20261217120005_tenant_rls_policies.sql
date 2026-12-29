-- B04 · Row level security: every business table is forced private and only a
-- transaction-local identity with an active membership can read or write.

alter table app.workspaces enable row level security;
alter table app.workspaces force row level security;
alter table app.profiles enable row level security;
alter table app.profiles force row level security;
alter table app.memberships enable row level security;
alter table app.memberships force row level security;
alter table app.session_controls enable row level security;
alter table app.session_controls force row level security;
alter table app.event_counters enable row level security;
alter table app.event_counters force row level security;
alter table app.events enable row level security;
alter table app.events force row level security;
alter table app.outbox enable row level security;
alter table app.outbox force row level security;
alter table app.inbox_receipts enable row level security;
alter table app.inbox_receipts force row level security;
alter table app.idempotency_keys enable row level security;
alter table app.idempotency_keys force row level security;
alter table app.trigger_deliveries enable row level security;
alter table app.trigger_deliveries force row level security;

drop policy if exists workspaces_api_select on app.workspaces;
create policy workspaces_api_select on app.workspaces for select to flowforge_api
  using (id = app.current_workspace_id() and app.is_workspace_member(id, app.current_user_id()));
drop policy if exists workspaces_api_update on app.workspaces;
create policy workspaces_api_update on app.workspaces for update to flowforge_api
  using (id = app.current_workspace_id() and app.is_workspace_member(id, app.current_user_id()))
  with check (id = app.current_workspace_id() and app.is_workspace_member(id, app.current_user_id()));

drop policy if exists profiles_api_select on app.profiles;
create policy profiles_api_select on app.profiles for select to flowforge_api
  using (id = app.current_user_id());
drop policy if exists profiles_api_update on app.profiles;
create policy profiles_api_update on app.profiles for update to flowforge_api
  using (id = app.current_user_id())
  with check (id = app.current_user_id());

drop policy if exists memberships_api_select on app.memberships;
create policy memberships_api_select on app.memberships for select to flowforge_api
  using (
    workspace_id = app.current_workspace_id()
    and (app.is_workspace_member(workspace_id, app.current_user_id()) or user_id = app.current_user_id())
  );

drop policy if exists session_controls_api_select on app.session_controls;
create policy session_controls_api_select on app.session_controls for select to flowforge_api
  using (user_id = app.current_user_id());

drop policy if exists events_api_select on app.events;
create policy events_api_select on app.events for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists events_api_insert on app.events;
create policy events_api_insert on app.events for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

drop policy if exists outbox_api_select on app.outbox;
create policy outbox_api_select on app.outbox for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists outbox_api_insert on app.outbox;
create policy outbox_api_insert on app.outbox for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

drop policy if exists inbox_api_select on app.inbox_receipts;
create policy inbox_api_select on app.inbox_receipts for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists inbox_api_insert on app.inbox_receipts;
create policy inbox_api_insert on app.inbox_receipts for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

drop policy if exists idempotency_api_select on app.idempotency_keys;
create policy idempotency_api_select on app.idempotency_keys for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists idempotency_api_insert on app.idempotency_keys;
create policy idempotency_api_insert on app.idempotency_keys for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

drop policy if exists triggers_api_select on app.trigger_deliveries;
create policy triggers_api_select on app.trigger_deliveries for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists triggers_api_insert on app.trigger_deliveries;
create policy triggers_api_insert on app.trigger_deliveries for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
