-- B16 · Evidence review, clarification and regeneration.
--
-- A question is asked only when stored evidence competes: two statements about
-- the same threshold with different operators become one explicit comparison
-- question with both citations. A single observed amount is evidence, never a
-- policy. Answers are append-only revisions authored by an authenticated user
-- with the evidence they cited; a newer answer supersedes the previous one by
-- reference. Feedback is private to the workspace and never rewrites an answer.
-- Every table is tenant-scoped with forced row level security and no browser
-- grants, exactly like the rest of app.

create table if not exists app.questions (
  id uuid primary key,
  workspace_id uuid not null,
  analysis_id uuid not null,
  field_path text not null check (char_length(field_path) between 1 and 120),
  reason text not null check (char_length(reason) between 1 and 80),
  prompt text not null check (char_length(prompt) between 1 and 400),
  candidates jsonb not null default '[]'::jsonb,
  citations jsonb not null default '[]'::jsonb,
  evidence_digest text not null check (char_length(evidence_digest) = 64),
  state text not null default 'open' check (state in ('open', 'answered', 'blocked', 'superseded')),
  revision integer not null check (revision > 0),
  resolved_operator text check (resolved_operator is null or resolved_operator in ('gt', 'gte')),
  resolved_value jsonb,
  resolved_currency text check (resolved_currency is null or resolved_currency ~ '^[A-Z]{3}$'),
  resolved_by uuid references auth.users (id) on delete set null,
  resolved_at timestamptz,
  superseded_by uuid,
  consent_revision integer not null default 0,
  created_at timestamptz not null default now(),
  unique (analysis_id, field_path, evidence_digest),
  unique (analysis_id, field_path, revision),
  foreign key (analysis_id, workspace_id) references app.analyses (id, workspace_id) on delete cascade
);

create table if not exists app.answers (
  id uuid primary key,
  workspace_id uuid not null,
  analysis_id uuid not null,
  question_id uuid not null,
  revision integer not null check (revision > 0),
  selected text not null check (char_length(selected) between 1 and 80),
  value jsonb,
  currency text check (currency is null or currency ~ '^[A-Z]{3}$'),
  evidence_ids jsonb not null default '[]'::jsonb,
  author_user_id uuid not null references auth.users (id) on delete cascade,
  supersedes uuid,
  created_at timestamptz not null default now(),
  unique (question_id, revision),
  foreign key (question_id) references app.questions (id) on delete cascade,
  foreign key (analysis_id, workspace_id) references app.analyses (id, workspace_id) on delete cascade
);

create table if not exists app.feedback (
  id uuid primary key default gen_random_uuid(),
  workspace_id uuid not null,
  analysis_id uuid not null,
  question_id uuid,
  actor_user_id uuid not null references auth.users (id) on delete cascade,
  note text not null check (char_length(note) between 1 and 1000),
  created_at timestamptz not null default now(),
  foreign key (question_id) references app.questions (id) on delete set null,
  foreign key (analysis_id, workspace_id) references app.analyses (id, workspace_id) on delete cascade
);

create index if not exists questions_analysis_idx
  on app.questions (analysis_id, field_path, revision desc);
create index if not exists answers_question_idx
  on app.answers (question_id, revision desc);
create index if not exists feedback_analysis_idx
  on app.feedback (analysis_id, created_at);

alter table app.questions enable row level security;
alter table app.questions force row level security;
alter table app.answers enable row level security;
alter table app.answers force row level security;
alter table app.feedback enable row level security;
alter table app.feedback force row level security;

drop policy if exists questions_api_select on app.questions;
create policy questions_api_select on app.questions for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists questions_api_insert on app.questions;
create policy questions_api_insert on app.questions for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists questions_api_update on app.questions;
create policy questions_api_update on app.questions for update to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()))
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

drop policy if exists answers_api_select on app.answers;
create policy answers_api_select on app.answers for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists answers_api_insert on app.answers;
create policy answers_api_insert on app.answers for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists answers_api_update on app.answers;
create policy answers_api_update on app.answers for update to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()))
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

drop policy if exists feedback_api_select on app.feedback;
create policy feedback_api_select on app.feedback for select to flowforge_api
  using (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));
drop policy if exists feedback_api_insert on app.feedback;
create policy feedback_api_insert on app.feedback for insert to flowforge_api
  with check (workspace_id = app.current_workspace_id() and app.is_workspace_member(workspace_id, app.current_user_id()));

grant select, insert, update on app.questions to flowforge_api;
grant select, insert, update on app.answers to flowforge_api;
grant select, insert on app.feedback to flowforge_api;
revoke all on app.questions from anon;
revoke all on app.questions from authenticated;
revoke all on app.answers from anon;
revoke all on app.answers from authenticated;
revoke all on app.feedback from anon;
revoke all on app.feedback from authenticated;
