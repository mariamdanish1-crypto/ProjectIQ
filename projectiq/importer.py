"""Import a schedule file as a snapshot, load/clear demo data, and keep stored summaries up to date."""
from . import database as db
from .demo import PROJECTS, make_snapshot
from .parsers import parse_schedule
from .summary import snapshot_summary


def read_file(blob, filename):
    """Parses a file. Returns (activities, meta). meta holds the detected project name and data date."""
    return parse_schedule(blob, filename)


def import_snapshot(df, meta, filename, blob, name, data_date, note=""):
    """Saves the file as a snapshot. A project with the same name is updated, otherwise a new one is created."""
    existing = db.get_project_by_name(name)
    if existing:
        pid = existing["project_id"]
    else:
        pid = db.next_project_id()
        db.save_project(pid, name.strip())
    summary = snapshot_summary(df, data_date)
    uid = db.save_upload(pid, filename, blob, str(data_date), note, {**meta, "summary": summary}, df)
    return pid, uid, summary


def refresh_summaries():
    """Calculates the stored summary for snapshots that have none (uploaded before summaries existed)."""
    n = 0
    for u in db.list_snapshots():
        if u.get("summary") is None:
            df = db.load_activities(u["project_id"], u["upload_id"])
            if not df.empty:
                meta = dict(u.get("meta") or {})
                meta["summary"] = snapshot_summary(df, u["data_date"])
                db.update_upload_meta(u["upload_id"], meta)
                n += 1
    return n


def load_demo():
    """Creates the four DEMO projects with three snapshots each. Skips ones that already exist."""
    made = 0
    for p in PROJECTS:
        if db.get_project(p["pid"]) or db.get_project_by_name(p["name"]):
            continue
        db.save_project(p["pid"], p["name"], p["category"], p["owner"], p["department"], p["manager"], "", p["stage"], p["budget"], p["scope"],
                        actual_spend=p["spend"])
        for k, (dd, perf, slip) in enumerate(p["snaps"]):
            df = make_snapshot(int(p["pid"][1:]) * 11, p, dd, perf, slip)
            src = "Primavera P6 XER (demo)" if p["source"] == "Primavera P6" else "Microsoft Project XML (demo)"
            ext = "xer" if p["source"] == "Primavera P6" else "xml"
            db.save_upload(p["pid"], f"demo_{dd}.{ext}", b"", dd, "Synthetic demo data", {"source_type": src, "demo": True, "summary": snapshot_summary(df, dd)}, df)
        made += 1
    return made


def clear_demo():
    n = 0
    for p in db.list_projects():
        if str(p.get("project_name", "")).startswith("DEMO "):
            db.delete_project(p["project_id"])
            n += 1
    return n
