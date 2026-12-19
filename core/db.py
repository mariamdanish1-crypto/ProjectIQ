"""History storage. Postgres (Supabase) when DATABASE_URL is set, else a local SQLite file."""
import numpy as np
import pandas as pd
from sqlalchemy import (Column, Date, DateTime, Float, ForeignKey, Integer, MetaData, String, Table, Text,
                        UniqueConstraint, create_engine, text)

md = MetaData()
snapshots = Table(
    "snapshots", md,
    Column("snapshot_id", Integer, primary_key=True, autoincrement=True),
    Column("project_name", Text, nullable=False),
    Column("data_date", Date, nullable=False),
    Column("uploaded_at", DateTime),
    Column("file_hash", String(64)),
    Column("baseline_label", Text),
    Column("pct_metric", Text), Column("weight_basis", Text),
    Column("planned_pct", Float), Column("actual_pct", Float), Column("spi", Float), Column("cpi", Float),
    Column("baseline_finish", Date), Column("forecast_finish", Date),
    Column("total_activities", Integer), Column("completed", Integer), Column("in_progress", Integer),
    Column("not_started", Integer), Column("delayed", Integer), Column("critical", Integer),
    UniqueConstraint("project_name", "data_date", name="uq_project_date"),
)
ACT_COLS = ["activity_id", "activity_name", "wbs", "sub_wbs", "activity_code", "discipline", "resource",
            "status_bucket", "actual_pct", "weight", "total_float", "original_duration", "remaining_duration",
            "baseline_start", "baseline_finish", "actual_start", "actual_finish", "start", "forecast_finish",
            "budgeted_units", "actual_units", "budgeted_cost", "actual_cost"]
_TEXT = {"activity_id", "activity_name", "wbs", "sub_wbs", "activity_code", "discipline", "resource", "status_bucket"}
_DATE = {"baseline_start", "baseline_finish", "actual_start", "actual_finish", "start", "forecast_finish"}
activity_snapshots = Table(
    "activity_snapshots", md,
    Column("snapshot_id", Integer, ForeignKey("snapshots.snapshot_id", ondelete="CASCADE"), index=True,
           nullable=False),
    *[Column(c, Text if c in _TEXT else (Date if c in _DATE else Float)) for c in ACT_COLS],
)


def normalise_url(url: str) -> str:
    for old in ("postgres://", "postgresql://"):
        if url.startswith(old):
            return "postgresql+psycopg2://" + url[len(old):]
    return url


def get_engine(url=None):
    if url:
        eng = create_engine(normalise_url(url), pool_pre_ping=True, pool_size=3, max_overflow=2)
    else:
        eng = create_engine("sqlite:///p6_history.db")
    md.create_all(eng)
    return eng


def _py(v):
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return None
    if v is pd.NaT:
        return None
    if isinstance(v, pd.Timestamp):
        return v.date()
    if isinstance(v, np.integer):
        return int(v)
    if isinstance(v, np.floating):
        return None if np.isnan(v) else float(v)
    return v


def _q(eng, sql, **params):
    with eng.connect() as c:
        return pd.read_sql(text(sql), c, params=params)


def snapshot_id(eng, project, data_date):
    r = _q(eng, "SELECT snapshot_id FROM snapshots WHERE project_name=:p AND data_date=:d",
           p=project, d=pd.Timestamp(data_date).date())
    return int(r.iloc[0, 0]) if len(r) else None


def delete_snapshot(eng, sid):
    with eng.begin() as c:
        c.execute(text("DELETE FROM activity_snapshots WHERE snapshot_id=:i"), {"i": int(sid)})
        c.execute(text("DELETE FROM snapshots WHERE snapshot_id=:i"), {"i": int(sid)})


def delete_project(eng, project):
    for sid in _q(eng, "SELECT snapshot_id FROM snapshots WHERE project_name=:p", p=project)["snapshot_id"]:
        delete_snapshot(eng, sid)


def save_snapshot(eng, project, data_date, df, head, file_hash=None, baseline_label=None, replace=False):
    dd = pd.Timestamp(data_date).date()
    existing = snapshot_id(eng, project, dd)
    if existing and not replace:
        raise ValueError("A snapshot for this project and data date already exists.")
    if existing:
        delete_snapshot(eng, existing)
    vals = {"project_name": project, "data_date": dd, "uploaded_at": pd.Timestamp.utcnow().tz_localize(None).to_pydatetime(),
            "file_hash": file_hash, "baseline_label": baseline_label,
            "pct_metric": df["pct_metric"].iloc[0] if len(df) else None,
            "weight_basis": df["weight_basis"].iloc[0] if len(df) else None,
            "planned_pct": head["planned"], "actual_pct": head["actual"], "spi": head["spi"], "cpi": head["cpi"],
            "baseline_finish": head["baseline_finish"], "forecast_finish": head["forecast_finish"],
            "total_activities": head["total"], "completed": head["completed"], "in_progress": head["in_progress"],
            "not_started": head["not_started"], "delayed": head["delayed"], "critical": head["critical"]}
    vals = {k: _py(v) for k, v in vals.items()}
    acts = pd.DataFrame({c: (df[c] if c in df else np.nan) for c in ACT_COLS})
    with eng.begin() as c:
        sid = c.execute(snapshots.insert().values(**vals)).inserted_primary_key[0]
        acts.insert(0, "snapshot_id", sid)
        size = max(1, (900 if eng.dialect.name == "sqlite" else 20000) // len(acts.columns))
        acts.to_sql("activity_snapshots", c, if_exists="append", index=False, method="multi", chunksize=size)
    return int(sid)


def _dates(df, cols):
    for c in cols:
        if c in df:
            df[c] = pd.to_datetime(df[c], errors="coerce")
    return df


def list_projects(eng):
    r = _q(eng, "SELECT project_name, MAX(data_date) AS d FROM snapshots GROUP BY project_name ORDER BY d DESC")
    return list(r["project_name"])


def list_snapshots(eng, project):
    r = _q(eng, "SELECT * FROM snapshots WHERE project_name=:p ORDER BY data_date", p=project)
    return _dates(r, ["data_date", "uploaded_at", "baseline_finish", "forecast_finish"])


def portfolio(eng):
    r = _q(eng, "SELECT * FROM snapshots s WHERE data_date = "
                "(SELECT MAX(data_date) FROM snapshots WHERE project_name = s.project_name) ORDER BY project_name")
    return _dates(r, ["data_date", "baseline_finish", "forecast_finish"])


def load_activities(eng, sid, snap_row=None):
    df = _q(eng, "SELECT * FROM activity_snapshots WHERE snapshot_id=:i", i=int(sid)).drop(columns="snapshot_id")
    df = _dates(df, _DATE)
    if snap_row is not None:
        df["pct_metric"], df["weight_basis"] = snap_row.get("pct_metric"), snap_row.get("weight_basis")
    return df


def previous_snapshot(eng, project, data_date):
    r = _q(eng, "SELECT * FROM snapshots WHERE project_name=:p AND data_date<:d ORDER BY data_date DESC LIMIT 1",
           p=project, d=pd.Timestamp(data_date).date())
    r = _dates(r, ["data_date"])
    return r.iloc[0] if len(r) else None


def activity_history(eng, project, activity_id):
    r = _q(eng, "SELECT s.data_date, a.actual_pct, a.total_float, a.forecast_finish, a.status_bucket "
                "FROM activity_snapshots a JOIN snapshots s ON s.snapshot_id=a.snapshot_id "
                "WHERE s.project_name=:p AND a.activity_id=:a ORDER BY s.data_date", p=project, a=str(activity_id))
    return _dates(r, ["data_date", "forecast_finish"])
