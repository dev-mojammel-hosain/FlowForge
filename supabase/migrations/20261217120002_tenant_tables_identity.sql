-- B04 · Tenant identity tables: workspaces, profiles, memberships, sessions.
-- Every business row carries a workspace key; relations use composite keys so a
-- row can never point at a resource in another workspace.

create table if not exists app.workspaces (
  id uuid primary key default gen_random_uuid(),
  name text not null check (char_length(name) between 1 and 120),
  owner_user_id uuid not null references auth.users (id) on delete restrict,
  status text not null default 'active' check (status in ('active', 'archived', 'transfer_pending')),
  version integer not null default 1 check (version > 0),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists app.profiles (
  id uuid primary key references auth.users (id) on delete cascade,
  display_name text not null check (char_length(display_name) between 1 and 120),
  version integer not null default 1 check (version > 0),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists app.memberships (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null references app.workspaces (id) on delete cascade,
  user_id uuid not null references auth.users (id) on delete cascade,
  role text not null check (role in ('owner', 'admin', 'builder', 'reviewer', 'viewer', 'operator')),
  status text not null default 'active' check (status in ('active', 'invited', 'suspended', 'removed')),
  version integer not null default 1 check (version > 0),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (workspace_id, user_id),
  unique (id, workspace_id)
);

-- One active owner per workspace.
create unique index if not exists memberships_one_active_owner
  on app.memberships (workspace_id)
  where role = 'owner' and status = 'active';

create table if not exists app.session_controls (
  session_id uuid primary key,
  user_id uuid not null references auth.users (id) on delete cascade,
  workspace_id uuid references app.workspaces (id) on delete cascade,
  first_seen_at timestamptz not null default now(),
  last_seen_at timestamptz not null default now(),
  step_up_at timestamptz,
  revoked_at timestamptz,
  version integer not null default 1 check (version > 0),
  updated_at timestamptz not null default now()
);

create table if not exists app.event_counters (
  workspace_id uuid primary key references app.workspaces (id) on delete cascade,
  last_position bigint not null default 0 check (last_position >= 0),
  updated_at timestamptz not null default now()
);
