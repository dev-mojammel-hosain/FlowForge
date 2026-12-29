-- B04 · Tenant event, outbox, receipt and idempotency tables.
-- Workspace positions are assigned by a definer function so a rollback cannot
-- skip an event; child tables join their parent on (id, workspace_id).

create table if not exists app.events (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null references app.workspaces (id) on delete cascade,
  aggregate_type text not null check (char_length(aggregate_type) between 1 and 64),
  aggregate_id uuid not null,
  aggregate_sequence bigint not null check (aggregate_sequence > 0),
  workspace_position bigint not null check (workspace_position > 0),
  schema_version integer not null default 1 check (schema_version > 0),
  data jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  unique (workspace_id, aggregate_type, aggregate_id, aggregate_sequence),
  unique (workspace_id, workspace_position),
  unique (id, workspace_id)
);

create table if not exists app.outbox (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null,
  event_id uuid not null,
  destination text not null check (char_length(destination) between 1 and 64),
  payload jsonb not null default '{}'::jsonb,
  status text not null default 'pending' check (status in ('pending', 'claimed', 'sent', 'failed')),
  attempts integer not null default 0 check (attempts >= 0),
  next_attempt_at timestamptz not null default now(),
  created_at timestamptz not null default now(),
  unique (workspace_id, event_id, destination),
  foreign key (event_id, workspace_id) references app.events (id, workspace_id) on delete cascade
);

create table if not exists app.inbox_receipts (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null,
  consumer text not null check (char_length(consumer) between 1 and 64),
  event_id uuid not null,
  received_at timestamptz not null default now(),
  unique (workspace_id, consumer, event_id),
  foreign key (event_id, workspace_id) references app.events (id, workspace_id) on delete cascade
);

create table if not exists app.idempotency_keys (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null references app.workspaces (id) on delete cascade,
  actor_user_id uuid not null references auth.users (id) on delete cascade,
  scope text not null check (char_length(scope) between 1 and 64),
  request_key text not null check (char_length(request_key) between 1 and 200),
  body_digest text not null check (body_digest ~ '^[a-f0-9]{64}$'),
  resource_kind text not null check (char_length(resource_kind) between 1 and 64),
  resource_id uuid,
  result jsonb,
  expires_at timestamptz not null,
  created_at timestamptz not null default now(),
  unique (workspace_id, actor_user_id, scope, request_key)
);

create table if not exists app.trigger_deliveries (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null references app.workspaces (id) on delete cascade,
  request_key text not null check (char_length(request_key) between 1 and 200),
  body_digest text not null check (body_digest ~ '^[a-f0-9]{64}$'),
  received_at timestamptz not null default now(),
  processed_at timestamptz,
  unique (workspace_id, request_key)
);
