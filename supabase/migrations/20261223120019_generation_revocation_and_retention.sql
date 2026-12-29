-- R05 · Generation-scoped purge queue and retention deadlines (A4-08, A2-05).
--
-- A purge job is a durable queue row: the tombstone, the revoked decisions and
-- the job are written in one transaction. Derived rows are removed in resumable
-- analysis pages, then bytes, and a failed task is retried with `attempts`.
-- A delayed task for an older generation is marked `superseded` instead of
-- touching a newer generation.

alter table app.purge_jobs add column if not exists generation integer not null default 1;
alter table app.purge_jobs add column if not exists attempts integer not null default 0;
alter table app.purge_jobs add column if not exists next_attempt_at timestamptz;
alter table app.purge_jobs add column if not exists updated_at timestamptz not null default now();

do $checks$
begin
  alter table app.purge_jobs drop constraint if exists purge_jobs_state_check;
  alter table app.purge_jobs
    add constraint purge_jobs_state_check
    check (state in ('scheduled', 'running', 'done', 'failed', 'superseded'));
end
$checks$;

create index if not exists purge_jobs_due
  on app.purge_jobs (state, next_attempt_at, scheduled_at);
