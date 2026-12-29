-- B14 · Versioned capability cards, lexical catalog chunks and draft proposals.
--
-- Capability cards are immutable reference material: the API may read and insert
-- a new version, never update a published one. Chunks carry the lexical document
-- and, when a local embedding model is provisioned, its model name, dimension
-- and vector. Proposals are draft candidates kept apart from saved user
-- revisions; only deterministic validation decides whether one is usable.

create table if not exists app.capabilities (
  id uuid primary key,
  app text not null check (app in ('invoice-intake', 'lead-qualification')),
  key text not null check (key ~ '^[a-z][a-z0-9_.]*$'),
  op text not null check (op ~ '^[a-z][a-z0-9_.]*@[0-9]+$'),
  version integer not null check (version > 0),
  title text not null check (char_length(title) between 1 and 120),
  description text not null check (char_length(description) between 1 and 600),
  profiles jsonb not null default '["desktop"]'::jsonb,
  input_schema jsonb not null default '{}'::jsonb,
  output_schema jsonb not null default '{}'::jsonb,
  doc_version text not null check (char_length(doc_version) between 1 and 40),
  namespace text not null default 'reference' check (namespace = 'reference'),
  state text not null default 'active' check (state in ('active', 'deprecated')),
  created_at timestamptz not null default now(),
  unique (app, key, version),
  unique (app, op, version)
);

create table if not exists app.catalog_chunks (
  id uuid primary key,
  capability_id uuid not null references app.capabilities (id) on delete cascade,
  chunk_index integer not null check (chunk_index >= 0),
  lexical_document text not null check (char_length(lexical_document) between 1 and 4000),
  embedding_model text,
  embedding_dimension integer,
  embedding jsonb,
  unique (capability_id, chunk_index),
  check ((embedding_model is null and embedding_dimension is null and embedding is null)
      or (embedding_model is not null and embedding_dimension = 384 and embedding is not null))
);

create table if not exists app.proposals (
  id uuid primary key,
  workspace_id uuid not null references app.workspaces (id) on delete cascade,
  analysis_id uuid not null,
  capability_app text not null check (capability_app in ('invoice-intake', 'lead-qualification')),
  revision integer not null check (revision > 0),
  state text not null default 'draft' check (state in ('draft', 'needs_manual', 'rejected')),
  payload jsonb not null default '{}'::jsonb,
  issues jsonb not null default '[]'::jsonb,
  evidence_links jsonb not null default '[]'::jsonb,
  attempts integer not null default 0 check (attempts between 0 and 2),
  provider text not null default 'local' check (char_length(provider) between 1 and 64),
  model_manifest_id uuid,
  created_by uuid not null references auth.users (id) on delete cascade,
  created_at timestamptz not null default now(),
  unique (analysis_id, revision),
  unique (id, workspace_id),
  foreign key (analysis_id, workspace_id) references app.analyses (id, workspace_id) on delete cascade,
  foreign key (model_manifest_id, workspace_id) references app.model_manifests (id, workspace_id) on delete set null
);

create index if not exists proposals_analysis_idx on app.proposals (analysis_id, revision desc);
alter table app.capabilities enable row level security;
alter table app.capabilities force row level security;
alter table app.catalog_chunks enable row level security;
alter table app.catalog_chunks force row level security;
alter table app.proposals enable row level security;
alter table app.proposals force row level security;

-- Cards and chunks are public reference material; they carry no tenant rows.
drop policy if exists capabilities_api_select on app.capabilities;
create policy capabilities_api_select on app.capabilities for select to flowforge_api using (true);
drop policy if exists chunks_api_select on app.catalog_chunks;
create policy chunks_api_select on app.catalog_chunks for select to flowforge_api using (true);

drop policy if exists proposals_api_select on app.proposals;
create policy proposals_api_select on app.proposals for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists proposals_api_insert on app.proposals;
create policy proposals_api_insert on app.proposals for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists proposals_api_update on app.proposals;
create policy proposals_api_update on app.proposals for update to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()))
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

grant select on app.capabilities to flowforge_api;
grant select on app.catalog_chunks to flowforge_api;
grant select, insert, update on app.proposals to flowforge_api;

revoke all on app.capabilities from anon;
revoke all on app.capabilities from authenticated;
revoke all on app.catalog_chunks from anon;
revoke all on app.catalog_chunks from authenticated;
revoke all on app.proposals from anon;
revoke all on app.proposals from authenticated;
