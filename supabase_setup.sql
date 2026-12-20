-- ProjectIQ tables for Supabase. Paste all of this in SQL Editor and click Run.
-- Safe to run again: it only creates what is missing.

create table if not exists projects (
  project_id  text primary key,
  project_name text not null,
  category    text,
  owner       text,
  department  text,
  manager     text,
  status      text,
  stage       text,
  budget      double precision,
  scope       text,
  created_at  text not null,
  updated_at  text not null
);

create table if not exists uploads (
  upload_id   bigint generated always as identity primary key,
  project_id  text not null references projects(project_id),
  filename    text,
  source_type text,
  file_b64    text,
  data_date   text,
  note        text,
  metadata    text,
  uploaded_at text not null
);

create table if not exists activities (
  row_id             bigint generated always as identity primary key,
  upload_id          bigint not null references uploads(upload_id) on delete cascade,
  project_id         text not null,
  activity_id        text,
  wbs                text,
  activity_name      text,
  status             text,
  start              text,
  finish             text,
  actual_start       text,
  actual_finish      text,
  baseline_start     text,
  baseline_finish    text,
  original_duration  double precision,
  remaining_duration double precision,
  duration_pct       double precision,
  physical_pct       double precision,
  planned_pct        double precision,
  total_float_days   double precision,
  is_critical        integer,
  resource_name      text,
  raw_json           text
);

create table if not exists risks (
  risk_id     bigint generated always as identity primary key,
  project_id  text,
  title       text,
  description text,
  kind        text,
  impact      text,
  probability text,
  owner       text,
  mitigation  text,
  target_date text,
  status      text,
  created_at  text
);

create table if not exists lessons (
  lesson_id         bigint generated always as identity primary key,
  project_id        text,
  category          text,
  issue             text,
  root_cause        text,
  impact            text,
  corrective_action text,
  recommendation    text,
  evidence          text,
  created_at        text
);

-- Makes loading faster
create index if not exists idx_uploads_project    on uploads(project_id);
create index if not exists idx_activities_upload  on activities(upload_id);
create index if not exists idx_activities_project on activities(project_id);

-- Let the app (using the publishable key) read and write these tables
alter table projects   disable row level security;
alter table uploads    disable row level security;
alter table activities disable row level security;
alter table risks      disable row level security;
alter table lessons    disable row level security;
