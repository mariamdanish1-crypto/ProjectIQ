-- ProjectIQ v2: run once in Supabase (SQL Editor, New query, Run). Safe to run again.

-- 1) two new project fields (actual spend and status override)
alter table projects add column if not exists actual_spend double precision;
alter table projects add column if not exists status_override text;

-- 2) saved AI summaries and Schedule Agent runs
create table if not exists ai_outputs (
  output_id  bigint generated always as identity primary key,
  project_id text not null,
  upload_id  bigint not null,
  kind       text not null,      -- 'summary' or 'agent'
  content    text not null,
  created_at text not null
);
create index if not exists idx_ai_outputs_lookup on ai_outputs(project_id, upload_id, kind);
alter table ai_outputs disable row level security;

-- 3) more time for big uploads and deletes
alter role anon set statement_timeout = '120s';
alter role authenticated set statement_timeout = '120s';
notify pgrst, 'reload config';
