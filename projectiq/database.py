"""ProjectIQ database layer - Supabase (PostgreSQL) version.

Same function names as the old SQLite version, so app.py does not need to change.
Needs two secrets: SUPABASE_URL and SUPABASE_KEY.
"""
import os
import json
import base64
import zlib
from datetime import datetime
from functools import lru_cache

import numpy as np
import pandas as pd
import streamlit as st
from supabase import create_client

PAGE = 1000   # Supabase returns max 1000 rows per request, so we read in pages
CHUNK = 100   # how many activity rows we send per insert (small = safer)


# ---------- connection ----------

def _secret(name):
    try:
        value = st.secrets[name]
    except Exception:
        value = os.environ.get(name)
    return str(value).strip().strip('"').strip("'") if value else None


@lru_cache(maxsize=1)
def client():
    url = _secret("SUPABASE_URL")
    key = _secret("SUPABASE_KEY")
    if not url or not key:
        raise RuntimeError("SUPABASE_URL or SUPABASE_KEY is missing in secrets.")
    url = url.rstrip("/")
    if not url.startswith("https://") or not url.endswith(".supabase.co"):
        raise RuntimeError("SUPABASE_URL must look like https://xxxx.supabase.co (nothing after .co).")
    return create_client(url, key)


def init_db():
    """Checks the Supabase connection. Tables are created once with the SQL script."""
    try:
        client().table("projects").select("project_id").limit(1).execute()
    except Exception as e:
        st.error(
            "Cannot connect to Supabase. Check SUPABASE_URL and SUPABASE_KEY in Secrets, "
            "and make sure the tables were created.\n\nDetails: " + str(e)
        )
        st.stop()


# ---------- helpers ----------

def _now():
    return datetime.utcnow().isoformat(timespec="seconds")


def _clean(v):
    """Turns pandas/numpy values into plain Python values that JSON accepts."""
    if v is None:
        return None
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, np.integer):
        return int(v)
    if isinstance(v, (float, np.floating)):
        return None if (np.isnan(v) or np.isinf(v)) else float(v)
    if isinstance(v, (str, int)):
        return v
    try:
        if not isinstance(v, (list, dict, tuple, set)) and pd.isna(v):
            return None
    except Exception:
        pass
    if isinstance(v, (pd.Timestamp, datetime)):
        return v.isoformat()
    return str(v)


def _fetch_all(make_query):
    """Reads every row, page by page. make_query() must return a fresh ordered query."""
    rows, start = [], 0
    while True:
        data = make_query().range(start, start + PAGE - 1).execute().data or []
        rows += data
        if len(data) < PAGE:
            break
        start += PAGE
    return rows


# ---------- projects ----------

def save_project(pid, name, category="", owner="", dept="", manager="", status="", stage="", budget=None, scope="",
                 actual_spend=None, status_override=None):
    now = _now()
    fields = {
        "project_name": name, "category": category, "owner": owner, "department": dept,
        "manager": manager, "status": status or "", "stage": stage,
        "budget": _clean(budget), "scope": scope, "updated_at": now,
    }
    extra = {"actual_spend": _clean(actual_spend), "status_override": status_override or ""}
    existing = get_project(pid)

    def write(payload):
        if existing:
            client().table("projects").update(payload).eq("project_id", pid).execute()
        else:
            client().table("projects").insert({"project_id": pid, "created_at": now, **payload}).execute()

    try:
        write({**fields, **extra})
    except Exception as ex:
        if "actual_spend" in str(ex) or "status_override" in str(ex):
            write(fields)          # the v2 SQL has not been run yet: save without the two new fields
        else:
            raise


def list_projects():
    return _fetch_all(lambda: client().table("projects").select("*").order("updated_at", desc=True))


def get_project(pid):
    data = client().table("projects").select("*").eq("project_id", pid).limit(1).execute().data
    return data[0] if data else None


# ---------- uploads and activities ----------

ACTIVITY_FIELDS = [
    "activity_id", "wbs", "activity_name", "status", "start", "finish", "actual_start",
    "actual_finish", "baseline_start", "baseline_finish", "original_duration",
    "remaining_duration", "duration_pct", "physical_pct", "planned_pct",
    "total_float_days", "is_critical", "resource_name",
]


def save_upload(pid, filename, blob, data_date, note, meta, df):
    res = client().table("uploads").insert({
        "project_id": pid,
        "filename": filename,
        "source_type": meta.get("source_type"),
        "file_b64": base64.b64encode(zlib.compress(blob, 9)).decode("ascii"),  # compressed copy of the original file
        "data_date": data_date,
        "note": note,
        "metadata": json.dumps(meta, default=str),
        "uploaded_at": _now(),
    }).execute()
    uid = res.data[0]["upload_id"]

    try:
        batch = []
        for _, r in df.iterrows():
            row = {"upload_id": uid, "project_id": pid}
            for k in ACTIVITY_FIELDS:
                v = _clean(r.get(k))
                if k == "is_critical" and v is not None:
                    v = int(bool(v))
                row[k] = v
            row["raw_json"] = json.dumps(r.to_dict(), default=str)
            batch.append(row)
            if len(batch) >= CHUNK:
                client().table("activities").insert(batch).execute()
                batch = []
        if batch:
            client().table("activities").insert(batch).execute()
    except Exception:
        # do not leave a half-saved upload behind
        try:
            client().table("uploads").delete().eq("upload_id", uid).execute()  # activities are removed with it
        except Exception:
            pass
        raise
    return uid


def latest_upload(pid):
    data = (client().table("uploads")
            .select("upload_id,filename,source_type,data_date,note,uploaded_at")
            .eq("project_id", pid).order("upload_id", desc=True).limit(1).execute().data)
    return data[0] if data else None


def load_activities(pid, uid=None):
    if uid is None:
        last = latest_upload(pid)
        if not last:
            return pd.DataFrame()
        uid = last["upload_id"]
    rows = _fetch_all(lambda: client().table("activities").select("*")
                      .eq("project_id", pid).eq("upload_id", uid).order("row_id"))
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    if "raw_json" in df:
        raw = df["raw_json"].apply(lambda x: json.loads(x) if x else {})
        extras = pd.json_normalize(raw)
        for col in extras:
            if col not in df:
                df[col] = extras[col]
    return df


def upload_history():
    return _fetch_all(lambda: client().table("uploads")
                      .select("upload_id,project_id,filename,source_type,data_date,note,uploaded_at")
                      .order("upload_id", desc=True))


# ---------- risks ----------

def _project_names():
    return {p["project_id"]: p["project_name"] for p in list_projects()}


def add_risk(pid, title, desc, kind, impact, prob, owner, mitigation, due, status):
    client().table("risks").insert({
        "project_id": pid, "title": title, "description": desc, "kind": kind,
        "impact": impact, "probability": prob, "owner": owner, "mitigation": mitigation,
        "target_date": due, "status": status, "created_at": _now(),
    }).execute()


def list_risks():
    rows = _fetch_all(lambda: client().table("risks").select("*").order("risk_id", desc=True))
    names = _project_names()
    for r in rows:
        r["project_name"] = names.get(r.get("project_id"))
    return rows


# ---------- lessons ----------

def add_lesson(pid, category, issue, cause, impact, action, recommendation, evidence):
    client().table("lessons").insert({
        "project_id": pid, "category": category, "issue": issue, "root_cause": cause,
        "impact": impact, "corrective_action": action, "recommendation": recommendation,
        "evidence": evidence, "created_at": _now(),
    }).execute()


def list_lessons():
    rows = _fetch_all(lambda: client().table("lessons").select("*").order("lesson_id", desc=True))
    names = _project_names()
    for r in rows:
        r["project_name"] = names.get(r.get("project_id"))
    return rows


# ---------- summaries ----------

def portfolio_summary():
    ps = list_projects()
    statuses = [(p.get("status") or "").lower() for p in ps]
    return {
        "total": len(ps),
        "ongoing": sum(x == "ongoing" for x in statuses),
        "completed": sum(x == "completed" for x in statuses),
        "not_started": sum(x == "not started" for x in statuses),
    }


def portfolio_frame():
    return pd.DataFrame([{
        "project_id": p["project_id"], "project_name": p["project_name"],
        "category": p["category"], "department": p["department"],
        "status": p["status"], "manager": p["manager"],
    } for p in list_projects()])


# ---------- saved AI outputs (summary and agent runs) ----------

def save_ai_output(pid, uid, kind, content):
    res = client().table("ai_outputs").insert({
        "project_id": pid, "upload_id": uid, "kind": kind,
        "content": content if isinstance(content, str) else json.dumps(content, default=str),
        "created_at": _now(),
    }).execute()
    return res.data[0]["output_id"]


def update_ai_output(output_id, content):
    client().table("ai_outputs").update(
        {"content": content if isinstance(content, str) else json.dumps(content, default=str)}
    ).eq("output_id", output_id).execute()


def latest_ai_output(pid, uid, kind):
    """Most recent saved output of this kind for this schedule, or None."""
    data = (client().table("ai_outputs").select("*").eq("project_id", pid).eq("upload_id", uid)
            .eq("kind", kind).order("output_id", desc=True).limit(1).execute().data)
    return data[0] if data else None


# ---------- snapshots (uploads with their stored summary) ----------

def _parse_meta(u):
    try:
        meta = json.loads(u.get("metadata") or "{}")
    except Exception:
        meta = {}
    u["summary"] = meta.get("summary")
    u["meta"] = meta
    return u


def list_snapshots(pid=None):
    """All uploads (newest first) with their stored summary. No activity rows are loaded."""
    def q():
        x = client().table("uploads").select("upload_id,project_id,filename,source_type,data_date,note,uploaded_at,metadata")
        if pid:
            x = x.eq("project_id", pid)
        return x.order("upload_id", desc=True)
    return [_parse_meta(u) for u in _fetch_all(q)]


def update_upload_meta(upload_id, meta):
    client().table("uploads").update({"metadata": json.dumps(meta, default=str)}).eq("upload_id", upload_id).execute()


def get_project_by_name(name):
    key = str(name or "").strip().lower()
    for p in list_projects():
        if (p.get("project_name") or "").strip().lower() == key:
            return p
    return None


def next_project_id():
    used = {p["project_id"] for p in list_projects()}
    n = len(used) + 1
    while f"P{n:03d}" in used:
        n += 1
    return f"P{n:03d}"


def delete_upload(upload_id):
    """Deletes one snapshot and its activities. Activities go in small batches so it never times out."""
    c = client()
    while True:
        ids = [r["row_id"] for r in (c.table("activities").select("row_id").eq("upload_id", upload_id).limit(500).execute().data or [])]
        if not ids:
            break
        c.table("activities").delete().in_("row_id", ids).execute()
    c.table("uploads").delete().eq("upload_id", upload_id).execute()


def delete_project(pid):
    """Deletes a project with all its snapshots, risks, lessons and saved AI outputs."""
    c = client()
    for u in _fetch_all(lambda: c.table("uploads").select("upload_id").eq("project_id", pid).order("upload_id")):
        delete_upload(u["upload_id"])
    c.table("risks").delete().eq("project_id", pid).execute()
    c.table("lessons").delete().eq("project_id", pid).execute()
    try:
        c.table("ai_outputs").delete().eq("project_id", pid).execute()
    except Exception:
        pass   # table may not exist yet
    c.table("projects").delete().eq("project_id", pid).execute()
