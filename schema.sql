-- OPTIONAL: run this once in the Supabase SQL Editor BEFORE first use.
-- (The app also creates these tables by itself, but this version turns on Row Level Security
--  so the tables are NOT reachable through Supabase's public API. The app connects as the
--  database owner, which still works.)

CREATE TABLE IF NOT EXISTS snapshots (
    snapshot_id      SERIAL PRIMARY KEY,
    project_name     TEXT NOT NULL,
    data_date        DATE NOT NULL,
    uploaded_at      TIMESTAMP,
    file_hash        VARCHAR(64),
    baseline_label   TEXT,
    pct_metric       TEXT,
    weight_basis     TEXT,
    planned_pct      DOUBLE PRECISION,
    actual_pct       DOUBLE PRECISION,
    spi              DOUBLE PRECISION,
    cpi              DOUBLE PRECISION,
    baseline_finish  DATE,
    forecast_finish  DATE,
    total_activities INTEGER,
    completed        INTEGER,
    in_progress      INTEGER,
    not_started      INTEGER,
    delayed          INTEGER,
    critical         INTEGER,
    CONSTRAINT uq_project_date UNIQUE (project_name, data_date)
);

CREATE TABLE IF NOT EXISTS activity_snapshots (
    snapshot_id        INTEGER NOT NULL REFERENCES snapshots(snapshot_id) ON DELETE CASCADE,
    activity_id        TEXT,
    activity_name      TEXT,
    wbs                TEXT,
    sub_wbs            TEXT,
    activity_code      TEXT,
    discipline         TEXT,
    resource           TEXT,
    status_bucket      TEXT,
    actual_pct         DOUBLE PRECISION,
    weight             DOUBLE PRECISION,
    total_float        DOUBLE PRECISION,
    original_duration  DOUBLE PRECISION,
    remaining_duration DOUBLE PRECISION,
    baseline_start     DATE,
    baseline_finish    DATE,
    actual_start       DATE,
    actual_finish      DATE,
    start              DATE,
    forecast_finish    DATE,
    budgeted_units     DOUBLE PRECISION,
    actual_units       DOUBLE PRECISION,
    budgeted_cost      DOUBLE PRECISION,
    actual_cost        DOUBLE PRECISION
);
CREATE INDEX IF NOT EXISTS ix_activity_snapshots_snapshot_id ON activity_snapshots (snapshot_id);

ALTER TABLE snapshots          ENABLE ROW LEVEL SECURITY;
ALTER TABLE activity_snapshots ENABLE ROW LEVEL SECURITY;
